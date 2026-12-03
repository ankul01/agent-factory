"""Coder provider router with automatic fallback."""

from __future__ import annotations

import logging
import os
import re
from typing import Any

import httpx

from factory_engine.coders.base import CoderError, CoderProvider, CoderResult
from factory_engine.coders.cursor import CursorCloudCoder
from factory_engine.coders.gemini_cli import GeminiCliCoder
from factory_engine.cursor.client import CursorClientError

logger = logging.getLogger(__name__)

DEFAULT_ORDER: list[str] = ["cursor", "gemini_cli"]

_PROVIDER_REGISTRY: dict[str, type[CursorCloudCoder | GeminiCliCoder]] = {
    "cursor": CursorCloudCoder,
    "gemini_cli": GeminiCliCoder,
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
    ) -> None:
        self.last_used_provider = None
        self.fallback_occurred = False
        self.fallback_from = None
        self.last_used_model = None
        if providers is not None:
            self._providers = providers
            return
        if candidates is not None:
            built: list[CoderProvider] = []
            for name, model in candidates:
                cls = _PROVIDER_REGISTRY.get(name)
                if cls is None:
                    raise ValueError(f"Unknown coder provider: {name}")
                if name == "cursor":
                    built.append(CursorCloudCoder(model=model))
                else:
                    built.append(cls())
            self._providers = built
            return
        if provider_names is not None:
            names = provider_names
        else:
            names = list(DEFAULT_ORDER)
        built = []
        for name in names:
            cls = _PROVIDER_REGISTRY.get(name)
            if cls is None:
                raise ValueError(f"Unknown coder provider: {name}")
            built.append(cls())
        self._providers = built

    def dispatch(self, task_context: dict[str, Any]) -> CoderResult:
        errors: list[str] = []
        failed_providers: list[str] = []
        last_exc: BaseException | None = None
        self.last_used_provider = None
        self.fallback_occurred = False
        self.fallback_from = None
        self.last_used_model = None
        for provider in self._providers:
            if isinstance(provider, CursorCloudCoder):
                cursor_key = (
                    task_context.get("cursor_api_key") or os.getenv("CURSOR_API_KEY") or ""
                ).strip()
                if not cursor_key:
                    logger.info("Cursor skipped – no API key")
                    continue
            ctx = task_context
            if provider.name == "gemini_cli":
                gemini_prompt = task_context.get("prompt_gemini_cli")
                if isinstance(gemini_prompt, str) and gemini_prompt.strip():
                    ctx = {**task_context, "prompt": gemini_prompt}
            ctx_with_model = dict(ctx)
            if isinstance(provider, CursorCloudCoder) and provider.model:
                ctx_with_model["model"] = provider.model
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
            if isinstance(provider, CursorCloudCoder):
                raw_model = ctx_with_model.get("model")
                if isinstance(raw_model, str) and raw_model.strip():
                    self.last_used_model = raw_model.strip()
                elif provider.model:
                    self.last_used_model = provider.model
                else:
                    self.last_used_model = None
            else:
                self.last_used_model = None
            logger.info("Coder dispatch succeeded via provider %s", provider.name)
            if errors:
                self.fallback_occurred = True
                self.fallback_from = failed_providers[0] if failed_providers else None
            return result

        detail = "; ".join(errors) if errors else "no providers configured"
        if last_exc is not None:
            raise RuntimeError(f"All coder providers failed: {detail}") from last_exc
        raise RuntimeError(f"All coder providers failed: {detail}")