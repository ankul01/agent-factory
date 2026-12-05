"""Unit tests for pluggable coder router and providers."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import httpx
import pytest
import respx

from factory_engine.coders.base import CoderError, CoderFallbackError, CoderResult
from factory_engine.coders.cursor import CursorCloudCoder
from factory_engine.coders.gemini_cli import GeminiCliCoder, _get_timeout, _resolve_cli_cmd
from factory_engine.coders.router import CoderRouter
from factory_engine.cursor.client import CURSOR_AGENTS_URL, CursorClientError
from factory_engine.github.api import GitHubClient


class _StubProvider:
    def __init__(self, name: str, behavior: Any) -> None:
        self.name = name
        self._behavior = behavior
        if name in ("gemini_cli", "custom_cli"):
            self.prompt_style = "local_cli"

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


def test_resolve_cli_cmd_falls_back_to_npx() -> None:
    with patch(
        "factory_engine.coders.gemini_cli.shutil.which",
        side_effect=lambda name: None if name == "gemini" else "/usr/bin/npx",
    ):
        assert _resolve_cli_cmd() == ["npx", "--yes", "@google/gemini-cli"]


def test_resolve_cli_cmd_raises_when_unavailable() -> None:
    with patch("factory_engine.coders.gemini_cli.shutil.which", return_value=None):
        with pytest.raises(RuntimeError, match="Gemini CLI not available"):
            _resolve_cli_cmd()


def test_get_timeout_respects_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_CLI_TIMEOUT_SEC", "300")
    assert _get_timeout() == 300.0


def test_get_timeout_defaults_to_600(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GEMINI_CLI_TIMEOUT_SEC", raising=False)
    assert _get_timeout() == 600.0


def test_get_timeout_invalid_env_falls_back(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_CLI_TIMEOUT_SEC", "not-a-number")
    assert _get_timeout() == 600.0


def test_get_timeout_rejects_non_positive(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_CLI_TIMEOUT_SEC", "0")
    assert _get_timeout() == 600.0
    monkeypatch.setenv("GEMINI_CLI_TIMEOUT_SEC", "-5")
    assert _get_timeout() == 600.0


def test_router_skips_cursor_without_api_key(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.delenv("CURSOR_API_KEY", raising=False)

    def _gemini_ok(_ctx: dict[str, Any]) -> CoderResult:
        return CoderResult(provider="gemini_cli", branch_name="feature/x")

    router = CoderRouter(
        providers=[
            CursorCloudCoder(),
            _StubProvider("gemini_cli", _gemini_ok),
        ]
    )
    with caplog.at_level("INFO"):
        result = router.dispatch(
            {
                "name": "Implement",
                "prompt": "work",
                "repo_url": "https://github.com/o/r",
                "starting_ref": "abc",
            }
        )
    assert result.provider == "gemini_cli"
    assert any("Cursor skipped" in r.message for r in caplog.records)


@respx.mock
def test_cursor_401_fails_fast_without_fallback(caplog: pytest.LogCaptureFixture) -> None:
    respx.post(CURSOR_AGENTS_URL).mock(return_value=httpx.Response(401, text="unauthorized"))
    gemini_called = {"value": False}

    def _gemini_stub(_ctx: dict[str, Any]) -> CoderResult:
        gemini_called["value"] = True
        raise AssertionError("gemini should not run after auth failure")

    router = CoderRouter(
        providers=[
            CursorCloudCoder(),
            _StubProvider("gemini_cli", _gemini_stub),
        ]
    )
    with caplog.at_level("ERROR"):
        with pytest.raises(CursorClientError):
            router.dispatch(
                {
                    "name": "Implement",
                    "prompt": "work",
                    "repo_url": "https://github.com/o/r",
                    "starting_ref": "abc",
                    "cursor_api_key": "cur_test_key",
                }
            )
    assert gemini_called["value"] is False


@respx.mock
def test_cursor_403_fails_fast(caplog: pytest.LogCaptureFixture) -> None:
    respx.post(CURSOR_AGENTS_URL).mock(return_value=httpx.Response(403, text="forbidden"))
    router = CoderRouter(
        providers=[
            CursorCloudCoder(),
            _StubProvider("gemini_cli", lambda _c: CoderResult(provider="gemini_cli")),
        ]
    )
    with caplog.at_level("ERROR"):
        with pytest.raises(CursorClientError):
            router.dispatch(
                {
                    "name": "Implement",
                    "prompt": "work",
                    "repo_url": "https://github.com/o/r",
                    "starting_ref": "abc",
                    "cursor_api_key": "cur_test_key",
                }
            )


@respx.mock
def test_cursor_400_sets_fallback_flags(caplog: pytest.LogCaptureFixture) -> None:
    respx.post(CURSOR_AGENTS_URL).mock(return_value=httpx.Response(400, text="limit"))
    router = CoderRouter(
        providers=[
            CursorCloudCoder(),
            _StubProvider(
                "gemini_cli",
                lambda _c: CoderResult(provider="gemini_cli", branch_name="feature/x"),
            ),
        ]
    )
    with caplog.at_level("INFO"):
        result = router.dispatch(
            {
                "name": "Implement",
                "prompt": "work",
                "repo_url": "https://github.com/o/r",
                "starting_ref": "abc",
                "cursor_api_key": "cur_test_key",
            }
        )
    assert result.provider == "gemini_cli"
    assert router.last_used_provider == "gemini_cli"
    assert router.fallback_occurred is True


def test_gemini_cli_protected_path_aborts_before_commit(
    tmp_path: Any,
    default_task_context: dict[str, Any],
) -> None:
    work_dir = tmp_path / "target"
    (work_dir / ".github" / "workflows").mkdir(parents=True)
    (work_dir / ".github" / "workflows" / "ci.yml").write_text("jobs: {}\n", encoding="utf-8")

    ctx = {
        **default_task_context,
        "protected_paths": [".github/workflows/**"],
    }
    proc = subprocess.CompletedProcess(args=[], returncode=0, stdout='{"files":{}}', stderr="")

    with patch("factory_engine.coders.gemini_cli.shutil.which", return_value="/usr/bin/gemini"):
        with patch("factory_engine.coders.gemini_cli.subprocess.run", return_value=proc):
            with patch.object(GeminiCliCoder, "_git") as git_mock:
                status_proc = MagicMock()
                status_proc.stdout = " M .github/workflows/ci.yml\n"
                git_mock.side_effect = [
                    subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr=""),
                    subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr=""),
                    status_proc,
                ]
                coder = GeminiCliCoder()
                with pytest.raises(CoderError, match="protected path"):
                    coder.dispatch(ctx)

    assert not any(
        call.args[1] and call.args[1][0] == "commit" for call in git_mock.call_args_list
    )


def test_gemini_cli_rename_protected_source_blocked(
    tmp_path: Any,
    default_task_context: dict[str, Any],
) -> None:
    ctx = {
        **default_task_context,
        "protected_paths": [".github/workflows/**"],
    }
    proc = subprocess.CompletedProcess(args=[], returncode=0, stdout='{"files":{}}', stderr="")

    with patch("factory_engine.coders.gemini_cli.shutil.which", return_value="/usr/bin/gemini"):
        with patch("factory_engine.coders.gemini_cli.subprocess.run", return_value=proc):
            with patch.object(GeminiCliCoder, "_git") as git_mock:
                status_proc = MagicMock()
                status_proc.stdout = "R  .github/workflows/ci.yml -> ci.txt\n"
                git_mock.side_effect = [
                    subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr=""),
                    subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr=""),
                    status_proc,
                ]
                coder = GeminiCliCoder()
                with pytest.raises(CoderError, match="protected path"):
                    coder.dispatch(ctx)


@respx.mock
def test_gemini_cli_fix_mode_fetch_checkout_commit_without_new_pr(
    tmp_path: Any,
    default_task_context: dict[str, Any],
) -> None:
    work_dir = Path(default_task_context["target_dir"])
    (work_dir / "README.md").write_text("hello\n", encoding="utf-8")

    ctx = {
        **default_task_context,
        "mode": "fix",
        "pr_head_ref": "cursor/fix-branch",
        "pr_url": "https://github.com/o/r/pull/1",
    }
    gemini_proc = subprocess.CompletedProcess(
        args=[], returncode=0, stdout='{"files":{}}', stderr=""
    )
    status_proc = subprocess.CompletedProcess(
        args=[], returncode=0, stdout=" M README.md\n", stderr=""
    )
    git_calls: list[list[str]] = []

    def _git_side_effect(
        _cwd: Any,
        args: list[str],
        *,
        check: bool = True,
        capture: bool = False,
        github_token: str | None = None,
    ) -> subprocess.CompletedProcess[str]:
        git_calls.append(args)
        if capture:
            return status_proc
        return subprocess.CompletedProcess(args=args, returncode=0, stdout="", stderr="")

    with patch("factory_engine.coders.gemini_cli.shutil.which", return_value="/usr/bin/gemini"):
        with patch("factory_engine.coders.gemini_cli.subprocess.run", return_value=gemini_proc):
            with patch.object(GeminiCliCoder, "_git", side_effect=_git_side_effect):
                with patch.object(GitHubClient, "create_pull_request") as create_pr:
                    result = GeminiCliCoder().dispatch(ctx)

    assert ["fetch", "origin", "cursor/fix-branch"] in git_calls
    assert ["checkout", "-B", "cursor/fix-branch", "FETCH_HEAD"] in git_calls
    assert any(c[:2] == ["commit", "-m"] for c in git_calls)
    assert ["push", "-u", "origin", "cursor/fix-branch"] in git_calls
    create_pr.assert_not_called()
    assert result.branch_name == "cursor/fix-branch"


@respx.mock
def test_coder_router_candidates_sets_fallback_from() -> None:
    respx.post(CURSOR_AGENTS_URL).mock(return_value=httpx.Response(429, text="busy"))
    router = CoderRouter(
        candidates=[("cursor", "composer-2.5"), ("gemini_cli", None)],
    )
    router._providers[1] = _StubProvider(
        "gemini_cli",
        lambda _c: CoderResult(provider="gemini_cli", branch_name="feature/x"),
    )
    result = router.dispatch(
        {
            "name": "Implement",
            "prompt": "work",
            "repo_url": "https://github.com/o/r",
            "starting_ref": "abc",
            "cursor_api_key": "cur_test_key",
        }
    )
    assert result.provider == "gemini_cli"
    assert router.fallback_from == "cursor"


def test_resolve_coder_routes_configured_order() -> None:
    from factory_engine.config import (
        FactoryConfig,
        ResolvedCoderRoute,
        StageRouteConfig,
        StagesConfig,
        resolve_coder_routes,
    )

    cfg = FactoryConfig(
        stages=StagesConfig(
            code=StageRouteConfig(
                provider="custom_cli",
                model="m1",
                fallback=[
                    {"provider": "gemini_cli", "model": "gemini-x"},
                    {"provider": "cursor", "model": "composer-2.5"},
                ],
            )
        )
    )
    routes = resolve_coder_routes(cfg, "code")
    assert routes == [
        ResolvedCoderRoute(provider="custom_cli", model="m1", timeout_sec=None),
        ResolvedCoderRoute(provider="gemini_cli", model="gemini-x", timeout_sec=None),
        ResolvedCoderRoute(provider="cursor", model="composer-2.5", timeout_sec=None),
    ]


def test_router_routes_passes_per_provider_model() -> None:
    seen_models: list[str | None] = []

    class _Rec:
        def __init__(self, name: str, model: str | None = None) -> None:
            self.name = name
            self.model = model
            if name in ("gemini_cli", "custom_cli"):
                self.prompt_style = "local_cli"

        def dispatch(self, ctx: dict[str, Any]) -> CoderResult:
            seen_models.append(ctx.get("model"))
            raise CoderFallbackError(f"{self.name} skip")

    from factory_engine.config import ResolvedCoderRoute

    router = CoderRouter(
        routes=[
            ResolvedCoderRoute(provider="custom_cli", model="m1"),
            ResolvedCoderRoute(provider="gemini_cli", model="gemini-x"),
            ResolvedCoderRoute(provider="cursor", model="composer-2.5"),
        ]
    )
    router._providers = [
        _Rec("custom_cli", "m1"),
        _Rec("gemini_cli", "gemini-x"),
        _Rec("cursor", "composer-2.5"),
    ]
    with pytest.raises(RuntimeError, match="All coder providers failed"):
        router.dispatch(
            {
                "name": "n",
                "prompt": "p",
                "repo_url": "https://github.com/o/r",
                "starting_ref": "abc",
                "cursor_api_key": "key",
            }
        )
    assert seen_models == ["m1", "gemini-x", "composer-2.5"]


def test_coder_fallback_error_enables_fallback() -> None:
    order: list[str] = []

    class _Fail:
        name = "custom_cli"
        prompt_style = "local_cli"

        def dispatch(self, _ctx: dict[str, Any]) -> CoderResult:
            order.append("custom")
            raise CoderFallbackError("fail")

    class _Ok:
        name = "gemini_cli"
        prompt_style = "local_cli"

        def dispatch(self, _ctx: dict[str, Any]) -> CoderResult:
            order.append("gemini")
            return CoderResult(provider="gemini_cli", branch_name="b")

    router = CoderRouter(providers=[_Fail(), _Ok()])
    router.dispatch(
        {
            "prompt": "p",
            "name": "n",
            "repo_url": "https://github.com/o/r",
            "starting_ref": "a",
        }
    )
    assert order == ["custom", "gemini"]
    assert router.fallback_from == "custom_cli"


def test_registry_matches_stage_provider_coder() -> None:
    from typing import get_args

    from factory_engine.coders.router import _PROVIDER_REGISTRY
    from factory_engine.config import StageProviderCoder

    assert set(_PROVIDER_REGISTRY) == set(get_args(StageProviderCoder))


def test_router_source_has_no_provider_specific_branches() -> None:
    from pathlib import Path

    text = Path("factory_engine/coders/router.py").read_text(encoding="utf-8")
    assert "isinstance(provider, CursorCloudCoder)" not in text
    assert 'name == "gemini_cli"' not in text