"""Plan revision stage (`factory-engine revise`)."""

from __future__ import annotations

import datetime
import json
import logging
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from factory_engine.coders.cursor import CursorCloudCoder
from factory_engine.config import FactoryConfig, load_config
from factory_engine.github.api import GitHubClient
from factory_engine.github.callback import CallbackPayload, post_workflow_callback
from factory_engine.llm.client import LLMClient, LLMError, strip_code_fences
from factory_engine.llm.telemetry import StageTelemetry, append_pr_telemetry_footer
from factory_engine.planning.dag import PlanManifest, extract_plan_manifest
from factory_engine.prompts.loader import load_prompts
from factory_engine.stages.planner import (
    _scrub_secrets,  # noqa: F401 — re-export surface for stage modules
    _scrubbed_failure_reason,
    count_open_questions,
    format_cursor_plan_manifest_instructions,
    resolve_plan_path,
)

logger = logging.getLogger(__name__)

_BOT_NAME = "github-actions[bot]"
_BOT_EMAIL = "41898282+github-actions[bot]@users.noreply.github.com"

_DEFAULT_REVISE_SYSTEM_PROMPT = """You are a software planning assistant.
A user has requested revisions on an existing draft software plan.
Revise the plan by applying the feedback thoroughly while keeping existing decisions that are \
still valid.

Instructions:
1. Return the COMPLETE revised Markdown document.
2. Preserve the YAML frontmatter at the very top (`---`), keeping existing fields (plan_id, \
status: draft, created_at, model, route_name, workflow_run_url, requirement).
3. Add or update the frontmatter field revised_at with the timestamp provided in the user message.
4. Keep the human review header right below the frontmatter.
5. Do not claim to have inspected a repository.
6. Do not write or execute code.
7. Output only the revised markdown text. Do not wrap the entire response in triple backticks."""


@dataclass(frozen=True)
class ReviseResult:
    """Outcome of executing the `planner_revise` stage."""

    plan_id: str
    slug: str
    plan_path: str
    branch_name: str
    pr_number: int
    commit_sha: str | None
    comment_url: str | None
    open_questions_count: int
    model_used: str
    route_name: str
    stage_telemetry: StageTelemetry | None = None


def extract_revise_feedback(comment_body: str) -> str:
    """Extract non-empty feedback following `/revise`."""
    feedback = comment_body.strip()
    if feedback.startswith("/revise"):
        feedback = feedback[len("/revise"):].strip()
    if not feedback:
        raise ValueError("Feedback following /revise is empty.")
    return feedback


def extract_slug_from_plan_id(plan_id: str) -> str:
    """Strip optional `YYYYMMDD-HHMMSS-` prefix from `plan_id` to recover slug."""
    match = re.match(r"^\d{8}-\d{6}-(.+)$", plan_id)
    raw = match.group(1) if match else plan_id
    return raw[:40]


def build_revise_prompts(
    current_plan: str,
    feedback: str,
    revised_at: str,
    config: FactoryConfig,
    factory_dir: Path,
    target_dir: Path | None = None,
) -> tuple[str, str]:
    """Construct `(system_prompt, user_prompt)` for revising an existing plan."""
    bundle = load_prompts(factory_dir, config.archetype, "planner-revise")
    system_prompt = bundle.stage_prompt or _DEFAULT_REVISE_SYSTEM_PROMPT
    if bundle.archetype_skill:
        system_prompt = (
            f"{system_prompt}\n\n"
            f"### Archetype Guidelines ({config.archetype})\n"
            f"{bundle.archetype_skill}"
        )
    user_prompt = (
        f'revised_at: "{revised_at}"\n\n'
        f"Existing Plan Document:\n"
        f"{current_plan}\n\n"
        f"User Feedback:\n"
        f"{feedback}\n"
    )
    if target_dir is not None:
        from factory_engine.primitives import render_primitives_context

        primitives_block = render_primitives_context(target_dir, match_mode="all")
        if primitives_block:
            user_prompt += f"\n{primitives_block}"
    return system_prompt, user_prompt


