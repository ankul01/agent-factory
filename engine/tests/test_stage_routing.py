"""Tests for declarative stage routing helpers."""

from __future__ import annotations

import errno
import json
import subprocess
from pathlib import Path
from typing import get_args
from unittest.mock import MagicMock

import httpx
import pytest
import respx

from factory_engine.coders.base import CoderResult
from factory_engine.coders.router import CoderRouter
from factory_engine.config import (
    FactoryConfig,
    StageProviderLLM,
    StageRouteConfig,
    load_config,
    resolve_coder_routes,
    resolve_coder_stage,
    resolve_llm_stage,
)
from factory_engine.cursor.client import CURSOR_AGENTS_URL
from factory_engine.llm.client import LLMClient, LLMError
from factory_engine.llm.cursor_cli import (
    CursorCliAuthError,
    CursorCliFallbackError,
    CursorCliUnavailable,
    invoke_cursor_cli_plan_review,
)
from factory_engine.llm.models import LLMProfilesConfig, ProfileRoutes, RouteConfig
from factory_engine.llm.stage_orchestrator import run_configured_llm_stage
from factory_engine.stage_routing import expand_llm_stage_chain, llm_provider_to_route
from factory_engine.stages.planner import run_plan
from factory_engine.stages.planner_revise import run_revise
from factory_engine.stages.pr_review import run_pr_review


def test_load_config_stages_parses_providers(tmp_path: Path) -> None:
    (tmp_path / ".agent-factory.yml").write_text(
        """
stages:
  plan:
    provider: groq
    model: openai/gpt-oss-120b
    fallback:
      - provider: gemini
  code:
    provider: cursor
    model: composer-2.5
    fallback: [gemini_cli]
  review:
    provider: openai_compat
    model: gpt-4o
  fix:
    provider: cursor
""".lstrip(),
        encoding="utf-8",
    )
    cfg = load_config(tmp_path)
    assert cfg.stages is not None
    assert cfg.stages.plan is not None
    assert cfg.stages.plan.provider == "groq"
    assert cfg.stages.plan.fallback[0].provider == "gemini"
    assert cfg.stages.code is not None
    assert cfg.stages.code.fallback[0].provider == "gemini_cli"


def test_load_config_accepts_gemini_on_code_as_api_cli(tmp_path: Path) -> None:
    (tmp_path / ".agent-factory.yml").write_text(
        "stages:\n  code:\n    provider: gemini\n",
        encoding="utf-8",
    )
    cfg = load_config(tmp_path)
    routes = resolve_coder_routes(cfg, "code")
    assert routes[0].provider == "api_cli"
    assert routes[0].api_llm_provider == "gemini"


