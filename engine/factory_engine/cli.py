"""CLI entrypoint for factory-engine."""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence
from pathlib import Path

from factory_engine.llm.telemetry import StageTelemetry, emit_telemetry, write_step_summary
from factory_engine.preflight_llm_secrets import run_preflight
from factory_engine.stage_routing import resolve_plan_model_override
from factory_engine.stages.code_fix import CodeFixResult, run_code_fix
from factory_engine.stages.plan_review import PLAN_STUB_MARKER, PlanReviewResult, run_plan_review
from factory_engine.stages.planner import PlanResult, run_plan
from factory_engine.stages.planner_revise import ReviseResult, run_revise
from factory_engine.stages.pr_review import PRReviewResult, run_pr_review
from factory_engine.stages.trigger_coder import run_trigger_coder


def _optional_id(cli_value: str | None, env_name: str) -> str | None:
    """Return a non-blank id from CLI (when set) or the named environment variable."""
    if cli_value is not None and cli_value.strip():
        return cli_value.strip()
    env_val = (os.environ.get(env_name) or "").strip()
    return env_val or None


def _stage_telemetry_env() -> tuple[str | None, str | None]:
    summary = (os.environ.get("GITHUB_STEP_SUMMARY") or "").strip() or None
    url = (os.environ.get("FACTORY_TELEMETRY_URL") or "").strip() or None
    return summary, url


def _publish_stage_telemetry(
    result_telemetry: StageTelemetry | None,
    telemetry_holder: list[StageTelemetry],
) -> None:
    telemetry = result_telemetry or (telemetry_holder[-1] if telemetry_holder else None)
    if telemetry is None:
        return
    summary_path, telemetry_url = _stage_telemetry_env()
    write_step_summary(telemetry, summary_path)
    emit_telemetry(telemetry, telemetry_url)


def _add_common_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--target-dir",
        type=Path,
        default=Path("."),
        help="Path to the target repository directory (default: current directory).",
    )
    parser.add_argument(
        "--factory-dir",
        type=Path,
        default=Path("."),
        help="Path to the agent-factory repository directory (default: current directory).",
    )


def _add_run_id_args(
    parser: argparse.ArgumentParser,
    *,
    include_requirement_id: bool = False,
) -> None:
    parser.add_argument(
        "--gh-run-id",
        default=None,
        help="Optional GitHub Actions run id (defaults to GITHUB_RUN_ID).",
    )
    if include_requirement_id:
        parser.add_argument(
            "--requirement-id",
            default=None,
            help="Optional orchestrator requirement UUID (defaults to REQUIREMENT_ID).",
        )


