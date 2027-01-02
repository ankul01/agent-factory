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
from factory_engine.coders.custom_cli import CustomCliCoder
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
        assert _resolve_cli_cmd() == ["npx", "--yes", "@google/gemini-cli@0.74.1"]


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
def test_cursor_401_falls_back_to_next_route(caplog: pytest.LogCaptureFixture) -> None:
    respx.post(CURSOR_AGENTS_URL).mock(return_value=httpx.Response(401, text="unauthorized"))
    gemini_called = {"value": False}

    def _gemini_stub(_ctx: dict[str, Any]) -> CoderResult:
        gemini_called["value"] = True
        return CoderResult(provider="gemini_cli", branch_name="feature/x")

    router = CoderRouter(
        providers=[
            CursorCloudCoder(),
            _StubProvider("gemini_cli", _gemini_stub),
        ]
    )
    with caplog.at_level("WARNING"):
        result = router.dispatch(
            {
                "name": "Implement",
                "prompt": "work",
                "repo_url": "https://github.com/o/r",
                "starting_ref": "abc",
                "cursor_api_key": "cur_test_key",
            }
        )
    assert gemini_called["value"] is True
    assert result.provider == "gemini_cli"


@respx.mock
def test_cursor_403_falls_back_to_next_route(caplog: pytest.LogCaptureFixture) -> None:
    respx.post(CURSOR_AGENTS_URL).mock(return_value=httpx.Response(403, text="forbidden"))
    router = CoderRouter(
        providers=[
            CursorCloudCoder(),
            _StubProvider(
                "gemini_cli",
                lambda _c: CoderResult(provider="gemini_cli", branch_name="feature/x"),
            ),
        ]
    )
    with caplog.at_level("WARNING"):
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
                    with patch.object(GitHubClient, "dispatch_workflow") as dispatch:
                        result = GeminiCliCoder().dispatch(ctx)
                    dispatch.assert_called_once()
                    assert dispatch.call_args.kwargs.get("ref") == "main" or (
                        len(dispatch.call_args.args) >= 1
                    )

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
    router_path = Path(__file__).resolve().parents[1] / "factory_engine" / "coders" / "router.py"
    text = router_path.read_text(encoding="utf-8")
    assert "isinstance(provider, CursorCloudCoder)" not in text
    assert 'provider.name == "gemini_cli"' not in text
    assert 'provider.name == "cursor"' not in text


def test_router_routes_constructed_provider_attrs_before_stub_swap() -> None:
    from factory_engine.config import ResolvedCoderRoute

    router = CoderRouter(
        routes=[
            ResolvedCoderRoute(provider="custom_cli", model="m1", timeout_sec=111),
            ResolvedCoderRoute(provider="gemini_cli", model="gemini-x", timeout_sec=222),
        ]
    )
    assert router._providers[0].model == "m1"
    assert router._providers[0].route_timeout_sec == 111
    assert router._providers[1].model == "gemini-x"
    assert router._providers[1].route_timeout_sec == 222


def test_resolve_coder_routes_default_chain() -> None:
    from factory_engine.config import FactoryConfig, resolve_coder_routes

    routes = resolve_coder_routes(FactoryConfig(), "code")
    assert [r.provider for r in routes] == ["cursor", "gemini_cli"]
    assert all(r.model is None for r in routes)


@respx.mock
def test_gemini_cli_argv_includes_model_when_set(
    default_task_context: dict[str, Any],
) -> None:
    proc = subprocess.CompletedProcess(args=[], returncode=0, stdout='{"files":{}}', stderr="")
    status_proc = subprocess.CompletedProcess(
        args=[], returncode=0, stdout=" M README.md\n", stderr=""
    )

    def _git(
        _cwd: Path,
        args: list[str],
        *,
        check: bool = True,
        capture: bool = False,
        github_token: str | None = None,
    ) -> subprocess.CompletedProcess[str]:
        if capture:
            return status_proc
        return subprocess.CompletedProcess(args=args, returncode=0, stdout="", stderr="")

    with patch("factory_engine.coders.gemini_cli.shutil.which", return_value="/usr/bin/gemini"):
        with patch("factory_engine.coders.gemini_cli.subprocess.run") as run_mock:
            run_mock.return_value = proc
            with patch.object(GeminiCliCoder, "_git", side_effect=_git):
                with patch.object(
                    GitHubClient,
                    "create_pull_request",
                    return_value={"html_url": "https://github.com/o/r/pull/9", "number": 9},
                ):
                    with patch.object(GitHubClient, "dispatch_workflow"):
                        GeminiCliCoder(model="gemini-x").dispatch(default_task_context)
    argv = run_mock.call_args.args[0]
    assert "-m" in argv
    assert "gemini-x" in argv


