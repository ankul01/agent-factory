"""Unit tests for pluggable coder router and providers."""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

import httpx
import pytest
import respx

from factory_engine.coders.base import CoderResult
from factory_engine.coders.cursor import CursorCloudCoder
from factory_engine.coders.router import CoderRouter
from factory_engine.cursor.client import CURSOR_AGENTS_URL, CursorClientError


class _StubProvider:
    def __init__(self, name: str, behavior: Any) -> None:
        self.name = name
        self._behavior = behavior

    def dispatch(self, task_context: dict[str, Any]) -> CoderResult:
        outcome = self._behavior(task_context)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome


@respx.mock
def test_cursor_success(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    cursor_route = respx.post(CURSOR_AGENTS_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "agent": {
                    "id": "bc_ok",
                    "url": "https://cursor.com/agents/bc_ok",
                    "target": {"branchName": "cursor/feat-1"},
                },
                "run": {"id": "run_ok"},
            },
        )
    )
    gemini_called = {"value": False}

    def _gemini_guard(_ctx: dict[str, Any]) -> CoderResult:
        gemini_called["value"] = True
        raise AssertionError("gemini_cli should not run when cursor succeeds")

    router = CoderRouter(
        providers=[
            CursorCloudCoder(),
            _StubProvider("gemini_cli", _gemini_guard),
        ]
    )
    with caplog.at_level("INFO"):
        result = router.dispatch(
            {
                "name": "Implement plan",
                "prompt": "do work",
                "repo_url": "https://github.com/o/r",
                "starting_ref": "abc123",
                "cursor_api_key": "cur_test_key",
            }
        )

    assert result.provider == "cursor"
    assert result.agent_id == "bc_ok"
    assert result.branch_name == "cursor/feat-1"
    assert cursor_route.call_count == 1
    assert gemini_called["value"] is False
    assert any("succeeded via provider cursor" in r.message for r in caplog.records)


@respx.mock
def test_cursor_400_fallback_to_gemini(caplog: pytest.LogCaptureFixture) -> None:
    respx.post(CURSOR_AGENTS_URL).mock(return_value=httpx.Response(400, text="concurrency limit"))

    fallback_result = CoderResult(
        provider="gemini_cli",
        tracking_url="https://github.com/o/r/pull/9",
        branch_name="feature/ai-deadbeef",
    )
    seen_prompt: dict[str, str] = {}

    def _gemini_stub(ctx: dict[str, Any]) -> CoderResult:
        seen_prompt["value"] = str(ctx.get("prompt"))
        return fallback_result

    router = CoderRouter(
        providers=[
            CursorCloudCoder(),
            _StubProvider("gemini_cli", _gemini_stub),
        ]
    )
    with caplog.at_level("INFO"):
        result = router.dispatch(
            {
                "name": "Implement plan",
                "prompt": "cursor: commit on prebound branch",
                "prompt_gemini_cli": "gemini: leave changes uncommitted",
                "repo_url": "https://github.com/o/r",
                "starting_ref": "abc123",
                "cursor_api_key": "cur_test_key",
            }
        )

    assert result.provider == "gemini_cli"
    assert result.branch_name == "feature/ai-deadbeef"
    assert seen_prompt.get("value") == "gemini: leave changes uncommitted"
    assert any("succeeded via provider gemini_cli" in r.message for r in caplog.records)


def test_all_providers_fail(caplog: pytest.LogCaptureFixture) -> None:
    def cursor_fail(_ctx: dict[str, Any]) -> CoderResult:
        raise CursorClientError("Cursor API error HTTP 503: unavailable")

    def gemini_fail(_ctx: dict[str, Any]) -> CoderResult:
        raise RuntimeError("gemini CLI failed (exit 1)")

    router = CoderRouter(
        providers=[
            _StubProvider("cursor", cursor_fail),
            _StubProvider("gemini_cli", gemini_fail),
        ]
    )
    with pytest.raises(RuntimeError, match="All coder providers failed"):
        router.dispatch({"name": "x", "prompt": "y", "repo_url": "u", "starting_ref": "r"})


@respx.mock
def test_gemini_cli_import_without_env() -> None:
    """GeminiCliCoder imports cleanly without GITHUB_TOKEN or gemini on PATH."""
    from factory_engine.coders.gemini_cli import GeminiCliCoder

    coder = GeminiCliCoder()
    assert coder.name == "gemini_cli"


def test_gemini_cli_dispatch_validates_token_at_runtime() -> None:
    from factory_engine.coders.gemini_cli import GeminiCliCoder

    coder = GeminiCliCoder()
    with patch("factory_engine.coders.gemini_cli.shutil.which", return_value="/usr/bin/gemini"):
        with pytest.raises(RuntimeError, match="GITHUB_TOKEN"):
            coder.dispatch(
                {
                    "prompt": "test",
                    "target_dir": "/tmp",
                    "repo": "o/r",
                }
            )