def build_parser() -> argparse.ArgumentParser:
    """Construct the top-level argument parser."""
    parser = argparse.ArgumentParser(
        prog="factory-engine",
        description="Agent Factory workflow execution engine.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    for name, help_text in (
        ("plan", "Generate a draft implementation plan PR."),
        ("revise", "Revise an existing draft plan from PR feedback."),
        ("trigger-coder", "Trigger coding agent on an approved plan."),
        ("review", "Run automated AI code review on a pull request."),
        ("qa-test", "Run native QA tests and security checks on a pull request."),
        ("review-plan", "Run automated AI review on a plan pull request."),
        ("fix-pr", "Dispatch Cursor Cloud Agent to fix an open pull request."),
        ("check-primitives", "Validate optional primitives.yaml and ADR numbering."),
        ("preflight-secrets", "Check the configured stage provider API key before LLM work."),
    ):
        sub = subparsers.add_parser(name, help=help_text)
        _add_common_args(sub)
        if name == "check-primitives":
            continue
        if name == "preflight-secrets":
            sub.add_argument(
                "--stage",
                required=True,
                choices=("plan", "review", "qa", "code", "fix"),
                help="SDLC stage whose configured provider secret to validate.",
            )
            continue
        if name == "plan":
            sub.add_argument(
                "--requirement",
                default=None,
                help="Requirement text (defaults to REQUIREMENT or PROMPT_TEXT env var).",
            )
            sub.add_argument(
                "--slug",
                default=None,
                help="Optional short slug (defaults to RAW_SLUG env var).",
            )
            sub.add_argument(
                "--requirement-id",
                default=None,
                help="Optional orchestrator requirement UUID (defaults to REQUIREMENT_ID).",
            )
            sub.add_argument(
                "--model-override",
                default=None,
                help="Optional LLM model override (defaults to MODEL_OVERRIDE).",
            )
            sub.add_argument(
                "--run-url",
                default="",
                help="Workflow run URL (defaults to RUN_URL).",
            )
            sub.add_argument(
                "--base-branch",
                default=None,
                help="Base branch for the plan PR (defaults to BASE_BRANCH or 'main').",
            )
            sub.add_argument(
                "--dry-run",
                action="store_true",
                help="Generate plan file locally without git push, PR creation, or callback.",
            )
            _add_run_id_args(sub)
        elif name == "revise":
            sub.add_argument(
                "--pr-number",
                type=int,
                default=None,
                help="Pull request number (defaults to PR_NUMBER env var).",
            )
            sub.add_argument(
                "--head-ref",
                default=None,
                help="PR head branch name (defaults to HEAD_REF env var).",
            )
            sub.add_argument(
                "--comment-body",
                default=None,
                help="PR comment body containing /revise feedback (defaults to COMMENT_BODY).",
            )
            sub.add_argument(
                "--requirement-id",
                default=None,
                help="Optional orchestrator requirement UUID (defaults to REQUIREMENT_ID).",
            )
            sub.add_argument(
                "--model-override",
                default=None,
                help="Optional LLM model override (defaults to MODEL_OVERRIDE).",
            )
            sub.add_argument(
                "--run-url",
                default="",
                help="Workflow run URL (defaults to RUN_URL).",
            )
            sub.add_argument(
                "--dry-run",
                action="store_true",
                help="Revise plan file locally without git push, PR comment, or callback.",
            )
            _add_run_id_args(sub)
        elif name == "trigger-coder":
            sub.add_argument(
                "--head-ref",
                default=None,
                help="Merged plan PR head ref (defaults to HEAD_REF env var).",
            )
            sub.add_argument(
                "--base-branch",
                default=None,
                help="Base branch name (defaults to BASE_REF or 'main').",
            )
            sub.add_argument(
                "--merge-sha",
                default=None,
                help="Merge commit SHA (defaults to MERGE_COMMIT_SHA or MERGE_SHA).",
            )
            sub.add_argument(
                "--pr-number",
                type=int,
                default=None,
                help="Optional merged PR number (defaults to PR_NUMBER).",
            )
            sub.add_argument(
                "--pr-body",
                default=None,
                help="Optional PR body text (defaults to PR_BODY).",
            )
            sub.add_argument(
                "--requirement-id",
                default=None,
                help="Optional orchestrator requirement UUID (defaults to REQUIREMENT_ID).",
            )
            sub.add_argument(
                "--run-url",
                default="",
                help="Workflow run URL (defaults to RUN_URL).",
            )
            sub.add_argument(
                "--dry-run",
                action="store_true",
                help="Build prompt without calling Cursor API or callback.",
            )
            sub.add_argument(
                "--max-parallel",
                type=int,
                default=3,
                help="Maximum Wave-1 tasks to dispatch in parallel (default: 3).",
            )
            sub.add_argument(
                "--no-coder-router",
                action="store_true",
                help="Use legacy Cursor client only (skip pluggable CoderRouter).",
            )
            _add_run_id_args(sub)
        elif name in ("review", "review-plan", "qa-test"):
            sub.add_argument(
                "--pr-number",
                type=int,
                default=None,
                help="Pull request number (defaults to PR_NUMBER env var).",
            )
            sub.add_argument(
                "--pr-body",
                default=None,
                help="Pull request body text (defaults to PR_BODY env var).",
            )
            sub.add_argument(
                "--run-url",
                default="",
                help="Workflow run URL (defaults to RUN_URL or GitHub Actions env vars).",
            )
            if name == "review":
                sub.add_argument(
                    "--test-status",
                    default=None,
                    help="Automated test suite status (PASSED, FAILED, PENDING).",
                )
                sub.add_argument(
                    "--summary-out",
                    type=Path,
                    default=None,
                    help="Optional path to write review/test summary when needs_fix=true.",
                )
            sub.add_argument(
                "--model-override",
                default=None,
                help="Optional LLM model override.",
            )
            sub.add_argument(
                "--dry-run",
                action="store_true",
                help=(
                    "Run QA without posting PR comments, labels, dispatch, or callbacks."
                    if name == "qa-test"
                    else "Run review without posting PR comments or callbacks."
                ),
            )
            if name in ("review-plan", "qa-test"):
                sub.add_argument(
                    "--head-ref",
                    default=None,
                    help="PR head branch (defaults to HEAD_REF env var).",
                )
                sub.add_argument(
                    "--base-ref",
                    default=None,
                    help="PR base branch (defaults to BASE_REF env var).",
                )
            if name == "qa-test":
                sub.add_argument(
                    "--test-status",
                    default=None,
                    help=(
                        "Precomputed QA command status from a secretless workflow step "
                        "(PASSED, FAILED, PENDING). Defaults to QA_TEST_STATUS."
                    ),
                )
                sub.add_argument(
                    "--test-output-file",
                    type=Path,
                    default=None,
                    help=(
                        "Path to redacted QA command output written by a secretless "
                        "workflow step (defaults to QA_TEST_OUTPUT_FILE)."
                    ),
                )
            _add_run_id_args(sub, include_requirement_id=True)
        elif name == "fix-pr":
            sub.add_argument(
                "--pr-number",
                type=int,
                default=None,
                help="Pull request number (defaults to PR_NUMBER env var).",
            )
            sub.add_argument(
                "--head-ref",
                default=None,
                help="PR head branch name (defaults to HEAD_REF env var).",
            )
            sub.add_argument(
                "--trigger-source",
                choices=["auto", "manual"],
                default="manual",
                help="Fix trigger source: 'auto' (retry-capped) or 'manual' (/fix override).",
            )
            sub.add_argument(
                "--max-retries",
                type=int,
                default=2,
                help="Maximum automatic fix attempts before escalating (default: 2).",
            )
            sub.add_argument(
                "--feedback",
                default=None,
                help="Feedback or failure summary text (defaults to FEEDBACK/COMMENT_BODY).",
            )
            sub.add_argument(
                "--feedback-file",
                type=Path,
                default=None,
                help="Optional path to a file containing review/test failure summary.",
            )
            sub.add_argument(
                "--cursor-model",
                default=None,
                help="Optional Cursor model ID override (defaults to CURSOR_MODEL).",
            )
            sub.add_argument(
                "--run-url",
                default="",
                help="Workflow run URL (defaults to RUN_URL).",
            )
            sub.add_argument(
                "--dry-run",
                action="store_true",
                help="Build prompt without calling Cursor API, GitHub comments, or callback.",
            )
            _add_run_id_args(sub, include_requirement_id=True)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Main CLI entrypoint."""
    parser = build_parser()
    args = parser.parse_args(argv)

    target_dir = args.target_dir.resolve()
    factory_dir = args.factory_dir.resolve()

    if args.command == "check-primitives":
        from factory_engine.primitives import PrimitivesValidationError, validate_primitives

        try:
            validate_primitives(target_dir)
        except PrimitivesValidationError as exc:
            print(f"[factory-engine] check-primitives failed: {exc}", file=sys.stderr)
            return 1
        print("[factory-engine] check-primitives ok")
        return 0

    if args.command == "preflight-secrets":
        return run_preflight(
            stage=args.stage,
            target_dir=target_dir,
            factory_dir=factory_dir,
        )

    if args.command == "plan":
        requirement = (
            args.requirement
            if args.requirement is not None
            else (os.environ.get("REQUIREMENT") or os.environ.get("PROMPT_TEXT") or "")
        )
        if not requirement.strip():
            parser.error("--requirement or REQUIREMENT/PROMPT_TEXT env var is required for 'plan'.")
        telemetry_holder: list[StageTelemetry] = []
        result: PlanResult | None = None
        try:
            result = run_plan(
                target_dir=target_dir,
                factory_dir=factory_dir,
                requirement=requirement,
                raw_slug=(
                    args.slug if args.slug is not None else os.environ.get("RAW_SLUG", "")
                ),
                requirement_id=_optional_id(args.requirement_id, "REQUIREMENT_ID"),
                model_override=resolve_plan_model_override(
                    args.model_override or os.environ.get("MODEL_OVERRIDE")
                ),
                run_url=args.run_url or os.environ.get("RUN_URL", ""),
                gh_run_id=_optional_id(args.gh_run_id, "GITHUB_RUN_ID"),
                base_branch=args.base_branch or os.environ.get("BASE_BRANCH") or "main",
                dry_run=args.dry_run,
                telemetry_holder=telemetry_holder,
            )
        finally:
            _publish_stage_telemetry(
                result.stage_telemetry if result is not None else None,
                telemetry_holder,
            )
        print(
            f"[factory-engine] plan complete: plan_id={result.plan_id} "
            f"branch={result.branch_name} pr=#{result.pr_number}"
        )
        gh_output = os.environ.get("GITHUB_OUTPUT", "").strip()
        if gh_output:
            plan_file = (target_dir / result.plan_path).resolve()
            plan_review_ready = "false"
            if (
                result.pr_number is not None
                and not args.dry_run
                and plan_file.is_file()
                and PLAN_STUB_MARKER not in plan_file.read_text(encoding="utf-8")
            ):
                plan_review_ready = "true"
            with Path(gh_output).open("a", encoding="utf-8") as fh:
                fh.write(f"plan_review_ready={plan_review_ready}\n")
                if result.pr_number is not None:
                    fh.write(f"pr_number={result.pr_number}\n")
                fh.write(f"head_ref={result.branch_name}\n")
        return 0

    if args.command == "revise":
        raw_pr = args.pr_number or os.environ.get("PR_NUMBER", "").strip()
        if not raw_pr:
            parser.error("--pr-number or PR_NUMBER env var is required for 'revise'.")
        head_ref = (
            args.head_ref if args.head_ref is not None else os.environ.get("HEAD_REF", "")
        ).strip()
        if not head_ref:
            parser.error("--head-ref or HEAD_REF env var is required for 'revise'.")
        comment_body = (
            args.comment_body
            if args.comment_body is not None
            else os.environ.get("COMMENT_BODY", "")
        )
        telemetry_holder: list[StageTelemetry] = []
        result: ReviseResult | None = None
        try:
            result = run_revise(
                target_dir=target_dir,
                factory_dir=factory_dir,
                pr_number=int(raw_pr),
                head_ref=head_ref,
                comment_body=comment_body,
                requirement_id=_optional_id(args.requirement_id, "REQUIREMENT_ID"),
                model_override=resolve_plan_model_override(
                    args.model_override or os.environ.get("MODEL_OVERRIDE")
                ),
                run_url=args.run_url or os.environ.get("RUN_URL", ""),
                gh_run_id=_optional_id(args.gh_run_id, "GITHUB_RUN_ID"),
                dry_run=args.dry_run,
                telemetry_holder=telemetry_holder,
            )
        finally:
            _publish_stage_telemetry(
                result.stage_telemetry if result is not None else None,
                telemetry_holder,
            )
        print(
            f"[factory-engine] revise complete: plan_id={result.plan_id} "
            f"pr=#{result.pr_number} commit={result.commit_sha}"
        )
        return 0

    if args.command == "trigger-coder":
        repo = os.environ.get("GH_REPO") or os.environ.get("GITHUB_REPOSITORY") or ""
        server_url = os.environ.get("GITHUB_SERVER_URL", "https://github.com").rstrip("/")
        repo_url = os.environ.get("REPO_URL") or (f"{server_url}/{repo}" if repo else "")
        merge_sha = (
            args.merge_sha
            if args.merge_sha is not None
            else (
                os.environ.get("MERGE_COMMIT_SHA")
                or os.environ.get("MERGE_SHA")
                or os.environ.get("GITHUB_SHA")
                or ""
            )
        )
        raw_pr = args.pr_number or os.environ.get("PR_NUMBER", "").strip()
        pr_number = int(raw_pr) if raw_pr else None
        result = run_trigger_coder(
            target_dir=target_dir,
            factory_dir=factory_dir,
            cursor_api_key=os.environ.get("CURSOR_API_KEY", ""),
            repo=repo,
            repo_url=repo_url,
            merge_commit_sha=merge_sha,
            head_ref=args.head_ref if args.head_ref is not None else os.environ.get("HEAD_REF", ""),
            base_branch=args.base_branch or os.environ.get("BASE_REF") or "main",
            pr_number=pr_number,
            pr_body=args.pr_body if args.pr_body is not None else os.environ.get("PR_BODY", ""),
            cursor_model=os.environ.get("CURSOR_MODEL", ""),
            requirement_id=_optional_id(args.requirement_id, "REQUIREMENT_ID"),
            run_url=args.run_url or os.environ.get("RUN_URL", ""),
            gh_run_id=_optional_id(args.gh_run_id, "GITHUB_RUN_ID"),
            dry_run=args.dry_run,
            max_parallel=args.max_parallel,
            use_router=not args.no_coder_router,
        )
        print(
            f"[factory-engine] trigger-coder complete: plan_id={result.plan_id} "
            f"agent_id={result.cursor_agent_id}"
        )
        return 0

    if args.command == "review":
        raw_pr = args.pr_number or os.environ.get("PR_NUMBER", "").strip()
        if not raw_pr:
            parser.error("--pr-number or PR_NUMBER environment variable is required for 'review'.")
        telemetry_holder: list[StageTelemetry] = []
        result: PRReviewResult | None = None
        try:
            result = run_pr_review(
                target_dir=target_dir,
                factory_dir=factory_dir,
                pr_number=int(raw_pr),
                pr_body=args.pr_body if args.pr_body is not None else os.environ.get("PR_BODY", ""),
                run_url=args.run_url or os.environ.get("RUN_URL", ""),
                test_status=args.test_status or os.environ.get("TEST_STATUS"),
                model_override=args.model_override or os.environ.get("MODEL_OVERRIDE"),
                head_ref=os.environ.get("HEAD_REF", ""),
                gh_run_id=_optional_id(args.gh_run_id, "GITHUB_RUN_ID"),
                requirement_id=_optional_id(args.requirement_id, "REQUIREMENT_ID"),
                dry_run=args.dry_run,
                summary_out=args.summary_out,
                telemetry_holder=telemetry_holder,
            )
        finally:
            _publish_stage_telemetry(
                result.stage_telemetry if result is not None else None,
                telemetry_holder,
            )
        gh_output = os.environ.get("GITHUB_OUTPUT", "").strip()
        if gh_output:
            with Path(gh_output).open("a", encoding="utf-8") as fh:
                fh.write(f"needs_fix={'true' if result.needs_fix else 'false'}\n")
        print(
            f"[factory-engine] review complete: pr=#{result.pr_number} "
            f"has_diff={result.has_diff} verdict={result.verdict} needs_fix={result.needs_fix}"
        )
        return 0

    if args.command == "qa-test":
        from factory_engine.stages.qa_test import (
            QaTestResult,
            _normalize_test_status,
            _read_test_output_file,
            run_qa_test,
        )

        raw_pr = args.pr_number or os.environ.get("PR_NUMBER", "").strip()
        if not raw_pr:
            parser.error(
                "--pr-number or PR_NUMBER environment variable is required for 'qa-test'."
            )
        telemetry_holder: list[StageTelemetry] = []
        result: QaTestResult | None = None
        try:
            output_path = args.test_output_file or os.environ.get("QA_TEST_OUTPUT_FILE")
            result = run_qa_test(
                target_dir=target_dir,
                factory_dir=factory_dir,
                pr_number=int(raw_pr),
                pr_body=args.pr_body if args.pr_body is not None else os.environ.get("PR_BODY", ""),
                run_url=args.run_url or os.environ.get("RUN_URL", ""),
                model_override=args.model_override or os.environ.get("MODEL_OVERRIDE"),
                head_ref=(
                    args.head_ref
                    if args.head_ref is not None
                    else os.environ.get("HEAD_REF", "")
                ),
                gh_run_id=_optional_id(args.gh_run_id, "GITHUB_RUN_ID"),
                requirement_id=_optional_id(args.requirement_id, "REQUIREMENT_ID"),
                dry_run=args.dry_run,
                base_ref=(
                    args.base_ref
                    if args.base_ref is not None
                    else (os.environ.get("BASE_REF") or None)
                ),
                telemetry_holder=telemetry_holder,
                precomputed_test_status=_normalize_test_status(
                    args.test_status
                    if args.test_status is not None
                    else os.environ.get("QA_TEST_STATUS")
                ),
                precomputed_test_output=_read_test_output_file(output_path),
            )
        finally:
            _publish_stage_telemetry(
                result.stage_telemetry if result is not None else None,
                telemetry_holder,
            )
        print(
            f"[factory-engine] qa-test complete: pr=#{result.pr_number} "
            f"verdict={result.verdict} attempt={result.attempt} "
            f"security={result.security_status} skipped={result.skipped}"
        )
        return 0

    if args.command == "review-plan":
        import httpx

        raw_pr = args.pr_number or os.environ.get("PR_NUMBER", "").strip()
        if not raw_pr:
            parser.error(
                "--pr-number or PR_NUMBER environment variable is required for 'review-plan'."
            )
        telemetry_holder: list[StageTelemetry] = []
        result: PlanReviewResult | None = None
        exit_code = 0
        try:
            result = run_plan_review(
                target_dir=target_dir,
                factory_dir=factory_dir,
                pr_number=int(raw_pr),
                head_ref=(
                    args.head_ref
                    if args.head_ref is not None
                    else os.environ.get("HEAD_REF", "")
                ),
                base_ref=(
                    args.base_ref
                    if args.base_ref is not None
                    else os.environ.get("BASE_REF", "")
                ),
                pr_body=args.pr_body if args.pr_body is not None else os.environ.get("PR_BODY", ""),
                run_url=args.run_url or os.environ.get("RUN_URL", ""),
                model_override=args.model_override or os.environ.get("MODEL_OVERRIDE"),
                dry_run=args.dry_run,
            )
        except ValueError as exc:
            print(f"[factory-engine] review-plan failed: {exc}", file=sys.stderr)
            exit_code = 1
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code if exc.response is not None else "unknown"
            print(
                f"[factory-engine] review-plan comment failed: HTTP {status}",
                file=sys.stderr,
            )
            exit_code = 1
        finally:
            _publish_stage_telemetry(
                result.stage_telemetry if result is not None else None,
                telemetry_holder,
            )
        if exit_code != 0 or result is None:
            return exit_code
        print(
            f"[factory-engine] review-plan complete: pr=#{result.pr_number} "
            f"skipped={result.skipped} verdict={result.verdict}"
        )
        return 0

    if args.command == "fix-pr":
        raw_pr = args.pr_number or os.environ.get("PR_NUMBER", "").strip()
        if not raw_pr:
            parser.error("--pr-number or PR_NUMBER env var is required for 'fix-pr'.")
        head_ref = (
            args.head_ref if args.head_ref is not None else os.environ.get("HEAD_REF", "")
        ).strip()
        if not head_ref:
            parser.error("--head-ref or HEAD_REF env var is required for 'fix-pr'.")

        feedback = args.feedback
        if feedback is None and args.feedback_file is not None and args.feedback_file.is_file():
            feedback = args.feedback_file.read_text(encoding="utf-8")
        if feedback is None:
            feedback = os.environ.get("FEEDBACK") or os.environ.get("COMMENT_BODY") or ""

        repo = os.environ.get("GH_REPO") or os.environ.get("GITHUB_REPOSITORY") or ""
        max_retries = args.max_retries
        env_max = (os.environ.get("MAX_AUTOFIX_RETRIES") or "").strip()
        if env_max:
            try:
                max_retries = int(env_max)
            except ValueError:
                print(
                    f"[factory-engine] Ignoring invalid MAX_AUTOFIX_RETRIES={env_max!r}",
                    file=sys.stderr,
                )
        telemetry_holder: list[StageTelemetry] = []
        result: CodeFixResult | None = None
        try:
            result = run_code_fix(
                target_dir=target_dir,
                factory_dir=factory_dir,
                cursor_api_key=os.environ.get("CURSOR_API_KEY", ""),
                repo=repo,
                pr_number=int(raw_pr),
                head_ref=head_ref,
                trigger_source=args.trigger_source,
                feedback=feedback,
                max_retries=max_retries,
                pr_url=os.environ.get("PR_URL", ""),
                cursor_model=(
                    args.cursor_model
                    if args.cursor_model is not None
                    else os.environ.get("CURSOR_MODEL", "")
                ),
                requirement_id=_optional_id(args.requirement_id, "REQUIREMENT_ID"),
                run_url=args.run_url or os.environ.get("RUN_URL", ""),
                gh_run_id=_optional_id(args.gh_run_id, "GITHUB_RUN_ID"),
                dry_run=args.dry_run,
                telemetry_holder=telemetry_holder,
            )
        finally:
            _publish_stage_telemetry(
                result.stage_telemetry if result is not None else None,
                telemetry_holder,
            )
        print(
            f"[factory-engine] fix-pr complete: pr=#{result.pr_number} "
            f"source={result.trigger_source} dispatched={result.dispatched} "
            f"limit_reached={result.limit_reached}"
        )
        return 0

    print(
        f"[factory-engine] Stage '{args.command}' placeholder "
        f"(target_dir={target_dir}, factory_dir={factory_dir})"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