def test_load_config_rejects_invalid_coder_provider(tmp_path: Path) -> None:
    (tmp_path / ".agent-factory.yml").write_text(
        "stages:\n  code:\n    provider: not_a_real_provider\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="Invalid coder provider"):
        load_config(tmp_path)


def test_empty_stages_mapping_treated_as_unset(tmp_path: Path) -> None:
    (tmp_path / ".agent-factory.yml").write_text("stages: {}\n", encoding="utf-8")
    cfg = load_config(tmp_path)
    assert cfg.stages is None


def test_resolve_coder_stage_fix_inherits_code(tmp_path: Path) -> None:
    (tmp_path / ".agent-factory.yml").write_text(
        """
stages:
  code:
    provider: cursor
    model: composer-2.5
""".lstrip(),
        encoding="utf-8",
    )
    cfg = load_config(tmp_path)
    assert resolve_coder_stage(cfg, "fix") == [("cursor", "composer-2.5")]


def test_resolve_coder_stage_defaults_without_stages() -> None:
    cfg = FactoryConfig()
    assert resolve_coder_stage(cfg, "code") == [("cursor", None), ("gemini_cli", None)]


def test_load_config_accepts_custom_cli(tmp_path: Path) -> None:
    (tmp_path / ".agent-factory.yml").write_text(
        "stages:\n  code:\n    provider: custom_cli\n  fix:\n    provider: custom_cli\n",
        encoding="utf-8",
    )
    cfg = load_config(tmp_path)
    assert cfg.stages is not None
    assert cfg.stages.code is not None
    assert cfg.stages.code.provider == "custom_cli"


def test_load_config_rejects_custom_cli_in_plan_stage(tmp_path: Path) -> None:
    (tmp_path / ".agent-factory.yml").write_text(
        "stages:\n  plan:\n    provider: custom_cli\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="Invalid LLM provider"):
        load_config(tmp_path)


def test_resolve_coder_routes_fix_inherits_code_timeout() -> None:
    cfg = FactoryConfig.model_validate(
        {
            "stages": {
                "code": {
                    "provider": "gemini_cli",
                    "timeout_sec": 420,
                }
            }
        }
    )
    routes = resolve_coder_routes(cfg, "fix")
    assert len(routes) == 1
    assert routes[0].provider == "gemini_cli"
    assert routes[0].timeout_sec == 420


@pytest.mark.parametrize("invalid", [0, -5, True, 12.5])
def test_invalid_timeout_sec_coerced_values(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, invalid: object
) -> None:
    (tmp_path / ".agent-factory.yml").write_text(
        f"stages:\n  code:\n    provider: cursor\n    timeout_sec: {invalid}\n",
        encoding="utf-8",
    )
    with caplog.at_level("WARNING"):
        cfg = load_config(tmp_path)
    assert cfg.stages is not None
    assert cfg.stages.code is not None
    assert cfg.stages.code.timeout_sec is None
    assert any("Invalid timeout_sec" in r.message for r in caplog.records)


def test_invalid_timeout_sec_coerced(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    (tmp_path / ".agent-factory.yml").write_text(
        "stages:\n  plan:\n    provider: groq\n    timeout_sec: abc\n",
        encoding="utf-8",
    )
    with caplog.at_level("WARNING"):
        cfg = load_config(tmp_path)
    assert cfg.stages is not None
    assert cfg.stages.plan is not None
    assert cfg.stages.plan.timeout_sec is None


def test_expand_llm_stage_chain_timeout_override() -> None:
    route = StageRouteConfig(provider="groq", model="m", timeout_sec=90)
    expanded = expand_llm_stage_chain(route, profile_label="planner")
    assert expanded[0].http_route is not None
    assert expanded[0].http_route.timeout_sec == 90.0


def test_resolve_coder_routes_includes_timeout() -> None:
    cfg = FactoryConfig.model_validate(
        {
            "stages": {
                "code": {
                    "provider": "cursor",
                    "timeout_sec": 300,
                    "fallback": [{"provider": "gemini_cli", "timeout_sec": 120}],
                }
            }
        }
    )
    routes = resolve_coder_routes(cfg, "code")
    assert routes[0].timeout_sec == 300
    assert routes[1].timeout_sec == 120


def test_expand_llm_stage_chain_string_fallback() -> None:
    route = StageRouteConfig(
        provider="groq",
        model="openai/gpt-oss-120b",
        fallback=["gemini"],
    )
    chain = expand_llm_stage_chain(route, profile_label="planner")
    assert len(chain) == 2
    assert chain[0].provider == "groq"
    assert chain[1].provider == "gemini"


@respx.mock
def test_openai_compat_requires_base_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENAI_COMPATIBLE_BASE_URL", raising=False)
    assert llm_provider_to_route("openai_compat", "gpt-4o") is None

    monkeypatch.setenv("OPENAI_COMPATIBLE_BASE_URL", "https://compat.example/v1")
    route = llm_provider_to_route("openai_compat", "gpt-4o")
    assert route is not None
    assert route.base_url == "https://compat.example/v1"

    monkeypatch.setenv("OPENAI_COMPATIBLE_API_KEY", "key_compat_test")
    respx.post("https://compat.example/v1/chat/completions").mock(
        return_value=respx.MockResponse(
            200,
            json={
                "choices": [{"message": {"content": '{"verdict":"APPROVED"}'}}],
            },
        )
    )
    client = LLMClient()
    response = client.generate_from_routes(
        [route],
        profile_label="reviewer",
        system_prompt="",
        user_prompt="review",
        provider_label="openai_compat",
    )
    assert response.text


def test_cursor_cli_unavailable_when_agent_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("factory_engine.llm.cursor_cli.shutil.which", lambda _: None)
    with pytest.raises(CursorCliUnavailable):
        invoke_cursor_cli_plan_review(
            mode="review",
            prompt="hello",
            model=None,
            timeout_sec=5.0,
        )


def test_cursor_cli_removes_config_dir(monkeypatch: pytest.MonkeyPatch) -> None:
    removed: list[str] = []

    def fake_rmtree(path: str, *, ignore_errors: bool) -> None:
        removed.append(path)

    monkeypatch.setattr("factory_engine.llm.cursor_cli.shutil.which", lambda _: "/bin/agent")
    monkeypatch.setattr(
        "factory_engine.llm.cursor_cli.tempfile.mkdtemp",
        lambda **_: "/tmp/af-cursor-test",
    )
    monkeypatch.setattr("factory_engine.llm.cursor_cli.shutil.rmtree", fake_rmtree)

    def fake_run(*_a, **_k):  # noqa: ANN002
        class _Proc:
            returncode = 0
            stdout = "plan output"
            stderr = ""

        return _Proc()

    monkeypatch.setattr("factory_engine.llm.cursor_cli.subprocess.run", fake_run)
    text = invoke_cursor_cli_plan_review(
        mode="plan",
        prompt="req",
        model="composer-2.5",
        timeout_sec=5.0,
    )
    assert text == "plan output"
    assert removed == ["/tmp/af-cursor-test"]


def test_cursor_cli_review_uses_ask_mode_and_devnull_stdin(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}

    monkeypatch.setattr("factory_engine.llm.cursor_cli.shutil.which", lambda _: "/bin/agent")
    monkeypatch.setattr(
        "factory_engine.llm.cursor_cli.tempfile.mkdtemp",
        lambda **_: "/tmp/af-cursor-review-test",
    )
    monkeypatch.setattr("factory_engine.llm.cursor_cli.shutil.rmtree", lambda *_a, **_k: None)

    def fake_run(cmd, **kwargs):  # noqa: ANN001, ANN003
        captured["cmd"] = cmd
        captured["stdin"] = kwargs.get("stdin")

        class _Proc:
            returncode = 0
            stdout = "review output"
            stderr = ""

        return _Proc()

    monkeypatch.setattr("factory_engine.llm.cursor_cli.subprocess.run", fake_run)
    text = invoke_cursor_cli_plan_review(
        mode="review",
        prompt="diff content",
        model="composer-2.5",
        timeout_sec=5.0,
    )
    assert text == "review output"
    assert captured["cmd"] == [
        "/bin/agent",
        "--mode",
        "ask",
        "--trust",
        "--output-format",
        "text",
        "--model",
        "composer-2.5",
        "-p",
        "diff content",
    ]
    assert captured["stdin"] is subprocess.DEVNULL


def test_resolve_llm_stage_empty_when_unset() -> None:
    cfg = FactoryConfig()
    assert resolve_llm_stage(cfg, "plan") == []


def _init_git_repo(repo_dir: Path) -> None:
    subprocess.run(["git", "init", "-b", "main"], cwd=repo_dir, check=True, capture_output=True)
    subprocess.run(
        ["git", "config", "user.name", "Tester"], cwd=repo_dir, check=True, capture_output=True
    )
    subprocess.run(
        ["git", "config", "user.email", "tester@example.com"],
        cwd=repo_dir,
        check=True,
        capture_output=True,
    )
    (repo_dir / "README.md").write_text("hello\n", encoding="utf-8")
    subprocess.run(["git", "add", "README.md"], cwd=repo_dir, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=repo_dir, check=True, capture_output=True)


def _stub_git_push(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GH_TOKEN", "test-gh-push-token")
    original_run = subprocess.run

    def fake_run(cmd: list[str], *args: object, **kwargs: object) -> subprocess.CompletedProcess:
        if cmd[:2] == ["git", "push"]:
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        return original_run(cmd, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(subprocess, "run", fake_run)


def _planner_llm_client() -> LLMClient:
    route = RouteConfig(
        name="gemini-planner",
        adapter="gemini",
        base_url="https://generativelanguage.googleapis.com/v1beta",
        model="gemini-4-hydrogen",
        api_key_env="GEMINI_API_KEY",
        retries=0,
    )
    cfg = LLMProfilesConfig(
        global_timeout_sec=60.0,
        profiles={"planner": ProfileRoutes(routes=[route])},
    )
    return LLMClient(config=cfg)


class _StubGeminiCli:
    name = "gemini_cli"

    def dispatch(self, task_context: dict) -> CoderResult:  # noqa: ANN001
        return CoderResult(provider="gemini_cli", branch_name="cursor/fallback-branch")


@respx.mock
def test_run_plan_stages_cursor_cloud_bridge_falls_back_to_gemini(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("factory_engine.llm.cursor_cli.shutil.which", lambda _: None)
    monkeypatch.setenv("CURSOR_API_KEY", "cursor-test-key")
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-test-key")
    monkeypatch.delenv("FACTORY_CALLBACK_URL", raising=False)

    target_dir = tmp_path / "target"
    target_dir.mkdir()
    _init_git_repo(target_dir)
    _stub_git_push(monkeypatch)

    (target_dir / ".agent-factory.yml").write_text(
        """
stages:
  plan:
    provider: cursor
    model: claude-4-sonnet
    fallback:
      - provider: gemini
""".lstrip(),
        encoding="utf-8",
    )

    factory_dir = tmp_path / "factory"
    factory_dir.mkdir()

    cursor_route = respx.post(CURSOR_AGENTS_URL).mock(
        return_value=httpx.Response(
            400,
            json={"error": "You can only run 3 agents simultaneously."},
        )
    )
    gemini_route = respx.post(
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-4-hydrogen:generateContent"
    ).mock(
        return_value=httpx.Response(
            200,
            json={
                "candidates": [
                    {"content": {"parts": [{"text": "### Clarifying Questions\n- None\n"}]}}
                ]
            },
        )
    )

    gh = MagicMock()
    gh.repo = "ankul01/task-manager"
    gh.token = "gh-secret"
    gh.create_pull_request.return_value = {
        "number": 55,
        "html_url": "https://github.com/ankul01/task-manager/pull/55",
    }

    result = run_plan(
        target_dir=target_dir,
        factory_dir=factory_dir,
        requirement="Stage routing fallback",
        raw_slug="stage-fallback",
        github_client=gh,
        llm_client=_planner_llm_client(),
    )

    assert cursor_route.call_count == 1
    sent = json.loads(cursor_route.calls[0].request.content.decode("utf-8"))
    assert sent["model"] == {"id": "claude-4-sonnet"}
    assert gemini_route.call_count == 1
    assert result.route_name == "stage-gemini"
    assert result.pr_number == 55
    assert gh.create_pull_request.call_count == 1
    assert result.stage_telemetry is not None
    routes = [a.route for a in result.stage_telemetry.attempts]
    assert "cursor-cloud" in routes or "cursor-cli" in routes
    fb_attempts = [a for a in result.stage_telemetry.attempts if a.fallback_from == "cursor"]
    assert fb_attempts


@respx.mock
def test_run_plan_stages_fail_fast_on_auth_without_fallback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("factory_engine.llm.cursor_cli.shutil.which", lambda _: None)
    monkeypatch.setenv("CURSOR_API_KEY", "cursor-test-key")
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-test-key")
    callback_url = "https://factory.example.com/api/callbacks/workflow"
    monkeypatch.setenv("FACTORY_CALLBACK_URL", callback_url)
    monkeypatch.setenv("ORCHESTRATOR_CALLBACK_SECRET", "cb-secret")

    target_dir = tmp_path / "target"
    target_dir.mkdir()
    _init_git_repo(target_dir)
    _stub_git_push(monkeypatch)

    (target_dir / ".agent-factory.yml").write_text(
        """
stages:
  plan:
    provider: cursor
    fallback:
      - provider: gemini
""".lstrip(),
        encoding="utf-8",
    )

    factory_dir = tmp_path / "factory"
    factory_dir.mkdir()

    respx.post(CURSOR_AGENTS_URL).mock(return_value=httpx.Response(401, text="unauthorized"))
    gemini_route = respx.post(
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-4-hydrogen:generateContent"
    ).mock(return_value=httpx.Response(200, json={"candidates": []}))
    cb_route = respx.post(callback_url).mock(return_value=httpx.Response(200, json={"ok": True}))

    gh = MagicMock()
    gh.repo = "ankul01/task-manager"
    gh.token = "gh-secret"
    gh.create_pull_request.return_value = {"number": 1, "html_url": "https://example/pr/1"}

    with pytest.raises((LLMError, Exception)):
        run_plan(
            target_dir=target_dir,
            factory_dir=factory_dir,
            requirement="Auth fail",
            raw_slug="auth-fail",
            requirement_id="req-auth",
            gh_run_id="99",
            github_client=gh,
            llm_client=_planner_llm_client(),
        )

    assert gemini_route.call_count == 0
    assert cb_route.call_count >= 1
    failed = json.loads(cb_route.calls[-1].request.content.decode("utf-8"))
    assert failed["status"] == "FAILED"


@respx.mock
def test_run_plan_stages_sends_failed_callback_when_all_routes_fail(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("factory_engine.llm.cursor_cli.shutil.which", lambda _: None)
    monkeypatch.setenv("CURSOR_API_KEY", "cursor-test-key")
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-test-key")
    callback_url = "https://factory.example.com/api/callbacks/workflow"
    monkeypatch.setenv("FACTORY_CALLBACK_URL", callback_url)
    monkeypatch.setenv("ORCHESTRATOR_CALLBACK_SECRET", "cb-secret")

    target_dir = tmp_path / "target"
    target_dir.mkdir()
    _init_git_repo(target_dir)
    _stub_git_push(monkeypatch)

    (target_dir / ".agent-factory.yml").write_text(
        """
stages:
  plan:
    provider: gemini
""".lstrip(),
        encoding="utf-8",
    )

    factory_dir = tmp_path / "factory"
    factory_dir.mkdir()

    respx.post(
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-4-hydrogen:generateContent"
    ).mock(return_value=httpx.Response(503, text="unavailable"))
    cb_route = respx.post(callback_url).mock(return_value=httpx.Response(200, json={"ok": True}))

    gh = MagicMock()
    gh.repo = "ankul01/task-manager"
    gh.token = "gh-secret"

    with pytest.raises(LLMError):
        run_plan(
            target_dir=target_dir,
            factory_dir=factory_dir,
            requirement="All fail",
            raw_slug="all-fail",
            requirement_id="req-fail",
            gh_run_id="100",
            github_client=gh,
            llm_client=_planner_llm_client(),
        )

    assert cb_route.call_count >= 1
    assert json.loads(cb_route.calls[-1].request.content.decode("utf-8"))["status"] == "FAILED"


@respx.mock
def test_run_revise_stages_fail_fast_on_auth(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("factory_engine.llm.cursor_cli.shutil.which", lambda _: None)
    monkeypatch.setenv("CURSOR_API_KEY", "cursor-test-key")
    callback_url = "https://factory.example.com/api/callbacks/workflow"
    monkeypatch.setenv("FACTORY_CALLBACK_URL", callback_url)
    monkeypatch.setenv("ORCHESTRATOR_CALLBACK_SECRET", "cb-secret")

    target_dir = tmp_path / "target"
    target_dir.mkdir()
    _init_git_repo(target_dir)
    plan_id = "20261203-120000-revise-auth"
    head_ref = f"plan/{plan_id}"
    subprocess.run(
        ["git", "checkout", "-b", head_ref], cwd=target_dir, check=True, capture_output=True
    )
    plan_file = target_dir / "docs" / "plans" / f"{plan_id}.md"
    plan_file.parent.mkdir(parents=True)
    plan_file.write_text("---\nstatus: draft\n---\n# Draft\n", encoding="utf-8")

    (target_dir / ".agent-factory.yml").write_text(
        """
stages:
  plan:
    provider: cursor
    fallback:
      - provider: gemini
""".lstrip(),
        encoding="utf-8",
    )

    factory_dir = tmp_path / "factory"
    factory_dir.mkdir()

    respx.post(CURSOR_AGENTS_URL).mock(return_value=httpx.Response(403, text="forbidden"))
    gemini_route = respx.post(
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-4-hydrogen:generateContent"
    ).mock(return_value=httpx.Response(200, json={"candidates": []}))
    cb_route = respx.post(callback_url).mock(return_value=httpx.Response(200, json={"ok": True}))

    gh = MagicMock()
    gh.repo = "ankul01/task-manager"
    gh.token = "gh-secret"

    with pytest.raises((LLMError, Exception)):
        run_revise(
            target_dir=target_dir,
            factory_dir=factory_dir,
            pr_number=3,
            head_ref=head_ref,
            comment_body="/revise tighten scope",
            github_client=gh,
            llm_client=_planner_llm_client(),
        )

    assert gemini_route.call_count == 0
    assert cb_route.call_count >= 1


@respx.mock
def test_run_pr_review_stages_skips_cursor_cli_uses_openai_compat(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("factory_engine.llm.cursor_cli.shutil.which", lambda _: None)
    monkeypatch.setenv("OPENAI_COMPATIBLE_BASE_URL", "https://compat.example/v1")
    monkeypatch.setenv("OPENAI_COMPATIBLE_API_KEY", "compat-key")

    target_dir = tmp_path / "target"
    target_dir.mkdir()
    (target_dir / ".agent-factory.yml").write_text(
        """
stages:
  review:
    provider: cursor
    fallback:
      - provider: openai_compat
        model: gpt-4o
""".lstrip(),
        encoding="utf-8",
    )
    factory_dir = tmp_path / "factory"
    factory_dir.mkdir()

    compat_route = respx.post("https://compat.example/v1/chat/completions").mock(
        return_value=httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": (
                                '{"verdict":"APPROVED","p0_count":0,"p1_count":0}'
                            )
                        }
                    }
                ]
            },
        )
    )

    gh = MagicMock()
    gh.repo = "ankul01/task-manager"
    gh.get_pr_diff.return_value = "diff --git a/foo b/foo\n+line\n"
    gh.get_pull_request.return_value = {"body": ""}
    gh.comment_on_pr.return_value = {"html_url": "https://example.com/comment"}

    result = run_pr_review(
        target_dir=target_dir,
        factory_dir=factory_dir,
        pr_number=9,
        github_client=gh,
        dry_run=True,
    )

    assert compat_route.call_count == 1
    assert result.verdict == "APPROVED"
    assert result.route_name is not None


@respx.mock
def test_run_pr_review_stages_falls_back_on_cursor_cli_auth_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("factory_engine.llm.cursor_cli.shutil.which", lambda _: "/bin/agent")
    monkeypatch.setattr(
        "factory_engine.llm.cursor_cli.tempfile.mkdtemp",
        lambda **_: "/tmp/af-cursor-auth-test",
    )
    monkeypatch.setattr("factory_engine.llm.cursor_cli.shutil.rmtree", lambda *_a, **_k: None)

    def fake_run(*_a, **_k):  # noqa: ANN002
        class _Proc:
            returncode = 1
            stdout = ""
            stderr = "HTTP 401 Unauthorized"

        return _Proc()

    monkeypatch.setattr("factory_engine.llm.cursor_cli.subprocess.run", fake_run)
    monkeypatch.setenv("CURSOR_API_KEY", "test-cursor-key")
    monkeypatch.setenv("OPENAI_COMPATIBLE_BASE_URL", "https://compat.example/v1")
    monkeypatch.setenv("OPENAI_COMPATIBLE_API_KEY", "compat-key")

    target_dir = tmp_path / "target"
    target_dir.mkdir()
    (target_dir / ".agent-factory.yml").write_text(
        """
stages:
  review:
    provider: cursor
    fallback:
      - provider: openai_compat
        model: gpt-4o
""".lstrip(),
        encoding="utf-8",
    )
    factory_dir = tmp_path / "factory"
    factory_dir.mkdir()

    compat_route = respx.post("https://compat.example/v1/chat/completions").mock(
        return_value=httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": '{"verdict":"APPROVED","p0_count":0,"p1_count":0}'
                        }
                    }
                ]
            },
        )
    )

    gh = MagicMock()
    gh.repo = "ankul01/task-manager"
    gh.get_pr_diff.return_value = "diff --git a/foo b/foo\n+line\n"
    gh.get_pull_request.return_value = {"body": ""}
    gh.comment_on_pr.return_value = {"html_url": "https://example.com/comment"}

    result = run_pr_review(
        target_dir=target_dir,
        factory_dir=factory_dir,
        pr_number=10,
        github_client=gh,
        dry_run=True,
    )

    assert compat_route.call_count == 1
    assert result.verdict == "APPROVED"
    assert result.stage_telemetry is not None
    assert result.stage_telemetry.attempts[0].error_type == "CursorCliAuthError"
    assert result.stage_telemetry.attempts[1].status == "success"


