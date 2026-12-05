"""Offline unit tests for factory_engine.stages.code_fix and pr_review needs_fix."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock

import httpx
import pytest
import respx

from factory_engine.coders.base import CoderResult
from factory_engine.coders.cursor import CursorCloudCoder
from factory_engine.coders.router import CoderRouter
from factory_engine.cursor.client import CURSOR_AGENTS_URL
from factory_engine.github.api import GitHubClient
from factory_engine.llm import LLMClient, LLMProfilesConfig, RouteConfig
from factory_engine.llm.models import ProfileRoutes
from factory_engine.config import FactoryConfig
from factory_engine.stages.code_fix import (
    CodeFixError,
    build_code_fix_prompt,
    count_autofix_attempts,
    extract_fix_feedback,
    run_code_fix,
)
from factory_engine.stages.pr_review import MAX_DIFF_CHARS, run_pr_review


def _setup_workspace(tmp_path: Path) -> tuple[Path, Path]:
    target_dir = tmp_path / "target"
    target_dir.mkdir(parents=True, exist_ok=True)
    (target_dir / ".agent-factory.yml").write_text(
        "archetype: fullstack-next\n"
        "test_command: \"npx tsc --noEmit && npm run build\"\n"
        "protected_paths:\n"
        "  - \".github/workflows/**\"\n"
        "  - \"src/proxy.ts\"\n",
        encoding="utf-8",
    )
    factory_dir = tmp_path / "factory"
    (factory_dir / "skills").mkdir(parents=True, exist_ok=True)
    (factory_dir / "skills" / "fullstack-next.md").write_text(
        "Use strict TypeScript.", encoding="utf-8"
    )
    (factory_dir / ".agent-factory" / "prompts").mkdir(parents=True, exist_ok=True)
    (factory_dir / ".agent-factory" / "prompts" / "coder.md").write_text(
        "Staff engineer rules.", encoding="utf-8"
    )
    return target_dir, factory_dir


def test_count_autofix_attempts() -> None:
    comments = [
        {"body": "Looks good overall"},
        {"body": "<!-- factory-autofix-attempt: 1 -->\nAttempt 1"},
        {"body": "<!-- factory-autofix-attempt: 2 -->\nAttempt 2"},
    ]
    assert count_autofix_attempts(comments) == 2
    assert count_autofix_attempts([]) == 0


def test_extract_fix_feedback_case_insensitive() -> None:
    assert extract_fix_feedback("  /fix update tests") == "update tests"
    assert extract_fix_feedback("/Fix\r\nFix the orphaned label") == "Fix the orphaned label"
    assert extract_fix_feedback("/FIX   handle null check") == "handle null check"
    assert extract_fix_feedback("  /Fix  ").startswith("Address the blocking review findings")
    assert extract_fix_feedback("/fixed-path should stay") == "/fixed-path should stay"


@respx.mock
def test_auto_fix_dispatches_cursor_and_posts_marker(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    callback_url = "https://factory.example.com/api/callbacks/workflow"
    monkeypatch.setenv("FACTORY_CALLBACK_URL", callback_url)
    monkeypatch.setenv("ORCHESTRATOR_CALLBACK_SECRET", "cb-secret")
    monkeypatch.setenv("CURSOR_API_KEY", "cur_secret_key")

    target_dir, factory_dir = _setup_workspace(tmp_path)
    gh = MagicMock()
    gh.repo = "ankul01/agent-factory"
    gh.list_pr_comments.return_value = []
    gh.comment_on_pr.return_value = {
        "html_url": "https://github.com/ankul01/agent-factory/pull/8#issuecomment-101"
    }

    cursor_route = respx.post(CURSOR_AGENTS_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "agent": {"id": "bc_fix_1", "url": "https://cursor.com/agents/bc_fix_1"},
                "run": {"id": "run_fix_1"},
            },
        )
    )
    cb_route = respx.post(callback_url).mock(
        return_value=httpx.Response(200, json={"ok": True})
    )

    result = run_code_fix(
        target_dir=target_dir,
        factory_dir=factory_dir,
        cursor_api_key="cur_secret_key",
        repo="ankul01/agent-factory",
        pr_number=8,
        head_ref="feat/20261128-120000-add-auth",
        trigger_source="auto",
        feedback="[P0] Missing HMAC check",
        max_retries=2,
        cursor_model="claude-4-sonnet",
        run_url="https://github.com/ankul01/agent-factory/actions/runs/555",
        gh_run_id="555",
        github_client=gh,
    )

    assert result.dispatched is True
    assert result.limit_reached is False
    assert result.attempt_number == 1
    assert result.cursor_agent_id == "bc_fix_1"
    assert cursor_route.call_count == 1

    payload = json.loads(cursor_route.calls[0].request.content.decode("utf-8"))
    assert payload["repos"] == [
        {
            "url": "https://github.com/ankul01/agent-factory",
            "prUrl": "https://github.com/ankul01/agent-factory/pull/8",
        }
    ]
    assert "prUrl" not in payload
    assert payload["workOnCurrentBranch"] is True
    assert payload["autoCreatePR"] is False
    assert payload["model"] == {"id": "claude-4-sonnet"}
    assert "Missing HMAC check" in payload["prompt"]["text"]
    assert "src/proxy.ts" in payload["prompt"]["text"]
    assert "Use strict TypeScript." in payload["prompt"]["text"]

    posted_comment = gh.comment_on_pr.call_args[0][1]
    assert "<!-- factory-autofix-attempt: 1 -->" in posted_comment
    assert "Provider: cursor" in posted_comment
    assert "https://cursor.com/agents/bc_fix_1" in posted_comment

    assert cb_route.call_count == 1
    cb_payload = json.loads(cb_route.calls[0].request.content.decode("utf-8"))
    assert cb_payload["status"] == "RUNNING"
    assert cb_payload["slug"] == "add-auth"
    assert cb_payload["prNumber"] == 8
    assert cb_payload["cursorTrackingUrl"] == "https://cursor.com/agents/bc_fix_1"


@respx.mock
def test_auto_fix_stops_at_max_retries_and_escalates(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    callback_url = "https://factory.example.com/api/callbacks/workflow"
    monkeypatch.setenv("FACTORY_CALLBACK_URL", callback_url)
    monkeypatch.setenv("ORCHESTRATOR_CALLBACK_SECRET", "cb-secret")

    target_dir, factory_dir = _setup_workspace(tmp_path)
    gh = MagicMock()
    gh.repo = "ankul01/agent-factory"
    gh.list_pr_comments.return_value = [
        {"body": "<!-- factory-autofix-attempt: 1 -->"},
        {"body": "<!-- factory-autofix-attempt: 2 -->"},
    ]
    gh.comment_on_pr.return_value = {
        "html_url": "https://github.com/ankul01/agent-factory/pull/8#issuecomment-202"
    }

    cursor_route = respx.post(CURSOR_AGENTS_URL).mock(
        return_value=httpx.Response(200, json={"agent": {"id": "should_not_run"}})
    )
    cb_route = respx.post(callback_url).mock(
        return_value=httpx.Response(200, json={"ok": True})
    )

    result = run_code_fix(
        target_dir=target_dir,
        factory_dir=factory_dir,
        cursor_api_key="cur_secret_key",
        repo="ankul01/agent-factory",
        pr_number=8,
        head_ref="feat/add-auth",
        trigger_source="auto",
        feedback="TypeScript build failed",
        max_retries=2,
        github_client=gh,
    )

    assert result.dispatched is False
    assert result.limit_reached is True
    assert result.attempt_number == 2
    assert cursor_route.call_count == 0

    posted_comment = gh.comment_on_pr.call_args[0][1]
    assert "Human Review Required" in posted_comment
    assert "TypeScript build failed" in posted_comment

    assert cb_route.call_count == 1
    cb_payload = json.loads(cb_route.calls[0].request.content.decode("utf-8"))
    assert cb_payload["status"] == "NEEDS_HUMAN"
    assert cb_payload["prNumber"] == 8


@respx.mock
def test_manual_fix_dispatches_even_after_max_auto_retries(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("FACTORY_CALLBACK_URL", raising=False)
    monkeypatch.delenv("ORCHESTRATOR_URL", raising=False)
    monkeypatch.setenv("CURSOR_API_KEY", "cur_secret_key")

    target_dir, factory_dir = _setup_workspace(tmp_path)
    gh = MagicMock()
    gh.repo = "ankul01/agent-factory"
    gh.list_pr_comments.return_value = [
        {"body": "<!-- factory-autofix-attempt: 1 -->"},
        {"body": "<!-- factory-autofix-attempt: 2 -->"},
    ]
    gh.comment_on_pr.return_value = {
        "html_url": "https://github.com/ankul01/agent-factory/pull/8#issuecomment-303"
    }

    cursor_route = respx.post(CURSOR_AGENTS_URL).mock(
        return_value=httpx.Response(
            200,
            json={"agent": {"id": "bc_manual_1", "url": "https://cursor.com/agents/bc_manual_1"}},
        )
    )

    result = run_code_fix(
        target_dir=target_dir,
        factory_dir=factory_dir,
        cursor_api_key="cur_secret_key",
        repo="ankul01/agent-factory",
        pr_number=8,
        head_ref="feat/add-auth",
        trigger_source="manual",
        feedback="/fix please add unit tests for proxy",
        max_retries=2,
        github_client=gh,
    )

    assert result.dispatched is True
    assert result.limit_reached is False
    assert cursor_route.call_count == 1
    payload = json.loads(cursor_route.calls[0].request.content.decode("utf-8"))
    assert "please add unit tests for proxy" in payload["prompt"]["text"]
    posted_comment = gh.comment_on_pr.call_args[0][1]
    assert posted_comment.startswith("Provider: cursor")
    assert "Manual `/fix` Dispatched" in posted_comment
    assert "factory-autofix-attempt" not in posted_comment


@respx.mock
def test_code_fix_scrubs_secret_and_supports_dry_run(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("FACTORY_CALLBACK_URL", raising=False)
    monkeypatch.delenv("ORCHESTRATOR_URL", raising=False)

    target_dir, factory_dir = _setup_workspace(tmp_path)
    dry = run_code_fix(
        target_dir=target_dir,
        factory_dir=factory_dir,
        cursor_api_key="",
        repo="ankul01/agent-factory",
        pr_number=8,
        head_ref="feat/add-auth",
        trigger_source="manual",
        feedback="/fix check",
        dry_run=True,
    )
    assert dry.dispatched is False
    assert dry.cursor_agent_id is None

    gh = MagicMock()
    gh.repo = "ankul01/agent-factory"
    gh.list_pr_comments.return_value = []
    secret_key = "cur_top_secret_token_value"
    respx.post(CURSOR_AGENTS_URL).mock(
        return_value=httpx.Response(500, text=f"Upstream error with {secret_key}")
    )

    from factory_engine.coders.cursor import CursorCloudCoder

    fail_router = CoderRouter(providers=[CursorCloudCoder()])

    with pytest.raises(CodeFixError) as exc_info:
        run_code_fix(
            target_dir=target_dir,
            factory_dir=factory_dir,
            cursor_api_key=secret_key,
            repo="ankul01/agent-factory",
            pr_number=8,
            head_ref="feat/add-auth",
            trigger_source="auto",
            feedback="CI failed",
            github_client=gh,
            coder_router=fail_router,
        )

    assert secret_key not in str(exc_info.value)
    assert "[REDACTED]" in str(exc_info.value)


@respx.mock
def test_pr_review_needs_fix_flags_and_summary_out(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.delenv("FACTORY_CALLBACK_URL", raising=False)
    monkeypatch.delenv("ORCHESTRATOR_URL", raising=False)

    route = RouteConfig(
        name="gemini-reviewer",
        adapter="gemini",
        base_url="https://generativelanguage.googleapis.com/v1beta",
        model="gemini-4-hydrogen",
        api_key_env="GEMINI_API_KEY",
        retries=0,
    )
    llm = LLMClient(
        config=LLMProfilesConfig(
            global_timeout_sec=60.0,
            profiles={"reviewer": ProfileRoutes(routes=[route])},
        )
    )

    gh = MagicMock()
    gh.repo = "ankul01/agent-factory"
    gh.get_pr_diff.return_value = "a" * (MAX_DIFF_CHARS + 100)
    gh.get_pull_request.return_value = {"body": ""}
    gh.comment_on_pr.return_value = {"html_url": "https://github.com/org/repo/pull/1#c1"}

    respx.post(
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-4-hydrogen:generateContent"
    ).mock(
        return_value=httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": "- **Verdict:** `APPROVED`"}]}}]},
        )
    )

    summary_file = tmp_path / "summary.md"
    truncated_res = run_pr_review(
        target_dir=tmp_path,
        factory_dir=tmp_path,
        pr_number=1,
        test_status="PASSED",
        github_client=gh,
        llm_client=llm,
        summary_out=summary_file,
    )
    assert truncated_res.verdict == "PENDING"
    assert truncated_res.needs_fix is False
    assert not summary_file.exists()

    gh.get_pr_diff.return_value = "diff --git a/a.ts b/a.ts\n+const x = 1;"
    failed_res = run_pr_review(
        target_dir=tmp_path,
        factory_dir=tmp_path,
        pr_number=1,
        test_status="FAILED",
        github_client=gh,
        llm_client=llm,
        summary_out=summary_file,
    )
    assert failed_res.needs_fix is True
    assert summary_file.is_file()
    assert "Test Status: FAILED" in summary_file.read_text(encoding="utf-8")

    with pytest.raises(ValueError, match="summary_out must be inside target_dir"):
        run_pr_review(
            target_dir=tmp_path,
            factory_dir=tmp_path,
            pr_number=1,
            test_status="FAILED",
            github_client=gh,
            llm_client=llm,
            summary_out=Path("../outside-summary.md"),
        )


@respx.mock
def test_github_client_list_pr_comments_paginates() -> None:
    gh = GitHubClient(repo="ankul01/agent-factory", token="ghp_test")
    page1_url = "https://api.github.com/repos/ankul01/agent-factory/issues/8/comments?per_page=100&page=1"
    page2_url = "https://api.github.com/repos/ankul01/agent-factory/issues/8/comments?per_page=100&page=2"

    route1 = respx.get(page1_url).mock(
        return_value=httpx.Response(
            200,
            json=[{"id": 1, "body": "First comment"}],
            headers={"Link": f'<{page2_url}>; rel="next"'},
        )
    )
    route2 = respx.get(page2_url).mock(
        return_value=httpx.Response(
            200,
            json=[{"id": 2, "body": "<!-- factory-autofix-attempt: 1 -->"}],
        )
    )

    comments = gh.list_pr_comments(8, per_page=100)
    assert route1.call_count == 1
    assert route2.call_count == 1
    assert [c["id"] for c in comments] == [1, 2]
    assert count_autofix_attempts(comments) == 1


@respx.mock
def test_code_fix_task_context_cli_timeouts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from factory_engine.stages.code_fix import CODER_CLI_TIMEOUT_SEC_FIX

    monkeypatch.delenv("FACTORY_CALLBACK_URL", raising=False)
    target_dir, factory_dir = _setup_workspace(tmp_path)
    gh = MagicMock()
    gh.repo = "ankul01/agent-factory"
    gh.list_pr_comments.return_value = []
    gh.comment_on_pr.return_value = {"html_url": "https://example.com/c"}

    seen: dict[str, object] = {}

    class _Cap(CoderRouter):
        def dispatch(self, task_context: dict) -> CoderResult:  # type: ignore[override]
            seen["cli_timeout_sec"] = task_context.get("cli_timeout_sec")
            seen["gemini_cli_timeout_sec"] = task_context.get("gemini_cli_timeout_sec")
            seen["prompt_local_cli"] = task_context.get("prompt_local_cli")
            return CoderResult(provider="cursor", agent_id="a", run_id="r", tracking_url="https://t")

    respx.post(CURSOR_AGENTS_URL).mock(
        return_value=httpx.Response(
            200,
            json={"agent": {"id": "a", "url": "https://t"}, "run": {"id": "r"}},
        )
    )

    run_code_fix(
        target_dir=target_dir,
        factory_dir=factory_dir,
        cursor_api_key="key",
        repo="ankul01/agent-factory",
        pr_number=8,
        head_ref="feat/x",
        trigger_source="manual",
        feedback="/fix",
        github_client=gh,
        coder_router=_Cap(),
    )
    assert seen["cli_timeout_sec"] == CODER_CLI_TIMEOUT_SEC_FIX == 540
    assert seen["gemini_cli_timeout_sec"] == 540
    assert isinstance(seen["prompt_local_cli"], str)


@respx.mock
def test_code_fix_falls_back_to_gemini_on_cursor_400(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("FACTORY_CALLBACK_URL", raising=False)
    monkeypatch.setenv("CURSOR_API_KEY", "cur_secret_key")

    target_dir, factory_dir = _setup_workspace(tmp_path)
    gh = MagicMock()
    gh.repo = "ankul01/agent-factory"
    gh.list_pr_comments.return_value = []
    gh.comment_on_pr.return_value = {
        "html_url": "https://github.com/ankul01/agent-factory/pull/8#issuecomment-404"
    }

    respx.post(CURSOR_AGENTS_URL).mock(return_value=httpx.Response(400, text="concurrency"))

    gemini_result = CoderResult(
        provider="gemini_cli",
        tracking_url="https://github.com/ankul01/agent-factory/pull/8",
        branch_name="feat/add-auth",
    )

    class _StubGemini:
        name = "gemini_cli"

        def dispatch(self, ctx: dict) -> CoderResult:
            assert ctx.get("mode") == "fix"
            assert ctx.get("pr_head_ref") == "feat/add-auth"
            return gemini_result

    router = CoderRouter(providers=[CursorCloudCoder(), _StubGemini()])

    result = run_code_fix(
        target_dir=target_dir,
        factory_dir=factory_dir,
        cursor_api_key="cur_secret_key",
        repo="ankul01/agent-factory",
        pr_number=8,
        head_ref="feat/add-auth",
        trigger_source="manual",
        feedback="/fix lint failures",
        github_client=gh,
        coder_router=router,
    )

    assert result.dispatched is True
    posted_comment = gh.comment_on_pr.call_args[0][1]
    assert posted_comment.startswith("Provider: gemini_cli (")
    assert "(fallback from cursor)" in posted_comment.split("\n", maxsplit=1)[0]
