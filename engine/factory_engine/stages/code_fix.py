"""Automated and manual PR code-fix stage (`factory-engine fix-pr`)."""

from __future__ import annotations

import logging
import re
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import httpx

from factory_engine.coders.base import format_coder_model_used
from factory_engine.coders.router import CoderRouter
from factory_engine.config import FactoryConfig, load_config, resolve_coder_routes
from factory_engine.github.api import GitHubClient
from factory_engine.github.callback import CallbackPayload, post_workflow_callback
from factory_engine.llm.telemetry import StageTelemetry, build_stage_telemetry
from factory_engine.prompts.loader import load_prompts

_FIX_BRANCH_PREFIX_RE = re.compile(r"^(cursor|feat|feature|fix)/", re.IGNORECASE)
_TIMESTAMP_TAIL_RE = re.compile(r"^\d{8}-\d{6}-(.+)$")
_TRAILING_HEX_SUFFIX_RE = re.compile(r"-[a-f0-9]{4,8}$")

TriggerSource = Literal["auto", "manual"]
_AUTOFIX_MARKER_RE = re.compile(r"<!--\s*factory-autofix-attempt:\s*(\d+)\s*-->")

logger = logging.getLogger(__name__)

# Fits the current 10-minute reusable code-fix job; overridden by env or route timeout_sec.
CODER_CLI_TIMEOUT_SEC_FIX = 540


class CodeFixError(RuntimeError):
    """Raised when dispatching a PR code-fix agent fails."""


@dataclass(frozen=True)
class CodeFixResult:
    """Outcome of executing the `code_fix` stage."""

    pr_number: int
    head_ref: str
    slug: str
    trigger_source: TriggerSource
    attempt_number: int
    max_retries: int
    dispatched: bool
    limit_reached: bool
    cursor_agent_id: str | None
    cursor_run_id: str | None
    cursor_tracking_url: str | None
    comment_url: str | None
    stage_telemetry: StageTelemetry | None = None


def _code_fix_telemetry(
    started: float,
    *,
    dispatched: bool,
) -> StageTelemetry:
    wall_ms = max(0, int((time.monotonic() - started) * 1000))
    return build_stage_telemetry(
        "code_fix",
        [],
        wall_clock_ms=wall_ms,
        status_override="success" if dispatched else "failed",
    )


def slug_from_fix_head_ref(head_ref: str, pr_number: int) -> str:
    """Derive the requirement slug for fix callbacks from a PR head branch name."""
    normalized = head_ref.strip().lower()
    remainder = _FIX_BRANCH_PREFIX_RE.sub("", normalized, count=1)

    marker_stripped = False
    if remainder.startswith("implement-"):
        remainder = remainder[len("implement-") :]
        marker_stripped = True

    ts_match = _TIMESTAMP_TAIL_RE.match(remainder)
    if ts_match:
        remainder = ts_match.group(1)
        marker_stripped = True

    if marker_stripped:
        without_hex = _TRAILING_HEX_SUFFIX_RE.sub("", remainder)
        if without_hex:
            remainder = without_hex

    slug = remainder[:40].rstrip("-")
    if not slug:
        slug = f"pr-{pr_number}"[:40]
    return slug


def count_autofix_attempts(comments: list[dict[str, Any]]) -> int:
    """Count prior automatic fix attempts from trusted PR issue comments."""
    from factory_engine.trusted_comments import is_trusted_factory_comment

    max_marker = 0
    marker_hits = 0
    for comment in comments:
        if not is_trusted_factory_comment(comment):
            continue
        body = comment.get("body") or ""
        for raw_num in _AUTOFIX_MARKER_RE.findall(body):
            marker_hits += 1
            max_marker = max(max_marker, int(raw_num))
    return max(max_marker, marker_hits)


def extract_fix_feedback(raw_feedback: str) -> str:
    """Normalize `/fix` comment text or automated review/test summary."""
    text = raw_feedback.strip()
    text = re.sub(r"^/fix(?=\s|$)", "", text, count=1, flags=re.IGNORECASE).strip()
    return text or "Address the blocking review findings and failing checks on this PR."


CoderFixPromptStyle = Literal["cloud_agent", "local_cli"]