def resolve_requirement_for_cursor_revise(current_plan: str, full_plan_path: Path) -> str:
    """Requirement text for Cursor revise sidecar instructions (frontmatter, then sidecar)."""
    from factory_engine.stages.plan_review import extract_requirement_text

    hint = extract_requirement_text(current_plan, None).strip()
    if hint:
        return hint
    sidecar = full_plan_path.with_suffix(".plan.json")
    if sidecar.is_file():
        try:
            parsed = json.loads(sidecar.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return ""
        if isinstance(parsed, dict):
            existing = parsed.get("requirement")
            if isinstance(existing, str) and existing.strip():
                return existing.strip()
    return ""


def build_cursor_revise_prompt(
    system_prompt: str,
    user_prompt: str,
    rel_plan_path: str,
    rel_manifest_path: str,
    plan_id: str,
    slug: str,
    requirement: str = "",
) -> str:
    """Build the full plan-revision instruction for Cursor Cloud Agent."""
    manifest_rules = format_cursor_plan_manifest_instructions(
        rel_manifest_path=rel_manifest_path,
        plan_id=plan_id,
        slug=slug,
        requirement=requirement,
    )
    preserve_req = ""
    if not requirement.strip():
        preserve_req = (
            "When updating the sidecar, preserve the existing `requirement` field unchanged "
            "unless you are deliberately rewriting scope from the `/revise` feedback.\n"
        )
    return (
        f"{system_prompt}\n\n"
        f"{user_prompt}\n\n"
        f"### Cursor Plan Revision Output Instructions\n"
        f"Update ONLY `{rel_plan_path}` (preserving `status: draft`, Clarifying Questions "
        f"with recommended defaults, Scope, Acceptance Criteria, Steps, Verification) "
        f"and `{rel_manifest_path}` when present (for `{plan_id}` / `{slug}`).\n"
        f"{preserve_req}"
        f"{manifest_rules}\n"
        f"Do not modify any other files in the repository."
    )


def format_revise_reply(
    plan_path: str,
    model: str,
    route_name: str,
    commit_sha: str,
    run_url: str,
    changed: bool = True,
) -> str:
    """Format the PR comment reply after processing a plan revision."""
    summary_line = (
        "The draft plan has been updated per your `/revise` comment."
        if changed
        else "Evaluated your `/revise` comment; no file changes were needed."
    )
    return (
        f"## Plan Revised from Feedback\n\n"
        f"{summary_line}\n\n"
        f"- **File:** `{plan_path}`\n"
        f"- **Model:** `{model}` (route: `{route_name}`)\n"
        f"- **Commit:** `{commit_sha}`\n"
        f"- **Workflow Run:** {run_url}\n\n"
        f"Review the updated Markdown document in the **Files changed** tab.\n"
    )


def _run_git(args: list[str], cwd: Path) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=True,
        text=True,
        capture_output=True,
    )
    return proc.stdout.strip()


