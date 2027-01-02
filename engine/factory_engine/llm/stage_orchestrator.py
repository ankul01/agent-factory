"""Stage-aware LLM execution: Cursor CLI, optional Cloud bridge, HTTP routes."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from factory_engine.coders.git_ops import scrub_cli_secrets
from factory_engine.coders.router import _auth_fatal_status, _is_fallback_error
from factory_engine.config import FactoryConfig, model_params_as_dicts, resolve_llm_stage
from factory_engine.cursor.model_spec import cursor_model_for_cli, parse_cursor_model
from factory_engine.llm.client import LLMClient, LLMError
from factory_engine.llm.cursor_cli import (
    CursorCliAuthError,
    CursorCliFallbackError,
    CursorCliUnavailable,
    invoke_cursor_cli_plan_review,
)
from factory_engine.llm.models import DEFAULT_PROFILES_CONFIG
from factory_engine.llm.telemetry import AttemptTrace, StageTelemetry, build_stage_telemetry

logger = logging.getLogger(__name__)

StageKind = Literal["plan", "review", "qa"]


@dataclass
class StageCloudDelegateSuccess(Exception):
    """Cloud bridge completed asynchronously; carries the stage result object."""

    result: Any


@dataclass(frozen=True)
class StageLLMOutcome:
    """Successful stage LLM / CLI result."""

    text: str
    model: str
    route_name: str
    provider: str | None
    stage_telemetry: StageTelemetry


def _profile_global_timeout(stage: StageKind) -> float:
    if stage == "plan":
        key = "planner"
    elif stage == "qa":
        key = "qa" if "qa" in DEFAULT_PROFILES_CONFIG.profiles else "reviewer"
    else:
        key = "reviewer"
    profile = DEFAULT_PROFILES_CONFIG.profiles[key]
    return profile.global_timeout_sec or DEFAULT_PROFILES_CONFIG.global_timeout_sec


def run_configured_llm_stage(
    *,
    config: FactoryConfig,
    stage: StageKind,
    llm: LLMClient,
    system_prompt: str,
    user_prompt: str,
    telemetry_stage_name: str,
    model_override: str | None = None,
    cursor_cloud_bridge: Callable[[str | None], str] | None = None,
    cli_timeout_sec: float | None = None,
) -> StageLLMOutcome | None:
    """
    Run the YAML ``stages.<stage>`` chain when configured.

    Returns ``None`` when no ``stages.<stage>`` block is present (caller uses legacy).
    """
    chain = resolve_llm_stage(config, stage)
    if not chain:
        return None

    attempts: list[AttemptTrace] = []
    stage_started = time.monotonic()
    combined_prompt = f"{system_prompt}\n\n{user_prompt}".strip()
    cli_mode = "plan" if stage == "plan" else "review"
    cli_timeout = cli_timeout_sec or (
        120.0 if stage == "plan" else 90.0
    )
    global_timeout = _profile_global_timeout(stage)
    fallback_from: str | None = None
    last_llm_error: LLMError | None = None

    for tier, entry in enumerate(chain):
        provider = entry.provider
        primary_override = (model_override or "").strip() if tier == 0 else ""
        model = primary_override or entry.model
        param_dicts = model_params_as_dicts(entry.model_params)
        cli_model = cursor_model_for_cli(model, param_dicts)
        resolved_spec = parse_cursor_model(model, param_dicts)
        display_model = resolved_spec.display_name() if resolved_spec else (model or "cursor")
        route_started = time.monotonic()

        if provider == "cursor":
            try:
                text = invoke_cursor_cli_plan_review(
                    mode=cli_mode,
                    prompt=combined_prompt,
                    model=cli_model,
                    timeout_sec=cli_timeout,
                )
            except CursorCliUnavailable:
                if stage == "plan" and cursor_cloud_bridge is not None:
                    try:
                        text = cursor_cloud_bridge(model)
                        latency = max(0, int((time.monotonic() - route_started) * 1000))
                        attempts.append(
                            AttemptTrace(
                                route="cursor-cloud",
                                model=display_model,
                                latency_ms=latency,
                                status="success",
                                provider="cursor",
                                fallback_from=fallback_from,
                            )
                        )
                        telemetry = build_stage_telemetry(
                            telemetry_stage_name,
                            attempts,
                            wall_clock_ms=max(
                                0, int((time.monotonic() - stage_started) * 1000)
                            ),
                        )
                        return StageLLMOutcome(
                            text=text,
                            model=display_model,
                            route_name="cursor-cloud",
                            provider="cursor",
                            stage_telemetry=telemetry,
                        )
                    except StageCloudDelegateSuccess:
                        raise
                    except Exception as exc:  # noqa: BLE001
                        latency = max(0, int((time.monotonic() - route_started) * 1000))
                        if _auth_fatal_status(exc):
                            attempts.append(
                                AttemptTrace(
                                    route="cursor-cloud",
                                    model=model or "cursor",
                                    latency_ms=latency,
                                    status="error",
                                    error_type=type(exc).__name__,
                                    provider="cursor",
                                    fallback_from=fallback_from,
                                )
                            )
                            raise
                        if not _is_fallback_error(exc):
                            raise
                        attempts.append(
                            AttemptTrace(
                                route="cursor-cloud",
                                model=model or "cursor",
                                latency_ms=latency,
                                status="error",
                                error_type=type(exc).__name__,
                                provider="cursor",
                                fallback_from=fallback_from,
                            )
                        )
                        if tier == 0:
                            fallback_from = "cursor"
                        continue
                else:
                    latency = max(0, int((time.monotonic() - route_started) * 1000))
                    attempts.append(
                        AttemptTrace(
                            route="cursor-cli",
                            model=model or "cursor",
                            latency_ms=latency,
                            status="error",
                            error_type="CursorCliUnavailable",
                            provider="cursor",
                            fallback_from=fallback_from,
                        )
                    )
                    if tier == 0:
                        fallback_from = "cursor"
                    continue
            except CursorCliAuthError:
                attempts.append(
                    AttemptTrace(
                        route="cursor-cli",
                        model=model or "cursor",
                        latency_ms=max(
                            0, int((time.monotonic() - route_started) * 1000)
                        ),
                        status="error",
                        error_type="CursorCliAuthError",
                        provider="cursor",
                        fallback_from=fallback_from,
                    )
                )
                if stage in ("review", "qa") and tier + 1 < len(chain):
                    logger.warning(
                        "Cursor CLI auth failed on review stage; failing over to next route."
                    )
                    if fallback_from is None:
                        fallback_from = "cursor"
                    continue
                raise
            except CursorCliFallbackError as exc:
                attempts.append(
                    AttemptTrace(
                        route="cursor-cli",
                        model=model or "cursor",
                        latency_ms=max(
                            0, int((time.monotonic() - route_started) * 1000)
                        ),
                        status="error",
                        error_type=type(exc).__name__,
                        provider="cursor",
                        fallback_from=fallback_from,
                    )
                )
                if tier == 0:
                    fallback_from = "cursor"
                continue
            else:
                latency = max(0, int((time.monotonic() - route_started) * 1000))
                attempts.append(
                    AttemptTrace(
                        route="cursor-cli",
                        model=model or "cursor",
                        latency_ms=latency,
                        status="success",
                        provider="cursor",
                        fallback_from=fallback_from,
                    )
                )
                telemetry = build_stage_telemetry(
                    telemetry_stage_name,
                    attempts,
                    wall_clock_ms=max(0, int((time.monotonic() - stage_started) * 1000)),
                )
                return StageLLMOutcome(
                    text=text,
                    model=model or "cursor",
                    route_name="cursor-cli",
                    provider="cursor",
                    stage_telemetry=telemetry,
                )

        http_route = entry.http_route
        if http_route is not None and primary_override:
            http_route = http_route.model_copy(update={"model": primary_override})
        if http_route is None:
            latency = max(0, int((time.monotonic() - route_started) * 1000))
            attempts.append(
                AttemptTrace(
                    route=provider,
                    model=model or provider,
                    latency_ms=latency,
                    status="error",
                    error_type="RouteNotConfigured",
                    provider=provider,
                    fallback_from=fallback_from,
                )
            )
            if tier == 0:
                fallback_from = provider
            continue

        try:
            response = llm.generate_from_routes(
                [http_route],
                profile_label=telemetry_stage_name,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                global_timeout_sec=global_timeout,
                provider_label=provider,
                fallback_from=fallback_from,
            )
        except LLMError as exc:
            last_llm_error = exc
            if llm._last_attempts:
                attempts.extend(llm._last_attempts)
            else:
                attempts.append(
                    AttemptTrace(
                        route=http_route.name,
                        model=http_route.model,
                        latency_ms=max(
                            0, int((time.monotonic() - route_started) * 1000)
                        ),
                        status="error",
                        error_type="LLMError",
                        provider=provider,
                        fallback_from=fallback_from,
                    )
                )
            logger.warning(
                "Stage %s route %s failed: %s %s",
                stage,
                http_route.name,
                type(exc).__name__,
                _format_attempt_failures(attempts),
            )
            fatal_auth = any(
                a.error_type in ("HTTP401", "HTTP403") for a in llm._last_attempts
            )
            if fatal_auth and tier + 1 < len(chain):
                logger.warning(
                    "Stage %s route %s auth failure; failing over to next route",
                    stage,
                    http_route.name,
                )
                if tier == 0:
                    fallback_from = provider
                continue
            if fatal_auth:
                telemetry = build_stage_telemetry(
                    telemetry_stage_name,
                    attempts,
                    status_override="failed",
                    wall_clock_ms=max(
                        0, int((time.monotonic() - stage_started) * 1000)
                    ),
                )
                llm.last_telemetry = telemetry
                raise
            if tier == 0:
                fallback_from = provider
            continue

        attempts.extend(llm._last_attempts)
        telemetry = build_stage_telemetry(
            telemetry_stage_name,
            attempts,
            wall_clock_ms=max(0, int((time.monotonic() - stage_started) * 1000)),
        )
        llm.last_telemetry = telemetry
        return StageLLMOutcome(
            text=response.text,
            model=response.model,
            route_name=response.route_name,
            provider=provider,
            stage_telemetry=telemetry,
        )

    telemetry = build_stage_telemetry(
        telemetry_stage_name,
        attempts,
        status_override="failed",
        wall_clock_ms=max(0, int((time.monotonic() - stage_started) * 1000)),
    )
    llm.last_telemetry = telemetry
    summary = _format_attempt_failures(attempts)
    logger.error(
        "All configured stage routes failed for stages.%s: %s (%s)",
        stage,
        summary,
        type(last_llm_error).__name__ if last_llm_error is not None else "LLMError",
    )
    message = f"All configured stage routes failed for stages.{stage}: {summary}"
    if last_llm_error is not None:
        detail = _redact_llm_error_text(str(last_llm_error))
        if detail:
            message = f"{message}; last: {detail}"
        raise LLMError(message) from last_llm_error
    raise LLMError(message)


def _format_attempt_failures(attempts: list[AttemptTrace]) -> str:
    parts: list[str] = []
    for attempt in attempts:
        if attempt.status == "success":
            continue
        err = attempt.error_type or "error"
        parts.append(f"{attempt.route}/{err}")
    return ", ".join(parts) if parts else "no attempt detail"


def _redact_llm_error_text(text: str) -> str:
    return scrub_cli_secrets(text, task_context={})