@respx.mock
def test_run_plan_stages_reraises_cursor_cli_auth_error_with_fallback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("factory_engine.llm.cursor_cli.shutil.which", lambda _: "/bin/agent")
    monkeypatch.setattr(
        "factory_engine.llm.cursor_cli.tempfile.mkdtemp",
        lambda **_: "/tmp/af-cursor-plan-auth",
    )
    monkeypatch.setattr("factory_engine.llm.cursor_cli.shutil.rmtree", lambda *_a, **_k: None)

    def fake_run(*_a, **_k):  # noqa: ANN002
        class _Proc:
            returncode = 1
            stdout = ""
            stderr = "HTTP 401 Unauthorized"

        return _Proc()

    monkeypatch.setattr("factory_engine.llm.cursor_cli.subprocess.run", fake_run)
    monkeypatch.setenv("CURSOR_API_KEY", "test-cursor-key")
    monkeypatch.setenv("OPENAI_COMPATIBLE_BASE_URL", "https://compat.example/v1")
    monkeypatch.setenv("OPENAI_COMPATIBLE_API_KEY", "compat-key")

    (tmp_path / ".agent-factory.yml").write_text(
        """
stages:
  plan:
    provider: cursor
    fallback:
      - provider: openai_compat
        model: gpt-4o
""".lstrip(),
        encoding="utf-8",
    )
    compat_route = respx.post("https://compat.example/v1/chat/completions").mock(
        return_value=httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})
    )

    with pytest.raises(CursorCliAuthError):
        run_configured_llm_stage(
            config=load_config(tmp_path),
            stage="plan",
            llm=_planner_llm_client(),
            system_prompt="sys",
            user_prompt="user",
            telemetry_stage_name="planner",
        )
    assert compat_route.call_count == 0