def run_revise(
    target_dir: Path,
    factory_dir: Path,
    pr_number: int,
    head_ref: str,
    comment_body: str,
    requirement_id: str | None = None,
    model_override: str | None = None,
    run_url: str = "",
    gh_run_id: str | None = None,
    github_client: GitHubClient | None = None,
    llm_client: LLMClient | None = None,
    dry_run: bool = False,
    telemetry_holder: list[StageTelemetry] | None = None,
    cursor_coder: CursorCloudCoder | None = None,
) -> ReviseResult:
    """Execute the `planner_revise` stage on an open `plan/*` PR."""
    if not head_ref.startswith("plan/"):
        raise ValueError(f"PR headRefName '{head_ref}' does not start with 'plan/'.")

    plan_id = head_ref.removeprefix("plan/")
    slug = extract_slug_from_plan_id(plan_id)
    feedback = extract_revise_feedback(comment_body)

    target_path = Path(target_dir).resolve()
    factory_path = Path(factory_dir).resolve()
    config = load_config(target_path)
    full_plan_path, rel_plan_path = resolve_plan_path(target_path, config.plan_dir, plan_id)

    if not full_plan_path.is_file():
        raise FileNotFoundError(f"Plan file not found: {rel_plan_path}")

    current_plan = full_plan_path.read_text(encoding="utf-8")
    revise_requirement = resolve_requirement_for_cursor_revise(current_plan, full_plan_path)
    revised_at = datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

    from factory_engine.primitives import validate_primitives

    validate_primitives(target_path)

    gh = github_client or GitHubClient()
    llm = llm_client or LLMClient()

    system_prompt, user_prompt = build_revise_prompts(
        current_plan=current_plan,
        feedback=feedback,
        revised_at=revised_at,
        config=config,
        factory_dir=factory_path,
        target_dir=target_path,
    )

    stages_plan_cfg = config.stages.plan if config.stages else None
    staged_revise_text: str | None = None
    staged_model: str | None = None
    staged_route: str | None = None
    stages_telemetry: StageTelemetry | None = None

    plan_provider = os.getenv("PLAN_PROVIDER", "auto").strip().lower()
    cursor_key = os.getenv("CURSOR_API_KEY", "").strip()

    if stages_plan_cfg is not None:
        from factory_engine.llm.stage_orchestrator import (
            StageCloudDelegateSuccess,
            run_configured_llm_stage,
        )

        def _revise_cursor_cloud_bridge(plan_model: str | None) -> str:
            if not cursor_key:
                from factory_engine.cursor.client import CursorClientError

                raise CursorClientError("HTTP 503: CURSOR_API_KEY not configured")

            effective_model = (
                (plan_model or "").strip()
                or (os.getenv("PLAN_MODEL") or "").strip()
                or (model_override or "").strip()
                or (stages_plan_cfg.model if stages_plan_cfg else None)
                or None
            )
            rel_manifest_path = f"{rel_plan_path[:-3]}.plan.json"
            cursor_prompt = build_cursor_revise_prompt(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                rel_plan_path=rel_plan_path,
                rel_manifest_path=rel_manifest_path,
                plan_id=plan_id,
                slug=slug,
                requirement=revise_requirement,
            )
            server_url = os.environ.get("GITHUB_SERVER_URL", "https://github.com").rstrip(
                "/"
            )
            repo_url = os.environ.get("REPO_URL") or (
                f"{server_url}/{gh.repo}" if gh.repo else ""
            )
            pr_url = f"{repo_url.rstrip('/')}/pull/{pr_number}" if repo_url else ""
            coder = cursor_coder or CursorCloudCoder(model=effective_model)
            launch = coder.dispatch(
                {
                    "mode": "fix",
                    "name": f"Revise Plan {plan_id}",
                    "prompt": cursor_prompt,
                    "repo_url": repo_url,
                    "pr_url": pr_url,
                    "starting_ref": head_ref,
                    "model": effective_model,
                    "cursor_api_key": cursor_key,
                }
            )
            comment_url: str | None = None
            if launch.tracking_url:
                created_comment = gh.comment_on_pr(
                    pr_number,
                    f"Cursor Cloud Agent started: {launch.tracking_url}",
                )
                comment_url = created_comment.get("html_url")
            _send_revise_callback(
                gh=gh,
                slug=slug,
                status="PR_OPEN",
                requirement_id=requirement_id,
                gh_run_id=gh_run_id,
                gh_run_url=run_url or None,
                plan_path=rel_plan_path,
                branch_name=head_ref,
                pr_number=pr_number,
                model_used=effective_model or "cursor",
                cursor_agent_id=launch.agent_id,
                cursor_run_id=launch.run_id,
                cursor_tracking_url=launch.tracking_url,
            )
            raise StageCloudDelegateSuccess(
                ReviseResult(
                    plan_id=plan_id,
                    slug=slug,
                    plan_path=rel_plan_path,
                    branch_name=head_ref,
                    pr_number=pr_number,
                    commit_sha=None,
                    comment_url=comment_url,
                    open_questions_count=0,
                    model_used=effective_model or "cursor",
                    route_name="cursor",
                    stage_telemetry=None,
                )
            )

        try:
            staged = run_configured_llm_stage(
                config=config,
                stage="plan",
                llm=llm,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                telemetry_stage_name="planner_revise",
                model_override=(model_override or "").strip() or None,
                cursor_cloud_bridge=_revise_cursor_cloud_bridge if not dry_run else None,
            )
        except StageCloudDelegateSuccess as delegated:
            return delegated.result
        except LLMError as exc:
            stages_telemetry = llm.last_telemetry
            if telemetry_holder is not None and stages_telemetry is not None:
                telemetry_holder.append(stages_telemetry)
            if not dry_run:
                _send_revise_callback(
                    gh=gh,
                    slug=slug,
                    status="FAILED",
                    requirement_id=requirement_id,
                    gh_run_id=gh_run_id,
                    gh_run_url=run_url or None,
                    plan_path=rel_plan_path,
                    branch_name=head_ref,
                    pr_number=pr_number,
                    failure_reason=_scrubbed_failure_reason(str(exc), cursor_key, gh.token),
                )
            raise
        except Exception as exc:
            from factory_engine.coders.router import _auth_fatal_status

            if not _auth_fatal_status(exc):
                raise
            stages_telemetry = llm.last_telemetry
            if telemetry_holder is not None and stages_telemetry is not None:
                telemetry_holder.append(stages_telemetry)
            if not dry_run:
                _send_revise_callback(
                    gh=gh,
                    slug=slug,
                    status="FAILED",
                    requirement_id=requirement_id,
                    gh_run_id=gh_run_id,
                    gh_run_url=run_url or None,
                    plan_path=rel_plan_path,
                    branch_name=head_ref,
                    pr_number=pr_number,
                    failure_reason=_scrubbed_failure_reason(str(exc), cursor_key, gh.token),
                )
            raise LLMError("Configured stage auth failure") from exc

        if staged is not None:
            staged_revise_text = staged.text
            staged_model = staged.model
            staged_route = staged.route_name
            stages_telemetry = staged.stage_telemetry
            if telemetry_holder is not None:
                telemetry_holder.append(stages_telemetry)

    use_cursor = stages_plan_cfg is None and (
        plan_provider == "cursor"
        or (plan_provider == "auto" and bool(cursor_key))
    )

    if use_cursor and not dry_run:
        plan_model = (
            (os.getenv("PLAN_MODEL") or "").strip()
            or (model_override or "").strip()
            or (stages_plan_cfg.model if stages_plan_cfg else None)
            or None
        )
        rel_manifest_path = f"{rel_plan_path[:-3]}.plan.json"
        cursor_prompt = build_cursor_revise_prompt(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            rel_plan_path=rel_plan_path,
            rel_manifest_path=rel_manifest_path,
            plan_id=plan_id,
            slug=slug,
            requirement=revise_requirement,
        )
        server_url = os.environ.get("GITHUB_SERVER_URL", "https://github.com").rstrip("/")
        repo_url = os.environ.get("REPO_URL") or (f"{server_url}/{gh.repo}" if gh.repo else "")
        pr_url = f"{repo_url.rstrip('/')}/pull/{pr_number}" if repo_url else ""
        coder = cursor_coder or CursorCloudCoder(model=plan_model)
        try:
            launch = coder.dispatch(
                {
                    "mode": "fix",
                    "name": f"Revise Plan {plan_id}",
                    "prompt": cursor_prompt,
                    "repo_url": repo_url,
                    "pr_url": pr_url,
                    "starting_ref": head_ref,
                    "model": plan_model,
                    "cursor_api_key": cursor_key,
                }
            )
        except Exception as exc:  # noqa: BLE001
            from factory_engine.coders.router import _is_fallback_error

            if plan_provider == "auto" and _is_fallback_error(exc):
                logger.warning(
                    "Cursor revise dispatch failed (%s); falling back to HTTP LLM waterfall.",
                    type(exc).__name__,
                )
            else:
                _send_revise_callback(
                    gh=gh,
                    slug=slug,
                    status="FAILED",
                    requirement_id=requirement_id,
                    gh_run_id=gh_run_id,
                    gh_run_url=run_url or None,
                    plan_path=rel_plan_path,
                    branch_name=head_ref,
                    pr_number=pr_number,
                    failure_reason=_scrubbed_failure_reason(str(exc), cursor_key, gh.token),
                )
                raise
        else:
            comment_url: str | None = None
            if launch.tracking_url:
                created_comment = gh.comment_on_pr(
                    pr_number,
                    f"Cursor Cloud Agent started: {launch.tracking_url}",
                )
                comment_url = created_comment.get("html_url")
            _send_revise_callback(
                gh=gh,
                slug=slug,
                status="PR_OPEN",
                requirement_id=requirement_id,
                gh_run_id=gh_run_id,
                gh_run_url=run_url or None,
                plan_path=rel_plan_path,
                branch_name=head_ref,
                pr_number=pr_number,
                model_used=plan_model or "cursor",
                cursor_agent_id=launch.agent_id,
                cursor_run_id=launch.run_id,
                cursor_tracking_url=launch.tracking_url,
            )
            return ReviseResult(
                plan_id=plan_id,
                slug=slug,
                plan_path=rel_plan_path,
                branch_name=head_ref,
                pr_number=pr_number,
                commit_sha=None,
                comment_url=comment_url,
                open_questions_count=0,
                model_used=plan_model or "cursor",
                route_name="cursor",
                stage_telemetry=None,
            )

    stage_telemetry: StageTelemetry | None = None
    if staged_revise_text is not None:
        stage_telemetry = stages_telemetry
        revised_text = strip_code_fences(staged_revise_text)
        llm_model = staged_model or "unknown"
        llm_route = staged_route or "stages"
    elif stages_plan_cfg is not None:
        raise LLMError("All configured stages.plan routes failed")
    else:
        try:
            response = llm.generate(
                profile="planner",
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                model_override=model_override or None,
            )
            stage_telemetry = llm.build_stage_telemetry("planner_revise")
        except Exception as exc:
            stage_telemetry = llm.build_stage_telemetry(
                "planner_revise", status_override="failed"
            )
            if telemetry_holder is not None:
                telemetry_holder.append(stage_telemetry)
            if not dry_run:
                _send_revise_callback(
                    gh=gh,
                    slug=slug,
                    status="FAILED",
                    requirement_id=requirement_id,
                    gh_run_id=gh_run_id,
                    gh_run_url=run_url or None,
                    plan_path=rel_plan_path,
                    branch_name=head_ref,
                    pr_number=pr_number,
                    failure_reason=_scrubbed_failure_reason(str(exc), cursor_key, gh.token),
                )
            raise

        revised_text = strip_code_fences(response.text)
        llm_model = response.model
        llm_route = response.route_name
    open_questions = count_open_questions(revised_text)
    full_plan_path.write_text(revised_text + "\n", encoding="utf-8")

    rel_manifest_path = f"{rel_plan_path[:-3]}.plan.json"
    full_manifest_path = full_plan_path.with_suffix(".plan.json")
    manifest: PlanManifest | None = None
    try:
        manifest = extract_plan_manifest(
            revised_text,
            plan_id=plan_id,
            slug=slug,
            requirement=slug,
        )
    except ValueError as exc:
        print(f"[planner-revise] Warning: ignoring invalid plan-manifest block: {exc}")

    files_to_stage = [rel_plan_path]
    if manifest is not None:
        full_manifest_path.write_text(
            manifest.model_dump_json(indent=2) + "\n",
            encoding="utf-8",
        )
        files_to_stage.append(rel_manifest_path)
    elif full_manifest_path.exists():
        full_manifest_path.unlink()
        files_to_stage.append(rel_manifest_path)

    commit_sha: str | None = None
    comment_url: str | None = None

    if not dry_run:
        _run_git(["config", "user.name", _BOT_NAME], cwd=target_path)
        _run_git(["config", "user.email", _BOT_EMAIL], cwd=target_path)
        _run_git(["add", "-A", "--", *files_to_stage], cwd=target_path)
        diff_check = subprocess.run(
            ["git", "diff", "--cached", "--quiet", "--", *files_to_stage],
            cwd=target_path,
            check=False,
        )
        has_changes = diff_check.returncode != 0
        if has_changes:
            _run_git(
                [
                    "commit",
                    "--only",
                    *files_to_stage,
                    "-m",
                    f"plan: revise {plan_id} from PR feedback",
                ],
                cwd=target_path,
            )
            _run_git(["push", "origin", f"HEAD:{head_ref}"], cwd=target_path)
        commit_sha = _run_git(["rev-parse", "--short", "HEAD"], cwd=target_path)

        reply_body = append_pr_telemetry_footer(
            format_revise_reply(
                plan_path=rel_plan_path,
                model=llm_model,
                route_name=llm_route,
                commit_sha=commit_sha,
                run_url=run_url,
                changed=has_changes,
            ),
            stage_telemetry,
        )
        created_comment = gh.comment_on_pr(pr_number, reply_body)
        comment_url = created_comment.get("html_url")

        _send_revise_callback(
            gh=gh,
            slug=slug,
            status="PR_OPEN",
            requirement_id=requirement_id,
            gh_run_id=gh_run_id,
            gh_run_url=run_url or None,
            plan_path=rel_plan_path,
            branch_name=head_ref,
            pr_number=pr_number,
            open_questions_count=open_questions,
            model_used=llm_model,
        )

    return ReviseResult(
        plan_id=plan_id,
        slug=slug,
        plan_path=rel_plan_path,
        branch_name=head_ref,
        pr_number=pr_number,
        commit_sha=commit_sha,
        comment_url=comment_url,
        open_questions_count=open_questions,
        model_used=llm_model,
        route_name=llm_route,
        stage_telemetry=stage_telemetry,
    )