@respx.mock
def test_default_chain_cursor_model_not_passed_to_gemini_cli(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CURSOR_API_KEY", "key")
    seen: list[str | None] = []

    class _CapGemini:
        name = "gemini_cli"
        prompt_style = "local_cli"
        model = None

        def dispatch(self, ctx: dict[str, Any]) -> CoderResult:
            seen.append(ctx.get("model"))
            return CoderResult(provider="gemini_cli", branch_name="feature/x")

    router = CoderRouter(providers=[CursorCloudCoder(), _CapGemini()])
    respx.post(CURSOR_AGENTS_URL).mock(return_value=httpx.Response(400, text="busy"))
    router.dispatch(
        {
            "name": "n",
            "prompt": "p",
            "repo_url": "https://github.com/o/r",
            "starting_ref": "abc",
            "cursor_api_key": "key",
            "cursor_model": "composer-2.5",
        }
    )
    assert seen == [None]


def test_gemini_cli_dispatch_passes_env_timeout_to_subprocess(
    default_task_context: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GEMINI_CLI_TIMEOUT_SEC", "600")
    proc = subprocess.CompletedProcess(args=[], returncode=0, stdout='{"files":{}}', stderr="")
    ctx = {**default_task_context, "cli_timeout_sec": 240}

    def _git(
        _cwd: Path,
        args: list[str],
        *,
        check: bool = True,
        capture: bool = False,
        github_token: str | None = None,
    ) -> subprocess.CompletedProcess[str]:
        if capture:
            return subprocess.CompletedProcess(
                args=args, returncode=0, stdout=" M README.md\n", stderr=""
            )
        return subprocess.CompletedProcess(args=args, returncode=0, stdout="", stderr="")

    with patch("factory_engine.coders.gemini_cli.shutil.which", return_value="/usr/bin/gemini"):
        with patch("factory_engine.coders.gemini_cli.subprocess.run") as run_mock:
            run_mock.return_value = proc
            with patch.object(GeminiCliCoder, "_git", side_effect=_git):
                with patch.object(
                    GitHubClient,
                    "create_pull_request",
                    return_value={"html_url": "https://github.com/o/r/pull/9", "number": 9},
                ):
                    with patch.object(GitHubClient, "dispatch_workflow"):
                        GeminiCliCoder().dispatch(ctx)
    assert run_mock.call_args.kwargs["timeout"] == 600.0


@pytest.mark.parametrize(
    "provider_name,env,ctx,expected,source",
    [
        (
            "custom_cli",
            {"CODER_FALLBACK_TIMEOUT_SEC": "450"},
            {},
            450.0,
            "env:CODER_FALLBACK_TIMEOUT_SEC",
        ),
        ("gemini_cli", {"GEMINI_CLI_TIMEOUT_SEC": "420"}, {}, 420.0, "env:GEMINI_CLI_TIMEOUT_SEC"),
        (
            "gemini_cli",
            {"CODER_FALLBACK_TIMEOUT_SEC": "500", "GEMINI_CLI_TIMEOUT_SEC": "420"},
            {},
            500.0,
            "env:CODER_FALLBACK_TIMEOUT_SEC",
        ),
        ("custom_cli", {}, {"route_timeout_sec": 300, "cli_timeout_sec": 240}, 300.0, "config"),
        ("gemini_cli", {}, {"cli_timeout_sec": 240}, 240.0, "stage"),
        ("custom_cli", {}, {}, 600.0, "default"),
        ("custom_cli", {"CODER_FALLBACK_TIMEOUT_SEC": "abc"}, {}, 600.0, "default"),
        ("gemini_cli", {"GEMINI_CLI_TIMEOUT_SEC": "0"}, {}, 600.0, "default"),
        ("custom_cli", {"CODER_FALLBACK_TIMEOUT_SEC": "-5"}, {}, 600.0, "default"),
        (
            "custom_cli",
            {"GEMINI_CLI_TIMEOUT_SEC": "420"},
            {},
            600.0,
            "default",
        ),
    ],
)
def test_cli_timeout_precedence_matrix(
    provider_name: str,
    env: dict[str, str],
    ctx: dict[str, object],
    expected: float,
    source: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from factory_engine.coders.cli_timeout import resolve_cli_timeout

    for key in ("CODER_FALLBACK_TIMEOUT_SEC", "GEMINI_CLI_TIMEOUT_SEC"):
        monkeypatch.delenv(key, raising=False)
    for key, val in env.items():
        monkeypatch.setenv(key, val)
    aliases = ("GEMINI_CLI_TIMEOUT_SEC",) if provider_name == "gemini_cli" else ()
    timeout, src = resolve_cli_timeout(ctx, env_aliases=aliases)
    assert timeout == expected
    assert src == source


def test_cursor_http_timeout_ignores_route_timeout_sec(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CURSOR_API_KEY", "key")
    captured: dict[str, float] = {}

    class _SpyCursor(CursorCloudCoder):
        def dispatch(self, task_context: dict[str, Any]) -> CoderResult:
            captured["timeout"] = float(task_context.get("timeout_sec") or 60.0)
            return CoderResult(provider="cursor", agent_id="a", run_id="r", tracking_url=None)

    router = CoderRouter(providers=[_SpyCursor(model=None, timeout_sec=300)])
    router.dispatch(
        {
            "name": "n",
            "prompt": "p",
            "repo_url": "https://github.com/o/r",
            "starting_ref": "main",
            "cursor_api_key": "key",
            "timeout_sec": 60,
        }
    )
    assert captured["timeout"] == 60.0
    coder = CursorCloudCoder(timeout_sec=300)
    assert coder.route_timeout_sec == 300


def test_custom_cli_model_not_passed_to_cursor_fallback() -> None:
    seen: list[str | None] = []

    class _FailCustom:
        name = "custom_cli"
        prompt_style = "local_cli"
        model = "gpt-4o"

        def dispatch(self, _ctx: dict[str, Any]) -> CoderResult:
            raise CoderFallbackError("fail")

    class _CapCursor(CursorCloudCoder):
        def dispatch(self, task_context: dict[str, Any]) -> CoderResult:
            seen.append(task_context.get("model"))
            return CoderResult(provider="cursor", agent_id="a", run_id="r", tracking_url=None)

    router = CoderRouter(providers=[_FailCustom(), _CapCursor(model=None, timeout_sec=None)])
    router.dispatch(
        {
            "name": "n",
            "prompt": "p",
            "repo_url": "https://github.com/o/r",
            "starting_ref": "main",
            "cursor_api_key": "key",
            "cursor_model": "composer-2.5",
        }
    )
    assert seen == ["composer-2.5"]


@pytest.mark.parametrize("provider", ["gemini_cli", "custom_cli"])
def test_cli_provider_error_scrubs_env_and_cmd_secrets(
    default_task_context: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    provider: str,
) -> None:
    import logging

    env_secrets = {
        "CURSOR_API_KEY": "cur-sentinel-key-abc",
        "GEMINI_API_KEY": "gem-sentinel-key-abc",
        "GROQ_API_KEY": "grq-sentinel-key-abc",
        "OPENAI_API_KEY": "opn-sentinel-key-abc",
    }
    ctx_token = "ctx-github-token-sentinel"
    cmd_secret = "custom-coder-cmd-secret-only"
    for key, val in env_secrets.items():
        monkeypatch.setenv(key, val)
    monkeypatch.setenv("GITHUB_TOKEN", "env-github-token-sentinel")
    ctx = {
        **default_task_context,
        "cursor_api_key": env_secrets["CURSOR_API_KEY"],
        "github_token": ctx_token,
    }
    leak_parts = [*env_secrets.values(), ctx_token, "env-github-token-sentinel"]
    secrets_to_check = list(leak_parts)
    if provider == "custom_cli":
        leak_parts.append(cmd_secret)
        secrets_to_check.append(cmd_secret)
    leak_blob = " ".join(leak_parts)

    with caplog.at_level(logging.WARNING):
        if provider == "gemini_cli":
            which_patch = patch(
                "factory_engine.coders.gemini_cli.shutil.which",
                return_value="/usr/bin/gemini",
            )
            git_stub = _git_stub_for_secret_test()
            with which_patch, patch.object(GeminiCliCoder, "_git", side_effect=git_stub):
                with patch(
                    "factory_engine.coders.gemini_cli.subprocess.run",
                    return_value=subprocess.CompletedProcess(
                        args=[], returncode=1, stdout="", stderr=leak_blob
                    ),
                ):
                    with pytest.raises(CoderFallbackError) as exc_info:
                        GeminiCliCoder().dispatch(ctx)
        else:
            monkeypatch.setenv("CUSTOM_CODER_CMD", f"mytool --token {cmd_secret} {{prompt_file}}")
            with patch.object(CustomCliCoder, "_git", side_effect=_git_stub_for_secret_test()):
                with patch(
                    "factory_engine.coders.custom_cli.subprocess.run",
                    return_value=subprocess.CompletedProcess(
                        args=[], returncode=1, stdout="", stderr=leak_blob
                    ),
                ):
                    with pytest.raises(CoderFallbackError) as exc_info:
                        CustomCliCoder().dispatch(ctx)

    err_text = str(exc_info.value)
    cap_text = caplog.text
    for secret in secrets_to_check:
        assert secret not in err_text
        assert secret not in cap_text
    assert "[redacted]" in err_text


def _git_stub_for_secret_test() -> Any:
    def _git(
        _cwd: Path,
        args: list[str],
        *,
        check: bool = True,
        capture: bool = False,
        github_token: str | None = None,
    ) -> subprocess.CompletedProcess[str]:
        if args[:2] == ["rev-parse", "HEAD"]:
            return subprocess.CompletedProcess(args=args, returncode=0, stdout="abc\n", stderr="")
        if capture:
            return subprocess.CompletedProcess(
                args=args, returncode=0, stdout=" M README.md\n", stderr=""
            )
        return subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr="")

    return _git


def test_gemini_cli_sanitizes_child_env(
    default_task_context: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GH_TOKEN", "gh-secret")
    monkeypatch.setenv("GITHUB_TOKEN", "gha-secret")
    monkeypatch.setenv("ORCHESTRATOR_CALLBACK_SECRET", "cb-secret")
    monkeypatch.setenv("CURSOR_API_KEY", "cur-secret")
    monkeypatch.setenv("GEMINI_API_KEY", "gem-secret")
    captured: dict[str, str] = {}

    def _run(argv: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        env = kwargs.get("env")
        assert isinstance(env, dict)
        captured.update(env)
        return subprocess.CompletedProcess(argv, 0, stdout='{"files":{}}', stderr="")

    with patch("factory_engine.coders.gemini_cli.shutil.which", return_value="/usr/bin/gemini"):
        with patch("factory_engine.coders.gemini_cli.subprocess.run", side_effect=_run):
            with patch.object(GeminiCliCoder, "_git", side_effect=_git_stub_for_secret_test()):
                with patch.object(
                    GitHubClient,
                    "create_pull_request",
                    return_value={"html_url": "https://github.com/o/r/pull/3", "number": 3},
                ):
                    with patch.object(GitHubClient, "dispatch_workflow") as dispatch:
                        GeminiCliCoder().dispatch(default_task_context)
    assert captured.get("GEMINI_API_KEY") == "gem-secret"
    assert captured.get("GEMINI_CLI_TRUST_WORKSPACE") == "true"
    for banned in ("GH_TOKEN", "GITHUB_TOKEN", "ORCHESTRATOR_CALLBACK_SECRET", "CURSOR_API_KEY"):
        assert banned not in captured
    dispatch.assert_called_once()
    assert dispatch.call_args.kwargs["ref"] == "main"
    assert dispatch.call_args.kwargs["inputs"]["pr_number"] == "3"


def test_gemini_cli_dispatch_failure_fails_coder(
    default_task_context: dict[str, Any],
) -> None:
    with patch("factory_engine.coders.gemini_cli.shutil.which", return_value="/usr/bin/gemini"):
        with patch(
            "factory_engine.coders.gemini_cli.subprocess.run",
            return_value=subprocess.CompletedProcess([], 0, stdout='{"files":{}}', stderr=""),
        ):
            with patch.object(GeminiCliCoder, "_git", side_effect=_git_stub_for_secret_test()):
                with patch.object(
                    GitHubClient,
                    "create_pull_request",
                    return_value={"html_url": "https://github.com/o/r/pull/4", "number": 4},
                ):
                    with patch.object(
                        GitHubClient,
                        "dispatch_workflow",
                        side_effect=RuntimeError("403"),
                    ):
                        with pytest.raises(CoderError, match="Failed to dispatch"):
                            GeminiCliCoder().dispatch(default_task_context)


def test_gemini_cli_resolves_pr_number_from_html_url(
    default_task_context: dict[str, Any],
) -> None:
    with patch("factory_engine.coders.gemini_cli.shutil.which", return_value="/usr/bin/gemini"):
        with patch(
            "factory_engine.coders.gemini_cli.subprocess.run",
            return_value=subprocess.CompletedProcess([], 0, stdout='{"files":{}}', stderr=""),
        ):
            with patch.object(GeminiCliCoder, "_git", side_effect=_git_stub_for_secret_test()):
                with patch.object(
                    GitHubClient,
                    "create_pull_request",
                    return_value={"html_url": "https://github.com/o/r/pull/77"},
                ):
                    with patch.object(GitHubClient, "dispatch_workflow") as dispatch:
                        GeminiCliCoder().dispatch(default_task_context)
    assert dispatch.call_args.kwargs["inputs"]["pr_number"] == "77"