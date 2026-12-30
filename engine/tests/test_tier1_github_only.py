"""Offline Tier-1 GitHub-only mode: callback skip, CLI ids, stages, guide."""

from __future__ import annotations

import json
import logging
import subprocess
from pathlib import Path
from unittest.mock import MagicMock

import httpx
import pytest
import respx

from factory_engine.cli import build_parser, main
from factory_engine.cursor.client import CURSOR_AGENTS_URL
from factory_engine.github.callback import CallbackPayload, post_workflow_callback
from factory_engine.llm import LLMClient, LLMProfilesConfig, RouteConfig
from factory_engine.llm.models import ProfileRoutes
from factory_engine.stages.code_fix import run_code_fix
from factory_engine.stages.planner import run_plan
from factory_engine.stages.planner_revise import run_revise
from factory_engine.stages.pr_review import run_pr_review
from factory_engine.stages.trigger_coder import run_trigger_coder

_LOG_URL_UNSET = (
    "workflow callback skipped: FACTORY_CALLBACK_URL and ORCHESTRATOR_URL are unset"
)
_LOG_SECRET_UNSET = "workflow callback skipped: ORCHESTRATOR_CALLBACK_SECRET is unset"
_CALLBACK_ENV_NAMES = (
    "FACTORY_CALLBACK_URL",
    "ORCHESTRATOR_URL",
    "ORCHESTRATOR_CALLBACK_SECRET",
)

REPO_ROOT = Path(__file__).resolve().parents[2]
GUIDE_PATH = REPO_ROOT / "docs" / "guides" / "tier1-github-only.md"


def _clear_callback_env(monkeypatch: pytest.MonkeyPatch, blank: bool = False) -> None:
    for name in _CALLBACK_ENV_NAMES:
        if blank:
            monkeypatch.setenv(name, "  ")
        else:
            monkeypatch.delenv(name, raising=False)


