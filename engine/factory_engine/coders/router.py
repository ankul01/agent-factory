"""Coder provider router with automatic fallback."""

from __future__ import annotations

import logging
import re
from typing import Any

import httpx

from factory_engine.coders.base import CoderProvider, CoderResult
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


def _is_fallback_error(exc: BaseException) -> bool:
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

    def __init__(
        self,
        providers: list[CoderProvider] | None = None,
        provider_names: list[str] | None = None,
    ) -> None:
        if providers is not None:
            self._providers = providers
            return
        names = provider_names if provider_names is not None else DEFAULT_ORDER
        built: list[CoderProvider] = []
        for name in names:
            cls = _PROVIDER_REGISTRY.get(name)
            if cls is None:
                raise ValueError(f"Unknown coder provider: {name}")
            built.append(cls())
        self._providers = built

    def dispatch(self, task_context: dict[str, Any]) -> CoderResult:
        errors: list[str] = []
        last_exc: BaseException | None = None
        for provider in self._providers:
            ctx = task_context
            if provider.name == "gemini_cli":
                gemini_prompt = task_context.get("prompt_gemini_cli")
                if isinstance(gemini_prompt, str) and gemini_prompt.strip():
                    ctx = {**task_context, "prompt": gemini_prompt}
            try:
                result = provider.dispatch(ctx)
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                err_summary = f"{provider.name}: {exc}"
                errors.append(err_summary)
                logger.warning("Coder provider %s failed: %s", provider.name, type(exc).__name__)
                if _is_fallback_error(exc):
                    continue
                if len(errors) == 1:
                    raise
                continue
            logger.info("Coder dispatch succeeded via provider %s", provider.name)
            return result

        detail = "; ".join(errors) if errors else "no providers configured"
        if last_exc is not None:
            raise RuntimeError(f"All coder providers failed: {detail}") from last_exc
        raise RuntimeError(f"All coder providers failed: {detail}")