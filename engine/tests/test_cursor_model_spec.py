"""Unit tests for Cursor Cloud Agents model resolution."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx

from factory_engine.coders.base import CoderResult
from factory_engine.coders.cursor import CursorCloudCoder
from factory_engine.coders.router import CoderRouter
from factory_engine.config import FactoryConfig, load_config
from factory_engine.cursor.client import CURSOR_AGENTS_URL, CursorClient
from factory_engine.cursor.model_spec import (
    cursor_model_for_cli,
    parse_cursor_model,
)

GROK_46_MEDIUM_PAYLOAD = {
    "id": "grok-4.6",
    "params": [{"id": "effort", "value": "medium"}],
}

GROK_47_MEDIUM_PAYLOAD = {
    "id": "grok-4.7",
    "params": [{"id": "reasoning_effort", "value": "medium"}],
}


def test_parse_shorthand_grok_46_medium() -> None:
    spec = parse_cursor_model("grok-4.6-medium")
    assert spec is not None
    assert spec.to_api_payload() == GROK_46_MEDIUM_PAYLOAD
    assert spec.display_name() == "grok-4.6-medium"


def test_parse_explicit_model_params_override_shorthand() -> None:
    spec = parse_cursor_model(
        "grok-4.6",
        [{"id": "effort", "value": "high"}],
    )
    assert spec is not None
    assert spec.to_api_payload() == {
        "id": "grok-4.6",
        "params": [{"id": "effort", "value": "high"}],
    }


def test_parse_grok_47_reasoning_effort_shorthand() -> None:
    spec = parse_cursor_model("grok-4.7-medium")
    assert spec is not None
    assert spec.to_api_payload() == GROK_47_MEDIUM_PAYLOAD
    assert cursor_model_for_cli("grok-4.7", [{"id": "reasoning_effort", "value": "medium"}]) == (
        "grok-4.7-medium"
    )


def test_display_name_grok_47_context_shorthand() -> None:
    spec = parse_cursor_model("grok-4.7-256k")
    assert spec is not None
    assert spec.display_name() == "grok-4.7-256k"
    assert spec.to_api_payload() == {
        "id": "grok-4.7",
        "params": [{"id": "context", "value": "256k"}],
    }


def test_cursor_model_for_cli_context_and_shorthand() -> None:
    assert cursor_model_for_cli("grok-4.7-256k") == "grok-4.7-256k"
    assert cursor_model_for_cli("grok-4.7-500k") == "grok-4.7-500k"
    assert cursor_model_for_cli("grok-4.7", [{"id": "context", "value": "500k"}]) == (
        "grok-4.7-500k"
    )


def test_cursor_model_for_cli_fast_false_and_multi_param_fallback_to_id() -> None:
    assert (
        cursor_model_for_cli("grok-4.6", [{"id": "fast", "value": "false"}]) == "grok-4.6"
    )
    assert (
        cursor_model_for_cli(
            "grok-4.7",
            [
                {"id": "context", "value": "500k"},
                {"id": "reasoning_effort", "value": "high"},
            ],
        )
        == "grok-4.7"
    )


def test_parse_shorthand_plus_explicit_params_normalizes_base_id() -> None:
    spec46 = parse_cursor_model(
        "grok-4.6-medium",
        [{"id": "effort", "value": "medium"}],
    )
    assert spec46 is not None
    assert spec46.to_api_payload() == GROK_46_MEDIUM_PAYLOAD
    assert spec46.display_name() == "grok-4.6-medium"

    spec47 = parse_cursor_model(
        "grok-4.7-medium",
        [{"id": "reasoning_effort", "value": "medium"}],
    )
    assert spec47 is not None
    assert spec47.to_api_payload() == GROK_47_MEDIUM_PAYLOAD
    assert spec47.display_name() == "grok-4.7-medium"


def test_plain_model_id_without_params() -> None:
    spec = parse_cursor_model("claude-4-sonnet")
    assert spec is not None
    assert spec.to_api_payload() == {"id": "claude-4-sonnet"}


@respx.mock
def test_cursor_client_posts_grok_46_medium_payload() -> None:
    route = respx.post(CURSOR_AGENTS_URL).mock(
        return_value=httpx.Response(200, json={"agent": {"id": "bc-test"}})
    )
    client = CursorClient(api_key="key")
    client.launch_feature_agent(
        name="test",
        prompt="hello",
        repo_url="https://github.com/o/r",
        starting_ref="main",
        model="grok-4.6-medium",
    )
    sent = json.loads(route.calls[0].request.content.decode("utf-8"))
    assert sent["model"] == GROK_46_MEDIUM_PAYLOAD


@respx.mock
def test_cursor_cloud_coder_dispatch_with_model_params() -> None:
    route = respx.post(CURSOR_AGENTS_URL).mock(
        return_value=httpx.Response(
            200,
            json={"agent": {"id": "bc-coder", "target": {"branchName": "feat/x"}}},
        )
    )
    coder = CursorCloudCoder(
        model="grok-4.6",
        model_params=[{"id": "effort", "value": "medium"}],
    )
    result = coder.dispatch(
        {
            "name": "Task",
            "prompt": "do work",
            "repo_url": "https://github.com/o/r",
            "starting_ref": "main",
            "cursor_api_key": "secret",
        }
    )
    sent = json.loads(route.calls[0].request.content.decode("utf-8"))
    assert sent["model"] == GROK_46_MEDIUM_PAYLOAD
    assert result.model == "grok-4.6-medium"


def test_factory_config_loads_model_params(tmp_path: Path) -> None:
    cfg_path = tmp_path / ".agent-factory.yml"
    cfg_path.write_text(
        "stages:\n"
        "  code:\n"
        "    provider: cursor\n"
        "    model: grok-4.6\n"
        "    model_params:\n"
        "      - id: effort\n"
        "        value: medium\n",
        encoding="utf-8",
    )
    cfg = load_config(tmp_path)
    assert cfg.stages is not None
    assert cfg.stages.code is not None
    assert cfg.stages.code.model == "grok-4.6"
    assert cfg.stages.code.model_params is not None
    assert cfg.stages.code.model_params[0].id == "effort"
    assert FactoryConfig.model_validate(
        {
            "stages": {
                "code": {
                    "provider": "cursor",
                    "model": "grok-4.6-medium",
                }
            }
        }
    ).stages.code.model == "grok-4.6-medium"


@respx.mock
def test_legacy_dispatch_coder_resolves_model_params() -> None:
    from factory_engine.stages.trigger_coder import _dispatch_coder

    route = respx.post(CURSOR_AGENTS_URL).mock(
        return_value=httpx.Response(
            200,
            json={"agent": {"id": "bc-legacy", "target": {"branchName": "feat/x"}}},
        )
    )
    _dispatch_coder(
        router=CoderRouter(),
        use_router=False,
        name="Task",
        prompt="work",
        repo="o/r",
        repo_url="https://github.com/o/r",
        starting_ref="main",
        model="grok-4.6",
        model_params=[{"id": "effort", "value": "medium"}],
        base_branch="main",
        plan_id="plan-1",
        plan_path="docs/plans/x.md",
        merge_commit_sha="abc",
        target_dir="/tmp",
        cursor_api_key="secret",
        timeout_sec=60.0,
        http_client=None,
        github_token="",
        protected_paths=[],
    )
    sent = json.loads(route.calls[0].request.content.decode("utf-8"))
    assert sent["model"] == GROK_46_MEDIUM_PAYLOAD


@respx.mock
def test_gemini_fallback_does_not_receive_cursor_model_params(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CURSOR_API_KEY", "key")
    seen: list[tuple[str | None, object]] = []

    class _CapGemini:
        name = "gemini_cli"
        prompt_style = "local_cli"
        model = None

        def dispatch(self, ctx: dict[str, Any]) -> CoderResult:
            seen.append((ctx.get("model"), ctx.get("model_params")))
            return CoderResult(provider="gemini_cli", branch_name="feature/x")

    router = CoderRouter(
        providers=[
            CursorCloudCoder(
                model="grok-4.6",
                model_params=[{"id": "effort", "value": "medium"}],
            ),
            _CapGemini(),
        ]
    )
    respx.post(CURSOR_AGENTS_URL).mock(return_value=httpx.Response(400, text="busy"))
    router.dispatch(
        {
            "name": "n",
            "prompt": "p",
            "repo_url": "https://github.com/o/r",
            "starting_ref": "abc",
            "cursor_api_key": "key",
            "model": "grok-4.6",
            "model_params": [{"id": "effort", "value": "medium"}],
        }
    )
    assert seen == [(None, None)]