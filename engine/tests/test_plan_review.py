"""Offline unit tests for factory_engine.stages.plan_review."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import httpx
import pytest

from factory_engine.cli import main
from factory_engine.llm.telemetry import (
    format_pr_telemetry_footer,
    format_step_summary_markdown,
)
from factory_engine.stages.plan_review import (
    PLAN_STUB_MARKER,
    _extract_paths_from_line,
    _looks_like_repo_path,
    _skip_result,
    compute_deterministic_findings,
    extract_requirement_text,
    run_plan_review,
)


def _plan_markdown(
    *,
    requirement: str = "Build the widgets service",
    owned_paths: list[str] | None = None,
    extra_body: str = "",
    include_ac: bool = True,
    include_verification: bool = True,
) -> str:
    manifest = {
        "plan_id": "20260101-test",
        "slug": "test",
        "requirement": requirement,
        "tasks": [
            {
                "id": "t1",
                "title": "Task",
                "type": "general",
                "description": "Do work",
                "depends_on": [],
                "owned_paths": owned_paths or ["src/app.ts"],
                "skills": [],
                "acceptance_criteria": [],
            }
        ],
    }
    ac = "## 3. Acceptance Criteria\n1. Ships\n\n" if include_ac else ""
    verification = "## Verification\nRun unit tests.\n\n" if include_verification else ""
    return (
        "---\n"
        "plan_id: 20260101-test\n"
        "status: draft\n"
        f"requirement: {json.dumps(requirement)}\n"
        "---\n\n"
        "# Draft Plan\n\n"
        f"{ac}"
        f"{verification}"
        f"{extra_body}\n"
        "```json plan-manifest\n"
        f"{json.dumps(manifest)}\n"
        "```\n"
    )


def _mock_gh(
    *,
    head_ref: str = "plan/20260101-test",
    head_repo: str = "owner/repo",
    repo: str = "owner/repo",
    diff: str,
    pr_body: str = "",
) -> MagicMock:
    gh = MagicMock()
    gh.repo = repo
    gh.get_pull_request.return_value = {
        "head": {"ref": head_ref, "repo": {"full_name": head_repo}},
        "base": {"ref": "main"},
        "body": pr_body,
    }
    gh.get_pr_diff.return_value = diff
    gh.comment_on_pr.return_value = {"html_url": "https://github.com/owner/repo/issues/1#issuecomment-1"}
    return gh


def _diff_for_paths(paths: list[str]) -> str:
    chunks = []
    for path in paths:
        chunks.append(f'diff --git a/{path} b/{path}\n+line\n')
    return "".join(chunks)


def test_compute_deterministic_protected_owned_paths_and_negation() -> None:
    owned_plan = _plan_markdown(owned_paths=["src/db/schema.ts"])
    findings = compute_deterministic_findings(
        plan_text=owned_plan,
        changed_files=["docs/plans/20260101-test.md"],
        plan_dir="docs/plans",
        owned_paths=["src/db/schema.ts"],
        base_tree_files=["README.md"],
        requirement_text="req",
    )
    p0_paths = [f.message for f in findings if f.severity == "P0"]
    assert any("src/db/schema.ts" in msg for msg in p0_paths)

    negated = _plan_markdown(
        extra_body="Do not edit src/db/schema.ts or .github/workflows/**.\n"
    )
    neg_findings = compute_deterministic_findings(
        plan_text=negated,
        changed_files=["docs/plans/20260101-test.md"],
        plan_dir="docs/plans",
        owned_paths=["src/app.ts"],
        base_tree_files=[],
        requirement_text="req",
    )
    assert not any("src/db/schema.ts" in f.message for f in neg_findings if f.severity == "P0")


def test_compute_agent_factory_yml_protected_in_scope() -> None:
    affirmative = _plan_markdown(
        extra_body="## Scope\nUpdate `./.agent-factory.yml` with archetype settings.\n",
    )
    findings = compute_deterministic_findings(
        plan_text=affirmative,
        changed_files=["docs/plans/20260101-test.md"],
        plan_dir="docs/plans",
        owned_paths=["src/app.ts"],
        base_tree_files=["README.md", ".agent-factory.yml"],
        requirement_text="req",
    )
    p0_agent = [f for f in findings if f.severity == "P0" and "agent-factory.yml" in f.message]
    assert len(p0_agent) >= 1

    negated = _plan_markdown(
        extra_body="## Scope\nDo not edit .agent-factory.yml during this change.\n",
    )
    neg_findings = compute_deterministic_findings(
        plan_text=negated,
        changed_files=["docs/plans/20260101-test.md"],
        plan_dir="docs/plans",
        owned_paths=["src/app.ts"],
        base_tree_files=["README.md"],
        requirement_text="req",
    )
    assert not any(f.severity == "P0" for f in neg_findings if "agent-factory.yml" in f.message)


def test_run_plan_review_agent_factory_yml_forces_changes_requested(
    tmp_path: Path,
) -> None:
    rel = "docs/plans/20260101-test.md"
    (tmp_path / rel).parent.mkdir(parents=True)
    (tmp_path / rel).write_text(
        _plan_markdown(
            extra_body="## Scope\nModify `.agent-factory.yml` to set deploy_mode.\n",
        ),
        encoding="utf-8",
    )
    gh = _mock_gh(diff=_diff_for_paths([rel]))
    staged = MagicMock()
    staged.text = "## Automated Plan Review Summary\n- **Verdict:** `APPROVED`\n"
    staged.model = "m"
    staged.route_name = "r"
    staged.stage_telemetry = None

    with patch(
        "factory_engine.llm.stage_orchestrator.run_configured_llm_stage",
        return_value=staged,
    ):
        result = run_plan_review(
            target_dir=tmp_path,
            factory_dir=tmp_path,
            pr_number=8,
            head_ref="plan/20260101-test",
            github_client=gh,
            dry_run=True,
            base_tree_lister=lambda _ref: [".agent-factory.yml"],
        )

    assert result.verdict == "CHANGES_REQUESTED"
    assert any(
        f.severity == "P0" and "agent-factory.yml" in f.message
        for f in result.deterministic_findings
    )


def test_compute_fenced_manifest_paths_not_missing_path_findings() -> None:
    plan = _plan_markdown(owned_paths=["src/only-in-fenced-manifest.ts"])
    findings = compute_deterministic_findings(
        plan_text=plan,
        changed_files=["docs/plans/20260101-test.md"],
        plan_dir="docs/plans",
        owned_paths=["src/only-in-fenced-manifest.ts"],
        base_tree_files=["README.md"],
        requirement_text="req",
    )
    missing = [
        f
        for f in findings
        if f.severity == "P1" and "only-in-fenced-manifest.ts" in f.message
    ]
    assert missing == []


def test_compute_missing_path_affirmative_and_non_goals() -> None:
    body = (
        "## Scope\n"
        "Update `src/lib/github.ts` for webhook handling.\n\n"
        "## Non-Goals\n"
        "Touch `src/lib/github.ts` later.\n"
    )
    plan = _plan_markdown(extra_body=body)
    findings = compute_deterministic_findings(
        plan_text=plan,
        changed_files=["docs/plans/20260101-test.md"],
        plan_dir="docs/plans",
        owned_paths=["src/app.ts"],
        base_tree_files=["README.md"],
        requirement_text="req",
    )
    p1_missing = [f for f in findings if f.severity == "P1" and "src/lib/github.ts" in f.message]
    assert len(p1_missing) == 1

    new_file_body = "## Scope\nCreate a new file `src/lib/github.ts`.\n"
    new_plan = _plan_markdown(extra_body=new_file_body)
    new_findings = compute_deterministic_findings(
        plan_text=new_plan,
        changed_files=["docs/plans/20260101-test.md"],
        plan_dir="docs/plans",
        owned_paths=["src/app.ts"],
        base_tree_files=[],
        requirement_text="req",
    )
    assert not any("src/lib/github.ts" in f.message for f in new_findings)


def _absent_path_messages(findings: list) -> list[str]:
    return [
        f.message
        for f in findings
        if f.severity == "P1" and "absent from the trusted base tree" in f.message
    ]


def test_compute_prose_slash_tokens_are_not_missing_paths() -> None:
    body = (
        "## Scope\n"
        "- Update the plan/code/review pipeline\n"
        "- Support read/write access for the token\n"
        "- Handle and/or, input/output, and CI/CD\n"
    )
    plan = _plan_markdown(extra_body=body)
    findings = compute_deterministic_findings(
        plan_text=plan,
        changed_files=["docs/plans/20260101-test.md"],
        plan_dir="docs/plans",
        owned_paths=["src/app.ts"],
        base_tree_files=["README.md"],
        requirement_text="req",
    )
    absent = _absent_path_messages(findings)
    for token in ("plan/code/review", "read/write", "and/or", "input/output", "CI/CD"):
        assert not any(token in msg for msg in absent)


def test_compute_denylist_backticks_are_not_missing_paths() -> None:
    body = (
        "## Scope\n"
        "Mention `and/or`, `read/write`, `input/output`, `plan/code/review`, and `CI/CD`.\n"
    )
    plan = _plan_markdown(extra_body=body)
    findings = compute_deterministic_findings(
        plan_text=plan,
        changed_files=["docs/plans/20260101-test.md"],
        plan_dir="docs/plans",
        owned_paths=["src/app.ts"],
        base_tree_files=["README.md", "plan/readme.md"],
        requirement_text="req",
    )
    absent = _absent_path_messages(findings)
    for token in ("and/or", "read/write", "input/output", "plan/code/review", "CI/CD"):
        assert not any(token in msg for msg in absent)


def test_compute_missing_backticked_status_and_plan_paths() -> None:
    body = "## Scope\nUpdate `src/lib/status.ts` and `docs/plans/x.md`.\n"
    plan = _plan_markdown(extra_body=body)
    missing = compute_deterministic_findings(
        plan_text=plan,
        changed_files=["docs/plans/20260101-test.md"],
        plan_dir="docs/plans",
        owned_paths=["src/app.ts"],
        base_tree_files=["README.md"],
        requirement_text="req",
    )
    absent = _absent_path_messages(missing)
    status_msg = "Proposed edit path `src/lib/status.ts` is absent from the trusted base tree."
    plan_msg = "Proposed edit path `docs/plans/x.md` is absent from the trusted base tree."
    assert sum(status_msg in m for m in absent) == 1
    assert sum(plan_msg in m for m in absent) == 1

    present = compute_deterministic_findings(
        plan_text=plan,
        changed_files=["docs/plans/20260101-test.md"],
        plan_dir="docs/plans",
        owned_paths=["src/app.ts"],
        base_tree_files=["README.md", "src/lib/status.ts", "docs/plans/x.md"],
        requirement_text="req",
    )
    present_absent = _absent_path_messages(present)
    assert not any("src/lib/status.ts" in m for m in present_absent)
    assert not any("docs/plans/x.md" in m for m in present_absent)


def test_compute_unbackticked_extension_path_still_missing() -> None:
    body = "## Scope\nUpdate src/lib/github.ts for webhook handling.\n"
    plan = _plan_markdown(extra_body=body)
    findings = compute_deterministic_findings(
        plan_text=plan,
        changed_files=["docs/plans/20260101-test.md"],
        plan_dir="docs/plans",
        owned_paths=["src/app.ts"],
        base_tree_files=["README.md"],
        requirement_text="req",
    )
    absent = _absent_path_messages(findings)
    assert sum("src/lib/github.ts" in m for m in absent) == 1


def test_looks_like_repo_path_globs_and_agent_factory() -> None:
    assert _looks_like_repo_path(".agent-factory.yml") is True
    assert _looks_like_repo_path("src/lib/") is True
    assert _looks_like_repo_path(".github/workflows/**") is True
    assert _looks_like_repo_path("engine/tests/*") is True
    assert _looks_like_repo_path("and/or", from_backticks=True) is False
    extracted = _extract_paths_from_line(
        "Touch `.github/workflows/**` and `.agent-factory.yml` plus src/db/schema.ts"
    )
    assert ".github/workflows/**" in extracted
    assert ".agent-factory.yml" in extracted
    assert "src/db/schema.ts" in extracted


def test_skip_result_telemetry_is_skipped_with_reason() -> None:
    reason = "head ref 'main' does not start with plan/"
    result = _skip_result(7, reason)
    assert result.skipped is True
    assert result.verdict == "PENDING"
    assert result.comment_body == ""
    assert result.skip_reason == reason
    telemetry = result.stage_telemetry
    assert telemetry is not None
    assert telemetry.status == "skipped"
    assert telemetry.skip_reason == reason
    assert telemetry.attempts == []

    footer = format_pr_telemetry_footer(telemetry)
    assert f"skipped · {reason}" in footer
    assert "none · 0.0s · 0 fallbacks" not in footer

    summary = format_step_summary_markdown(telemetry)
    assert "**Status:** `skipped`" in summary
    assert f"**Reason:** {reason}" in summary
    assert "none · 0.0s · 0 fallbacks" not in summary
    assert "Total latency" not in summary


def test_compute_outside_plan_dir_and_companion_json(tmp_path: Path) -> None:
    plan = _plan_markdown()
    findings = compute_deterministic_findings(
        plan_text=plan,
        changed_files=[
            "docs/plans/20260101-test.md",
            "docs/plans/20260101-test.plan.json",
            "src/other.py",
        ],
        plan_dir="docs/plans",
        owned_paths=["src/app.ts"],
        base_tree_files=[],
        requirement_text="req",
    )
    outside = [f for f in findings if f.severity == "P0" and "src/other.py" in f.message]
    assert len(outside) == 1
    assert not any(".plan.json" in f.message for f in findings)


def test_extract_requirement_from_frontmatter() -> None:
    plan = _plan_markdown(requirement="hello world")
    assert extract_requirement_text(plan, "") == "hello world"


@pytest.mark.parametrize("head_ref", ["feature/x", "main"])
def test_run_plan_review_skips_non_plan_head(head_ref: str, tmp_path: Path) -> None:
    gh = _mock_gh(
        head_ref=head_ref,
        diff=_diff_for_paths(["docs/plans/x.md"]),
    )
    result = run_plan_review(
        target_dir=tmp_path,
        factory_dir=tmp_path,
        pr_number=1,
        head_ref=head_ref,
        github_client=gh,
        dry_run=True,
    )
    assert result.skipped
    assert result.comment_body == ""
    assert result.verdict == "PENDING"
    assert result.stage_telemetry is not None
    assert result.stage_telemetry.status == "skipped"
    assert result.stage_telemetry.skip_reason == result.skip_reason
    gh.comment_on_pr.assert_not_called()


def test_run_plan_review_skips_stub_and_empty_diff(tmp_path: Path) -> None:
    plan_path = tmp_path / "docs" / "plans" / "x.md"
    plan_path.parent.mkdir(parents=True)
    plan_path.write_text(
        "---\nplan_id: x\n---\n\n# Plan\n\n" + PLAN_STUB_MARKER + "\n",
        encoding="utf-8",
    )
    gh = _mock_gh(diff=_diff_for_paths(["docs/plans/x.md"]))
    stub_result = run_plan_review(
        target_dir=tmp_path,
        factory_dir=tmp_path,
        pr_number=1,
        head_ref="plan/x",
        github_client=gh,
        dry_run=True,
    )
    assert stub_result.skipped

    gh_empty = _mock_gh(diff="")
    empty_result = run_plan_review(
        target_dir=tmp_path,
        factory_dir=tmp_path,
        pr_number=2,
        head_ref="plan/x",
        github_client=gh_empty,
        dry_run=True,
    )
    assert empty_result.skipped


def test_run_plan_review_posts_comment_with_mocked_llm(tmp_path: Path) -> None:
    rel = "docs/plans/20260101-test.md"
    plan_file = tmp_path / rel
    plan_file.parent.mkdir(parents=True)
    plan_file.write_text(_plan_markdown(), encoding="utf-8")

    gh = _mock_gh(diff=_diff_for_paths([rel]))

    staged = MagicMock()
    staged.text = "## Automated Plan Review Summary\n- **Verdict:** `APPROVED`\n"
    staged.model = "test-model"
    staged.route_name = "test-route"
    staged.stage_telemetry = None

    with patch(
        "factory_engine.llm.stage_orchestrator.run_configured_llm_stage",
        return_value=staged,
    ) as run_stage:
        result = run_plan_review(
            target_dir=tmp_path,
            factory_dir=tmp_path,
            pr_number=7,
            head_ref="plan/20260101-test",
            base_ref="main",
            github_client=gh,
            dry_run=False,
            base_tree_lister=lambda _ref: ["README.md"],
        )

    assert not result.skipped
    assert result.comment_url
    gh.comment_on_pr.assert_called_once()
    assert run_stage.call_args.kwargs["stage"] == "review"
    assert "Build the widgets service" in run_stage.call_args.kwargs["user_prompt"]
    assert "Automated Code Review" not in result.comment_body


def test_run_plan_review_forces_changes_requested_on_protected_owned_paths(
    tmp_path: Path,
) -> None:
    rel = "docs/plans/20260101-test.md"
    (tmp_path / rel).parent.mkdir(parents=True)
    (tmp_path / rel).write_text(_plan_markdown(owned_paths=["src/db/schema.ts"]), encoding="utf-8")
    gh = _mock_gh(diff=_diff_for_paths([rel]))

    staged = MagicMock()
    staged.text = "## Automated Plan Review Summary\n- **Verdict:** `APPROVED`\n"
    staged.model = "m"
    staged.route_name = "r"
    staged.stage_telemetry = None

    with patch(
        "factory_engine.llm.stage_orchestrator.run_configured_llm_stage",
        return_value=staged,
    ):
        result = run_plan_review(
            target_dir=tmp_path,
            factory_dir=tmp_path,
            pr_number=3,
            head_ref="plan/20260101-test",
            github_client=gh,
            dry_run=True,
            base_tree_lister=lambda _ref: [],
        )

    assert result.verdict == "CHANGES_REQUESTED"
    assert result.p0_count >= 1
    assert "[P0]" in result.comment_body


def test_run_plan_review_secret_findings_skip_llm(tmp_path: Path) -> None:
    rel = "docs/plans/x.md"
    (tmp_path / rel).parent.mkdir(parents=True)
    (tmp_path / rel).write_text(_plan_markdown(), encoding="utf-8")
    fake_token = "ghp_" + ("1" * 36)
    secret_diff = (
        f"diff --git a/docs/plans/x.md b/docs/plans/x.md\n+{fake_token}\n"
    )
    gh = _mock_gh(diff=secret_diff)

    with patch(
        "factory_engine.llm.stage_orchestrator.run_configured_llm_stage",
    ) as run_stage:
        result = run_plan_review(
            target_dir=tmp_path,
            factory_dir=tmp_path,
            pr_number=4,
            head_ref="plan/x",
            github_client=gh,
            dry_run=True,
        )

    run_stage.assert_not_called()
    assert result.verdict == "CHANGES_REQUESTED"


def test_cli_plan_github_output_plan_review_ready(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out_file = tmp_path / "outputs.txt"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out_file))

    plan_dir = tmp_path / "docs" / "plans"
    plan_dir.mkdir(parents=True)
    plan_rel = "docs/plans/20260101-test.md"
    plan_file = tmp_path / plan_rel
    plan_file.write_text(_plan_markdown(), encoding="utf-8")

    from factory_engine.stages.planner import PlanResult

    fake_result = PlanResult(
        plan_id="20260101-test",
        slug="test",
        plan_path=plan_rel,
        branch_name="plan/20260101-test",
        pr_number=99,
        pr_url="https://example.com/pr/99",
        open_questions_count=0,
        model_used="m",
        route_name="r",
        stage_telemetry=None,
    )

    with patch("factory_engine.cli.run_plan", return_value=fake_result):
        code = main(
            [
                "plan",
                "--target-dir",
                str(tmp_path),
                "--factory-dir",
                str(tmp_path),
                "--requirement",
                "hello",
            ]
        )
    assert code == 0
    output = out_file.read_text(encoding="utf-8")
    assert "plan_review_ready=true" in output
    assert "pr_number=99" in output
    assert "head_ref=plan/20260101-test" in output


def test_cli_plan_github_output_stub_is_false(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out_file = tmp_path / "outputs.txt"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out_file))

    plan_rel = "docs/plans/20260101-test.md"
    plan_file = tmp_path / plan_rel
    plan_file.parent.mkdir(parents=True)
    plan_file.write_text(
        "---\nplan_id: x\n---\n\n# Draft\n\n" + PLAN_STUB_MARKER + "\n",
        encoding="utf-8",
    )

    from factory_engine.stages.planner import PlanResult

    fake_result = PlanResult(
        plan_id="20260101-test",
        slug="test",
        plan_path=plan_rel,
        branch_name="plan/20260101-test",
        pr_number=12,
        pr_url=None,
        open_questions_count=0,
        model_used="m",
        route_name="r",
        stage_telemetry=None,
    )

    with patch("factory_engine.cli.run_plan", return_value=fake_result):
        main(
            [
                "plan",
                "--target-dir",
                str(tmp_path),
                "--factory-dir",
                str(tmp_path),
                "--requirement",
                "hello",
            ]
        )
    output = out_file.read_text(encoding="utf-8")
    assert "plan_review_ready=false" in output


def test_cli_review_plan_does_not_write_needs_fix(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out_file = tmp_path / "outputs.txt"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out_file))

    from factory_engine.stages.plan_review import PlanReviewResult

    skipped = PlanReviewResult(
        pr_number=1,
        skipped=True,
        skip_reason="test",
        comment_body="",
        comment_url=None,
        verdict="PENDING",
        p0_count=0,
        p1_count=0,
        model_used=None,
        route_name=None,
        stage_telemetry=None,
    )

    with patch("factory_engine.cli.run_plan_review", return_value=skipped):
        code = main(
            [
                "review-plan",
                "--target-dir",
                str(tmp_path),
                "--factory-dir",
                str(tmp_path),
                "--pr-number",
                "1",
                "--head-ref",
                "plan/x",
            ]
        )
    assert code == 0
    if out_file.is_file():
        assert "needs_fix" not in out_file.read_text(encoding="utf-8")


def test_cli_review_plan_http_error_exits_one(tmp_path: Path) -> None:
    gh = _mock_gh(diff=_diff_for_paths(["docs/plans/x.md"]))
    rel = "docs/plans/x.md"
    (tmp_path / rel).parent.mkdir(parents=True)
    (tmp_path / rel).write_text(_plan_markdown(), encoding="utf-8")

    request = httpx.Request("POST", "https://api.github.com/test")
    response = httpx.Response(403, request=request)
    gh.comment_on_pr.side_effect = httpx.HTTPStatusError(
        "denied", request=request, response=response
    )

    staged = MagicMock()
    staged.text = "## Automated Plan Review Summary\n- **Verdict:** `APPROVED`\n"
    staged.model = "m"
    staged.route_name = "r"
    staged.stage_telemetry = None

    with (
        patch("factory_engine.cli.run_plan_review") as run_review,
        patch(
            "factory_engine.llm.stage_orchestrator.run_configured_llm_stage",
            return_value=staged,
        ),
    ):
        run_review.side_effect = httpx.HTTPStatusError("denied", request=request, response=response)
        code = main(
            [
                "review-plan",
                "--target-dir",
                str(tmp_path),
                "--factory-dir",
                str(tmp_path),
                "--pr-number",
                "1",
                "--head-ref",
                "plan/x",
            ]
        )
    assert code == 1


def _staged_llm_patch():
    staged = MagicMock()
    staged.text = "## Automated Plan Review Summary\n- **Verdict:** `APPROVED`\n"
    staged.model = "m"
    staged.route_name = "r"
    staged.stage_telemetry = None
    return patch(
        "factory_engine.llm.stage_orchestrator.run_configured_llm_stage",
        return_value=staged,
    )


def test_run_plan_review_skips_without_plan_markdown_or_companion(tmp_path: Path) -> None:
    gh = _mock_gh(diff=_diff_for_paths(["src/unrelated.py"]))
    result = run_plan_review(
        target_dir=tmp_path,
        factory_dir=tmp_path,
        pr_number=3,
        head_ref="plan/20260101-test",
        github_client=gh,
        dry_run=True,
    )
    assert result.skipped
    assert "no markdown files under" in result.skip_reason


def test_run_plan_review_sidecar_only_diff(tmp_path: Path) -> None:
    rel_md = "docs/plans/20260101-test.md"
    rel_json = "docs/plans/20260101-test.plan.json"
    (tmp_path / rel_md).parent.mkdir(parents=True)
    (tmp_path / rel_md).write_text(_plan_markdown(), encoding="utf-8")
    (tmp_path / rel_json).write_text(
        json.dumps(
            {
                "plan_id": "20260101-test",
                "slug": "test",
                "requirement": "req",
                "tasks": [
                    {
                        "id": "t1",
                        "title": "T",
                        "type": "general",
                        "description": "d",
                        "depends_on": [],
                        "owned_paths": ["src/a.ts"],
                        "skills": [],
                        "acceptance_criteria": [],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    gh = _mock_gh(diff=_diff_for_paths([rel_json]))
    with _staged_llm_patch() as llm_mock:
        result = run_plan_review(
            target_dir=tmp_path,
            factory_dir=tmp_path,
            pr_number=4,
            head_ref="plan/20260101-test",
            github_client=gh,
            dry_run=True,
            base_tree_lister=lambda _ref: [],
        )
    assert not result.skipped
    llm_mock.assert_called_once()


def test_run_plan_review_invalid_sibling_companion_blocks_without_llm(
    tmp_path: Path,
) -> None:
    rel_md = "docs/plans/20260101-test.md"
    rel_json = "docs/plans/20260101-test.plan.json"
    (tmp_path / rel_md).parent.mkdir(parents=True)
    (tmp_path / rel_md).write_text(_plan_markdown(), encoding="utf-8")
    (tmp_path / rel_json).write_text("{not-json", encoding="utf-8")
    gh = _mock_gh(diff=_diff_for_paths([rel_md]))
    with _staged_llm_patch() as llm_mock:
        result = run_plan_review(
            target_dir=tmp_path,
            factory_dir=tmp_path,
            pr_number=5,
            head_ref="plan/20260101-test",
            github_client=gh,
            dry_run=True,
            base_tree_lister=lambda _ref: [],
        )
    assert result.verdict == "CHANGES_REQUESTED"
    llm_mock.assert_not_called()
    assert "[P0]" in result.comment_body
    assert "input" not in result.comment_body.lower()


def test_run_plan_review_legacy_companion_warnings_call_llm(
    tmp_path: Path,
) -> None:
    rel_md = "docs/plans/20260101-test.md"
    rel_json = "docs/plans/20260101-test.plan.json"
    (tmp_path / rel_md).parent.mkdir(parents=True)
    (tmp_path / rel_md).write_text(_plan_markdown(), encoding="utf-8")
    legacy = json.loads(
        (
            Path(__file__).resolve().parent
            / "fixtures"
            / "legacy-rf"
            / "rf-03.plan.json"
        ).read_text(encoding="utf-8")
    )
    (tmp_path / rel_json).write_text(json.dumps(legacy), encoding="utf-8")
    gh = _mock_gh(diff=_diff_for_paths([rel_md, rel_json]))
    with _staged_llm_patch() as llm_mock:
        result = run_plan_review(
            target_dir=tmp_path,
            factory_dir=tmp_path,
            pr_number=6,
            head_ref="plan/20260101-test",
            github_client=gh,
            dry_run=True,
            base_tree_lister=lambda _ref: [],
        )
    assert not result.skipped
    llm_mock.assert_called_once()
    p1 = [f for f in result.deterministic_findings if f.severity == "P1"]
    assert p1
    assert "rf-03.plan.json" in p1[0].message or rel_json in p1[0].message


def test_run_plan_review_malformed_companion_sorted_p0(tmp_path: Path) -> None:
    rel_a = "docs/plans/a.plan.json"
    rel_b = "docs/plans/b.plan.json"
    rel_md_a = "docs/plans/a.md"
    (tmp_path / rel_a).parent.mkdir(parents=True)
    (tmp_path / rel_md_a).write_text(_plan_markdown(), encoding="utf-8")
    legacy = json.loads(
        (
            Path(__file__).resolve().parent
            / "fixtures"
            / "legacy-rf"
            / "rf-01.plan.json"
        ).read_text(encoding="utf-8")
    )
    (tmp_path / rel_a).write_text(json.dumps(legacy), encoding="utf-8")
    (tmp_path / rel_b).write_text("{bad", encoding="utf-8")
    gh = _mock_gh(diff=_diff_for_paths([rel_a, rel_b]))
    with _staged_llm_patch() as llm_mock:
        result = run_plan_review(
            target_dir=tmp_path,
            factory_dir=tmp_path,
            pr_number=7,
            head_ref="plan/a",
            github_client=gh,
            dry_run=True,
            base_tree_lister=lambda _ref: [],
        )
    llm_mock.assert_not_called()
    assert result.verdict == "CHANGES_REQUESTED"
    assert "b.plan.json" in result.comment_body


def test_run_plan_review_cyclic_companion_p0_no_llm_no_input_leak(
    tmp_path: Path,
) -> None:
    rel_md = "docs/plans/20260101-test.md"
    rel_json = "docs/plans/20260101-test.plan.json"
    (tmp_path / rel_md).parent.mkdir(parents=True)
    (tmp_path / rel_md).write_text(_plan_markdown(), encoding="utf-8")
    cyclic = {
        "plan_id": "20260101-test",
        "slug": "test",
        "requirement": "req",
        "tasks": [
            {
                "id": "task-a",
                "title": "A",
                "description": "a",
                "depends_on": ["task-b"],
                "owned_paths": [],
            },
            {
                "id": "task-b",
                "title": "B",
                "description": "b",
                "depends_on": ["task-a"],
                "owned_paths": [],
            },
        ],
    }
    (tmp_path / rel_json).write_text(json.dumps(cyclic), encoding="utf-8")
    gh = _mock_gh(diff=_diff_for_paths([rel_json]))
    with _staged_llm_patch() as llm_mock:
        result = run_plan_review(
            target_dir=tmp_path,
            factory_dir=tmp_path,
            pr_number=10,
            head_ref="plan/20260101-test",
            github_client=gh,
            dry_run=True,
            base_tree_lister=lambda _ref: [],
        )
    assert result.verdict == "CHANGES_REQUESTED"
    llm_mock.assert_not_called()
    assert "[P0]" in result.comment_body
    assert "input_value" not in result.comment_body


def test_run_plan_review_markdown_only_no_sidecar_has_no_manifest_findings(
    tmp_path: Path,
) -> None:
    rel_md = "docs/plans/20260101-test.md"
    (tmp_path / rel_md).parent.mkdir(parents=True)
    (tmp_path / rel_md).write_text(_plan_markdown(), encoding="utf-8")
    gh = _mock_gh(diff=_diff_for_paths([rel_md]))
    with _staged_llm_patch() as llm_mock:
        result = run_plan_review(
            target_dir=tmp_path,
            factory_dir=tmp_path,
            pr_number=11,
            head_ref="plan/20260101-test",
            github_client=gh,
            dry_run=True,
            base_tree_lister=lambda _ref: [],
        )
    assert not result.skipped
    llm_mock.assert_called_once()
    manifest_findings = [
        f
        for f in result.deterministic_findings
        if "plan.json" in f.message.lower() or "validation failed" in f.message.lower()
    ]
    assert manifest_findings == []


def test_run_plan_review_secret_scan_before_companion(tmp_path: Path) -> None:
    rel_md = "docs/plans/20260101-test.md"
    rel_json = "docs/plans/20260101-test.plan.json"
    (tmp_path / rel_md).parent.mkdir(parents=True)
    (tmp_path / rel_md).write_text(_plan_markdown(), encoding="utf-8")
    (tmp_path / rel_json).write_text("{bad", encoding="utf-8")
    secret_diff = (
        f"diff --git a/{rel_md} b/{rel_md}\n"
        "+AWS_SECRET_ACCESS_KEY=AKIAIOSFODNN7EXAMPLE\n"
    )
    gh = _mock_gh(diff=secret_diff)
    with _staged_llm_patch() as llm_mock:
        result = run_plan_review(
            target_dir=tmp_path,
            factory_dir=tmp_path,
            pr_number=9,
            head_ref="plan/20260101-test",
            github_client=gh,
            dry_run=True,
        )
    llm_mock.assert_not_called()
    assert result.verdict == "CHANGES_REQUESTED"
    assert "Expecting" not in result.comment_body