def test_run_review_stages_reraises_cursor_cli_auth_error_when_last_route(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("factory_engine.llm.cursor_cli.shutil.which", lambda _: "/bin/agent")
    monkeypatch.setattr(
        "factory_engine.llm.cursor_cli.tempfile.mkdtemp",
        lambda **_: "/tmp/af-cursor-review-last-auth",
    )
    monkeypatch.setattr("factory_engine.llm.cursor_cli.shutil.rmtree", lambda *_a, **_k: None)

    def fake_run(*_a, **_k):  # noqa: ANN002
        class _Proc:
            returncode = 1
            stdout = ""
            stderr = "HTTP 403 Forbidden"

        return _Proc()

    monkeypatch.setattr("factory_engine.llm.cursor_cli.subprocess.run", fake_run)
    monkeypatch.setenv("CURSOR_API_KEY", "test-cursor-key")

    (tmp_path / ".agent-factory.yml").write_text(
        """
stages:
  review:
    provider: cursor
""".lstrip(),
        encoding="utf-8",
    )

    with pytest.raises(CursorCliAuthError):
        run_configured_llm_stage(
            config=load_config(tmp_path),
            stage="review",
            llm=_planner_llm_client(),
            system_prompt="sys",
            user_prompt="diff",
            telemetry_stage_name="pr_review",
        )


@respx.mock
def test_cursor_cli_oversized_prompt_and_e2big_fail_over_to_http_route(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("factory_engine.llm.cursor_cli.shutil.which", lambda _: "/bin/agent")
    monkeypatch.setattr(
        "factory_engine.llm.cursor_cli.tempfile.mkdtemp",
        lambda **_: "/tmp/af-cursor-e2big",
    )
    monkeypatch.setattr("factory_engine.llm.cursor_cli.shutil.rmtree", lambda *_a, **_k: None)

    def fake_e2big(*_a, **_k):  # noqa: ANN002
        raise OSError(errno.E2BIG, "Argument list too long")

    monkeypatch.setattr("factory_engine.llm.cursor_cli.subprocess.run", fake_e2big)

    with pytest.raises(CursorCliFallbackError, match="argv byte limit"):
        invoke_cursor_cli_plan_review(
            mode="review",
            prompt="x" * 120_001,
            model="composer-2.5",
            timeout_sec=5.0,
        )

    with pytest.raises(CursorCliFallbackError, match="OSError"):
        invoke_cursor_cli_plan_review(
            mode="review",
            prompt="small prompt",
            model="composer-2.5",
            timeout_sec=5.0,
        )

    monkeypatch.setenv("CURSOR_API_KEY", "test-cursor-key")
    monkeypatch.setenv("OPENAI_COMPATIBLE_BASE_URL", "https://compat.example/v1")
    monkeypatch.setenv("OPENAI_COMPATIBLE_API_KEY", "compat-key")
    (tmp_path / ".agent-factory.yml").write_text(
        """
stages:
  review:
    provider: cursor
    fallback:
      - provider: openai_compat
        model: gpt-4o
""".lstrip(),
        encoding="utf-8",
    )
    compat_route = respx.post("https://compat.example/v1/chat/completions").mock(
        return_value=httpx.Response(
            200,
            json={"choices": [{"message": {"content": '{"verdict":"APPROVED"}'}}]},
        )
    )

    outcome = run_configured_llm_stage(
        config=load_config(tmp_path),
        stage="review",
        llm=_planner_llm_client(),
        system_prompt="sys",
        user_prompt="diff",
        telemetry_stage_name="pr_review",
    )
    assert outcome is not None
    assert compat_route.call_count == 1
    assert outcome.stage_telemetry.attempts[0].error_type == "CursorCliFallbackError"
    assert outcome.stage_telemetry.attempts[1].status == "success"


@respx.mock
def test_coder_router_sends_model_id_and_clears_last_model_on_gemini_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CURSOR_API_KEY", "cursor-test-key")
    cursor_route = respx.post(CURSOR_AGENTS_URL).mock(
        return_value=httpx.Response(429, text="busy")
    )
    router = CoderRouter(candidates=[("cursor", "composer-2.5"), ("gemini_cli", None)])
    router._providers[1] = _StubGeminiCli()
    router.dispatch(
        {
            "name": "Task",
            "prompt": "implement",
            "repo_url": "https://github.com/o/r",
            "starting_ref": "main",
            "cursor_api_key": "cursor-test-key",
        }
    )
    sent = json.loads(cursor_route.calls[0].request.content.decode("utf-8"))
    assert sent["model"] == {"id": "composer-2.5"}
    assert router.last_used_model is None
    assert router.last_used_provider == "gemini_cli"
    assert router.fallback_from == "cursor"


@respx.mock
def test_coder_router_omits_model_when_none(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CURSOR_API_KEY", "cursor-test-key")
    cursor_route = respx.post(CURSOR_AGENTS_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "agent": {"id": "a1", "url": "https://cursor.com/agents/a1"},
                "run": {"id": "r1"},
            },
        )
    )
    router = CoderRouter(candidates=[("cursor", None)])
    router.dispatch(
        {
            "name": "Task",
            "prompt": "work",
            "repo_url": "https://github.com/o/r",
            "starting_ref": "main",
            "cursor_api_key": "cursor-test-key",
        }
    )
    sent = json.loads(cursor_route.calls[0].request.content.decode("utf-8"))
    assert "model" not in sent


def test_llm_provider_to_route_xai_uses_xai_api_key() -> None:
    route = llm_provider_to_route("xai", "grok-3-mini", profile_label="planner")
    assert route is not None
    assert route.api_key_env == "XAI_API_KEY"
    assert route.base_url == "https://api.x.ai/v1"


def test_providers_json_parity_with_stage_provider_llm() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    payload = json.loads((repo_root / "providers.json").read_text(encoding="utf-8"))
    allowed = set(get_args(StageProviderLLM))
    for entry in payload["providers"]:
        slug = entry["slug"]
        assert slug in allowed, f"{slug} missing from StageProviderLLM"
        route = llm_provider_to_route(slug, None)
        assert route is not None, f"llm_provider_to_route({slug!r}, None) returned None"
        assert route.base_url == entry["baseUrl"]
        assert route.adapter == entry["adapter"]
        assert route.api_key_env == entry["secretEnv"]
        registry_route = llm_provider_to_route(slug, entry["defaultModel"])
        assert registry_route is not None
        assert registry_route.model == entry["defaultModel"]
        assert registry_route.base_url == entry["baseUrl"]
        assert registry_route.adapter == entry["adapter"]
        assert registry_route.api_key_env == entry["secretEnv"]
        if slug != "gemini":
            assert route.model == entry["defaultModel"]


def test_resolve_plan_model_override_precedence(monkeypatch: pytest.MonkeyPatch) -> None:
    from factory_engine.stage_routing import resolve_plan_model_override

    monkeypatch.setenv("PLAN_MODEL", "from-env")
    assert resolve_plan_model_override("from-workflow") == "from-workflow"
    assert resolve_plan_model_override("  ") == "from-env"
    monkeypatch.delenv("PLAN_MODEL", raising=False)
    assert resolve_plan_model_override(None) is None


@respx.mock
def test_primary_http_route_applies_model_override(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "gem-key")
    (tmp_path / ".agent-factory.yml").write_text(
        """
stages:
  plan:
    provider: gemini
    model: gemini-configured
    fallback:
      - provider: groq
        model: openai/gpt-oss-120b
""".lstrip(),
        encoding="utf-8",
    )
    gemini = respx.post(
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-override:generateContent"
    ).mock(
        return_value=httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": "ok"}]}}]},
        )
    )
    outcome = run_configured_llm_stage(
        config=load_config(tmp_path),
        stage="plan",
        llm=_planner_llm_client(),
        system_prompt="sys",
        user_prompt="user",
        telemetry_stage_name="planner",
        model_override="gemini-override",
    )
    assert outcome is not None
    assert gemini.call_count == 1
    assert outcome.model == "gemini-override" or "gemini-override" in outcome.model