def build_code_fix_prompt(
    pr_number: int,
    head_ref: str,
    feedback: str,
    config: FactoryConfig,
    factory_dir: Path,
    *,
    coder_provider: CoderFixPromptStyle = "cloud_agent",
) -> str:
    """Construct the fix prompt for cloud agents or local CLI coders."""
    bundle = load_prompts(factory_dir, config.archetype, "coder")
    test_rule = (
        f"run `{config.test_command}` until all checks pass"
        if config.test_command
        else "verify all relevant tests and checks pass"
    )
    protected = ", ".join(config.protected_paths)

    if coder_provider == "local_cli":
        workflow_rules = (
            "Rules:\n"
            f"1. Resolve every issue described in the feedback below and {test_rule}.\n"
            "2. Leave all file changes **uncommitted** in the working tree; do NOT run "
            "`git commit`, `git push`, `git checkout`, or `gh pr create`. The orchestrator "
            f"checks out `{head_ref}`, commits fix changes, and pushes to that branch.\n"
            f"3. Do NOT modify protected paths: {protected}.\n"
            "4. Keep changes tightly scoped to the reported failures or requested fixes."
        )
        intro = (
            f"Fix Pull Request #{pr_number} on branch `{head_ref}`.\n"
            "Do NOT open a new Pull Request; the orchestrator pushes fix commits to "
            f"`{head_ref}` after you finish."
        )
    else:
        workflow_rules = (
            "Rules:\n"
            f"1. Resolve every issue described in the feedback below and {test_rule}.\n"
            f"2. Do NOT modify protected paths: {protected}.\n"
            "3. Keep changes tightly scoped to the reported failures or requested fixes."
        )
        intro = (
            f"Fix Pull Request #{pr_number} directly on its existing branch `{head_ref}`.\n"
            f"Do NOT open a new Pull Request; push your fix commits to `{head_ref}`."
        )

    parts = [
        bundle.stage_prompt or "You are the Software Developer Agent for this repository.",
        intro,
        workflow_rules,
        f"### Feedback / Failures to Fix\n{feedback}",
    ]
    if bundle.archetype_skill:
        parts.append(f"### Archetype Guidelines ({config.archetype})\n{bundle.archetype_skill}")

    return "\n\n".join(parts)


def _format_dispatch_comment(
    trigger_source: TriggerSource,
    attempt_number: int,
    max_retries: int,
    tracking_url: str | None,
    provider_line: str,
) -> str:
    tracking_line = (
        f"- **Track progress:** {tracking_url}"
        if tracking_url
        else "- **Dispatch:** In progress on the runner"
    )
    if trigger_source == "auto":
        return (
            f"<!-- factory-autofix-attempt: {attempt_number} -->\n"
            f"{provider_line}\n"
            f"## Automated PR Fix Dispatched (Attempt {attempt_number}/{max_retries})\n\n"
            "Blocking CI or `[P0]` review issues were detected. "
            "A coding agent has been dispatched to push fixes to this branch.\n\n"
            f"{tracking_line}\n"
        )
    return (
        f"{provider_line}\n"
        "## Manual `/fix` Dispatched\n\n"
        "A coding agent has been dispatched from your `/fix` comment "
        "to push updates to this branch.\n\n"
        f"{tracking_line}\n"
    )


def _format_escalation_comment(max_retries: int, feedback: str) -> str:
    snippet = feedback.strip()[:1500]
    return (
        "## Automated Fix Limit Reached — Human Review Required\n\n"
        f"The automated fix loop has reached the maximum of **{max_retries}** automatic retries "
        "without resolving all blocking issues.\n\n"
        "### Remaining Blockers\n"
        f"{snippet}\n\n"
        "Push a manual fix or comment `/fix <instructions>` to trigger a manual override.\n"
    )


