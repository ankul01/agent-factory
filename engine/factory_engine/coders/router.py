"""Coder provider router with automatic fallback."""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import replace
from typing import Any

import httpx

from factory_engine.coders.base import CoderError, CoderFallbackError, CoderProvider, CoderResult
from factory_engine.coders.cursor import CursorCloudCoder
from factory_engine.coders.custom_cli import CustomCliCoder
from factory_engine.coders.gemini_cli import GeminiCliCoder
from factory_engine.config import ResolvedCoderRoute
from factory_engine.cursor.client import CursorClientError

logger = logging.getLogger(__name__)

DEFAULT_ORDER: list[str] = ["cursor", "gemini_cli"]

_PROVIDER_REGISTRY: dict[str, Callable[..., CoderProvider]] = {
    "cursor": CursorCloudCoder,
    "gemini_cli": GeminiCliCoder,
    "custom_cli": CustomCliCoder,
}


def _http_status_from_cursor_error(exc: CursorClientError) -> int | None:
    match = re.search(r"HTTP (\d+)", str(exc))
    if not match:
        return None
    return int(match.group(1))


def _auth_fatal_status(exc: BaseException) -> bool:
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code in (401, 403)
    if isinstance(exc, CursorClientError):
        code = _http_status_from_cursor_error(exc)
        return code in (401, 403)
    return False


def _is_fallback_error(exc: BaseException) -> bool:
    if isinstance(exc, CoderFallbackError):
        return True
    if isinstance(exc, CoderError):
        return False
    if _auth_fatal_status(exc):
        return False
    if isinstance(exc, (httpx.TimeoutException, TimeoutError)):
        return True
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        return code == 400 or code == 429 or code >= 500
    if isinstance(exc, CursorClientError):
        msg = str(exc)
        if "transport error" in msg:
            return True
        code = _http_status_from_cursor_error(exc)
        if code is None:
            return False
        return code == 400 or code == 429 or code >= 500
    return False


class CoderRouter:
    """Try coder providers in order until one succeeds."""

    last_used_provider: str | None
    fallback_occurred: bool
    fallback_from: str | None
    last_used_model: str | None

    def __init__(
        self,
        providers: list[CoderProvider] | None = None,
        provider_names: list[str] | None = None,
        candidates: list[tuple[str, str | None]] | None = None,
        routes: list[ResolvedCoderRoute] | None = None,
    ) -> None:
        self.last_used_provider = None
        self.fallback_occurred = False
        self.fallback_from = None
        self.last_used_model = None
        if providers is not None:
            self._providers = providers
            return

        def _build(
            name: str,
            model: str | None,
            model_params: list | None,
            timeout_sec: int | None,
        ) -> CoderProvider:
            cls = _PROVIDER_REGISTRY.get(name)
            if cls is None:
                raise ValueError(f"Unknown coder provider: {name}")
            param_dicts = (
                [{"id": p.id, "value": p.value} for p in model_params]
                if model_params
                else None
            )
            if name == "cursor":
                return cls(model=model, model_params=param_dicts, timeout_sec=timeout_sec)
            return cls(model=model, timeout_sec=timeout_sec)

        if routes is not None:
            self._providers = [
                _build(r.provider, r.model, r.model_params, r.timeout_sec) for r in routes
            ]
            return
        if candidates is not None:
            self._providers = [_build(name, model, None, None) for name, model in candidates]
            return
        if provider_names is not None:
            names = provider_names
        else:
            names = list(DEFAULT_ORDER)
        self._providers = [_build(name, None, None, None) for name in names]

    def dispatch(self, task_context: dict[str, Any]) -> CoderResult:
        errors: list[str] = []
        failed_providers: list[str] = []
        last_exc: BaseException | None = None
        self.last_used_provider = None
        self.fallback_occurred = False
        self.fallback_from = None
        self.last_used_model = None

        stage_default_raw = task_context.get("model") or task_context.get("cursor_model")
        if not (isinstance(stage_default_raw, str) and stage_default_raw.strip()):
            stage_default_model: str | None = None
        else:
            stage_default_model = stage_default_raw.strip()

        for provider in self._providers:
            skip_reason_fn = getattr(provider, "skip_reason", None)
            if callable(skip_reason_fn):
                reason = skip_reason_fn(task_context)
                if reason:
                    skip_log_fn = getattr(provider, "skip_log_message", None)
                    if callable(skip_log_fn):
                        logger.info("%s", skip_log_fn(reason))
                    else:
                        logger.info("%s skipped – %s", provider.name, reason)
                    continue

            prompt_style = getattr(provider, "prompt_style", "cloud_agent")
            ctx = dict(task_context)
            if prompt_style == "local_cli":
                local_prompt = task_context.get("prompt_local_cli") or task_context.get(
                    "prompt_gemini_cli"
                )
                if isinstance(local_prompt, str) and local_prompt.strip():
                    ctx = {**task_context, "prompt": local_prompt}

            provider_model = getattr(provider, "model", None)
            accepts_default = bool(getattr(provider, "accepts_default_model", False))
            if isinstance(provider_model, str) and provider_model.strip():
                effective_model: str | None = provider_model.strip()
            elif accepts_default:
                effective_model = stage_default_model
            else:
                effective_model = None

            provider_params = getattr(provider, "model_params", None)
            ctx_with_model = {
                **ctx,
                "model": effective_model,
                "model_params": provider_params,
            }
            route_timeout = getattr(provider, "route_timeout_sec", None)
            ctx_with_model["route_timeout_sec"] = route_timeout

            try:
                result = provider.dispatch(ctx_with_model)
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                err_summary = f"{provider.name}: {exc}"
                errors.append(err_summary)
                failed_providers.append(provider.name)
                if _auth_fatal_status(exc):
                    logger.error(
                        "Coder provider %s auth failure; not falling back",
                        provider.name,
                    )
                    raise
                logger.warning("Coder provider %s failed: %s", provider.name, type(exc).__name__)
                if isinstance(exc, CoderError):
                    raise
                if _is_fallback_error(exc):
                    continue
                if len(errors) == 1:
                    raise
                continue

            self.last_used_provider = provider.name
            self.last_used_model = effective_model
            logger.info("Coder dispatch succeeded via provider %s", provider.name)
            if errors:
                self.fallback_occurred = True
                self.fallback_from = failed_providers[0] if failed_providers else None
            resolved_model = result.model if result.model else effective_model
            return replace(result, model=resolved_model)

        detail = "; ".join(errors) if errors else "no providers configured"
        if last_exc is not None:
            raise RuntimeError(f"All coder providers failed: {detail}") from last_exc
        raise RuntimeError(f"All coder providers failed: {detail}")