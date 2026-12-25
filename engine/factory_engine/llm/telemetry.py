"""LLM execution telemetry models, formatters, and fire-and-forget emission."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Literal

import httpx
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

AttemptStatus = Literal["success", "error", "timeout", "rate_limited", "schema_error"]
StageStatus = Literal["success", "failed", "skipped"]
StageName = Literal["planner", "planner_revise", "pr_review", "code_fix"]


class AttemptTrace(BaseModel):
    """Single LLM route attempt within a waterfall."""

    route: str
    model: str
    latency_ms: int = Field(ge=0)
    status: AttemptStatus
    error_type: str | None = None
    tokens_in: int | None = Field(default=None, ge=0)
    tokens_out: int | None = Field(default=None, ge=0)
    provider: str | None = None
    fallback_from: str | None = None


class StageTelemetry(BaseModel):
    """Aggregated telemetry for one factory-engine stage run."""

    stage: StageName | str
    winning_model: str | None = None
    total_latency_ms: int = Field(ge=0)
    fallback_count: int = Field(ge=0)
    status: StageStatus
    attempts: list[AttemptTrace] = Field(default_factory=list)
    schema_valid: bool | None = None
    skip_reason: str | None = None


def sanitize_error_type(
    exc: BaseException,
    http_status: int | None = None,
) -> tuple[AttemptStatus, str]:
    """Map an exception to attempt status and a sanitized error_type (no message bodies)."""
    if isinstance(exc, httpx.TimeoutException):
        return "timeout", "TimeoutError"
    if http_status == 429:
        return "rate_limited", "HTTP429"
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        if code == 429:
            return "rate_limited", "HTTP429"
        return "error", f"HTTP{code}"
    if isinstance(exc, (ValueError, TypeError)) and "schema" in type(exc).__name__.lower():
        return "schema_error", "SchemaValidationError"
    return "error", type(exc).__name__


def build_stage_telemetry(
    stage: StageName | str,
    attempts: list[AttemptTrace],
    *,
    schema_valid: bool | None = None,
    status_override: StageStatus | None = None,
    wall_clock_ms: int | None = None,
    skip_reason: str | None = None,
) -> StageTelemetry:
    """Aggregate per-attempt traces into stage-level telemetry."""
    if wall_clock_ms is not None:
        total_latency = wall_clock_ms
    else:
        total_latency = sum(a.latency_ms for a in attempts)
    winning: str | None = None
    stage_status: StageStatus = "failed"
    for attempt in attempts:
        if attempt.status == "success":
            winning = attempt.model
            stage_status = "success"
            break
    if status_override is not None:
        stage_status = status_override
    if schema_valid is False:
        stage_status = "failed"
    fallback_count = max(0, len(attempts) - 1)
    if stage_status == "failed" and not attempts:
        fallback_count = 0
    return StageTelemetry(
        stage=stage,
        winning_model=winning,
        total_latency_ms=max(0, total_latency),
        fallback_count=fallback_count,
        status=stage_status,
        attempts=list(attempts),
        schema_valid=schema_valid,
        skip_reason=skip_reason,
    )


def format_step_summary_markdown(telemetry: StageTelemetry) -> str:
    """Render a compact Markdown section for GitHub Actions step summary."""
    if telemetry.status == "skipped":
        reason = (telemetry.skip_reason or "").strip() or "plan review skipped"
        return "\n".join(
            [
                f"## LLM Telemetry — `{telemetry.stage}`",
                "",
                "**Status:** `skipped`",
                "",
                f"**Reason:** {reason}",
                "",
            ]
        )
    lines = [
        f"## LLM Telemetry — `{telemetry.stage}`",
        "",
        (
            f"**Status:** `{telemetry.status}` · **Total latency:** "
            f"{telemetry.total_latency_ms} ms · **Fallbacks:** {telemetry.fallback_count}"
        ),
        "",
        "| Route | Model | Status | Latency | Tokens (in/out) | Error |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for attempt in telemetry.attempts:
        tok_in = str(attempt.tokens_in) if attempt.tokens_in is not None else "-"
        tok_out = str(attempt.tokens_out) if attempt.tokens_out is not None else "-"
        err = attempt.error_type or "-"
        route_cell = attempt.route
        if attempt.provider:
            route_cell = f"{attempt.provider} ({route_cell})"
        if attempt.fallback_from:
            route_cell = f"{route_cell} ← {attempt.fallback_from}"
        lines.append(
            f"| {route_cell} | {attempt.model} | {attempt.status} | {attempt.latency_ms} ms "
            f"| {tok_in} / {tok_out} | {err} |"
        )
    if not telemetry.attempts:
        lines.append("| — | — | — | — | — | — |")
    lines.append("")
    return "\n".join(lines)


def write_step_summary(telemetry: StageTelemetry, summary_path: str | Path | None) -> bool:
    """Append UTF-8 Markdown telemetry to ``summary_path``; no-op when unset."""
    if summary_path is None:
        return False
    path_str = str(summary_path).strip()
    if not path_str:
        return False
    try:
        path = Path(path_str)
        markdown = format_step_summary_markdown(telemetry)
        with path.open("a", encoding="utf-8") as fh:
            fh.write("\n")
            fh.write(markdown)
        return True
    except OSError as exc:
        logger.warning("Failed to write GITHUB_STEP_SUMMARY telemetry: %s", type(exc).__name__)
        return False


def _fallback_label(count: int) -> str:
    if count == 1:
        return "1 fallback"
    return f"{count} fallbacks"


def format_pr_telemetry_footer(telemetry: StageTelemetry) -> str:
    """Render a single collapsible HTML footer for PR / plan comments."""
    if telemetry.status == "skipped":
        reason = (telemetry.skip_reason or "").strip() or "plan review skipped"
        summary_line = f"skipped · {reason}"
    else:
        model_label = telemetry.winning_model or "none"
        seconds = telemetry.total_latency_ms / 1000.0
        fb = _fallback_label(telemetry.fallback_count)
        summary_line = f"⚡ {model_label} · {seconds:.1f}s · {fb}"
    detail_rows: list[str] = []
    for attempt in telemetry.attempts:
        tok_in = str(attempt.tokens_in) if attempt.tokens_in is not None else "-"
        tok_out = str(attempt.tokens_out) if attempt.tokens_out is not None else "-"
        route_label = attempt.route
        if attempt.provider:
            route_label = f"{attempt.provider}/{route_label}"
        fb = f", fallback from {attempt.fallback_from}" if attempt.fallback_from else ""
        detail_rows.append(
            f"- `{route_label}` / `{attempt.model}`: **{attempt.status}** "
            f"({attempt.latency_ms} ms, tokens {tok_in}/{tok_out}{fb})"
        )
    if not detail_rows:
        detail_rows.append("- No LLM attempts recorded.")
    inner = "\n".join(detail_rows)
    return (
        f"<details>\n<summary>{summary_line}</summary>\n\n{inner}\n</details>"
    )


_TELEMETRY_FOOTER_MARKER = "<details>\n<summary>"


def append_pr_telemetry_footer(body: str, telemetry: StageTelemetry | None) -> str:
    """Append telemetry footer once; skip if body already contains a footer."""
    if telemetry is None:
        return body
    if _TELEMETRY_FOOTER_MARKER in body:
        return body
    footer = format_pr_telemetry_footer(telemetry)
    return f"{body.rstrip()}\n\n{footer}"


def emit_telemetry(
    telemetry: StageTelemetry,
    telemetry_url: str | None,
    *,
    client: httpx.Client | None = None,
) -> bool:
    """POST stage telemetry to ``telemetry_url``; never raises (5s timeout)."""
    if telemetry_url is None or not str(telemetry_url).strip():
        return False
    url = str(telemetry_url).strip()
    if not url.startswith(("http://", "https://")):
        return False
    owns_client = client is None
    http = client or httpx.Client(timeout=httpx.Timeout(5.0))
    try:
        response = http.post(url, json=telemetry.model_dump(mode="json"))
        response.raise_for_status()
        return True
    except Exception as exc:  # noqa: BLE001
        logger.warning("Telemetry emit failed: %s", type(exc).__name__)
        return False
    finally:
        if owns_client:
            http.close()