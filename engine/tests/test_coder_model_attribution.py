"""Offline tests for coding callback modelUsed attribution."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import httpx
import pytest
import respx

from factory_engine.coders.base import CoderResult, format_coder_model_used
from factory_engine.coders.router import CoderRouter
from factory_engine.cursor.client import CURSOR_AGENTS_URL
from factory_engine.github.callback import CallbackPayload
from factory_engine.stages.code_fix import CodeFixError, run_code_fix
from factory_engine.stages.trigger_coder import CoderTriggerError, run_trigger_coder
from tests.conftest import factory_bot_comment


def test_format_coder_model_used() -> None:
    assert format_coder_model_used("cursor", "composer-2.5") == "cursor/composer-2.5"
    assert format_coder_model_used("gemini_cli", None) == "gemini_cli"
    assert format_coder_model_used("cursor", "cursor/composer-2.5") == "cursor/composer-2.5"
    assert format_coder_model_used(None, None) is None


def test_coder_router_stamps_model_on_result() -> None:
    raw: list[CoderResult] = []

    class _StubProvider:
        name = "cursor"
        model = "composer-2.5"
        prompt_style = "cloud_agent"

        def dispatch(self, task_context: dict[str, Any]) -> CoderResult:
            result = CoderResult(
                provider="cursor",
                agent_id="bc_stub",
                tracking_url="https://cursor.com/agents/bc_stub",
            )
            raw.append(result)
            return result

    router = CoderRouter(providers=[_StubProvider()])
    launch = router.dispatch({"model": "ignored"})
    assert launch.model == "composer-2.5"
    assert router.last_used_model == "composer-2.5"
    assert raw[0].model is None


def _trigger_workspace(tmp_path: Path) -> tuple[Path, Path]:
    target_dir = tmp_path / "target"
    target_dir.mkdir()
    (target_dir / ".agent-factory.yml").write_text(
        "archetype: backend-java\nplan_dir: docs/plans\n",
        encoding="utf-8",
    )
    plan_file = target_dir / "docs" / "plans" / "20261127-190000-add-tags.md"
    plan_file.parent.mkdir(parents=True)
    plan_file.write_text("# Plan\n", encoding="utf-8")

    factory_dir = tmp_path / "factory"
    (factory_dir / "skills").mkdir(parents=True)
    (factory_dir / "skills" / "backend-java.md").write_text("Java rules.", encoding="utf-8")
    (factory_dir / ".agent-factory" / "prompts").mkdir(parents=True)
    coder_prompt = factory_dir / ".agent-factory" / "prompts" / "coder.md"
    coder_prompt.write_text("Coder rules.", encoding="utf-8")
    return target_dir, factory_dir


def _code_fix_workspace(tmp_path: Path) -> tuple[Path, Path]:
    target_dir = tmp_path / "target"
    target_dir.mkdir(parents=True)
    (target_dir / ".agent-factory.yml").write_text(
        "archetype: fullstack-next\nprotected_paths:\n  - \".github/workflows/**\"\n",
        encoding="utf-8",
    )
    factory_dir = tmp_path / "factory"
    (factory_dir / "skills").mkdir(parents=True)
    (factory_dir / "skills" / "fullstack-next.md").write_text("TS rules.", encoding="utf-8")
    (factory_dir / ".agent-factory" / "prompts").mkdir(parents=True)
    (factory_dir / ".agent-factory" / "prompts" / "coder.md").write_text("Coder.", encoding="utf-8")
    return target_dir, factory_dir


def test_run_trigger_coder_running_callback_model_from_result_not_stale_router(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("FACTORY_CALLBACK_URL", raising=False)
    target_dir, factory_dir = _trigger_workspace(tmp_path)
    posted: list[dict[str, object]] = []

    def _capture(payload: CallbackPayload) -> None:
        posted.append(payload.model_dump(exclude_none=True))

    monkeypatch.setattr(
        "factory_engine.stages.trigger_coder.post_workflow_callback",
        _capture,
    )

    class _StubRouter(CoderRouter):
        def dispatch(self, task_context: dict[str, Any]) -> CoderResult:  # type: ignore[override]
            self.last_used_model = "stale-model"
            return CoderResult(
                provider="cursor",
                model="composer-2.5",
                agent_id="bc_1",
                run_id="run_1",
                tracking_url="https://cursor.com/agents/bc_1",
                branch_name="feature/20261127-190000-add-tags-cursor-feat",
            )

    run_trigger_coder(
        target_dir=target_dir,
        factory_dir=factory_dir,
        cursor_api_key="cur_key",
        repo="ankul01/task-manager",
        repo_url="https://github.com/ankul01/task-manager",
        merge_commit_sha="deadbeef1234",
        head_ref="plan/20261127-190000-add-tags",
        coder_router=_StubRouter(),
    )

    assert len(posted) == 1
    assert posted[0]["status"] == "RUNNING"
    assert posted[0]["modelUsed"] == "cursor/composer-2.5"


@respx.mock
def test_run_trigger_coder_two_task_wave_model_used_per_task(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("FACTORY_CALLBACK_URL", raising=False)
    target_dir = tmp_path / "target"
    target_dir.mkdir()
    (target_dir / ".agent-factory.yml").write_text("plan_dir: docs/plans\n", encoding="utf-8")
    plan_dir = target_dir / "docs" / "plans"
    plan_dir.mkdir(parents=True)
    plan_id = "20261128-120000-multi-model"
    (plan_dir / f"{plan_id}.md").write_text("# Multi\n", encoding="utf-8")
    (plan_dir / f"{plan_id}.plan.json").write_text(
        json.dumps(
            {
                "plan_id": plan_id,
                "slug": "multi-model",
                "requirement": "Two tasks",
                "tasks": [
                    {
                        "id": "task-a",
                        "title": "A",
                        "type": "api",
                        "description": "Task A",
                        "depends_on": [],
                        "owned_paths": ["src/a.ts"],
                        "skills": [],
                        "acceptance_criteria": ["ok"],
                    },
                    {
                        "id": "task-b",
                        "title": "B",
                        "type": "api",
                        "description": "Task B",
                        "depends_on": [],
                        "owned_paths": ["src/b.ts"],
                        "skills": [],
                        "acceptance_criteria": ["ok"],
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    factory_dir = tmp_path / "factory"
    (factory_dir / ".agent-factory" / "prompts").mkdir(parents=True)
    (factory_dir / ".agent-factory" / "prompts" / "coder.md").write_text("Coder.", encoding="utf-8")

    posted: list[dict[str, object]] = []

    def _capture(payload: CallbackPayload) -> None:
        posted.append(payload.model_dump(exclude_none=True))

    monkeypatch.setattr(
        "factory_engine.stages.trigger_coder.post_workflow_callback",
        _capture,
    )

    models = iter(["composer-2.5", "composer-2.5-fast"])

    class _WaveRouter(CoderRouter):
        def dispatch(self, task_context: dict[str, Any]) -> CoderResult:  # type: ignore[override]
            self.last_used_model = "stale-model"
            model = next(models)
            return CoderResult(
                provider="cursor",
                model=model,
                agent_id=f"bc_{model}",
                tracking_url=f"https://cursor.com/agents/bc_{model}",
                branch_name=f"feature/{plan_id}-cursor-wave",
            )

    run_trigger_coder(
        target_dir=target_dir,
        factory_dir=factory_dir,
        cursor_api_key="cur_key",
        repo="ankul01/agent-factory",
        repo_url="https://github.com/ankul01/agent-factory",
        merge_commit_sha="cafebabe",
        head_ref=f"plan/{plan_id}",
        max_parallel=2,
        coder_router=_WaveRouter(),
    )

    assert [p["modelUsed"] for p in posted] == [
        "cursor/composer-2.5",
        "cursor/composer-2.5-fast",
    ]


@respx.mock
def test_run_trigger_coder_legacy_use_router_false_includes_model_used(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("FACTORY_CALLBACK_URL", raising=False)
    target_dir, factory_dir = _trigger_workspace(tmp_path)
    posted: list[dict[str, object]] = []

    def _capture(payload: CallbackPayload) -> None:
        posted.append(payload.model_dump(exclude_none=True))

    monkeypatch.setattr(
        "factory_engine.stages.trigger_coder.post_workflow_callback",
        _capture,
    )

    respx.post(CURSOR_AGENTS_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "agent": {
                    "id": "bc_legacy",
                    "url": "https://cursor.com/agents/bc_legacy",
                    "target": {
                        "branchName": "feature/20261127-190000-add-tags-cursor-legacy"
                    },
                },
                "run": {"id": "run_legacy"},
            },
        )
    )

    run_trigger_coder(
        target_dir=target_dir,
        factory_dir=factory_dir,
        cursor_api_key="cur_key",
        repo="ankul01/task-manager",
        repo_url="https://github.com/ankul01/task-manager",
        merge_commit_sha="deadbeef1234",
        head_ref="plan/20261127-190000-add-tags",
        use_router=False,
        cursor_model="composer-2.5",
    )

    assert posted[0]["modelUsed"] == "cursor/composer-2.5"


def test_run_trigger_coder_failed_callback_omits_model_used(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("FACTORY_CALLBACK_URL", raising=False)
    target_dir, factory_dir = _trigger_workspace(tmp_path)
    posted: list[dict[str, object]] = []

    def _capture(payload: CallbackPayload) -> None:
        posted.append(payload.model_dump(exclude_none=True))

    monkeypatch.setattr(
        "factory_engine.stages.trigger_coder.post_workflow_callback",
        _capture,
    )

    class _FailRouter(CoderRouter):
        def dispatch(self, task_context: dict[str, Any]) -> CoderResult:  # type: ignore[override]
            raise RuntimeError("dispatch failed")

    with pytest.raises(CoderTriggerError):
        run_trigger_coder(
            target_dir=target_dir,
            factory_dir=factory_dir,
            cursor_api_key="cur_key",
            repo="ankul01/task-manager",
            repo_url="https://github.com/ankul01/task-manager",
            merge_commit_sha="deadbeef1234",
            head_ref="plan/20261127-190000-add-tags",
            coder_router=_FailRouter(),
        )

    assert posted[0]["status"] == "FAILED"
    assert "modelUsed" not in posted[0]


def test_run_code_fix_running_callback_model_used(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("FACTORY_CALLBACK_URL", raising=False)
    target_dir, factory_dir = _code_fix_workspace(tmp_path)
    posted: list[dict[str, object]] = []

    def _capture(payload: CallbackPayload) -> None:
        posted.append(payload.model_dump(exclude_none=True))

    monkeypatch.setattr(
        "factory_engine.stages.code_fix.post_workflow_callback",
        _capture,
    )

    gh = MagicMock()
    gh.repo = "ankul01/agent-factory"
    gh.list_pr_comments.return_value = []
    gh.comment_on_pr.return_value = {"html_url": "https://github.com/x/pull/1#issuecomment-1"}

    class _FixRouter(CoderRouter):
        def dispatch(self, task_context: dict[str, Any]) -> CoderResult:  # type: ignore[override]
            return CoderResult(
                provider="cursor",
                model="composer-2.5",
                agent_id="bc_fix",
                tracking_url="https://cursor.com/agents/bc_fix",
            )

    run_code_fix(
        target_dir=target_dir,
        factory_dir=factory_dir,
        cursor_api_key="cur_key",
        repo="ankul01/agent-factory",
        pr_number=8,
        head_ref="feat/add-auth",
        trigger_source="manual",
        feedback="/fix tests",
        github_client=gh,
        coder_router=_FixRouter(),
    )

    assert posted[-1]["status"] == "RUNNING"
    assert posted[-1]["modelUsed"] == "cursor/composer-2.5"


def test_run_code_fix_gemini_cli_provider_only_model_used(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("FACTORY_CALLBACK_URL", raising=False)
    target_dir, factory_dir = _code_fix_workspace(tmp_path)
    posted: list[dict[str, object]] = []

    def _capture(payload: CallbackPayload) -> None:
        posted.append(payload.model_dump(exclude_none=True))

    monkeypatch.setattr(
        "factory_engine.stages.code_fix.post_workflow_callback",
        _capture,
    )

    gh = MagicMock()
    gh.repo = "ankul01/agent-factory"
    gh.list_pr_comments.return_value = []
    gh.comment_on_pr.return_value = {"html_url": "https://github.com/x/pull/1#issuecomment-1"}

    class _GeminiRouter(CoderRouter):
        def dispatch(self, task_context: dict[str, Any]) -> CoderResult:  # type: ignore[override]
            self.last_used_model = None
            return CoderResult(
                provider="gemini_cli",
                model=None,
                agent_id=None,
                tracking_url="https://github.com/ankul01/agent-factory/pull/8",
            )

    run_code_fix(
        target_dir=target_dir,
        factory_dir=factory_dir,
        cursor_api_key="cur_key",
        repo="ankul01/agent-factory",
        pr_number=8,
        head_ref="feat/add-auth",
        trigger_source="manual",
        feedback="/fix tests",
        github_client=gh,
        coder_router=_GeminiRouter(),
    )

    assert posted[-1]["modelUsed"] == "gemini_cli"


def test_run_code_fix_failed_callback_omits_model_used(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("FACTORY_CALLBACK_URL", raising=False)
    target_dir, factory_dir = _code_fix_workspace(tmp_path)
    posted: list[dict[str, object]] = []

    def _capture(payload: CallbackPayload) -> None:
        posted.append(payload.model_dump(exclude_none=True))

    monkeypatch.setattr(
        "factory_engine.stages.code_fix.post_workflow_callback",
        _capture,
    )

    gh = MagicMock()
    gh.repo = "ankul01/agent-factory"
    gh.list_pr_comments.return_value = []

    class _FailRouter(CoderRouter):
        def dispatch(self, task_context: dict[str, Any]) -> CoderResult:  # type: ignore[override]
            raise RuntimeError("fix dispatch failed")

    with pytest.raises(CodeFixError):
        run_code_fix(
            target_dir=target_dir,
            factory_dir=factory_dir,
            cursor_api_key="cur_key",
            repo="ankul01/agent-factory",
            pr_number=8,
            head_ref="feat/add-auth",
            trigger_source="manual",
            feedback="/fix tests",
            github_client=gh,
            coder_router=_FailRouter(),
        )

    assert posted[-1]["status"] == "FAILED"
    assert "modelUsed" not in posted[-1]


def test_run_code_fix_needs_human_omits_model_used(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("FACTORY_CALLBACK_URL", raising=False)
    target_dir, factory_dir = _code_fix_workspace(tmp_path)
    posted: list[dict[str, object]] = []

    def _capture(payload: CallbackPayload) -> None:
        posted.append(payload.model_dump(exclude_none=True))

    monkeypatch.setattr(
        "factory_engine.stages.code_fix.post_workflow_callback",
        _capture,
    )

    gh = MagicMock()
    gh.repo = "ankul01/agent-factory"
    gh.list_pr_comments.return_value = [
        factory_bot_comment("<!-- factory-autofix-attempt: 1 -->"),
        factory_bot_comment("<!-- factory-autofix-attempt: 2 -->"),
    ]
    gh.comment_on_pr.return_value = {"html_url": "https://github.com/x/pull/1#issuecomment-1"}

    dispatch_called = False

    class _ShouldNotRunRouter(CoderRouter):
        def dispatch(self, task_context: dict[str, Any]) -> CoderResult:  # type: ignore[override]
            nonlocal dispatch_called
            dispatch_called = True
            return CoderResult(provider="cursor", model="x")

    run_code_fix(
        target_dir=target_dir,
        factory_dir=factory_dir,
        cursor_api_key="cur_key",
        repo="ankul01/agent-factory",
        pr_number=8,
        head_ref="feat/add-auth",
        trigger_source="auto",
        feedback="build failed",
        max_retries=2,
        github_client=gh,
        coder_router=_ShouldNotRunRouter(),
    )

    assert dispatch_called is False
    assert posted[-1]["status"] == "NEEDS_HUMAN"
    assert "modelUsed" not in posted[-1]