def _planner_llm_client() -> LLMClient:
    route = RouteConfig(
        name="gemini-hydrogen",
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


def _reviewer_client() -> LLMClient:
    route = RouteConfig(
        name="gemini-reviewer",
        adapter="gemini",
        base_url="https://generativelanguage.googleapis.com/v1beta",
        model="gemini-4-hydrogen",
        api_key_env="GEMINI_API_KEY",
        retries=0,
    )
    cfg = LLMProfilesConfig(
        global_timeout_sec=60.0,
        profiles={"reviewer": ProfileRoutes(routes=[route])},
    )
    return LLMClient(config=cfg)


def _init_git_repo(repo_dir: Path) -> None:
    subprocess.run(["git", "init", "-b", "main"], cwd=repo_dir, check=True, capture_output=True)
    subprocess.run(
        ["git", "config", "user.name", "Test"], cwd=repo_dir, check=True, capture_output=True
    )
    subprocess.run(
        ["git", "config", "user.email", "test@example.com"],
        cwd=repo_dir,
        check=True,
        capture_output=True,
    )
    readme = repo_dir / "README.md"
    readme.write_text("# test\n", encoding="utf-8")
    subprocess.run(["git", "add", "README.md"], cwd=repo_dir, check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-m", "init"], cwd=repo_dir, check=True, capture_output=True
    )


def _fake_git_push(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GH_TOKEN", "test-gh-push-token")
    original_run = subprocess.run

    def fake_run(cmd: list[str], *args: object, **kwargs: object) -> subprocess.CompletedProcess:
        if cmd[:2] == ["git", "push"]:
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        return original_run(cmd, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(subprocess, "run", fake_run)


def _spy_callback(monkeypatch: pytest.MonkeyPatch) -> list[object | None]:
    from factory_engine.github import callback as callback_mod

    results: list[object | None] = []
    original = callback_mod.post_workflow_callback

    def spy(*args: object, **kwargs: object) -> object | None:
        out = original(*args, **kwargs)  # type: ignore[misc]
        results.append(out)
        return out

    monkeypatch.setattr(callback_mod, "post_workflow_callback", spy)
    for mod_name in (
        "factory_engine.stages.planner",
        "factory_engine.stages.planner_revise",
        "factory_engine.stages.trigger_coder",
        "factory_engine.stages.pr_review",
        "factory_engine.stages.code_fix",
    ):
        monkeypatch.setattr(f"{mod_name}.post_workflow_callback", spy)
    return results


def _assert_no_callback_http() -> None:
    for call in respx.calls:
        path = httpx.URL(str(call.request.url)).path
        assert path != "/api/callbacks/workflow", f"unexpected callback HTTP: {call.request.url}"


@pytest.fixture
def minimal_payload() -> CallbackPayload:
    return CallbackPayload(
        repoOwner="o",
        repoName="r",
        slug="s",
        stage="plan",
        status="PR_OPEN",
    )


class TestPostWorkflowCallbackSkip:
    @pytest.mark.parametrize("blank", [False, True])
    def test_skips_when_url_unset(
        self,
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
        minimal_payload: CallbackPayload,
        blank: bool,
    ) -> None:
        _clear_callback_env(monkeypatch, blank=blank)
        client = MagicMock()
        with caplog.at_level(logging.INFO):
            assert post_workflow_callback(minimal_payload, http_client=client) is None
        client.post.assert_not_called()
        assert [(r.levelname, r.getMessage()) for r in caplog.records] == [
            ("INFO", _LOG_URL_UNSET)
        ]
        assert _LOG_SECRET_UNSET not in caplog.text
        assert "test-secret" not in caplog.text
        assert "Authorization" not in caplog.text

    def test_skips_when_url_unset_secret_not_leaked(
        self,
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
        minimal_payload: CallbackPayload,
    ) -> None:
        _clear_callback_env(monkeypatch)
        monkeypatch.setenv("ORCHESTRATOR_CALLBACK_SECRET", "sentinel-secret-val")
        client = MagicMock()
        with caplog.at_level(logging.INFO):
            assert post_workflow_callback(minimal_payload, http_client=client) is None
        client.post.assert_not_called()
        assert [(r.levelname, r.getMessage()) for r in caplog.records] == [
            ("INFO", _LOG_URL_UNSET)
        ]
        assert "sentinel-secret-val" not in caplog.text

    @pytest.mark.parametrize("blank", [False, True])
    def test_skips_when_secret_unset(
        self,
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
        minimal_payload: CallbackPayload,
        blank: bool,
    ) -> None:
        monkeypatch.setenv("FACTORY_CALLBACK_URL", "https://factory.example/cb")
        if blank:
            monkeypatch.setenv("ORCHESTRATOR_CALLBACK_SECRET", "  ")
        else:
            monkeypatch.delenv("ORCHESTRATOR_CALLBACK_SECRET", raising=False)
        client = MagicMock()
        with caplog.at_level(logging.INFO):
            assert post_workflow_callback(minimal_payload, http_client=client) is None
        client.post.assert_not_called()
        assert [(r.levelname, r.getMessage()) for r in caplog.records] == [
            ("INFO", _LOG_SECRET_UNSET)
        ]
        assert _LOG_URL_UNSET not in caplog.text
        assert "https://factory.example/cb" not in caplog.text

    @respx.mock
    def test_posts_with_factory_callback_url(
        self,
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
        minimal_payload: CallbackPayload,
    ) -> None:
        url = "https://factory.example.com/api/callbacks/workflow"
        monkeypatch.setenv("FACTORY_CALLBACK_URL", url)
        monkeypatch.setenv("ORCHESTRATOR_CALLBACK_SECRET", "test-secret")
        route = respx.post(url).mock(return_value=httpx.Response(200, json={"ok": True}))
        with caplog.at_level(logging.INFO):
            out = post_workflow_callback(minimal_payload)
        assert out == {"ok": True}
        assert route.call_count == 1
        req = route.calls[0].request
        assert req.headers["Authorization"] == "Bearer test-secret"
        assert req.headers["Content-Type"] == "application/json"
        assert _LOG_URL_UNSET not in caplog.text
        assert _LOG_SECRET_UNSET not in caplog.text
        sent = json.loads(route.calls[0].request.content.decode("utf-8"))
        assert "requirementId" not in sent
        assert "ghRunId" not in sent
        assert all(v is not None for v in sent.values())

    @respx.mock
    def test_raises_on_http_500(
        self,
        monkeypatch: pytest.MonkeyPatch,
        minimal_payload: CallbackPayload,
    ) -> None:
        url = "https://factory.example.com/api/callbacks/workflow"
        monkeypatch.setenv("FACTORY_CALLBACK_URL", url)
        monkeypatch.setenv("ORCHESTRATOR_CALLBACK_SECRET", "test-secret")
        respx.post(url).mock(return_value=httpx.Response(500, text="internal error"))
        with pytest.raises(httpx.HTTPStatusError):
            post_workflow_callback(minimal_payload)

    @respx.mock
    def test_returns_none_on_http_404(
        self,
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
        minimal_payload: CallbackPayload,
    ) -> None:
        url = "https://factory.example.com/api/callbacks/workflow"
        monkeypatch.setenv("FACTORY_CALLBACK_URL", url)
        monkeypatch.setenv("ORCHESTRATOR_CALLBACK_SECRET", "test-secret")
        respx.post(url).mock(
            return_value=httpx.Response(404, json={"error": "Requirement not found"})
        )
        with caplog.at_level(logging.INFO):
            out = post_workflow_callback(minimal_payload)
        assert out is None
        assert "unregistered requirement" in caplog.text
        assert not any(r.levelno >= logging.WARNING for r in caplog.records)

    @respx.mock
    def test_returns_none_and_warns_on_non_json_404(
        self,
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
        minimal_payload: CallbackPayload,
    ) -> None:
        url = "https://factory.example.com/api/callbacks/workflow"
        monkeypatch.setenv("FACTORY_CALLBACK_URL", url)
        monkeypatch.setenv("ORCHESTRATOR_CALLBACK_SECRET", "test-secret")
        respx.post(url).mock(
            return_value=httpx.Response(
                404,
                text="<html>Not Found</html>",
                headers={"content-type": "text/html"},
            )
        )
        with caplog.at_level(logging.WARNING):
            out = post_workflow_callback(minimal_payload)
        assert out is None
        assert "possible misconfigured callback URL" in caplog.text

    @respx.mock
    def test_posts_with_orchestrator_url_derivation(
        self,
        monkeypatch: pytest.MonkeyPatch,
        minimal_payload: CallbackPayload,
    ) -> None:
        base = "https://orch.example/base/"
        expected = "https://orch.example/base/api/callbacks/workflow"
        monkeypatch.delenv("FACTORY_CALLBACK_URL", raising=False)
        monkeypatch.setenv("ORCHESTRATOR_URL", base)
        monkeypatch.setenv("ORCHESTRATOR_CALLBACK_SECRET", "tok")
        route = respx.post(expected).mock(return_value=httpx.Response(200, json={"ok": True}))
        assert post_workflow_callback(minimal_payload) == {"ok": True}
        assert route.call_count == 1

    @respx.mock
    def test_posts_when_orchestrator_url_already_suffixed(
        self,
        monkeypatch: pytest.MonkeyPatch,
        minimal_payload: CallbackPayload,
    ) -> None:
        url = "https://orch.example/api/callbacks/workflow"
        monkeypatch.delenv("FACTORY_CALLBACK_URL", raising=False)
        monkeypatch.setenv("ORCHESTRATOR_URL", url)
        monkeypatch.setenv("ORCHESTRATOR_CALLBACK_SECRET", "tok")
        route = respx.post(url).mock(return_value=httpx.Response(200, json={"ok": True}))
        assert post_workflow_callback(minimal_payload) == {"ok": True}
        assert route.call_count == 1

    @respx.mock
    def test_explicit_callback_url_when_env_unset(
        self,
        monkeypatch: pytest.MonkeyPatch,
        minimal_payload: CallbackPayload,
    ) -> None:
        _clear_callback_env(monkeypatch)
        explicit = "https://explicit.example/api/callbacks/workflow"
        monkeypatch.setenv("ORCHESTRATOR_CALLBACK_SECRET", "tok")
        route = respx.post(explicit).mock(return_value=httpx.Response(200, json={"ok": True}))
        assert (
            post_workflow_callback(minimal_payload, callback_url=explicit, secret="tok")
            == {"ok": True}
        )
        assert route.call_count == 1

    @respx.mock
    def test_custom_timeout(
        self,
        monkeypatch: pytest.MonkeyPatch,
        minimal_payload: CallbackPayload,
    ) -> None:
        url = "https://factory.example.com/api/callbacks/workflow"
        monkeypatch.setenv("FACTORY_CALLBACK_URL", url)
        monkeypatch.setenv("ORCHESTRATOR_CALLBACK_SECRET", "s")
        route = respx.post(url).mock(return_value=httpx.Response(200, json={"ok": True}))
        post_workflow_callback(minimal_payload, timeout_sec=30.0)
        assert route.call_count == 1


class TestTier1StagesOffline:
    @pytest.mark.parametrize("deploy_mode", ["local", "cloud"])
    @pytest.mark.parametrize("blank_env", [False, True])
    @respx.mock
    def test_run_plan_skips_callback(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
        deploy_mode: str,
        blank_env: bool,
    ) -> None:
        monkeypatch.setenv("GEMINI_API_KEY", "test-key")
        monkeypatch.delenv("CURSOR_API_KEY", raising=False)
        monkeypatch.delenv("PLAN_PROVIDER", raising=False)
        _clear_callback_env(monkeypatch, blank=blank_env)
        _fake_git_push(monkeypatch)
        spy_results = _spy_callback(monkeypatch)

        target_dir = tmp_path / "target"
        target_dir.mkdir()
        _init_git_repo(target_dir)
        (target_dir / ".agent-factory.yml").write_text(
            f"deploy_mode: {deploy_mode}\narchetype: backend-java\nplan_dir: specs/plans\n",
            encoding="utf-8",
        )
        factory_dir = tmp_path / "factory"
        (factory_dir / "skills").mkdir(parents=True)
        (factory_dir / "skills" / "backend-java.md").write_text("Java", encoding="utf-8")

        plan_markdown = "## 1. Clarifying Questions and Assumptions\n- Q?\n"
        respx.post(
            "https://generativelanguage.googleapis.com/v1beta/models/"
            "gemini-4-hydrogen:generateContent"
        ).mock(
            return_value=httpx.Response(
                200,
                json={"candidates": [{"content": {"parts": [{"text": plan_markdown}]}}]},
            )
        )

        gh = MagicMock()
        gh.repo = "ankul01/task-manager"
        gh.token = "gh_test_token"
        gh.create_pull_request.return_value = {
            "number": 1,
            "html_url": "https://github.com/ankul01/task-manager/pull/1",
        }

        result = run_plan(
            target_dir=target_dir,
            factory_dir=factory_dir,
            requirement="Add feature",
            raw_slug="add-feature",
            run_url="https://github.com/ankul01/task-manager/actions/runs/1",
            gh_run_id="1",
            github_client=gh,
            llm_client=_planner_llm_client(),
        )
        assert result.pr_number == 1
        assert spy_results.count(None) >= 1
        _assert_no_callback_http()
        assert "Warning: callback failed" not in capsys.readouterr().out

    @pytest.mark.parametrize("deploy_mode", ["local", "cloud"])
    @pytest.mark.parametrize("blank_env", [False, True])
    @respx.mock
    def test_run_revise_skips_callback(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
        deploy_mode: str,
        blank_env: bool,
    ) -> None:
        monkeypatch.setenv("GEMINI_API_KEY", "test-key")
        monkeypatch.delenv("CURSOR_API_KEY", raising=False)
        monkeypatch.delenv("PLAN_PROVIDER", raising=False)
        _clear_callback_env(monkeypatch, blank=blank_env)
        _fake_git_push(monkeypatch)
        spy_results = _spy_callback(monkeypatch)

        target_dir = tmp_path / "target"
        target_dir.mkdir()
        _init_git_repo(target_dir)
        plan_id = "20261127-180000-add-tags"
        head_ref = f"plan/{plan_id}"
        subprocess.run(
            ["git", "checkout", "-b", head_ref], cwd=target_dir, check=True, capture_output=True
        )
        plan_file = target_dir / "docs" / "plans" / f"{plan_id}.md"
        plan_file.parent.mkdir(parents=True)
        plan_file.write_text("---\nplan_id: old\n---\n# Old\n", encoding="utf-8")
        (target_dir / ".agent-factory.yml").write_text(
            f"deploy_mode: {deploy_mode}\n", encoding="utf-8"
        )
        subprocess.run(
            ["git", "add", "."], cwd=target_dir, check=True, capture_output=True
        )
        subprocess.run(
            ["git", "commit", "-m", "draft"], cwd=target_dir, check=True, capture_output=True
        )

        factory_dir = tmp_path / "factory"
        factory_dir.mkdir()
        revised = (
            f"---\nplan_id: {plan_id}\n---\n"
            "## 1. Open Questions\n- Any?\n"
        )
        respx.post(
            "https://generativelanguage.googleapis.com/v1beta/models/"
            "gemini-4-hydrogen:generateContent"
        ).mock(
            return_value=httpx.Response(
                200,
                json={
                    "candidates": [
                        {"content": {"parts": [{"text": f"```markdown\n{revised}```"}]}}
                    ]
                },
            )
        )

        gh = MagicMock()
        gh.repo = "ankul01/task-manager"
        gh.comment_on_pr.return_value = {"html_url": "https://github.com/o/r/pull/2#issuecomment-1"}

        result = run_revise(
            target_dir=target_dir,
            factory_dir=factory_dir,
            pr_number=2,
            head_ref=head_ref,
            comment_body="/revise update",
            github_client=gh,
            llm_client=_planner_llm_client(),
        )
        assert result.pr_number == 2
        assert spy_results.count(None) >= 1
        _assert_no_callback_http()
        assert "Warning: callback failed" not in capsys.readouterr().out

    @pytest.mark.parametrize("deploy_mode", ["local", "cloud"])
    @pytest.mark.parametrize("blank_env", [False, True])
    @respx.mock
    def test_run_trigger_coder_skips_callback(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
        deploy_mode: str,
        blank_env: bool,
    ) -> None:
        _clear_callback_env(monkeypatch, blank=blank_env)
        spy_results = _spy_callback(monkeypatch)

        target_dir = tmp_path / "target"
        target_dir.mkdir()
        (target_dir / ".agent-factory.yml").write_text(
            f"deploy_mode: {deploy_mode}\narchetype: backend-java\nplan_dir: docs/plans\n",
            encoding="utf-8",
        )
        plan_file = target_dir / "docs" / "plans" / "20261127-190000-add-tags.md"
        plan_file.parent.mkdir(parents=True)
        plan_file.write_text("# Plan\n", encoding="utf-8")

        factory_dir = tmp_path / "factory"
        (factory_dir / "skills").mkdir(parents=True)
        (factory_dir / "skills" / "backend-java.md").write_text("Java", encoding="utf-8")
        (factory_dir / ".agent-factory" / "prompts").mkdir(parents=True)
        coder_prompt = factory_dir / ".agent-factory" / "prompts" / "coder.md"
        coder_prompt.write_text("Coder", encoding="utf-8")

        respx.post(CURSOR_AGENTS_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "agent": {"id": "bc_1", "url": "https://cursor.com/agents/bc_1"},
                    "run": {"id": "run_1"},
                },
            )
        )

        result = run_trigger_coder(
            target_dir=target_dir,
            factory_dir=factory_dir,
            cursor_api_key="cur_key",
            repo="ankul01/task-manager",
            repo_url="https://github.com/ankul01/task-manager",
            merge_commit_sha="abc123",
            head_ref="plan/20261127-190000-add-tags",
            base_branch="main",
        )
        assert result.cursor_agent_id == "bc_1"
        assert spy_results.count(None) >= 1
        _assert_no_callback_http()
        assert "Warning: callback failed" not in capsys.readouterr().out

    @pytest.mark.parametrize("deploy_mode", ["local", "cloud"])
    @pytest.mark.parametrize("blank_env", [False, True])
    @respx.mock
    def test_run_pr_review_skips_callback(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
        deploy_mode: str,
        blank_env: bool,
    ) -> None:
        monkeypatch.setenv("GEMINI_API_KEY", "test-key")
        _clear_callback_env(monkeypatch, blank=blank_env)
        spy_results = _spy_callback(monkeypatch)

        (tmp_path / ".agent-factory.yml").write_text(
            f"deploy_mode: {deploy_mode}\n", encoding="utf-8"
        )
        (tmp_path / "skills").mkdir()
        (tmp_path / "skills" / "general.md").write_text("Rules", encoding="utf-8")

        gh = MagicMock()
        gh.repo = "ankul01/task-manager"
        gh.get_pr_diff.return_value = "diff --git a/a.py b/a.py\n+x=1\n"
        gh.get_pull_request.return_value = {"body": ""}
        gh.comment_on_pr.return_value = {
            "html_url": "https://github.com/ankul01/task-manager/pull/3#issuecomment-1"
        }

        review_md = (
            "## Automated Code Review Summary\n"
            "- **Verdict:** `APPROVED`\n"
        )
        respx.post(
            "https://generativelanguage.googleapis.com/v1beta/models/"
            "gemini-4-hydrogen:generateContent"
        ).mock(
            return_value=httpx.Response(
                200,
                json={"candidates": [{"content": {"parts": [{"text": review_md}]}}]},
            )
        )

        result = run_pr_review(
            target_dir=tmp_path,
            factory_dir=tmp_path,
            pr_number=3,
            github_client=gh,
            llm_client=_reviewer_client(),
        )
        assert result.has_diff is True
        assert spy_results.count(None) >= 1
        _assert_no_callback_http()
        assert "Warning: callback failed" not in capsys.readouterr().out

    @pytest.mark.parametrize("deploy_mode", ["local", "cloud"])
    @pytest.mark.parametrize("blank_env", [False, True])
    @respx.mock
    def test_run_code_fix_skips_callback(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
        deploy_mode: str,
        blank_env: bool,
    ) -> None:
        _clear_callback_env(monkeypatch, blank=blank_env)
        spy_results = _spy_callback(monkeypatch)
        monkeypatch.setenv("CURSOR_API_KEY", "cur_key")

        target_dir = tmp_path / "target"
        target_dir.mkdir(parents=True)
        (target_dir / ".agent-factory.yml").write_text(
            f"deploy_mode: {deploy_mode}\narchetype: fullstack-next\n",
            encoding="utf-8",
        )
        factory_dir = tmp_path / "factory"
        (factory_dir / "skills").mkdir(parents=True)
        (factory_dir / "skills" / "fullstack-next.md").write_text("TS", encoding="utf-8")
        (factory_dir / ".agent-factory" / "prompts").mkdir(parents=True)
        coder_prompt = factory_dir / ".agent-factory" / "prompts" / "coder.md"
        coder_prompt.write_text("Coder", encoding="utf-8")

        gh = MagicMock()
        gh.repo = "ankul01/agent-factory"
        gh.list_pr_comments.return_value = []
        gh.comment_on_pr.return_value = {
            "html_url": "https://github.com/ankul01/agent-factory/pull/4#issuecomment-1"
        }

        respx.post(CURSOR_AGENTS_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "agent": {"id": "bc_fix", "url": "https://cursor.com/agents/bc_fix"},
                    "run": {"id": "run_fix"},
                },
            )
        )

        result = run_code_fix(
            target_dir=target_dir,
            factory_dir=factory_dir,
            cursor_api_key="cur_key",
            repo="ankul01/agent-factory",
            pr_number=4,
            head_ref="feat/add-auth",
            trigger_source="manual",
            feedback="/fix tests",
            github_client=gh,
        )
        assert result.dispatched is True
        assert spy_results.count(None) >= 1
        _assert_no_callback_http()
        assert "Warning: callback failed" not in capsys.readouterr().out