def run_code_fix(
    target_dir: Path,
    factory_dir: Path,
    cursor_api_key: str,
    repo: str,
    pr_number: int,
    head_ref: str,
    trigger_source: TriggerSource = "manual",
    feedback: str = "",
    max_retries: int = 2,
    pr_url: str = "",
    cursor_model: str = "",
    requirement_id: str | None = None,
    run_url: str = "",
    gh_run_id: str | None = None,
    timeout_sec: float = 60.0,
    github_client: GitHubClient | None = None,
    http_client: httpx.Client | None = None,
    dry_run: bool = False,
    telemetry_holder: list[StageTelemetry] | None = None,
    coder_router: CoderRouter | None = None,
    github_token: str | None = None,
) -> CodeFixResult:
    """Dispatch a Cursor Cloud Agent to fix an open PR, enforcing auto-fix retry caps."""
    if max_retries < 0:
        raise ValueError("max_retries must be non-negative.")

    stage_started = time.monotonic()
    target_path = Path(target_dir).resolve()
    factory_path = Path(factory_dir).resolve()
    config = load_config(target_path)

    slug = slug_from_fix_head_ref(head_ref, pr_number) if head_ref.strip() else f"pr-{pr_number}"
    normalized_feedback = extract_fix_feedback(feedback)
    effective_repo_url = f"https://github.com/{repo}" if repo else ""
    effective_pr_url = pr_url.strip() or (
        f"https://github.com/{repo}/pull/{pr_number}" if repo else ""
    )

    gh = github_client or GitHubClient(repo=repo or None)

    attempt_count = 0
    if not dry_run:
        comments = gh.list_pr_comments(pr_number)
        attempt_count = count_autofix_attempts(comments)

    if trigger_source == "auto" and attempt_count >= max_retries:
        comment_url: str | None = None
        if not dry_run:
            esc_body = _format_escalation_comment(max_retries, normalized_feedback)
            created = gh.comment_on_pr(pr_number, esc_body)
            comment_url = created.get("html_url")
            _send_fix_callback(
                repo=repo,
                slug=slug,
                status="NEEDS_HUMAN",
                pr_number=pr_number,
                branch_name=head_ref,
                requirement_id=requirement_id,
                gh_run_id=gh_run_id,
                gh_run_url=run_url or None,
                failure_reason=f"Auto-fix limit ({max_retries}) reached.",
            )
        return CodeFixResult(
            pr_number=pr_number,
            head_ref=head_ref,
            slug=slug,
            trigger_source=trigger_source,
            attempt_number=attempt_count,
            max_retries=max_retries,
            dispatched=False,
            limit_reached=True,
            cursor_agent_id=None,
            cursor_run_id=None,
            cursor_tracking_url=None,
            comment_url=comment_url,
            stage_telemetry=_code_fix_telemetry(stage_started, dispatched=False),
        )

    prompt_text = build_code_fix_prompt(
        pr_number=pr_number,
        head_ref=head_ref,
        feedback=normalized_feedback,
        config=config,
        factory_dir=factory_path,
        coder_provider="cloud_agent",
    )
    prompt_local = build_code_fix_prompt(
        pr_number=pr_number,
        head_ref=head_ref,
        feedback=normalized_feedback,
        config=config,
        factory_dir=factory_path,
        coder_provider="local_cli",
    )

    if dry_run:
        return CodeFixResult(
            pr_number=pr_number,
            head_ref=head_ref,
            slug=slug,
            trigger_source=trigger_source,
            attempt_number=attempt_count + (1 if trigger_source == "auto" else 0),
            max_retries=max_retries,
            dispatched=False,
            limit_reached=False,
            cursor_agent_id=None,
            cursor_run_id=None,
            cursor_tracking_url=None,
            comment_url=None,
            stage_telemetry=_code_fix_telemetry(stage_started, dispatched=False),
        )

    cursor_stage_model = cursor_model.strip() if cursor_model and cursor_model.strip() else None

    router = coder_router
    if router is None:
        router = CoderRouter(routes=resolve_coder_routes(config, "fix"))
    token = (github_token or getattr(gh, "token", None) or "").strip()

    task_context = {
        "name": f"Fix PR #{pr_number} ({slug})",
        "prompt": prompt_text,
        "repo_url": effective_repo_url,
        "pr_url": effective_pr_url,
        "repo": repo,
        "mode": "fix",
        "pr_head_ref": head_ref,
        "model": cursor_stage_model,
        "target_dir": str(target_path),
        "cursor_api_key": cursor_api_key,
        "timeout_sec": timeout_sec,
        "http_client": http_client,
        "protected_paths": config.protected_paths,
        "github_token": token,
        "plan_id": slug,
        "gemini_cli_timeout_sec": CODER_CLI_TIMEOUT_SEC_FIX,
        "cli_timeout_sec": CODER_CLI_TIMEOUT_SEC_FIX,
        "prompt_local_cli": prompt_local,
    }
    try:
        launch = router.dispatch(task_context)
    except Exception as exc:  # noqa: BLE001
        err_msg = str(exc)
        failed_telemetry = _code_fix_telemetry(stage_started, dispatched=False)
        if telemetry_holder is not None:
            telemetry_holder.append(failed_telemetry)
        if trigger_source == "auto" and not dry_run:
            failed_attempt = attempt_count + 1
            try:
                fail_body = (
                    f"<!-- factory-autofix-attempt: {failed_attempt} -->\n"
                    f"Auto-fix dispatch failed (attempt {failed_attempt}/{max_retries}): "
                    f"{err_msg[:500]}"
                )
                gh.comment_on_pr(pr_number, fail_body)
            except Exception as comment_exc:  # noqa: BLE001
                logger.warning("Failed to post auto-fix failure marker: %s", comment_exc)
        _send_fix_callback(
            repo=repo,
            slug=slug,
            status="FAILED",
            pr_number=pr_number,
            branch_name=head_ref,
            requirement_id=requirement_id,
            gh_run_id=gh_run_id,
            gh_run_url=run_url or None,
            failure_reason=err_msg,
        )
        raise CodeFixError(err_msg) from exc

    provider_line = f"Provider: {router.last_used_provider or launch.provider}"
    used_model = router.last_used_model
    if used_model:
        provider_line += f" ({used_model})"
    if router.fallback_from:
        provider_line += f" (fallback from {router.fallback_from})"
    logger.info("%s", provider_line)

    next_attempt = attempt_count + 1 if trigger_source == "auto" else attempt_count
    ack_body = _format_dispatch_comment(
        trigger_source=trigger_source,
        attempt_number=next_attempt,
        max_retries=max_retries,
        tracking_url=launch.tracking_url,
        provider_line=provider_line,
    )
    created_comment = gh.comment_on_pr(pr_number, ack_body)
    comment_url = created_comment.get("html_url")

    _send_fix_callback(
        repo=repo,
        slug=slug,
        status="RUNNING",
        pr_number=pr_number,
        branch_name=head_ref,
        requirement_id=requirement_id,
        gh_run_id=gh_run_id,
        gh_run_url=run_url or None,
        cursor_agent_id=launch.agent_id,
        cursor_run_id=launch.run_id,
        cursor_tracking_url=launch.tracking_url,
        model_used=format_coder_model_used(
            launch.provider, launch.model or router.last_used_model
        ),
    )

    agent_id = launch.agent_id
    run_id = launch.run_id
    tracking_url = launch.tracking_url

    return CodeFixResult(
        pr_number=pr_number,
        head_ref=head_ref,
        slug=slug,
        trigger_source=trigger_source,
        attempt_number=next_attempt,
        max_retries=max_retries,
        dispatched=True,
        limit_reached=False,
        cursor_agent_id=agent_id,
        cursor_run_id=run_id,
        cursor_tracking_url=tracking_url,
        comment_url=comment_url,
        stage_telemetry=_code_fix_telemetry(stage_started, dispatched=True),
    )


