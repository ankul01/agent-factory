"""Offline unit tests for LLM execution telemetry."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest
import respx

from factory_engine.llm import LLMClient, LLMError, LLMProfilesConfig, RouteConfig
from factory_engine.llm.models import ProfileRoutes
from factory_engine.llm.telemetry import (
    AttemptTrace,
    StageTelemetry,
    append_pr_telemetry_footer,
    build_stage_telemetry,
    emit_telemetry,
    format_pr_telemetry_footer,
    format_step_summary_markdown,
    write_step_summary,
)
from factory_engine.stages.planner import format_plan_pr_body
from factory_engine.stages.planner_revise import format_revise_reply
from factory_engine.stages.pr_review import format_review_comment


def _config(routes: list[RouteConfig]) -> LLMProfilesConfig:
    return LLMProfilesConfig(
        global_timeout_sec=60.0,
        profiles={"default": ProfileRoutes(routes=routes)},
    )


def test_attempt_and_stage_models_json_roundtrip() -> None:
    attempt = AttemptTrace(
        route="gemini-hydrogen",
        model="gemini-4-hydrogen",
        latency_ms=120,
        status="success",
        tokens_in=10,
        tokens_out=20,
    )
    stage = StageTelemetry(
        stage="planner",
        winning_model="gemini-4-hydrogen",
        total_latency_ms=120,
        fallback_count=0,
        status="success",
        attempts=[attempt],
        schema_valid=None,
    )
    assert attempt.model_dump(mode="json")["tokens_in"] == 10
    assert StageTelemetry.model_validate(stage.model_dump(mode="json")) == stage


def test_build_stage_telemetry_aggregation() -> None:
    attempts = [
        AttemptTrace(
            route="a",
            model="m1",
            latency_ms=50,
            status="rate_limited",
            error_type="HTTP429",
        ),
        AttemptTrace(
            route="b",
            model="m2",
            latency_ms=80,
            status="success",
            tokens_in=1,
            tokens_out=2,
        ),
    ]
    telemetry = build_stage_telemetry("planner", attempts, wall_clock_ms=200)
    assert telemetry.winning_model == "m2"
    assert telemetry.fallback_count == 1
    assert telemetry.status == "success"
    assert telemetry.total_latency_ms == 200


def test_write_step_summary_append_and_noop(tmp_path: Path) -> None:
    path = tmp_path / "step.md"
    path.write_text("existing\n", encoding="utf-8")
    telemetry = build_stage_telemetry(
        "pr_review",
        [
            AttemptTrace(
                route="r",
                model="m",
                latency_ms=0,
                status="success",
            )
        ],
        wall_clock_ms=0,
    )
    assert write_step_summary(telemetry, None) is False
    assert write_step_summary(telemetry, "") is False
    assert write_step_summary(telemetry, path) is True
    text = path.read_text(encoding="utf-8")
    assert text.startswith("existing\n")
    assert "LLM Telemetry" in text
    assert format_step_summary_markdown(telemetry) in text


def test_write_step_summary_unwritable_warns(tmp_path: Path) -> None:
    telemetry = build_stage_telemetry("code_fix", [], wall_clock_ms=1, status_override="success")
    assert write_step_summary(telemetry, tmp_path / "missing" / "nope.md") is False


def test_format_pr_telemetry_footer_labels() -> None:
    telemetry = StageTelemetry(
        stage="planner",
        winning_model="gemini-3.8-flash",
        total_latency_ms=4200,
        fallback_count=1,
        status="success",
        attempts=[
            AttemptTrace(
                route="a",
                model="m1",
                latency_ms=100,
                status="error",
                error_type="HTTP429",
            ),
            AttemptTrace(route="b", model="gemini-3.8-flash", latency_ms=200, status="success"),
        ],
    )
    footer = format_pr_telemetry_footer(telemetry)
    assert "<details>" in footer
    assert "⚡ gemini-3.8-flash · 4.2s · 1 fallback" in footer

    zero = telemetry.model_copy(update={"fallback_count": 0})
    assert "0 fallbacks" in format_pr_telemetry_footer(zero)

    failed = telemetry.model_copy(update={"winning_model": None, "status": "failed"})
    assert "⚡ none ·" in format_pr_telemetry_footer(failed)

    skipped = build_stage_telemetry(
        "plan_review",
        [],
        wall_clock_ms=0,
        status_override="skipped",
        skip_reason="head ref 'main' does not start with plan/",
    )
    skipped_footer = format_pr_telemetry_footer(skipped)
    assert "skipped · head ref 'main' does not start with plan/" in skipped_footer
    assert "none · 0.0s · 0 fallbacks" not in skipped_footer
    skipped_summary = format_step_summary_markdown(skipped)
    assert "**Status:** `skipped`" in skipped_summary
    assert "**Reason:** head ref 'main' does not start with plan/" in skipped_summary
    assert "Total latency" not in skipped_summary

    blank_skip = build_stage_telemetry(
        "plan_review", [], wall_clock_ms=0, status_override="skipped"
    )
    assert "skipped · plan review skipped" in format_pr_telemetry_footer(blank_skip)


def test_append_pr_telemetry_footer_detects_skipped_summary() -> None:
    skipped = build_stage_telemetry(
        "plan_review",
        [],
        wall_clock_ms=0,
        status_override="skipped",
        skip_reason="pull request diff is empty",
    )
    once = append_pr_telemetry_footer("body", skipped)
    twice = append_pr_telemetry_footer(once, skipped)
    assert once.count("<details>") == 1
    assert twice == once


def test_stage_telemetry_json_roundtrip_default_skip_reason() -> None:
    stage = StageTelemetry(
        stage="planner",
        winning_model="m",
        total_latency_ms=1,
        fallback_count=0,
        status="success",
        attempts=[],
    )
    loaded = StageTelemetry.model_validate(stage.model_dump(mode="json"))
    assert loaded.skip_reason is None
    assert loaded.status == "success"


def test_append_pr_telemetry_footer_idempotent() -> None:
    telemetry = build_stage_telemetry(
        "planner_revise",
        [AttemptTrace(route="r", model="m", latency_ms=1, status="success")],
        wall_clock_ms=10,
    )
    body = format_revise_reply("docs/plans/x.md", "m", "r", "abc", "http://run", changed=True)
    once = append_pr_telemetry_footer(body, telemetry)
    twice = append_pr_telemetry_footer(once, telemetry)
    assert once.count("<details>") == 1
    assert twice == once


def test_plan_and_review_comment_builders_include_footer() -> None:
    telemetry = build_stage_telemetry(
        "planner",
        [AttemptTrace(route="r", model="gemini-3.8-flash", latency_ms=100, status="success")],
        wall_clock_ms=100,
    )
    plan_pr = append_pr_telemetry_footer(
        format_plan_pr_body("id", "docs/plans/id.md", "gemini-3.8-flash", "r", "http://run"),
        telemetry,
    )
    assert "⚡ gemini-3.8-flash" in plan_pr

    review = append_pr_telemetry_footer(
        format_review_comment("Review body", "gemini-3.8-flash", "r", "http://run"),
        telemetry,
    )
    assert "⚡ gemini-3.8-flash" in review


@respx.mock
def test_emit_telemetry_noop_and_post(monkeypatch: pytest.MonkeyPatch) -> None:
    telemetry = build_stage_telemetry("planner", [], wall_clock_ms=1, status_override="failed")
    assert respx.calls.call_count == 0
    assert emit_telemetry(telemetry, None) is False
    assert emit_telemetry(telemetry, "   ") is False

    route = respx.post("https://telemetry.example.com/ingest").mock(
        return_value=httpx.Response(204)
    )
    assert emit_telemetry(telemetry, "https://telemetry.example.com/ingest") is True
    assert route.call_count == 1
    payload = route.calls.last.request.content  # type: ignore[union-attr]
    assert b'"stage"' in payload


@respx.mock
def test_emit_telemetry_never_raises_on_failure() -> None:
    telemetry = build_stage_telemetry("pr_review", [], wall_clock_ms=1, status_override="failed")
    respx.post("https://telemetry.example.com/ingest").mock(
        return_value=httpx.Response(500)
    )
    assert emit_telemetry(telemetry, "https://telemetry.example.com/ingest") is False

    respx.post("https://telemetry.example.com/slow").mock(side_effect=httpx.TimeoutException("t"))
    assert emit_telemetry(telemetry, "https://telemetry.example.com/slow") is False


@respx.mock
def test_llm_client_records_waterfall_traces(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    monkeypatch.setenv("NVIDIA_API_KEY", "n")

    routes = [
        RouteConfig(
            name="gemini-primary",
            adapter="gemini",
            base_url="https://generativelanguage.googleapis.com/v1beta",
            model="gemini-4-hydrogen",
            api_key_env="GEMINI_API_KEY",
            retries=0,
        ),
        RouteConfig(
            name="nvidia-glm",
            adapter="openai_compat",
            base_url="https://integrate.api.nvidia.com/v1",
            model="z-ai/glm-5.3-flash",
            api_key_env="NVIDIA_API_KEY",
            retries=0,
        ),
    ]
    respx.post(
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-4-hydrogen:generateContent"
    ).mock(return_value=httpx.Response(429, text="rate limited"))
    respx.post("https://integrate.api.nvidia.com/v1/chat/completions").mock(
        return_value=httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "ok"}}],
                "usage": {"prompt_tokens": 3, "completion_tokens": 5},
            },
        )
    )

    client = LLMClient(config=_config(routes))
    client.generate(user_prompt="hi")
    telemetry = client.build_stage_telemetry("planner")
    assert len(telemetry.attempts) == 2
    assert telemetry.attempts[0].status == "rate_limited"
    assert telemetry.attempts[0].error_type == "HTTP429"
    assert telemetry.attempts[1].status == "success"
    assert telemetry.attempts[1].tokens_in == 3
    assert telemetry.winning_model == "z-ai/glm-5.3-flash"
    assert telemetry.fallback_count == 1


@respx.mock
def test_llm_client_all_routes_fail_preserves_traces(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    route = RouteConfig(
        name="gemini-primary",
        adapter="gemini",
        base_url="https://generativelanguage.googleapis.com/v1beta",
        model="gemini-4-hydrogen",
        api_key_env="GEMINI_API_KEY",
        retries=0,
    )
    respx.post(
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-4-hydrogen:generateContent"
    ).mock(return_value=httpx.Response(401, json={"error": "bad"}))

    client = LLMClient(config=_config([route]))
    with pytest.raises(LLMError):
        client.generate(user_prompt="hi")
    telemetry = client.build_stage_telemetry("planner", status_override="failed")
    assert telemetry.status == "failed"
    assert telemetry.winning_model is None
    assert len(telemetry.attempts) == 1