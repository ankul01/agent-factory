"""Offline unit tests for factory_engine.stages.pr_review."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from unittest.mock import MagicMock

import httpx
import pytest
import respx

from factory_engine.llm import LLMClient, LLMProfilesConfig, RouteConfig
from factory_engine.llm.models import ProfileRoutes
from factory_engine.planning.dag import PlanManifest, PlanTask
from factory_engine.prompts.loader import load_skill
from factory_engine.stages.pr_review import (
    MAX_DIFF_CHARS,
    _file_matches_owned_path,
    _git_ref_candidates,
    _load_plan_owned_paths_from_sidecar,
    _normalize_test_status,
    extract_changed_files_from_diff,
    extract_plan_reference,
    extract_review_metrics,
    find_out_of_scope_files,
    find_protected_path_violations,
    format_review_comment,
    resolve_plan_owned_paths_for_review,
    run_pr_review,
    strip_lockfile_diffs,
    truncate_diff,
)


def _init_git_repo(repo: Path) -> None:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "test",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "test",
        "GIT_COMMITTER_EMAIL": "test@example.com",
    }
    subprocess.run(["git", "init", "-b", "main"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True, capture_output=True, env=env)
    subprocess.run(
        ["git", "commit", "-m", "base"],
        cwd=repo,
        check=True,
        capture_output=True,
        env=env,
    )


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


def test_normalize_test_status() -> None:
    assert _normalize_test_status("PASSED") == "PASSED"
    assert _normalize_test_status("success") == "PASSED"
    assert _normalize_test_status("FAILED") == "FAILED"
    assert _normalize_test_status("failure") == "FAILED"
    assert _normalize_test_status("skipped") == "PENDING"
    assert _normalize_test_status(None) == "PASSED"


def test_truncate_diff() -> None:
    short = "diff --git a/a.py b/a.py\n+hello"
    assert truncate_diff(short) == short

    long_diff = "x" * (MAX_DIFF_CHARS + 50)
    truncated = truncate_diff(long_diff)
    assert len(truncated) < len(long_diff)
    assert truncated.endswith("... [DIFF TRUNCATED]")


def test_strip_lockfile_diffs_and_build_prompts(tmp_path: Path) -> None:
    from factory_engine.config import FactoryConfig
    from factory_engine.stages.pr_review import build_review_prompts

    diff = (
        "diff --git a/src/app.py b/src/app.py\n"
        "+print('hello')\n"
        "diff --git a/package-lock.json b/package-lock.json\n"
        "+{\"lockfileVersion\": 3}\n"
        "diff --git a/engine/uv.lock b/engine/uv.lock\n"
        "+version = 1\n"
        "diff --git a/web/pnpm-lock.yaml b/web/pnpm-lock.yaml\n"
        "+lockfileVersion: '9.0'\n"
        "diff --git a/yarn.lock b/yarn.lock\n"
        "+# yarn lockfile v1\n"
        "diff --git a/README.md b/README.md\n"
        "+Updated docs\n"
    )
    cleaned = strip_lockfile_diffs(diff)
    assert "src/app.py" in cleaned
    assert "README.md" in cleaned
    for lockfile in ("package-lock.json", "uv.lock", "pnpm-lock.yaml", "yarn.lock"):
        assert lockfile not in cleaned

    _, user_prompt = build_review_prompts(
        diff_text=diff,
        plan_context="No plan",
        config=FactoryConfig(),
        factory_dir=tmp_path,
    )
    assert "src/app.py" in user_prompt
    assert "README.md" in user_prompt
    for lockfile in ("package-lock.json", "uv.lock", "pnpm-lock.yaml", "yarn.lock"):
        assert lockfile not in user_prompt


def test_extract_plan_reference(tmp_path: Path) -> None:
    plan_file = tmp_path / "docs" / "plans" / "20261127-add-auth.md"
    plan_file.parent.mkdir(parents=True)
    plan_file.write_text("# Plan\nImplement auth.", encoding="utf-8")

    rel, ctx = extract_plan_reference(
        "Implements `docs/plans/20261127-add-auth.md`",
        tmp_path,
    )
    assert rel == "docs/plans/20261127-add-auth.md"
    assert "Implement auth." in ctx

    rel_missing, ctx_missing = extract_plan_reference(
        "Implements `docs/plans/nonexistent.md`",
        tmp_path,
    )
    assert rel_missing is None
    assert ctx_missing == "No approved plan file referenced in PR body."


def test_extract_review_metrics_and_comment_formatting() -> None:
    body = (
        "## Automated Code Review Summary\n"
        "- **Approved Plan Checked:** None referenced\n"
        "- **Verdict:** `CHANGES_REQUESTED`\n\n"
        "### Blocking Issues (Must Fix Before Merge)\n"
        "- [P0] Null pointer in TaskController\n"
        "- [P1] Missing index on user_id\n"
        "- [p1] Minor naming issue\n"
    )
    formatted = format_review_comment(
        review_text=body,
        model="gemini-4-hydrogen",
        route_name="gemini-reviewer",
        run_url="https://github.com/org/repo/actions/runs/123",
    )
    assert "*Model: `gemini-4-hydrogen` · Route: `gemini-reviewer`" in formatted
    assert "[Workflow Run](https://github.com/org/repo/actions/runs/123)" in formatted

    metrics = extract_review_metrics(formatted)
    assert metrics.verdict == "CHANGES_REQUESTED"
    assert metrics.p0_count == 1
    assert metrics.p1_count == 2


def test_format_review_comment_fallback_notice() -> None:
    notice_passed = format_review_comment(
        review_text=None,
        model=None,
        route_name=None,
        run_url="https://github.com/org/repo/actions/runs/99",
        test_status="PASSED",
    )
    assert "## Automated Code Review Notice" in notice_passed
    assert "All automated test suites passed." in notice_passed

    notice_failed = format_review_comment(
        review_text="",
        model=None,
        route_name=None,
        run_url="https://github.com/org/repo/actions/runs/99",
        test_status="FAILED",
    )
    assert "Automated test suite status: `FAILED`." in notice_failed


@respx.mock
def test_run_pr_review_posts_comment_and_extracts_verdict(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.delenv("FACTORY_CALLBACK_URL", raising=False)
    monkeypatch.delenv("ORCHESTRATOR_URL", raising=False)

    (tmp_path / "skills").mkdir()
    (tmp_path / "skills" / "general.md").write_text("Follow clean code.", encoding="utf-8")

    gh = MagicMock()
    gh.repo = "ankul01/task-manager"
    gh.get_pr_diff.return_value = "diff --git a/Main.java b/Main.java\n+class Main {}"
    gh.get_pull_request.return_value = {"body": ""}
    gh.comment_on_pr.return_value = {
        "html_url": "https://github.com/ankul01/task-manager/pull/5#issuecomment-1"
    }

    review_md = (
        "## Automated Code Review Summary\n"
        "- **Approved Plan Checked:** None referenced\n"
        "- **Verdict:** `APPROVED`\n"
    )
    respx.post(
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-4-hydrogen:generateContent"
    ).mock(
        return_value=httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": review_md}]}}]},
        )
    )

    result = run_pr_review(
        target_dir=tmp_path,
        factory_dir=tmp_path,
        pr_number=5,
        pr_body="",
        run_url="https://github.com/ankul01/task-manager/actions/runs/10",
        test_status="PASSED",
        github_client=gh,
        llm_client=_reviewer_client(),
    )

    assert result.has_diff is True
    assert result.verdict == "APPROVED"
    assert result.p0_count == 0
    assert result.p1_count == 0
    assert result.model_used == "gemini-4-hydrogen"
    assert result.comment_url == "https://github.com/ankul01/task-manager/pull/5#issuecomment-1"
    gh.comment_on_pr.assert_called_once()


def test_run_pr_review_skips_empty_diff(tmp_path: Path) -> None:
    gh = MagicMock()
    gh.repo = "ankul01/task-manager"
    gh.get_pr_diff.return_value = "   \n"

    result = run_pr_review(
        target_dir=tmp_path,
        factory_dir=tmp_path,
        pr_number=7,
        github_client=gh,
        llm_client=_reviewer_client(),
    )

    assert result.has_diff is False
    assert result.comment_body == ""
    gh.comment_on_pr.assert_not_called()


def test_extract_review_metrics_prioritizes_explicit_verdict_line() -> None:
    body = (
        "## Automated Code Review Summary\n"
        "- **Verdict:** `APPROVED`\n\n"
        "### Minor Feedback & Suggestions (Optional / Non-Blocking)\n"
        "- Note: previously this would have been CHANGES_REQUESTED, but now fixed.\n"
    )
    metrics = extract_review_metrics(body)
    assert metrics.verdict == "APPROVED"


@respx.mock
def test_send_review_callback_payload(monkeypatch: pytest.MonkeyPatch) -> None:
    import json

    from factory_engine.stages.pr_review import ReviewMetrics, _send_review_callback

    callback_url = "https://factory.example.com/api/callbacks/workflow"
    monkeypatch.setenv("FACTORY_CALLBACK_URL", callback_url)
    monkeypatch.setenv("ORCHESTRATOR_CALLBACK_SECRET", "test-secret")

    route = respx.post(callback_url).mock(
        return_value=httpx.Response(200, json={"ok": True, "status": "IN_REVIEW"})
    )

    gh = MagicMock()
    gh.repo = "ankul01/task-manager"

    _send_review_callback(
        gh=gh,
        pr_number=42,
        run_url="https://github.com/ankul01/task-manager/actions/runs/777",
        test_status="PASSED",
        metrics=ReviewMetrics(verdict="CHANGES_REQUESTED", p0_count=1, p1_count=2),
        model_used="gemini-4-hydrogen",
        comment_url="https://github.com/ankul01/task-manager/pull/42#issuecomment-99",
        head_ref="feat/add-auth",
        gh_run_id="777",
    )

    assert route.call_count == 1
    sent = json.loads(route.calls[0].request.content.decode("utf-8"))
    assert sent["prNumber"] == 42
    assert sent["verdict"] == "CHANGES_REQUESTED"
    assert sent["testStatus"] == "PASSED"
    assert sent["p0Count"] == 1
    assert sent["p1Count"] == 2
    assert sent["ghRunId"] == "777"
    assert sent["slug"] == "add-auth"


@respx.mock
def test_send_review_callback_strips_plan_timestamp(monkeypatch: pytest.MonkeyPatch) -> None:
    import json

    from factory_engine.stages.pr_review import ReviewMetrics, _send_review_callback

    callback_url = "https://factory.example.com/api/callbacks/workflow"
    monkeypatch.setenv("FACTORY_CALLBACK_URL", callback_url)
    monkeypatch.setenv("ORCHESTRATOR_CALLBACK_SECRET", "test-secret")

    route = respx.post(callback_url).mock(
        return_value=httpx.Response(200, json={"ok": True})
    )

    gh = MagicMock()
    gh.repo = "ankul01/task-manager"

    _send_review_callback(
        gh=gh,
        pr_number=43,
        run_url="https://github.com/ankul01/task-manager/actions/runs/778",
        test_status="PASSED",
        metrics=ReviewMetrics(verdict="APPROVED", p0_count=0, p1_count=0),
        model_used="gemini-4-hydrogen",
        comment_url="https://github.com/ankul01/task-manager/pull/43#issuecomment-1",
        head_ref="feat/20261127-190000-add-tags",
        gh_run_id="778",
    )

    sent = json.loads(route.calls[0].request.content.decode("utf-8"))
    assert sent["slug"] == "add-tags"


@respx.mock
def test_run_pr_review_downgrades_approved_when_diff_truncated(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.delenv("FACTORY_CALLBACK_URL", raising=False)
    monkeypatch.delenv("ORCHESTRATOR_URL", raising=False)

    gh = MagicMock()
    gh.repo = "ankul01/task-manager"
    gh.get_pr_diff.return_value = "a" * (MAX_DIFF_CHARS + 500)
    gh.get_pull_request.return_value = {"body": ""}
    gh.comment_on_pr.return_value = {
        "html_url": "https://github.com/ankul01/task-manager/pull/99#issuecomment-1"
    }

    respx.post(
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-4-hydrogen:generateContent"
    ).mock(
        return_value=httpx.Response(
            200,
            json={
                "candidates": [
                    {"content": {"parts": [{"text": "- **Verdict:** `APPROVED`"}]}}
                ]
            },
        )
    )

    result = run_pr_review(
        target_dir=tmp_path,
        factory_dir=tmp_path,
        pr_number=99,
        github_client=gh,
        llm_client=_reviewer_client(),
    )

    assert result.verdict == "PENDING"
    assert "truncated" in result.comment_body.lower()
    assert "downgraded to `PENDING`" in result.comment_body


def test_extract_changed_files_and_protected_path_matching() -> None:
    diff_text = (
        "diff --git a/.github/workflows/ci.yml b/.github/workflows/ci.yml\n"
        "+name: CI\n"
        "diff --git a/src/proxy.ts b/src/proxy.ts\n"
        "+export function proxy() {}\n"
        "diff --git a/src/app/page.tsx b/src/app/page.tsx\n"
        "+export default function Page() {}\n"
    )
    changed = extract_changed_files_from_diff(diff_text)
    assert changed == [".github/workflows/ci.yml", "src/proxy.ts", "src/app/page.tsx"]

    violations = find_protected_path_violations(
        changed,
        [".github/workflows/**", "src/proxy.ts"],
    )
    assert violations == [".github/workflows/ci.yml", "src/proxy.ts"]


@respx.mock
def test_run_pr_review_blocks_protected_path_violations_and_disables_autofix(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.delenv("FACTORY_CALLBACK_URL", raising=False)
    monkeypatch.delenv("ORCHESTRATOR_URL", raising=False)

    (tmp_path / ".agent-factory.yml").write_text(
        "archetype: fullstack-next\n"
        "protected_paths:\n"
        '  - ".github/workflows/**"\n'
        '  - "src/proxy.ts"\n',
        encoding="utf-8",
    )
    (tmp_path / "skills").mkdir()
    (tmp_path / "skills" / "fullstack-next.md").write_text("Next.js rules.", encoding="utf-8")

    gh = MagicMock()
    gh.repo = "ankul01/agent-factory"
    gh.get_pr_diff.return_value = (
        "diff --git a/.github/workflows/ci.yml b/.github/workflows/ci.yml\n"
        "+on: push\n"
        "diff --git a/src/proxy.ts b/src/proxy.ts\n"
        "+export const x = 1;\n"
    )
    gh.get_pull_request.return_value = {"body": ""}
    gh.comment_on_pr.return_value = {
        "html_url": "https://github.com/ankul01/agent-factory/pull/10#issuecomment-1"
    }

    respx.post(
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-4-hydrogen:generateContent"
    ).mock(
        return_value=httpx.Response(
            200,
            json={
                "candidates": [
                    {"content": {"parts": [{"text": "- **Verdict:** `APPROVED`"}]}}
                ]
            },
        )
    )

    result = run_pr_review(
        target_dir=tmp_path,
        factory_dir=tmp_path,
        pr_number=10,
        test_status="FAILED",
        github_client=gh,
        llm_client=_reviewer_client(),
    )

    assert result.protected_violations == [".github/workflows/ci.yml", "src/proxy.ts"]
    assert result.verdict == "CHANGES_REQUESTED"
    assert result.p0_count == 2
    assert result.needs_fix is False
    assert "### Protected Path Violation ([P0] — Human Approval Required)" in result.comment_body
    assert "`.github/workflows/ci.yml`" in result.comment_body
    assert "`src/proxy.ts`" in result.comment_body


@respx.mock
def test_run_pr_review_catches_protected_rename_and_ignores_weakened_pr_config(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.delenv("FACTORY_CALLBACK_URL", raising=False)
    monkeypatch.delenv("ORCHESTRATOR_URL", raising=False)

    # PR attempts to weaken protected_paths to [] in .agent-factory.yml
    (tmp_path / ".agent-factory.yml").write_text("protected_paths: []\n", encoding="utf-8")
    (tmp_path / "skills").mkdir()
    (tmp_path / "skills" / "general.md").write_text("General rules.", encoding="utf-8")

    gh = MagicMock()
    gh.repo = "ankul01/agent-factory"
    # Rename protected .github/workflows/ci.yml -> ci.yml + edit .agent-factory.yml
    gh.get_pr_diff.return_value = (
        "diff --git a/.github/workflows/ci.yml b/ci.yml\n"
        "similarity index 100%\n"
        "rename from .github/workflows/ci.yml\n"
        "rename to ci.yml\n"
        "diff --git a/.agent-factory.yml b/.agent-factory.yml\n"
        "+protected_paths: []\n"
    )
    gh.get_pull_request.return_value = {"body": ""}
    gh.comment_on_pr.return_value = {
        "html_url": "https://github.com/ankul01/agent-factory/pull/11#issuecomment-1"
    }

    respx.post(
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-4-hydrogen:generateContent"
    ).mock(
        return_value=httpx.Response(
            200,
            json={
                "candidates": [
                    {"content": {"parts": [{"text": "- **Verdict:** `APPROVED`"}]}}
                ]
            },
        )
    )

    result = run_pr_review(
        target_dir=tmp_path,
        factory_dir=tmp_path,
        pr_number=11,
        github_client=gh,
        llm_client=_reviewer_client(),
    )

    assert result.protected_violations == [".github/workflows/ci.yml", ".agent-factory.yml"]
    assert result.verdict == "CHANGES_REQUESTED"
    assert result.p0_count == 2
    assert result.needs_fix is False


def test_review_prompt_orders_required_changes_before_strengths(tmp_path: Path) -> None:
    from factory_engine.config import FactoryConfig
    from factory_engine.stages.pr_review import build_review_prompts

    system_prompt, _ = build_review_prompts(
        diff_text="diff --git a/a.py b/a.py\n+x = 1\n",
        plan_context="No plan",
        config=FactoryConfig(),
        factory_dir=tmp_path,
    )
    blocking_idx = system_prompt.index("### Blocking Issues (Must Fix Before Merge)")
    strengths_idx = system_prompt.index("### What Looks Good (Key Strengths)")
    assert blocking_idx < strengths_idx
    assert "at most 3 short bullets" in system_prompt


@respx.mock
def test_run_pr_review_downgrades_empty_changes_requested(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    gh = MagicMock()
    gh.repo = "ankul01/task-manager"
    gh.get_pr_diff.return_value = "diff --git a/src/app.py b/src/app.py\n+x = 1\n"
    gh.get_pull_request.return_value = {"body": "", "base": {"ref": "main"}}
    gh.comment_on_pr.return_value = {"html_url": "https://github.com/org/repo/pull/12#issuecomment-1"}

    respx.post(
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-4-hydrogen:generateContent"
    ).mock(
        return_value=httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "finishReason": "STOP",
                        "content": {
                            "parts": [
                                {
                                    "text": (
                                        "## Automated Code Review Summary\n"
                                        "- **Approved Plan Checked:** None referenced\n"
                                        "- **Verdict:** `CHANGES_REQUESTED`\n\n"
                                        "### Blocking Issues (Must Fix Before Merge)\n"
                                    )
                                }
                            ]
                        },
                    }
                ]
            },
        )
    )

    result = run_pr_review(
        target_dir=tmp_path,
        factory_dir=tmp_path,
        pr_number=12,
        github_client=gh,
        llm_client=_reviewer_client(),
    )

    assert result.verdict == "PENDING"
    assert result.p0_count == 0
    assert result.p1_count == 0
    assert "downgraded to `PENDING`" in result.comment_body


def test_find_out_of_scope_files_exact_prefix_glob_and_lockfiles() -> None:
    owned = [
        "engine/foo.py",
        "src/components/",
        "engine/tests/**",
    ]
    changed = [
        "engine/foo.py",
        "src/components/card.tsx",
        "src/app/page.tsx",
        "engine/tests/test_foo.py",
        "package-lock.json",
        "engine/uv.lock",
    ]
    out = find_out_of_scope_files(changed, owned)
    assert out == ["src/app/page.tsx"]


def test_find_out_of_scope_files_empty_owned_paths_is_noop() -> None:
    assert find_out_of_scope_files(["src/a.ts"], []) == []
    assert find_out_of_scope_files(["src/a.ts"], ["", "  "]) == []


def test_file_matches_owned_path_single_segment_glob_and_literal_brackets() -> None:
    assert not _file_matches_owned_path("src/app/secret.ts", "src/*.ts")
    assert _file_matches_owned_path("src/foo.ts", "src/*.ts")
    route = "src/app/api/posts/[id]/route.ts"
    assert _file_matches_owned_path(route, route)
    assert not _file_matches_owned_path("src/app/api/posts/aid/route.ts", route)


def test_resolve_plan_owned_paths_scopes_multi_task_to_dispatched_task() -> None:
    manifest = PlanManifest(
        plan_id="20261129-040838-panel",
        slug="panel",
        requirement="panel",
        tasks=[
            PlanTask(
                id="task-api",
                title="API",
                description="api",
                owned_paths=["src/app/api/**"],
            ),
            PlanTask(
                id="task-ui",
                title="UI",
                description="ui",
                owned_paths=["src/components/**"],
            ),
        ],
    )
    api_paths = resolve_plan_owned_paths_for_review(
        manifest,
        head_ref="feature/20261129-040838-panel-task-task-api",
    )
    assert api_paths == ["src/app/api/**"]

    cursor_branch = (
        "cursor/implement-20261129-040838-add-a-plan-task-action-panel-task-api-c47b"
    )
    assert (
        resolve_plan_owned_paths_for_review(manifest, head_ref=cursor_branch)
        == ["src/app/api/**"]
    )

    ui_paths = resolve_plan_owned_paths_for_review(
        manifest,
        pr_title="Implement 20261129-040838-panel [task-ui]",
    )
    assert ui_paths == ["src/components/**"]

    assert resolve_plan_owned_paths_for_review(
        manifest,
        head_ref="feature/20261129-panel",
    ) == ["src/app/api/**", "src/components/**"]


def test_resolve_plan_owned_paths_prefers_longest_task_id_in_branch() -> None:
    manifest = PlanManifest(
        plan_id="20261201-add-task-widget",
        slug="widget",
        requirement="x",
        tasks=[
            PlanTask(
                id="task-a",
                title="A",
                description="a",
                owned_paths=["src/a/**"],
            ),
            PlanTask(
                id="task-api",
                title="API",
                description="api",
                owned_paths=["src/api/**"],
            ),
        ],
    )
    paths = resolve_plan_owned_paths_for_review(
        manifest,
        head_ref="feature/20261201-add-task-widget-task-task-api-deadbeef",
    )
    assert paths == ["src/api/**"]


def test_load_plan_owned_paths_uses_trusted_base_not_pr_head_copy(tmp_path: Path) -> None:
    import json

    plan_rel = "docs/plans/scope-trust.md"
    plan_file = tmp_path / plan_rel
    plan_file.parent.mkdir(parents=True)
    plan_file.write_text("# Plan\n", encoding="utf-8")
    sidecar = plan_file.with_suffix(".plan.json")
    narrow = {
        "plan_id": "scope-trust",
        "slug": "trust",
        "requirement": "r",
        "tasks": [
            {
                "id": "only",
                "title": "Only",
                "type": "general",
                "description": "d",
                "depends_on": [],
                "owned_paths": ["src/allowed.ts"],
                "skills": [],
                "acceptance_criteria": [],
            }
        ],
    }
    sidecar.write_text(json.dumps(narrow), encoding="utf-8")
    _init_git_repo(tmp_path)

    wide = {**narrow, "tasks": [{**narrow["tasks"][0], "owned_paths": ["**"]}]}
    sidecar.write_text(json.dumps(wide), encoding="utf-8")

    owned = _load_plan_owned_paths_from_sidecar(
        tmp_path,
        plan_rel,
        base_ref="main",
    )
    assert owned == ["src/allowed.ts"]


def test_git_ref_candidates_never_include_head() -> None:
    assert "HEAD" not in _git_ref_candidates("main")
    assert "HEAD" not in _git_ref_candidates(None)
    assert "HEAD" not in _git_ref_candidates("HEAD")
    assert "FETCH_HEAD" not in _git_ref_candidates("FETCH_HEAD")
    assert _git_ref_candidates("main") == ["origin/main", "main"]
    assert _git_ref_candidates("HEAD") == ["origin/main"]
    assert _git_ref_candidates(None) == ["origin/main"]


def test_load_plan_owned_paths_does_not_fall_back_to_untrusted_head(tmp_path: Path) -> None:
    """Shallow PR-head checkout without main/origin/main must not read HEAD .plan.json."""
    import json

    plan_rel = "docs/plans/scope-head.md"
    plan_file = tmp_path / plan_rel
    plan_file.parent.mkdir(parents=True)
    plan_file.write_text("# Plan\n", encoding="utf-8")
    sidecar = plan_file.with_suffix(".plan.json")
    wide = {
        "plan_id": "scope-head",
        "slug": "head",
        "requirement": "r",
        "tasks": [
            {
                "id": "only",
                "title": "Only",
                "type": "general",
                "description": "d",
                "depends_on": [],
                "owned_paths": ["**"],
                "skills": [],
                "acceptance_criteria": [],
            }
        ],
    }
    sidecar.write_text(json.dumps(wide), encoding="utf-8")

    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "test",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "test",
        "GIT_COMMITTER_EMAIL": "test@example.com",
    }
    subprocess.run(["git", "init", "-b", "pr-head"], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True, capture_output=True, env=env)
    subprocess.run(
        ["git", "commit", "-m", "pr head widens owned_paths"],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        env=env,
    )

    owned = _load_plan_owned_paths_from_sidecar(
        tmp_path,
        plan_rel,
        base_ref="main",
    )
    assert owned == []


@respx.mock
def test_run_pr_review_reports_out_of_scope_files_as_p1_non_blocking(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import json

    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.delenv("FACTORY_CALLBACK_URL", raising=False)
    monkeypatch.delenv("ORCHESTRATOR_URL", raising=False)

    plan_rel = "docs/plans/20261225-owned.md"
    plan_file = tmp_path / plan_rel
    plan_file.parent.mkdir(parents=True)
    plan_file.write_text("# Plan\nOne file.", encoding="utf-8")
    plan_file.with_suffix(".plan.json").write_text(
        json.dumps(
            {
                "plan_id": "20261225-owned",
                "slug": "owned",
                "requirement": "Owned paths test",
                "tasks": [
                    {
                        "id": "only",
                        "title": "Only",
                        "type": "general",
                        "description": "Edit one file",
                        "depends_on": [],
                        "owned_paths": ["src/allowed.ts"],
                        "skills": [],
                        "acceptance_criteria": ["ok"],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    _init_git_repo(tmp_path)

    (tmp_path / "skills").mkdir()
    (tmp_path / "skills" / "general.md").write_text("Rules.", encoding="utf-8")

    gh = MagicMock()
    gh.repo = "ankul01/task-manager"
    gh.get_pr_diff.return_value = (
        "diff --git a/src/allowed.ts b/src/allowed.ts\n"
        "+export const ok = true;\n"
        "diff --git a/src/extra.ts b/src/extra.ts\n"
        "+export const nope = true;\n"
    )
    gh.get_pull_request.return_value = {"body": f"Plan: `{plan_rel}`"}
    gh.comment_on_pr.return_value = {
        "html_url": "https://github.com/ankul01/task-manager/pull/20#issuecomment-1"
    }

    review_md = (
        "## Automated Code Review Summary\n"
        f"- **Approved Plan Checked:** {plan_rel}\n"
        "- **Verdict:** `APPROVED`\n"
    )
    respx.post(
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-4-hydrogen:generateContent"
    ).mock(
        return_value=httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": review_md}]}}]},
        )
    )

    result = run_pr_review(
        target_dir=tmp_path,
        factory_dir=tmp_path,
        pr_number=20,
        pr_body=f"Implements `{plan_rel}`",
        base_ref="main",
        github_client=gh,
        llm_client=_reviewer_client(),
    )

    assert result.verdict == "APPROVED"
    assert result.p1_count == 1
    assert result.needs_fix is False
    assert "### Scope Discipline ([P1] — Non-Blocking)" in result.comment_body
    assert (
        "[P1] Out-of-scope file modified outside plan owned_paths: `src/extra.ts`"
        in result.comment_body
    )


def test_load_skill_engine_python_from_factory_dir() -> None:
    factory_dir = Path(__file__).resolve().parents[2]
    skill = load_skill(factory_dir, "engine-python")
    assert skill is not None
    assert "uv run ruff check" in skill
    assert "engine-python" in skill or "Factory Engine" in skill
