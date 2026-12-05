"""Shared CLI subprocess timeout resolution for coder providers."""

from __future__ import annotations

import logging
import os
from typing import Any

logger = logging.getLogger(__name__)

GENERIC_TIMEOUT_ENV = "CODER_FALLBACK_TIMEOUT_SEC"
DEFAULT_CLI_TIMEOUT_SEC = 600.0


def _parse_positive_int(raw: str) -> float | None:
    text = raw.strip()
    if not text:
        return None
    try:
        parsed = float(int(text))
    except ValueError:
        return None
    if parsed <= 0:
        return None
    return parsed


def _is_invalid_timeout_scalar(raw: object) -> bool:
    if isinstance(raw, bool):
        return True
    if isinstance(raw, float):
        return True
    return False


def _env_timeout(name: str) -> tuple[float, str] | None:
    raw = os.getenv(name)
    if raw is None or not str(raw).strip():
        return None
    parsed = _parse_positive_int(str(raw))
    if parsed is None:
        logger.info("Invalid %s=%r; trying next timeout source", name, raw)
        return None
    return parsed, f"env:{name}"


def resolve_cli_timeout(
    task_context: dict[str, Any],
    *,
    env_aliases: tuple[str, ...] = (),
) -> tuple[float, str]:
    """Return ``(timeout_sec, source)`` for CLI subprocess dispatch."""
    generic = _env_timeout(GENERIC_TIMEOUT_ENV)
    if generic is not None:
        return generic

    for alias in env_aliases:
        hit = _env_timeout(alias)
        if hit is not None:
            return hit

    route_raw = task_context.get("route_timeout_sec")
    if route_raw is not None and str(route_raw).strip():
        if _is_invalid_timeout_scalar(route_raw):
            logger.info(
                "Invalid route_timeout_sec=%r; trying next timeout source",
                route_raw,
            )
        else:
            parsed = _parse_positive_int(str(route_raw))
            if parsed is not None:
                return parsed, "config"
            logger.info(
                "Invalid route_timeout_sec=%r; trying next timeout source",
                route_raw,
            )

    for key in ("cli_timeout_sec", "gemini_cli_timeout_sec"):
        stage_raw = task_context.get(key)
        if stage_raw is not None and str(stage_raw).strip():
            if _is_invalid_timeout_scalar(stage_raw):
                logger.info("Invalid %s=%r; trying next timeout source", key, stage_raw)
                continue
            try:
                stage_val = float(int(stage_raw))
            except (TypeError, ValueError):
                logger.info("Invalid %s=%r; trying next timeout source", key, stage_raw)
                continue
            if stage_val > 0:
                return stage_val, "stage"
            logger.info("Invalid %s=%r; trying next timeout source", key, stage_raw)

    return DEFAULT_CLI_TIMEOUT_SEC, "default"