_CLI_EXTRAS: dict[str, list[str]] = {
    "plan": ["--requirement", "r"],
    "revise": ["--pr-number", "1", "--head-ref", "h"],
    "trigger-coder": [],
    "review": ["--pr-number", "1"],
    "fix-pr": ["--pr-number", "1", "--head-ref", "h"],
}

_CLI_STAGE_ATTR: dict[str, str] = {
    "plan": "factory_engine.cli.run_plan",
    "revise": "factory_engine.cli.run_revise",
    "trigger-coder": "factory_engine.cli.run_trigger_coder",
    "review": "factory_engine.cli.run_pr_review",
    "fix-pr": "factory_engine.cli.run_code_fix",
}


def _install_cli_stage_capture(
    monkeypatch: pytest.MonkeyPatch,
    command: str,
    captured: dict[str, object],
) -> None:
    def fake_plan(**kwargs: object) -> object:
        captured.update(kwargs)
        from factory_engine.stages.planner import PlanResult

        return PlanResult(
            plan_id="p",
            slug="s",
            plan_path="x",
            branch_name="plan/p",
            pr_number=1,
            pr_url=None,
            open_questions_count=0,
            model_used="m",
            route_name="r",
        )

    def fake_revise(**kwargs: object) -> object:
        captured.update(kwargs)
        from factory_engine.stages.planner_revise import ReviseResult

        return ReviseResult(
            plan_id="p",
            slug="s",
            plan_path="docs/plans/p.md",
            branch_name="plan/p",
            pr_number=1,
            commit_sha="sha",
            comment_url=None,
            open_questions_count=0,
            model_used="m",
            route_name="r",
        )

    def fake_trigger(**kwargs: object) -> object:
        captured.update(kwargs)
        from factory_engine.stages.trigger_coder import TriggerCoderResult

        return TriggerCoderResult(
            plan_id="p",
            slug="s",
            plan_path="docs/plans/p.md",
            branch_name="cursor/x",
            merge_commit_sha="abc",
            cursor_agent_id="id",
            cursor_run_id="run",
            cursor_tracking_url="https://cursor.com/agents/id",
        )

    def fake_review(**kwargs: object) -> object:
        captured.update(kwargs)
        from factory_engine.stages.pr_review import PRReviewResult

        return PRReviewResult(
            pr_number=1,
            has_diff=True,
            comment_body="c",
            comment_url=None,
            verdict="APPROVED",
            p0_count=0,
            p1_count=0,
            model_used=None,
            route_name=None,
            plan_path=None,
        )

    def fake_fix(**kwargs: object) -> object:
        captured.update(kwargs)
        from factory_engine.stages.code_fix import CodeFixResult

        return CodeFixResult(
            pr_number=1,
            head_ref="feat/x",
            slug="x",
            trigger_source="manual",
            attempt_number=0,
            max_retries=2,
            dispatched=False,
            limit_reached=False,
            cursor_agent_id=None,
            cursor_run_id=None,
            cursor_tracking_url=None,
            comment_url=None,
        )

    stage_patch = {
        "plan": fake_plan,
        "revise": fake_revise,
        "trigger-coder": fake_trigger,
        "review": fake_review,
        "fix-pr": fake_fix,
    }
    monkeypatch.setattr(_CLI_STAGE_ATTR[command], stage_patch[command])


