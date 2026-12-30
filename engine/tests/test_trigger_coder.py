"""Offline unit tests for factory_engine.stages.trigger_coder."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
import respx

from factory_engine.coders.base import CoderResult
from factory_engine.coders.router import CoderRouter
from factory_engine.stages.trigger_coder import (
    CURSOR_AGENTS_URL,
    CoderTriggerError,
    resolve_approved_plan,
    run_trigger_coder,
)


@pytest.fixture(autouse=True)
def _default_cursor_env_key(monkeypatch: pytest.MonkeyPatch) -> None:
    """CoderRouter includes Cursor when ``CURSOR_API_KEY`` is set in the environment."""
    monkeypatch.setenv("CURSOR_API_KEY", "cur_secret_key_value")


def test_resolve_approved_plan_head_ref_body_and_traversal(tmp_path: Path) -> None:
    plan_file = tmp_path / "specs" / "plans" / "20261127-add-auth.md"
    plan_file.parent.mkdir(parents=True)
    plan_file.write_text("# Approved Auth Plan\n", encoding="utf-8")

    plan_id, full_path, rel_path = resolve_approved_plan(
        tmp_path, "specs/plans", head_ref="plan/20261127-add-auth"
    )
    assert plan_id == "20261127-add-auth"
    assert full_path == plan_file.resolve()
    assert rel_path == "specs/plans/20261127-add-auth.md"

    # Fallback to PR body when head_ref is not plan/*
    plan_id2, _, rel_path2 = resolve_approved_plan(
        tmp_path,
        "specs/plans",
        head_ref="manual-trigger",
        pr_body="Implements specs/plans/20261127-add-auth.md",
    )
    assert plan_id2 == "20261127-add-auth"
    assert rel_path2 == "specs/plans/20261127-add-auth.md"

    # Path traversal rejected
    with pytest.raises(ValueError, match="Unsafe plan_id"):
        resolve_approved_plan(tmp_path, "specs/plans", head_ref="plan/../../etc/passwd")

    # Missing plan file rejected
    with pytest.raises(FileNotFoundError, match="Approved plan file not found"):
        resolve_approved_plan(tmp_path, "specs/plans", head_ref="plan/20261127-missing")


@respx.mock
def test_run_trigger_coder_launches_agent_and_posts_callback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    callback_url = "https://factory.example.com/api/callbacks/workflow"
    monkeypatch.setenv("FACTORY_CALLBACK_URL", callback_url)
    monkeypatch.setenv("ORCHESTRATOR_CALLBACK_SECRET", "cb-secret")

    target_dir = tmp_path / "target"
    target_dir.mkdir()
    (target_dir / ".agent-factory.yml").write_text(
        "archetype: backend-java\n"
        "test_command: \"mvn -B test\"\n"
        "protected_paths:\n"
        "  - \".github/workflows/**\"\n"
        "plan_dir: docs/plans\n",
        encoding="utf-8",
    )
    plan_file = target_dir / "docs" / "plans" / "20261127-190000-add-tags.md"
    plan_file.parent.mkdir(parents=True)
    plan_file.write_text("# Plan\nAdd tags.", encoding="utf-8")

    factory_dir = tmp_path / "factory"
    (factory_dir / "skills").mkdir(parents=True)
    (factory_dir / "skills" / "backend-java.md").write_text(
        "Use Spring Boot 3 + Java 21.", encoding="utf-8"
    )
    (factory_dir / ".agent-factory" / "prompts").mkdir(parents=True)
    (factory_dir / ".agent-factory" / "prompts" / "coder.md").write_text(
        "Custom coder instructions.", encoding="utf-8"
    )

    cursor_route = respx.post(CURSOR_AGENTS_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "agent": {
                    "id": "bc_12345",
                    "url": "https://cursor.com/agents/bc_12345",
                    "target": {
                        "branchName": (
                            "feature/20261127-190000-add-tags-cursor-add-tags-a1b2"
                        )
                    },
                },
                "run": {"id": "run_999"},
            },
        )
    )
    cb_route = respx.post(callback_url).mock(
        return_value=httpx.Response(200, json={"ok": True})
    )

    result = run_trigger_coder(
        target_dir=target_dir,
        factory_dir=factory_dir,
        cursor_api_key="cur_secret_key_value",
        repo="ankul01/task-manager",
        repo_url="https://github.com/ankul01/task-manager",
        merge_commit_sha="deadbeef1234",
        head_ref="plan/20261127-190000-add-tags",
        base_branch="main",
        pr_number=15,
        cursor_model="claude-4-sonnet",
        requirement_id="33333333-3333-3333-3333-333333333333",
        run_url="https://github.com/ankul01/task-manager/actions/runs/321",
        gh_run_id="321",
    )

    assert result.cursor_agent_id == "bc_12345"
    assert result.cursor_run_id == "run_999"
    assert result.cursor_tracking_url == "https://cursor.com/agents/bc_12345"
    assert result.branch_name == (
        "feature/20261127-190000-add-tags-cursor-add-tags-a1b2"
    )

    assert cursor_route.call_count == 1
    req = cursor_route.calls[0].request
    assert req.headers["Authorization"] == "Bearer cur_secret_key_value"
    cursor_payload = json.loads(req.content.decode("utf-8"))
    assert cursor_payload["name"] == "Implement 20261127-190000-add-tags"
    assert cursor_payload["repos"] == [
        {"url": "https://github.com/ankul01/task-manager", "startingRef": "deadbeef1234"}
    ]
    assert cursor_payload["model"] == {"id": "claude-4-sonnet"}
    assert cursor_payload["autoCreatePR"] is True
    prompt_text = cursor_payload["prompt"]["text"]
    assert "Custom coder instructions." in prompt_text
    assert "Use Spring Boot 3 + Java 21." in prompt_text
    assert "mvn -B test" in prompt_text
    assert "docs/plans/20261127-190000-add-tags.md" in prompt_text

    assert cb_route.call_count == 1
    cb_payload = json.loads(cb_route.calls[0].request.content.decode("utf-8"))
    assert cb_payload == {
        "repoOwner": "ankul01",
        "repoName": "task-manager",
        "slug": "add-tags",
        "requirementId": "33333333-3333-3333-3333-333333333333",
        "stage": "coding",
        "status": "RUNNING",
        "planPath": "docs/plans/20261127-190000-add-tags.md",
        "branchName": "feature/20261127-190000-add-tags-cursor-add-tags-a1b2",
        "mergeCommitSha": "deadbeef1234",
        "ghRunId": "321",
        "ghRunUrl": "https://github.com/ankul01/task-manager/actions/runs/321",
        "cursorAgentId": "bc_12345",
        "cursorRunId": "run_999",
        "cursorTrackingUrl": "https://cursor.com/agents/bc_12345",
        "modelUsed": "cursor/claude-4-sonnet",
    }
    assert "prNumber" not in cb_payload


@respx.mock
def test_run_trigger_coder_missing_key_and_http_error_no_leak(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    callback_url = "https://factory.example.com/api/callbacks/workflow"
    monkeypatch.setenv("FACTORY_CALLBACK_URL", callback_url)
    monkeypatch.setenv("ORCHESTRATOR_CALLBACK_SECRET", "cb-secret")

    target_dir = tmp_path / "target"
    plan_file = target_dir / "docs" / "plans" / "20261127-190000-add-tags.md"
    plan_file.parent.mkdir(parents=True)
    plan_file.write_text("# Plan\n", encoding="utf-8")

    cb_route = respx.post(callback_url).mock(
        return_value=httpx.Response(200, json={"ok": True})
    )

    with pytest.raises(CoderTriggerError, match="GITHUB_TOKEN is required for gemini_cli"):
        run_trigger_coder(
            target_dir=target_dir,
            factory_dir=tmp_path,
            cursor_api_key="   ",
            repo="ankul01/task-manager",
            repo_url="https://github.com/ankul01/task-manager",
            merge_commit_sha="deadbeef",
            head_ref="plan/20261127-190000-add-tags",
        )

    assert cb_route.call_count == 1
    assert json.loads(cb_route.calls[0].request.content.decode("utf-8"))["status"] == "FAILED"

    secret_key = "cur_super_secret_do_not_leak"
    respx.post(CURSOR_AGENTS_URL).mock(
        return_value=httpx.Response(502, text="Bad Gateway")
    )

    with pytest.raises(CoderTriggerError) as exc_info:
        run_trigger_coder(
            target_dir=target_dir,
            factory_dir=tmp_path,
            cursor_api_key=secret_key,
            repo="ankul01/task-manager",
            repo_url="https://github.com/ankul01/task-manager",
            merge_commit_sha="deadbeef",
            head_ref="plan/20261127-190000-add-tags",
        )

    assert secret_key not in str(exc_info.value)
    assert cb_route.call_count == 2
    fail_payload = json.loads(cb_route.calls[1].request.content.decode("utf-8"))
    assert fail_payload["status"] == "FAILED"
    assert "HTTP 502" in fail_payload["failureReason"]
    assert secret_key not in fail_payload["failureReason"]


def test_run_trigger_coder_dry_run_without_api_key(tmp_path: Path) -> None:
    target_dir = tmp_path / "target"
    plan_file = target_dir / "docs" / "plans" / "20261127-190000-add-tags.md"
    plan_file.parent.mkdir(parents=True)
    plan_file.write_text("# Plan\n", encoding="utf-8")

    result = run_trigger_coder(
        target_dir=target_dir,
        factory_dir=tmp_path,
        cursor_api_key="",
        repo="ankul01/task-manager",
        repo_url="https://github.com/ankul01/task-manager",
        merge_commit_sha="deadbeef",
        head_ref="plan/20261127-190000-add-tags",
        dry_run=True,
    )
    assert result.plan_path == "docs/plans/20261127-190000-add-tags.md"
    assert result.cursor_agent_id is None


@respx.mock
def test_run_trigger_coder_timeout_sends_failed_callback_no_leak(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    callback_url = "https://factory.example.com/api/callbacks/workflow"
    monkeypatch.setenv("FACTORY_CALLBACK_URL", callback_url)
    monkeypatch.setenv("ORCHESTRATOR_CALLBACK_SECRET", "cb-secret")

    target_dir = tmp_path / "target"
    plan_file = target_dir / "docs" / "plans" / "20261127-190000-add-tags.md"
    plan_file.parent.mkdir(parents=True)
    plan_file.write_text("# Plan\n", encoding="utf-8")

    secret_key = "cur_timeout_secret_do_not_leak"
    respx.post(CURSOR_AGENTS_URL).mock(
        side_effect=httpx.ReadTimeout("timed out")
    )
    cb_route = respx.post(callback_url).mock(
        return_value=httpx.Response(200, json={"ok": True})
    )

    with pytest.raises(CoderTriggerError, match="ReadTimeout"):
        run_trigger_coder(
            target_dir=target_dir,
            factory_dir=tmp_path,
            cursor_api_key=secret_key,
            repo="ankul01/task-manager",
            repo_url="https://github.com/ankul01/task-manager",
            merge_commit_sha="deadbeef",
            head_ref="plan/20261127-190000-add-tags",
        )

    assert cb_route.call_count == 1
    fail_payload = json.loads(cb_route.calls[0].request.content.decode("utf-8"))
    assert fail_payload["status"] == "FAILED"
    assert "ReadTimeout" in fail_payload["failureReason"]
    assert secret_key not in fail_payload["failureReason"]
    assert "branchName" not in fail_payload


@respx.mock
def test_run_trigger_coder_omits_branch_when_not_in_cursor_response(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    callback_url = "https://factory.example.com/api/callbacks/workflow"
    monkeypatch.setenv("FACTORY_CALLBACK_URL", callback_url)
    monkeypatch.setenv("ORCHESTRATOR_CALLBACK_SECRET", "cb-secret")

    target_dir = tmp_path / "target"
    plan_file = target_dir / "docs" / "plans" / "20261127-190000-add-tags.md"
    plan_file.parent.mkdir(parents=True)
    plan_file.write_text("# Plan\n", encoding="utf-8")

    respx.post(CURSOR_AGENTS_URL).mock(
        return_value=httpx.Response(
            200,
            json={"agent": {"id": "bc_777"}, "run": {"id": "run_777"}},
        )
    )
    cb_route = respx.post(callback_url).mock(
        return_value=httpx.Response(200, json={"ok": True})
    )

    result = run_trigger_coder(
        target_dir=target_dir,
        factory_dir=tmp_path,
        cursor_api_key="cur_key",
        repo="ankul01/task-manager",
        repo_url="https://github.com/ankul01/task-manager",
        merge_commit_sha="deadbeef",
        head_ref="plan/20261127-190000-add-tags",
    )

    assert result.branch_name is None
    assert result.cursor_agent_id == "bc_777"
    assert result.cursor_tracking_url == "https://cursor.com/agents/bc_777"
    cb_payload = json.loads(cb_route.calls[0].request.content.decode("utf-8"))
    assert "branchName" not in cb_payload


@respx.mock
def test_run_trigger_coder_rejects_branch_without_plan_id(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    callback_url = "https://factory.example.com/api/callbacks/workflow"
    monkeypatch.setenv("FACTORY_CALLBACK_URL", callback_url)
    monkeypatch.setenv("ORCHESTRATOR_CALLBACK_SECRET", "cb-secret")

    target_dir = tmp_path / "target"
    plan_file = target_dir / "docs" / "plans" / "20261127-190000-add-tags.md"
    plan_file.parent.mkdir(parents=True)
    plan_file.write_text("# Plan\n", encoding="utf-8")

    respx.post(CURSOR_AGENTS_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "agent": {
                    "id": "bc_bad",
                    "target": {"branchName": "cursor/no-plan-id"},
                },
                "run": {"id": "run_bad"},
            },
        )
    )
    cb_route = respx.post(callback_url).mock(
        return_value=httpx.Response(200, json={"ok": True})
    )

    with pytest.raises(CoderTriggerError, match="without plan id"):
        run_trigger_coder(
            target_dir=target_dir,
            factory_dir=tmp_path,
            cursor_api_key="cur_key",
            repo="ankul01/task-manager",
            repo_url="https://github.com/ankul01/task-manager",
            merge_commit_sha="deadbeef",
            head_ref="plan/20261127-190000-add-tags",
        )

    assert cb_route.call_count == 1
    cb_payload = json.loads(cb_route.calls[0].request.content.decode("utf-8"))
    assert cb_payload["status"] == "FAILED"


@respx.mock
def test_run_trigger_coder_comments_tracking_url_on_plan_pr(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from unittest.mock import MagicMock

    monkeypatch.delenv("FACTORY_CALLBACK_URL", raising=False)
    monkeypatch.delenv("ORCHESTRATOR_URL", raising=False)

    target_dir = tmp_path / "target"
    plan_file = target_dir / "docs" / "plans" / "20261127-190000-add-tags.md"
    plan_file.parent.mkdir(parents=True)
    plan_file.write_text("# Plan\n", encoding="utf-8")

    respx.post(CURSOR_AGENTS_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "agent": {
                    "id": "bc_999",
                    "url": "https://cursor.com/agents/bc_999",
                }
            },
        )
    )

    gh = MagicMock()
    gh.token = "ghs_test_token"

    result = run_trigger_coder(
        target_dir=target_dir,
        factory_dir=tmp_path,
        cursor_api_key="cur_key",
        repo="ankul01/task-manager",
        repo_url="https://github.com/ankul01/task-manager",
        merge_commit_sha="deadbeef",
        head_ref="plan/20261127-190000-add-tags",
        pr_number=11,
        github_client=gh,
    )

    assert result.cursor_tracking_url == "https://cursor.com/agents/bc_999"
    gh.comment_on_pr.assert_called_once_with(
        11,
        "Cursor Cloud Agent started: https://cursor.com/agents/bc_999",
    )


@respx.mock
def test_run_trigger_coder_multi_task_comments_tracking_urls_on_plan_pr(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from unittest.mock import MagicMock

    monkeypatch.delenv("FACTORY_CALLBACK_URL", raising=False)
    monkeypatch.delenv("ORCHESTRATOR_URL", raising=False)

    target_dir = tmp_path / "target"
    plan_file = target_dir / "docs" / "plans" / "20261129-040838-panel.md"
    plan_file.parent.mkdir(parents=True)
    plan_file.write_text("# Plan\n", encoding="utf-8")
    plan_json = target_dir / "docs" / "plans" / "20261129-040838-panel.plan.json"
    plan_json.write_text(
        json.dumps(
            {
                "plan_id": "20261129-040838-panel",
                "slug": "panel",
                "requirement": "Add panel",
                "tasks": [
                    {
                        "id": "task-api",
                        "title": "API",
                        "type": "api",
                        "description": "Add API",
                        "depends_on": [],
                        "owned_paths": ["src/app/api/**"],
                        "skills": ["fullstack-next"],
                        "acceptance_criteria": ["Returns 200"],
                    },
                    {
                        "id": "task-ui",
                        "title": "UI",
                        "type": "ui",
                        "description": "Add UI",
                        "depends_on": [],
                        "owned_paths": ["src/components/**"],
                        "skills": ["fullstack-next"],
                        "acceptance_criteria": ["Renders panel"],
                    },
                ],
            }
        ),
        encoding="utf-8",
    )

    respx.post(CURSOR_AGENTS_URL).mock(
        side_effect=[
            httpx.Response(
                200,
                json={"agent": {"id": "bc_api", "url": "https://cursor.com/agents/bc_api"}},
            ),
            httpx.Response(
                200,
                json={"agent": {"id": "bc_ui", "url": "https://cursor.com/agents/bc_ui"}},
            ),
        ]
    )

    gh = MagicMock()
    gh.token = "ghs_test_token"

    result = run_trigger_coder(
        target_dir=target_dir,
        factory_dir=tmp_path,
        cursor_api_key="cur_key",
        repo="ankul01/agent-factory",
        repo_url="https://github.com/ankul01/agent-factory",
        merge_commit_sha="deadbeef",
        head_ref="plan/20261129-040838-panel",
        pr_number=11,
        github_client=gh,
    )

    assert len(result.dispatched_tasks) == 2
    gh.comment_on_pr.assert_called_once_with(
        11,
        "Cursor Cloud Agents started:\n"
        "- `task-api`: https://cursor.com/agents/bc_api\n"
        "- `task-ui`: https://cursor.com/agents/bc_ui",
    )


@respx.mock
def test_run_trigger_coder_multi_task_dispatches_wave1_with_task_slugs_and_ui_skill(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    callback_url = "https://factory.example.com/api/callbacks/workflow"
    monkeypatch.setenv("FACTORY_CALLBACK_URL", callback_url)
    monkeypatch.setenv("ORCHESTRATOR_CALLBACK_SECRET", "cb-secret")

    target_dir = tmp_path / "target"
    target_dir.mkdir()
    (target_dir / ".agent-factory.yml").write_text(
        "archetype: fullstack-next\nplan_dir: docs/plans\n",
        encoding="utf-8",
    )
    plan_dir = target_dir / "docs" / "plans"
    plan_dir.mkdir(parents=True)
    plan_id = "20261128-120000-multi-wave"
    (plan_dir / f"{plan_id}.md").write_text("# Multi-wave Plan\n", encoding="utf-8")
    (plan_dir / f"{plan_id}.plan.json").write_text(
        json.dumps(
            {
                "plan_id": plan_id,
                "slug": "multi-wave",
                "requirement": "Build multi-wave feature",
                "tasks": [
                    {
                        "id": "task-ui",
                        "title": "Build dashboard card",
                        "type": "ui",
                        "description": "Render responsive card.",
                        "depends_on": [],
                        "owned_paths": ["src/components/card.tsx"],
                        "skills": [],
                        "acceptance_criteria": ["Mobile and desktop responsive."],
                    },
                    {
                        "id": "task-api",
                        "title": "Add API route",
                        "type": "api",
                        "description": "Add GET handler.",
                        "depends_on": [],
                        "owned_paths": ["src/app/api/card/route.ts"],
                        "skills": [],
                        "acceptance_criteria": ["Returns 200 JSON."],
                    },
                ],
            }
        ),
        encoding="utf-8",
    )

    factory_dir = tmp_path / "factory"
    (factory_dir / "skills").mkdir(parents=True)
    (factory_dir / "skills" / "fullstack-next.md").write_text(
        "Fullstack Next rules.", encoding="utf-8"
    )
    (factory_dir / "skills" / "frontend-ui.md").write_text(
        "Frontend UI accessibility and Tailwind v4 rules.", encoding="utf-8"
    )

    cursor_route = respx.post(CURSOR_AGENTS_URL).mock(
        side_effect=[
            httpx.Response(
                200,
                json={
                    "agent": {
                        "id": "bc_ui",
                        "url": "https://cursor.com/agents/bc_ui",
                        "target": {
                            "branchName": "feature/20261128-120000-multi-wave-cursor-ui-1"
                        },
                    },
                    "run": {"id": "run_ui"},
                },
            ),
            httpx.Response(
                200,
                json={
                    "agent": {
                        "id": "bc_api",
                        "url": "https://cursor.com/agents/bc_api",
                        "target": {
                            "branchName": "feature/20261128-120000-multi-wave-cursor-api-2"
                        },
                    },
                    "run": {"id": "run_api"},
                },
            ),
        ]
    )
    cb_route = respx.post(callback_url).mock(
        return_value=httpx.Response(200, json={"ok": True})
    )

    result = run_trigger_coder(
        target_dir=target_dir,
        factory_dir=factory_dir,
        cursor_api_key="cur_key",
        repo="ankul01/agent-factory",
        repo_url="https://github.com/ankul01/agent-factory",
        merge_commit_sha="cafebabe",
        head_ref=f"plan/{plan_id}",
        max_parallel=2,
    )

    assert cursor_route.call_count == 2
    assert cb_route.call_count == 2

    ui_payload = json.loads(cursor_route.calls[0].request.content.decode("utf-8"))
    api_payload = json.loads(cursor_route.calls[1].request.content.decode("utf-8"))

    assert ui_payload["name"] == f"Implement {plan_id} [task-ui]"
    assert "Frontend UI accessibility and Tailwind v4 rules." in ui_payload["prompt"]["text"]
    assert "Only modify files under: src/components/card.tsx" in ui_payload["prompt"]["text"]

    assert api_payload["name"] == f"Implement {plan_id} [task-api]"
    assert "Frontend UI accessibility and Tailwind v4 rules." not in api_payload["prompt"]["text"]
    assert "Only modify files under: src/app/api/card/route.ts" in api_payload["prompt"]["text"]

    cb_slugs = [json.loads(c.request.content.decode("utf-8"))["slug"] for c in cb_route.calls]
    assert cb_slugs == ["multi-wave-task-ui", "multi-wave-task-api"]

    assert result.cursor_agent_id == "bc_ui"
    assert len(result.dispatched_tasks) == 2
    assert [d["task_id"] for d in result.dispatched_tasks] == ["task-ui", "task-api"]


@respx.mock
@pytest.mark.parametrize(
    ("tasks", "max_parallel"),
    [
        # (a) Task omits owned_paths
        (
            [
                {
                    "id": "t1",
                    "title": "T1",
                    "type": "ui",
                    "description": "D1",
                    "depends_on": [],
                    "owned_paths": [],
                    "skills": [],
                    "acceptance_criteria": [],
                },
                {
                    "id": "t2",
                    "title": "T2",
                    "type": "api",
                    "description": "D2",
                    "depends_on": [],
                    "owned_paths": ["src/api/"],
                    "skills": [],
                    "acceptance_criteria": [],
                },
            ],
            3,
        ),
        # (b) Overlapping owned_paths
        (
            [
                {
                    "id": "t1",
                    "title": "T1",
                    "type": "ui",
                    "description": "D1",
                    "depends_on": [],
                    "owned_paths": ["src/app"],
                    "skills": [],
                    "acceptance_criteria": [],
                },
                {
                    "id": "t2",
                    "title": "T2",
                    "type": "api",
                    "description": "D2",
                    "depends_on": [],
                    "owned_paths": ["src/app/api/"],
                    "skills": [],
                    "acceptance_criteria": [],
                },
            ],
            3,
        ),
        # (c) Dependent Wave-2 task or exceeds max_parallel
        (
            [
                {
                    "id": "t1",
                    "title": "T1",
                    "type": "ui",
                    "description": "D1",
                    "depends_on": [],
                    "owned_paths": ["src/ui/"],
                    "skills": [],
                    "acceptance_criteria": [],
                },
                {
                    "id": "t2",
                    "title": "T2",
                    "type": "api",
                    "description": "D2",
                    "depends_on": ["t1"],
                    "owned_paths": ["src/api/"],
                    "skills": [],
                    "acceptance_criteria": [],
                },
            ],
            3,
        ),
        (
            [
                {
                    "id": "t1",
                    "title": "T1",
                    "type": "ui",
                    "description": "D1",
                    "depends_on": [],
                    "owned_paths": ["src/ui/"],
                    "skills": [],
                    "acceptance_criteria": [],
                },
                {
                    "id": "t2",
                    "title": "T2",
                    "type": "api",
                    "description": "D2",
                    "depends_on": [],
                    "owned_paths": ["src/api/"],
                    "skills": [],
                    "acceptance_criteria": [],
                },
            ],
            1,
        ),
    ],
)
def test_run_trigger_coder_falls_back_to_single_agent_on_ineligible_manifest(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    tasks: list[dict[str, object]],
    max_parallel: int,
) -> None:
    monkeypatch.delenv("FACTORY_CALLBACK_URL", raising=False)
    monkeypatch.delenv("ORCHESTRATOR_URL", raising=False)

    target_dir = tmp_path / "target"
    plan_dir = target_dir / "docs" / "plans"
    plan_dir.mkdir(parents=True)
    plan_id = "20261128-120000-fallback"
    (plan_dir / f"{plan_id}.md").write_text("# Plan\n", encoding="utf-8")
    (plan_dir / f"{plan_id}.plan.json").write_text(
        json.dumps(
            {
                "plan_id": plan_id,
                "slug": "fallback",
                "requirement": "Fallback test",
                "tasks": tasks,
            }
        ),
        encoding="utf-8",
    )

    cursor_route = respx.post(CURSOR_AGENTS_URL).mock(
        return_value=httpx.Response(
            200,
            json={"agent": {"id": "bc_single"}, "run": {"id": "run_single"}},
        )
    )

    result = run_trigger_coder(
        target_dir=target_dir,
        factory_dir=tmp_path,
        cursor_api_key="cur_key",
        repo="ankul01/agent-factory",
        repo_url="https://github.com/ankul01/agent-factory",
        merge_commit_sha="deadbeef",
        head_ref=f"plan/{plan_id}",
        max_parallel=max_parallel,
    )

    assert cursor_route.call_count == 1
    payload = json.loads(cursor_route.calls[0].request.content.decode("utf-8"))
    assert payload["name"] == f"Implement {plan_id}"
    assert result.cursor_agent_id == "bc_single"
    assert result.dispatched_tasks == []


def test_run_trigger_coder_passes_gh_token_from_env_without_github_client(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("FACTORY_CALLBACK_URL", raising=False)
    env_token = "ghs_test_from_workflow_monkeypatched"
    monkeypatch.setenv("GH_TOKEN", env_token)

    target_dir = tmp_path / "target"
    target_dir.mkdir()
    plan_file = target_dir / "docs" / "plans" / "20261127-190000-add-tags.md"
    plan_file.parent.mkdir(parents=True)
    plan_file.write_text("# Plan\n", encoding="utf-8")

    factory_dir = tmp_path / "factory"
    (factory_dir / ".agent-factory" / "prompts").mkdir(parents=True)
    (factory_dir / ".agent-factory" / "prompts" / "coder.md").write_text("Coder.", encoding="utf-8")

    seen: dict[str, object] = {}

    class _CapturingRouter(CoderRouter):
        def dispatch(self, task_context: dict) -> CoderResult:  # type: ignore[override]
            seen["github_token"] = task_context.get("github_token")
            return CoderResult(
                provider="gemini_cli",
                agent_id=None,
                run_id=None,
                tracking_url=None,
                branch_name="feature/20261127-190000-add-tags-gemini-cap",
            )

    run_trigger_coder(
        target_dir=target_dir,
        factory_dir=factory_dir,
        cursor_api_key="cur_key",
        repo="ankul01/agent-factory-v110-test",
        repo_url="https://github.com/ankul01/agent-factory-v110-test",
        merge_commit_sha="deadbeef",
        head_ref="plan/20261127-190000-add-tags",
        coder_router=_CapturingRouter(),
    )

    assert seen["github_token"] == env_token


def test_run_trigger_coder_passes_protected_paths_to_router(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("FACTORY_CALLBACK_URL", raising=False)

    target_dir = tmp_path / "target"
    target_dir.mkdir()
    (target_dir / ".agent-factory.yml").write_text(
        "protected_paths:\n"
        "  - docs/plans/**\n"
        "  - .github/workflows/**\n",
        encoding="utf-8",
    )
    plan_file = target_dir / "docs" / "plans" / "20261127-190000-add-tags.md"
    plan_file.parent.mkdir(parents=True)
    plan_file.write_text("# Plan\n", encoding="utf-8")

    factory_dir = tmp_path / "factory"
    (factory_dir / ".agent-factory" / "prompts").mkdir(parents=True)
    (factory_dir / ".agent-factory" / "prompts" / "coder.md").write_text("Coder.", encoding="utf-8")

    seen: dict[str, object] = {}

    class _CapturingRouter(CoderRouter):
        def dispatch(self, task_context: dict) -> CoderResult:  # type: ignore[override]
            seen["protected_paths"] = task_context.get("protected_paths")
            seen["gemini_cli_timeout_sec"] = task_context.get("gemini_cli_timeout_sec")
            seen["cli_timeout_sec"] = task_context.get("cli_timeout_sec")
            seen["prompt_local_cli"] = task_context.get("prompt_local_cli")
            seen["prompt_gemini_cli"] = task_context.get("prompt_gemini_cli")
            return CoderResult(
                provider="cursor",
                agent_id="bc_cap",
                run_id="run_cap",
                tracking_url="https://cursor.com/agents/bc_cap",
                branch_name="feature/20261127-190000-add-tags-cursor-cap",
            )

    run_trigger_coder(
        target_dir=target_dir,
        factory_dir=factory_dir,
        cursor_api_key="cur_key",
        repo="o/r",
        repo_url="https://github.com/o/r",
        merge_commit_sha="deadbeef",
        head_ref="plan/20261127-190000-add-tags",
        coder_router=_CapturingRouter(),
    )

    assert seen["protected_paths"] == ["docs/plans/**", ".github/workflows/**"]
    assert seen["gemini_cli_timeout_sec"] == 720
    assert seen["cli_timeout_sec"] == 720
    assert seen["prompt_local_cli"] == seen["prompt_gemini_cli"]


def test_run_trigger_coder_passes_stage_cli_timeout_when_fallback_env_set(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from factory_engine.stages.trigger_coder import CODER_CLI_TIMEOUT_SEC_TRIGGER

    monkeypatch.delenv("FACTORY_CALLBACK_URL", raising=False)
    monkeypatch.setenv("CODER_FALLBACK_TIMEOUT_SEC", "600")

    target_dir = tmp_path / "target"
    target_dir.mkdir()
    plan_file = target_dir / "docs" / "plans" / "20261127-190000-add-tags.md"
    plan_file.parent.mkdir(parents=True)
    plan_file.write_text("# Plan\n", encoding="utf-8")

    factory_dir = tmp_path / "factory"
    (factory_dir / ".agent-factory" / "prompts").mkdir(parents=True)
    (factory_dir / ".agent-factory" / "prompts" / "coder.md").write_text("Coder.", encoding="utf-8")

    seen: dict[str, object] = {}

    class _CapturingRouter(CoderRouter):
        def dispatch(self, task_context: dict) -> CoderResult:  # type: ignore[override]
            seen["cli_timeout_sec"] = task_context.get("cli_timeout_sec")
            return CoderResult(
                provider="cursor",
                agent_id="bc_cap",
                run_id="run_cap",
                tracking_url="https://cursor.com/agents/bc_cap",
                branch_name="feature/20261127-190000-add-tags-cursor-cap",
            )

    run_trigger_coder(
        target_dir=target_dir,
        factory_dir=factory_dir,
        cursor_api_key="cur_key",
        repo="o/r",
        repo_url="https://github.com/o/r",
        merge_commit_sha="deadbeef",
        head_ref="plan/20261127-190000-add-tags",
        coder_router=_CapturingRouter(),
    )

    assert seen["cli_timeout_sec"] == CODER_CLI_TIMEOUT_SEC_TRIGGER == 720


def test_build_coder_prompt_injects_single_task_owned_paths_from_plan_json(
    tmp_path: Path,
) -> None:
    import json

    from factory_engine.config import FactoryConfig
    from factory_engine.stages.trigger_coder import build_coder_prompt

    plan_file = tmp_path / "docs" / "plans" / "20261225-scope.md"
    plan_file.parent.mkdir(parents=True)
    plan_file.write_text("# Plan\nImplement scope sample.", encoding="utf-8")
    sidecar = plan_file.with_suffix(".plan.json")
    sidecar.write_text(
        json.dumps(
            {
                "plan_id": "20261225-scope",
                "slug": "scope",
                "requirement": "Scope sample",
                "tasks": [
                    {
                        "id": "task-engine",
                        "title": "Engine change",
                        "type": "engine",
                        "description": "Touch one module",
                        "depends_on": [],
                        "owned_paths": [
                            "engine/factory_engine/stages/trigger_coder.py",
                            "engine/tests/**",
                        ],
                        "skills": ["engine-python"],
                        "acceptance_criteria": ["Tests pass"],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    prompt = build_coder_prompt(
        plan_id="20261225-scope",
        plan_path="docs/plans/20261225-scope.md",
        merge_commit_sha="cafebabe",
        base_branch="main",
        config=FactoryConfig(),
        factory_dir=tmp_path,
        target_dir=tmp_path,
        full_plan_path=plan_file,
    )

    assert "### Strict Scope & File Boundary" in prompt
    assert "engine/factory_engine/stages/trigger_coder.py" in prompt
    assert "engine/tests/**" in prompt
    assert "failing check or import" in prompt


def test_build_coder_prompt_no_owned_paths_without_sidecar(tmp_path: Path) -> None:
    from factory_engine.config import FactoryConfig
    from factory_engine.stages.trigger_coder import build_coder_prompt

    plan_file = tmp_path / "docs" / "plans" / "20261225-nosidecar.md"
    plan_file.parent.mkdir(parents=True)
    plan_file.write_text("# Plan\nNo sidecar.", encoding="utf-8")

    prompt = build_coder_prompt(
        plan_id="20261225-nosidecar",
        plan_path="docs/plans/20261225-nosidecar.md",
        merge_commit_sha="deadbeef",
        base_branch="main",
        config=FactoryConfig(),
        factory_dir=tmp_path,
        target_dir=tmp_path,
        full_plan_path=plan_file,
    )

    assert "### Strict Scope & File Boundary" not in prompt


def test_build_coder_prompt_preserves_prebound_branch(tmp_path: Path) -> None:
    from factory_engine.config import FactoryConfig
    from factory_engine.stages.trigger_coder import build_coder_prompt

    prompt = build_coder_prompt(
        plan_id="20261201-120000-sample",
        plan_path="docs/plans/20261201-120000-sample.md",
        merge_commit_sha="deadbeef",
        base_branch="main",
        config=FactoryConfig(),
        factory_dir=tmp_path,
        coder_provider="cursor",
    )

    assert "feature/20261201-120000-sample" in prompt
    assert "Plan: 20261201-120000-sample" in prompt
    assert "docs/plans/20261201-120000-sample.md" in prompt
    assert "Create a new feature branch" not in prompt
    assert "do NOT run `git checkout -b`" in prompt
    assert "pre-checked-out branch" in prompt


def test_build_coder_prompt_gemini_leaves_changes_uncommitted(tmp_path: Path) -> None:
    from factory_engine.config import FactoryConfig
    from factory_engine.stages.trigger_coder import build_coder_prompt

    prompt = build_coder_prompt(
        plan_id="20261201-120000-sample",
        plan_path="docs/plans/20261201-120000-sample.md",
        merge_commit_sha="deadbeef",
        base_branch="main",
        config=FactoryConfig(),
        factory_dir=tmp_path,
        coder_provider="gemini_cli",
    )

    assert "uncommitted" in prompt.lower()
    assert "do not run `git commit`" in prompt.lower()
    assert "pre-checked-out branch" not in prompt


def test_cli_trigger_coder_real_git_without_identity(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import os
    import subprocess
    from unittest.mock import patch

    from factory_engine.cli import main
    from factory_engine.github.api import GitHubClient

    monkeypatch.delenv("CURSOR_API_KEY", raising=False)
    monkeypatch.delenv("FACTORY_CALLBACK_URL", raising=False)
    monkeypatch.delenv("ORCHESTRATOR_URL", raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", "gem-test-key")
    monkeypatch.setenv("GH_TOKEN", "gh-test-token")
    cfg = tmp_path / "gitconfig"
    cfg.write_text("", encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(cfg))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for key in (
        "GIT_AUTHOR_NAME",
        "GIT_AUTHOR_EMAIL",
        "GIT_COMMITTER_NAME",
        "GIT_COMMITTER_EMAIL",
    ):
        monkeypatch.delenv(key, raising=False)

    isolated = {
        **os.environ,
        "GIT_CONFIG_GLOBAL": str(cfg),
        "GIT_CONFIG_NOSYSTEM": "1",
    }
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "--bare", str(remote)], check=True, capture_output=True)
    target = tmp_path / "target"
    target.mkdir()
    subprocess.run(["git", "init"], cwd=target, check=True, capture_output=True, env=isolated)
    subprocess.run(
        ["git", "checkout", "-B", "main"],
        cwd=target,
        check=True,
        capture_output=True,
        env=isolated,
    )
    subprocess.run(
        ["git", "config", "user.name", "seed"],
        cwd=target,
        check=True,
        capture_output=True,
        env=isolated,
    )
    subprocess.run(
        ["git", "config", "user.email", "seed@example.com"],
        cwd=target,
        check=True,
        capture_output=True,
        env=isolated,
    )
    (target / ".agent-factory.yml").write_text(
        "stages:\n  code:\n    provider: gemini_cli\n",
        encoding="utf-8",
    )
    plan_dir = target / "docs" / "plans"
    plan_dir.mkdir(parents=True)
    plan_file = plan_dir / "20261229-083834-sample.md"
    plan_file.write_text("# Plan\nDo the thing.\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=target, check=True, capture_output=True, env=isolated)
    subprocess.run(
        ["git", "commit", "-m", "seed"],
        cwd=target,
        check=True,
        capture_output=True,
        env=isolated,
    )
    merge_sha = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=target,
        check=True,
        capture_output=True,
        text=True,
        env=isolated,
    ).stdout.strip()
    subprocess.run(
        ["git", "remote", "add", "origin", str(remote)],
        cwd=target,
        check=True,
        capture_output=True,
        env=isolated,
    )
    subprocess.run(
        ["git", "push", "-u", "origin", "main"],
        cwd=target,
        check=True,
        capture_output=True,
        env=isolated,
    )
    # Drop seed identity so CLI commit must set bot identity.
    subprocess.run(
        ["git", "config", "--unset", "user.name"],
        cwd=target,
        check=False,
        capture_output=True,
        env=isolated,
    )
    subprocess.run(
        ["git", "config", "--unset", "user.email"],
        cwd=target,
        check=False,
        capture_output=True,
        env=isolated,
    )

    factory = tmp_path / "factory"
    (factory / ".agent-factory" / "prompts").mkdir(parents=True)
    (factory / ".agent-factory" / "prompts" / "coder.md").write_text(
        "Coder.", encoding="utf-8"
    )

    monkeypatch.setenv("HEAD_REF", "plan/20261229-083834-sample")
    monkeypatch.setenv("BASE_REF", "main")
    monkeypatch.setenv("MERGE_COMMIT_SHA", merge_sha)
    monkeypatch.setenv("GH_REPO", "o/r")
    monkeypatch.setenv("REPO_URL", "https://github.com/o/r")

    with patch("factory_engine.coders.gemini_cli.shutil.which", return_value="/usr/bin/gemini"):
        with patch(
            "factory_engine.coders.gemini_cli.subprocess.run",
            return_value=subprocess.CompletedProcess(
                [], 0, stdout='{"files":{"hello.txt":"from-cli\\n"}}', stderr=""
            ),
        ):
            with patch.object(
                GitHubClient,
                "create_pull_request",
                return_value={"html_url": "https://github.com/o/r/pull/5", "number": 5},
            ):
                with patch.object(GitHubClient, "dispatch_workflow"):
                    rc = main(
                        [
                            "trigger-coder",
                            "--target-dir",
                            str(target),
                            "--factory-dir",
                            str(factory),
                        ]
                    )
    assert rc == 0
    assert (target / "hello.txt").is_file()