def _send_revise_callback(
    gh: GitHubClient,
    slug: str,
    status: str,
    requirement_id: str | None = None,
    gh_run_id: str | None = None,
    gh_run_url: str | None = None,
    plan_path: str | None = None,
    branch_name: str | None = None,
    pr_number: int | None = None,
    open_questions_count: int | None = None,
    model_used: str | None = None,
    failure_reason: str | None = None,
    cursor_agent_id: str | None = None,
    cursor_run_id: str | None = None,
    cursor_tracking_url: str | None = None,
) -> None:
    if "/" not in gh.repo:
        return
    owner, repo_name = gh.repo.split("/", 1)
    payload = CallbackPayload(
        repoOwner=owner,
        repoName=repo_name,
        slug=slug[:40],
        requirementId=requirement_id or None,
        stage="plan",
        status=status,
        ghRunId=gh_run_id,
        ghRunUrl=gh_run_url,
        planPath=plan_path,
        branchName=branch_name,
        prNumber=pr_number,
        openQuestionsCount=open_questions_count,
        modelUsed=model_used,
        cursorAgentId=cursor_agent_id,
        cursorRunId=cursor_run_id,
        cursorTrackingUrl=cursor_tracking_url,
        failureReason=failure_reason,
    )
    try:
        post_workflow_callback(payload)
    except Exception as exc:  # noqa: BLE001
        print(
            f"[planner-revise] Warning: callback failed: "
            f"{_scrubbed_failure_reason(str(exc), gh.token)}"
        )