class TestTier1Cli:
    @pytest.mark.parametrize(
        "command",
        ["plan", "revise", "trigger-coder", "review", "fix-pr"],
    )
    def test_parser_accepts_blank_ids(self, command: str) -> None:
        extra: list[str] = []
        if command == "plan":
            extra = ["--requirement", "text"]
        elif command in ("revise", "fix-pr"):
            extra = ["--pr-number", "1", "--head-ref", "feat/x"]
        elif command == "review":
            extra = ["--pr-number", "1"]
        args = build_parser().parse_args(
            [command, *extra, "--requirement-id", "", "--gh-run-id", ""]
        )
        assert args.command == command
        assert args.requirement_id == ""
        assert args.gh_run_id == ""

    @pytest.mark.parametrize("command", ["plan", "revise", "trigger-coder", "review", "fix-pr"])
    def test_main_blank_ids_pass_none_to_stage(
        self,
        monkeypatch: pytest.MonkeyPatch,
        command: str,
    ) -> None:
        monkeypatch.delenv("REQUIREMENT_ID", raising=False)
        monkeypatch.delenv("GITHUB_RUN_ID", raising=False)
        monkeypatch.delenv("FACTORY_TELEMETRY_URL", raising=False)
        monkeypatch.setenv("GEMINI_API_KEY", "k")

        captured: dict[str, object] = {}

        def fake_plan(**kwargs: object) -> object:
            captured.update(kwargs)
            from factory_engine.stages.planner import PlanResult

            return PlanResult(
                plan_id="p",
                slug="s",
                plan_path="docs/plans/p.md",
                branch_name="plan/p",
                pr_number=1,
                pr_url="https://github.com/o/r/pull/1",
                open_questions_count=0,
                model_used="m",
                route_name="r",
            )

        def fake_revise(**kwargs: object) -> object:
            captured.update(kwargs)
            from factory_engine.stages.planner_revise import ReviseResult

            return ReviseResult(
                plan_id="p",
                slug="s",
                plan_path="docs/plans/p.md",
                branch_name="plan/p",
                pr_number=1,
                commit_sha="sha",
                comment_url=None,
                open_questions_count=0,
                model_used="m",
                route_name="r",
            )

        def fake_trigger(**kwargs: object) -> object:
            captured.update(kwargs)
            from factory_engine.stages.trigger_coder import TriggerCoderResult

            return TriggerCoderResult(
                plan_id="p",
                slug="s",
                plan_path="docs/plans/p.md",
                branch_name="cursor/x",
                merge_commit_sha="abc",
                cursor_agent_id="id",
                cursor_run_id="run",
                cursor_tracking_url="https://cursor.com/agents/id",
            )

        def fake_review(**kwargs: object) -> object:
            captured.update(kwargs)
            from factory_engine.stages.pr_review import PRReviewResult

            return PRReviewResult(
                pr_number=1,
                has_diff=True,
                comment_body="c",
                comment_url=None,
                verdict="APPROVED",
                p0_count=0,
                p1_count=0,
                model_used=None,
                route_name=None,
                plan_path=None,
            )

        def fake_fix(**kwargs: object) -> object:
            captured.update(kwargs)
            from factory_engine.stages.code_fix import CodeFixResult

            return CodeFixResult(
                pr_number=1,
                head_ref="feat/x",
                slug="x",
                trigger_source="manual",
                attempt_number=0,
                max_retries=2,
                dispatched=False,
                limit_reached=False,
                cursor_agent_id=None,
                cursor_run_id=None,
                cursor_tracking_url=None,
                comment_url=None,
            )

        extras_map: dict[str, list[str]] = {
            "plan": ["--requirement", "r"],
            "revise": ["--pr-number", "1", "--head-ref", "h"],
            "trigger-coder": [],
            "review": ["--pr-number", "1"],
            "fix-pr": ["--pr-number", "1", "--head-ref", "h"],
        }
        stage_patch = {
            "plan": fake_plan,
            "revise": fake_revise,
            "trigger-coder": fake_trigger,
            "review": fake_review,
            "fix-pr": fake_fix,
        }
        attr = {
            "plan": "factory_engine.cli.run_plan",
            "revise": "factory_engine.cli.run_revise",
            "trigger-coder": "factory_engine.cli.run_trigger_coder",
            "review": "factory_engine.cli.run_pr_review",
            "fix-pr": "factory_engine.cli.run_code_fix",
        }[command]
        monkeypatch.setattr(attr, stage_patch[command])

        argv = [command, "--requirement-id", "", "--gh-run-id", "", *extras_map[command]]
        assert main(argv) == 0
        assert captured.get("requirement_id") is None
        assert captured.get("gh_run_id") is None

    @pytest.mark.parametrize(
        "command",
        ["plan", "revise", "trigger-coder", "review", "fix-pr"],
    )
    def test_whitespace_cli_id_falls_through_to_env(
        self,
        monkeypatch: pytest.MonkeyPatch,
        command: str,
    ) -> None:
        monkeypatch.setenv("REQUIREMENT_ID", "req-env")
        monkeypatch.setenv("GITHUB_RUN_ID", "run-env")
        monkeypatch.delenv("FACTORY_TELEMETRY_URL", raising=False)
        captured: dict[str, object] = {}
        _install_cli_stage_capture(monkeypatch, command, captured)
        argv = [
            command,
            "--requirement-id",
            "  ",
            "--gh-run-id",
            "  ",
            *_CLI_EXTRAS[command],
        ]
        assert main(argv) == 0
        assert captured["requirement_id"] == "req-env"
        assert captured["gh_run_id"] == "run-env"

    @pytest.mark.parametrize(
        "command",
        ["plan", "revise", "trigger-coder", "review", "fix-pr"],
    )
    def test_cli_id_wins_over_env(
        self,
        monkeypatch: pytest.MonkeyPatch,
        command: str,
    ) -> None:
        monkeypatch.setenv("REQUIREMENT_ID", "req-env")
        monkeypatch.setenv("GITHUB_RUN_ID", "run-env")
        monkeypatch.delenv("FACTORY_TELEMETRY_URL", raising=False)
        captured: dict[str, object] = {}
        _install_cli_stage_capture(monkeypatch, command, captured)
        argv = [
            command,
            "--requirement-id",
            "req-cli",
            "--gh-run-id",
            "run-cli",
            *_CLI_EXTRAS[command],
        ]
        assert main(argv) == 0
        assert captured["requirement_id"] == "req-cli"
        assert captured["gh_run_id"] == "run-cli"

    @respx.mock
    def test_run_pr_review_callback_requirement_id(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        url = "https://factory.example.com/api/callbacks/workflow"
        monkeypatch.setenv("FACTORY_CALLBACK_URL", url)
        monkeypatch.setenv("ORCHESTRATOR_CALLBACK_SECRET", "sec")
        monkeypatch.setenv("GEMINI_API_KEY", "test-key")
        route = respx.post(url).mock(return_value=httpx.Response(200, json={"ok": True}))

        (tmp_path / ".agent-factory.yml").write_text("deploy_mode: local\n", encoding="utf-8")
        (tmp_path / "skills").mkdir()
        (tmp_path / "skills" / "general.md").write_text("Rules", encoding="utf-8")

        gh = MagicMock()
        gh.repo = "o/r"
        gh.get_pr_diff.return_value = "diff --git a/a.py b/a.py\n+x=1\n"
        gh.get_pull_request.return_value = {"body": ""}
        gh.comment_on_pr.return_value = {
            "html_url": "https://github.com/o/r/pull/1#issuecomment-1"
        }

        review_md = "## Automated Code Review Summary\n- **Verdict:** `APPROVED`\n"
        respx.post(
            "https://generativelanguage.googleapis.com/v1beta/models/"
            "gemini-4-hydrogen:generateContent"
        ).mock(
            return_value=httpx.Response(
                200,
                json={"candidates": [{"content": {"parts": [{"text": review_md}]}}]},
            )
        )

        run_pr_review(
            target_dir=tmp_path,
            factory_dir=tmp_path,
            pr_number=1,
            github_client=gh,
            llm_client=_reviewer_client(),
            requirement_id="req-1",
        )
        sent = json.loads(route.calls[0].request.content.decode("utf-8"))
        assert sent["requirementId"] == "req-1"

        route.reset()
        run_pr_review(
            target_dir=tmp_path,
            factory_dir=tmp_path,
            pr_number=1,
            github_client=gh,
            llm_client=_reviewer_client(),
            requirement_id="   ",
        )
        sent2 = json.loads(route.calls[0].request.content.decode("utf-8"))
        assert "requirementId" not in sent2

    @respx.mock
    def test_review_callback_includes_requirement_id(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        from factory_engine.stages.pr_review import ReviewMetrics, _send_review_callback

        url = "https://factory.example.com/api/callbacks/workflow"
        monkeypatch.setenv("FACTORY_CALLBACK_URL", url)
        monkeypatch.setenv("ORCHESTRATOR_CALLBACK_SECRET", "sec")

        route = respx.post(url).mock(return_value=httpx.Response(200, json={"ok": True}))
        gh = MagicMock()
        gh.repo = "o/r"
        _send_review_callback(
            gh=gh,
            pr_number=1,
            run_url="https://github.com/o/r/actions/runs/1",
            test_status="PASSED",
            metrics=ReviewMetrics(verdict="APPROVED", p0_count=0, p1_count=0),
            model_used="m",
            comment_url="https://github.com/o/r/pull/1#issuecomment-1",
            gh_run_id="1",
            requirement_id="req-1",
        )
        sent = json.loads(route.calls[0].request.content.decode("utf-8"))
        assert sent["requirementId"] == "req-1"

        route.reset()
        _send_review_callback(
            gh=gh,
            pr_number=1,
            run_url="",
            test_status="PASSED",
            metrics=ReviewMetrics(verdict="APPROVED", p0_count=0, p1_count=0),
            model_used="m",
            comment_url=None,
        )
        sent2 = json.loads(route.calls[0].request.content.decode("utf-8"))
        assert "requirementId" not in sent2


def test_tier1_guide_content() -> None:
    assert GUIDE_PATH.is_file(), "docs/guides/tier1-github-only.md must exist"
    text = GUIDE_PATH.read_text(encoding="utf-8")
    required = [
        "GEMINI_API_KEY",
        "GROQ_API_KEY",
        "gemini_cli",
        "CURSOR_API_KEY",
        "GH_TOKEN",
        "github.token",
        "FACTORY_CALLBACK_URL",
        "ORCHESTRATOR_URL",
        "ORCHESTRATOR_CALLBACK_SECRET",
        "workflow_dispatch",
        "planner.yml",
        "/revise",
        "plan/",
        "trigger-coder",
        "pr-review.yml",
        "/fix",
        "factory-engine plan",
        "fix-pr",
    ]
    for snippet in required:
        assert snippet in text, f"missing guide phrase: {snippet}"
    assert "GROQ_API_KEY alone" in text or "GROQ alone" in text
    assert "Vercel" in text
    assert "Neon" in text
    lower = text.lower()
    assert "do not deploy vercel" in lower
    assert "provision neon" in lower and "do not" in lower