def _send_fix_callback(
    repo: str,
    slug: str,
    status: str,
    pr_number: int,
    branch_name: str,
    requirement_id: str | None = None,
    gh_run_id: str | None = None,
    gh_run_url: str | None = None,
    cursor_agent_id: str | None = None,
    cursor_run_id: str | None = None,
    cursor_tracking_url: str | None = None,
    failure_reason: str | None = None,
    model_used: str | None = None,
) -> None:
    if "/" not in repo:
        return
    owner, repo_name = repo.split("/", 1)

    canonical_requirement_id: str | None = None
    if requirement_id is not None:
        stripped_id = requirement_id.strip()
        if stripped_id:
            try:
                canonical_requirement_id = str(uuid.UUID(stripped_id))
            except ValueError:
                pass

    wire_slug = slug[:40].rstrip("-")
    if not wire_slug:
        wire_slug = f"pr-{pr_number}"[:40]

    payload = CallbackPayload(
        repoOwner=owner,
        repoName=repo_name,
        slug=wire_slug,
        requirementId=canonical_requirement_id,
        stage="coding",
        status=status,
        prNumber=pr_number,
        branchName=branch_name,
        ghRunId=gh_run_id,
        ghRunUrl=gh_run_url,
        cursorAgentId=cursor_agent_id,
        cursorRunId=cursor_run_id,
        cursorTrackingUrl=cursor_tracking_url,
        failureReason=failure_reason,
        modelUsed=model_used,
    )
    try:
        post_workflow_callback(payload)
    except Exception as exc:  # noqa: BLE001
        print(f"[code-fix] Warning: callback failed: {exc}")