@respx.mock
def test_stage_orchestrator_includes_attempt_errors(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "gem-key")
    monkeypatch.setenv("GROQ_API_KEY", "groq-key")
    (tmp_path / ".agent-factory.yml").write_text(
        """
stages:
  plan:
    provider: gemini
    model: gemini-x
    fallback:
      - provider: groq
        model: openai/gpt-oss-120b
""".lstrip(),
        encoding="utf-8",
    )
    respx.post(
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-x:generateContent"
    ).mock(return_value=httpx.Response(429, text="slow"))
    respx.post("https://api.groq.com/openai/v1/chat/completions").mock(
        return_value=httpx.Response(500, text="down")
    )
    with pytest.raises(LLMError, match="HTTP429|HTTP500|stages.plan") as exc_info:
        run_configured_llm_stage(
            config=load_config(tmp_path),
            stage="plan",
            llm=_planner_llm_client(),
            system_prompt="sys",
            user_prompt="user",
            telemetry_stage_name="planner",
        )
    msg = str(exc_info.value)
    assert "stages.plan" in msg
    assert "HTTP429" in msg or "HTTP500" in msg


@respx.mock
def test_stage_orchestrator_logs_structured_fields_not_secrets(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    secret = "gem-key-must-not-appear-in-logs"
    monkeypatch.setenv("GEMINI_API_KEY", secret)
    monkeypatch.setenv("GROQ_API_KEY", "groq-key")
    (tmp_path / ".agent-factory.yml").write_text(
        """
stages:
  plan:
    provider: gemini
    model: gemini-x
    fallback:
      - provider: groq
        model: openai/gpt-oss-120b
""".lstrip(),
        encoding="utf-8",
    )
    respx.post(
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-x:generateContent"
    ).mock(return_value=httpx.Response(429, text=f"quota {secret}"))
    respx.post("https://api.groq.com/openai/v1/chat/completions").mock(
        return_value=httpx.Response(500, text=f"down {secret}")
    )
    with caplog.at_level("WARNING"):
        with pytest.raises(LLMError) as exc_info:
            run_configured_llm_stage(
                config=load_config(tmp_path),
                stage="plan",
                llm=_planner_llm_client(),
                system_prompt="sys",
                user_prompt="user",
                telemetry_stage_name="planner",
            )
    assert secret not in caplog.text
    msg = str(exc_info.value)
    assert secret not in msg
    assert "[redacted]" in msg
    assert "HTTP429" in msg or "HTTP500" in msg
    assert "stages.plan" in msg
    src = Path(__file__).resolve().parents[1] / "factory_engine/llm/stage_orchestrator.py"
    text = src.read_text(encoding="utf-8")
    assert "os.getenv" not in text
    assert "extra_literals" not in text