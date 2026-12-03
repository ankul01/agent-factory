"""Unit tests for CursorClient tracking URL resolution."""

from __future__ import annotations

import httpx
import respx

from factory_engine.cursor.client import CURSOR_AGENTS_URL, CursorClient


@respx.mock
def test_launch_feature_agent_falls_back_to_agent_id_tracking_url() -> None:
    respx.post(CURSOR_AGENTS_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "agent": {"id": "bc-feature-123"},
                "run": {"id": "run-1"},
            },
        )
    )
    client = CursorClient(api_key="test-cursor-key")
    result = client.launch_feature_agent(
        name="Plan test",
        prompt="Generate plan",
        repo_url="https://github.com/ankul01/agent-factory",
        starting_ref="main",
    )
    assert result.agent_id == "bc-feature-123"
    assert result.tracking_url == "https://cursor.com/agents/bc-feature-123"


@respx.mock
def test_launch_pr_fix_agent_falls_back_to_agent_id_tracking_url() -> None:
    respx.post(CURSOR_AGENTS_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "agent": {"id": "bc-fix-456"},
                "run": {"id": "run-2"},
            },
        )
    )
    client = CursorClient(api_key="test-cursor-key")
    result = client.launch_pr_fix_agent(
        name="Plan fix",
        repo_url="https://github.com/ankul01/agent-factory",
        pr_url="https://github.com/ankul01/agent-factory/pull/45",
        prompt="Update plan",
    )
    assert result.agent_id == "bc-fix-456"
    assert result.tracking_url == "https://cursor.com/agents/bc-fix-456"


@respx.mock
def test_launch_prefers_explicit_agent_url_over_fallback() -> None:
    respx.post(CURSOR_AGENTS_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "agent": {
                    "id": "bc-explicit-789",
                    "url": "https://cursor.com/agents/custom-789",
                },
            },
        )
    )
    client = CursorClient(api_key="test-cursor-key")
    result = client.launch_pr_fix_agent(
        name="Plan fix",
        repo_url="https://github.com/ankul01/agent-factory",
        pr_url="https://github.com/ankul01/agent-factory/pull/45",
        prompt="Update plan",
    )
    assert result.tracking_url == "https://cursor.com/agents/custom-789"
