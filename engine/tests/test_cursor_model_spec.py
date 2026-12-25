"""Unit tests for Cursor Cloud Agents model resolution."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import respx

from factory_engine.coders.cursor import CursorCloudCoder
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