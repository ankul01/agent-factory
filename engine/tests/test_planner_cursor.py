"""Unit tests for Cursor Cloud Agent routing in planner and planner_revise."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from unittest.mock import MagicMock

import httpx
import pytest
import respx

from factory_engine.cursor.client import CURSOR_AGENTS_URL
from factory_engine.llm import LLMClient, LLMProfilesConfig, RouteConfig
from factory_engine.llm.models import ProfileRoutes
from factory_engine.stages.planner import build_cursor_plan_prompt, run_plan
from factory_engine.stages.planner_revise import build_cursor_revise_prompt, run_revise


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


@respx.mock
def test_planner_dispatches_cursor_on_seeded_plan_pr_with_plan_model(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CURSOR_API_KEY", "cursor-secret-key")
    monkeypatch.setenv("PLAN_PROVIDER", "auto")
    monkeypatch.setenv("PLAN_MODEL", "claude-4-sonnet")
    monkeypatch.delenv("FACTORY_CALLBACK_URL", raising=False)
    monkeypatch.delenv("ORCHESTRATOR_URL", raising=False)

    target_dir = tmp_path / "target"
    target_dir.mkdir()
    _init_git_repo(target_dir)
    _stub_git_push(monkeypatch)

    factory_dir = tmp_path / "factory"
    prompts_dir = factory_dir / ".agent-factory" / "prompts"
    prompts_dir.mkdir(parents=True)
    (prompts_dir / "planner.md").write_text("SYSTEM PLANNER CONTRACT", encoding="utf-8")

    cursor_route = respx.post(CURSOR_AGENTS_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "agent": {
                    "id": "agent-plan-1",
                    "url": "https://cursor.com/agents/agent-plan-1",
                },
                "run": {"id": "run-plan-1"},
            },
        )
    )

    gh = MagicMock()
    gh.repo = "ankul01/task-manager"
    gh.token = "gh-secret-token"
    gh.create_pull_request.return_value = {
        "number": 77,
        "html_url": "https://github.com/ankul01/task-manager/pull/77",
    }
    gh.comment_on_pr.return_value = {
        "html_url": "https://github.com/ankul01/task-manager/pull/77#issuecomment-1"
    }

    result = run_plan(
        target_dir=target_dir,
        factory_dir=factory_dir,
        requirement="Add due dates to tasks",
        raw_slug="add-due-dates",
        github_client=gh,
        llm_client=_planner_llm_client(),
    )

    assert cursor_route.call_count == 1
    sent = json.loads(cursor_route.calls[0].request.content.decode("utf-8"))
    assert sent["model"] == {"id": "claude-4-sonnet"}
    assert sent["repos"][0]["prUrl"] == "https://github.com/ankul01/task-manager/pull/77"
    assert sent["workOnCurrentBranch"] is True
    assert sent["autoCreatePR"] is False
    assert "SYSTEM PLANNER CONTRACT" in sent["prompt"]["text"]
    assert "Add due dates to tasks" in sent["prompt"]["text"]
    assert "docs/plans/" in sent["prompt"]["text"]
    assert ".plan.json" in sent["prompt"]["text"]
    assert "PlanManifest" in sent["prompt"]["text"]
    assert "requirement_ref" in sent["prompt"]["text"]

    gh.create_pull_request.assert_called_once()
    assert gh.create_pull_request.call_args.kwargs["head"].startswith("plan/")
    gh.comment_on_pr.assert_called_once_with(
        77,
        "Cursor Cloud Agent started: https://cursor.com/agents/agent-plan-1",
    )

    assert (target_dir / result.plan_path).is_file()
    assert result.route_name == "cursor"
    assert result.model_used == "claude-4-sonnet"
    assert result.branch_name.startswith("plan/")
    assert result.pr_number == 77
    assert result.pr_url == "https://github.com/ankul01/task-manager/pull/77"


@respx.mock
def test_planner_omits_model_when_plan_and_cursor_model_unset(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CURSOR_API_KEY", "cursor-secret-key")
    monkeypatch.setenv("PLAN_PROVIDER", "cursor")
    monkeypatch.delenv("PLAN_MODEL", raising=False)
    monkeypatch.delenv("CURSOR_MODEL", raising=False)

    target_dir = tmp_path / "target"
    target_dir.mkdir()
    _init_git_repo(target_dir)
    _stub_git_push(monkeypatch)

    factory_dir = tmp_path / "factory"
    factory_dir.mkdir()

    cursor_route = respx.post(CURSOR_AGENTS_URL).mock(
        return_value=httpx.Response(
            200,
            json={"agent": {"id": "agent-plan-2"}, "run": {"id": "run-plan-2"}},
        )
    )

    gh = MagicMock()
    gh.repo = "ankul01/task-manager"
    gh.token = "gh-secret-token"
    gh.create_pull_request.return_value = {
        "number": 78,
        "html_url": "https://github.com/ankul01/task-manager/pull/78",
    }

    result = run_plan(
        target_dir=target_dir,
        factory_dir=factory_dir,
        requirement="Add tags",
        raw_slug="add-tags",
        github_client=gh,
        llm_client=_planner_llm_client(),
    )

    sent = json.loads(cursor_route.calls[0].request.content.decode("utf-8"))
    assert "model" not in sent
    assert sent["repos"][0]["prUrl"] == "https://github.com/ankul01/task-manager/pull/78"
    assert result.route_name == "cursor"
    assert result.model_used == "cursor"
    assert result.pr_number == 78


@respx.mock
def test_planner_falls_back_to_llm_on_cursor_400_concurrency_limit(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CURSOR_API_KEY", "cursor-secret-key")
    monkeypatch.setenv("PLAN_PROVIDER", "auto")
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-key")
    monkeypatch.delenv("FACTORY_CALLBACK_URL", raising=False)
    monkeypatch.delenv("ORCHESTRATOR_URL", raising=False)

    target_dir = tmp_path / "target"
    target_dir.mkdir()
    _init_git_repo(target_dir)
    _stub_git_push(monkeypatch)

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
            json={"candidates": [{"content": {"parts": [{"text": "## Scope\n- Fallback plan"}]}}]},
        )
    )

    gh = MagicMock()
    gh.repo = "ankul01/task-manager"
    gh.token = "gh-secret-token"
    gh.create_pull_request.return_value = {
        "number": 42,
        "html_url": "https://github.com/ankul01/task-manager/pull/42",
    }

    result = run_plan(
        target_dir=target_dir,
        factory_dir=factory_dir,
        requirement="Add fallback test",
        raw_slug="fallback-test",
        github_client=gh,
        llm_client=_planner_llm_client(),
    )

    assert cursor_route.call_count == 1
    assert gemini_route.call_count == 1
    assert result.route_name == "gemini-planner"
    assert result.model_used == "gemini-4-hydrogen"
    assert result.pr_number == 42
    assert result.pr_url == "https://github.com/ankul01/task-manager/pull/42"
    gh.create_pull_request.assert_called_once()


@respx.mock
def test_planner_revise_dispatches_cursor_onto_existing_pr_branch_and_comments(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CURSOR_API_KEY", "cursor-secret-key")
    monkeypatch.setenv("PLAN_PROVIDER", "auto")
    monkeypatch.setenv("PLAN_MODEL", "gpt-5")
    monkeypatch.delenv("FACTORY_CALLBACK_URL", raising=False)
    monkeypatch.delenv("ORCHESTRATOR_URL", raising=False)

    target_dir = tmp_path / "target"
    target_dir.mkdir()
    _init_git_repo(target_dir)

    plan_id = "20261203-120000-add-due-dates"
    head_ref = f"plan/{plan_id}"
    subprocess.run(
        ["git", "checkout", "-b", head_ref], cwd=target_dir, check=True, capture_output=True
    )
    plan_file = target_dir / "docs" / "plans" / f"{plan_id}.md"
    plan_file.parent.mkdir(parents=True)
    plan_file.write_text("---\nstatus: draft\n---\n# Draft\n", encoding="utf-8")

    factory_dir = tmp_path / "factory"
    factory_dir.mkdir()

    cursor_route = respx.post(CURSOR_AGENTS_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "agent": {
                    "id": "agent-rev-1",
                    "url": "https://cursor.com/agents/agent-rev-1",
                },
                "run": {"id": "run-rev-1"},
            },
        )
    )

    gh = MagicMock()
    gh.repo = "ankul01/task-manager"
    gh.token = "gh-secret-token"
    gh.comment_on_pr.return_value = {
        "html_url": "https://github.com/ankul01/task-manager/pull/15#issuecomment-1"
    }

    result = run_revise(
        target_dir=target_dir,
        factory_dir=factory_dir,
        pr_number=15,
        head_ref=head_ref,
        comment_body="/revise Add timezone validation",
        github_client=gh,
        llm_client=_planner_llm_client(),
    )

    assert cursor_route.call_count == 1
    sent = json.loads(cursor_route.calls[0].request.content.decode("utf-8"))
    assert sent["repos"][0]["prUrl"] == "https://github.com/ankul01/task-manager/pull/15"
    assert sent["workOnCurrentBranch"] is True
    assert sent["autoCreatePR"] is False
    assert sent["model"] == {"id": "gpt-5"}
    assert "Add timezone validation" in sent["prompt"]["text"]

    gh.comment_on_pr.assert_called_once_with(
        15,
        "Cursor Cloud Agent started: https://cursor.com/agents/agent-rev-1",
    )
    assert result.route_name == "cursor"
    assert result.branch_name == head_ref
    assert result.comment_url == "https://github.com/ankul01/task-manager/pull/15#issuecomment-1"
    assert "PlanManifest" in sent["prompt"]["text"]
    assert "requirement_ref" in sent["prompt"]["text"]
    assert "Forbidden" in sent["prompt"]["text"]


def test_build_cursor_plan_prompt_includes_plan_manifest_schema_contract() -> None:
    prompt = build_cursor_plan_prompt(
        system_prompt="SYS",
        user_prompt="USER",
        rel_plan_path="docs/plans/20260101-000000-feature.md",
        rel_manifest_path="docs/plans/20260101-000000-feature.plan.json",
        plan_id="20260101-000000-feature",
        slug="feature",
        created_at="2026-01-01T00:00:00Z",
        requirement="Implement the feature end to end",
    )
    assert "PlanManifest" in prompt
    assert "plan_id" in prompt
    assert "requirement_ref" in prompt
    assert "top-level `waves`" in prompt or "`waves`" in prompt
    assert "Forbidden" in prompt
    assert "task-api" in prompt
    assert "Implement the feature end to end" in prompt


def test_build_cursor_revise_prompt_includes_plan_manifest_schema_contract() -> None:
    prompt = build_cursor_revise_prompt(
        system_prompt="SYS",
        user_prompt="USER",
        rel_plan_path="docs/plans/20260101-000000-feature.md",
        rel_manifest_path="docs/plans/20260101-000000-feature.plan.json",
        plan_id="20260101-000000-feature",
        slug="feature",
        requirement="Keep full requirement text in the sidecar",
    )
    assert "PlanManifest" in prompt
    assert "requirement_ref" in prompt
    assert "Forbidden" in prompt
    assert "flat `tasks`" in prompt or "top-level `tasks`" in prompt
