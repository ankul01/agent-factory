"""Cursor Cloud Agent trigger stage (`factory-engine trigger-coder`)."""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import httpx

from factory_engine.coders import git_ops
from factory_engine.coders.base import CoderResult, format_coder_model_used
from factory_engine.coders.router import CoderRouter
from factory_engine.config import (
    FactoryConfig,
    load_config,
    model_params_as_dicts,
    resolve_coder_routes,
)
from factory_engine.cursor.client import (
    CURSOR_AGENTS_URL,
    CursorClient,
    CursorClientError,
)
from factory_engine.cursor.model_spec import parse_cursor_model
from factory_engine.github.api import GitHubClient
from factory_engine.github.callback import CallbackPayload, post_workflow_callback
from factory_engine.planning.dag import PlanManifest, PlanTask, load_plan_manifest_dict
from factory_engine.prompts.loader import load_prompts, load_skill
from factory_engine.stages.plan_review import extract_requirement_text
from factory_engine.stages.planner import resolve_plan_path
from factory_engine.stages.planner_revise import extract_slug_from_plan_id

logger = logging.getLogger(__name__)

# Fits the 15-minute reusable trigger-coder job with checkout/setup margin.
CODER_CLI_TIMEOUT_SEC_TRIGGER = 720


class CoderTriggerError(RuntimeError):
    """Raised when triggering the Cursor Cloud Agent fails."""


@dataclass(frozen=True)
class TriggerCoderResult:
    """Outcome of executing the `trigger_coder` stage."""

    plan_id: str
    slug: str
    plan_path: str
    branch_name: str | None
    merge_commit_sha: str
    cursor_agent_id: str | None
    cursor_run_id: str | None
    cursor_tracking_url: str | None
    dispatched_tasks: list[dict[str, str | None]] = field(default_factory=list)


def resolve_approved_plan(
    target_dir: Path,
    plan_dir: str,
    head_ref: str = "",
    pr_body: str = "",
) -> tuple[str, Path, str]:
    """
    Resolve `(plan_id, full_plan_path, rel_plan_path)` inside `target_dir`.

    Prefers `head_ref` (`plan/<plan_id>`); falls back to an anchored
    `<plan_dir>/<plan_id>.md` reference in `pr_body`.
    """
    clean_dir = plan_dir.strip("/") or "docs/plans"
    if head_ref.startswith("plan/"):
        plan_id = head_ref.removeprefix("plan/").strip()
    else:
        pattern = re.compile(rf"\b{re.escape(clean_dir)}/([A-Za-z0-9._-]+)\.md\b")
        match = pattern.search(pr_body or "")
        if not match:
            raise ValueError(
                f"Unable to determine approved plan from head_ref={head_ref!r} or PR body."
            )
        plan_id = match.group(1)

    full_path, rel_path = resolve_plan_path(target_dir, clean_dir, plan_id)
    if not full_path.is_file():
        raise FileNotFoundError(f"Approved plan file not found: {rel_path}")
    return plan_id, full_path, rel_path


CoderProviderName = Literal["cursor", "gemini_cli", "local_cli"]


def _load_companion_plan_manifest(
    full_plan_path: Path,
    *,
    pr_body: str = "",
) -> PlanManifest | None:
    """Load companion `<plan_id>.plan.json` when present and valid."""
    manifest_path = full_plan_path.with_suffix(".plan.json")
    if not manifest_path.is_file():
        return None
    markdown = full_plan_path.read_text(encoding="utf-8")
    requirement_override = extract_requirement_text(markdown, pr_body)
    parsed = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(parsed, dict):
        raise ValueError("Companion plan manifest must be a JSON object.")
    plan_id = full_plan_path.stem
    slug = extract_slug_from_plan_id(plan_id)
    return load_plan_manifest_dict(
        parsed,
        plan_id=plan_id,
        slug=slug,
        requirement=requirement_override,
    )


def _single_task_owned_paths_from_manifest(manifest: PlanManifest | None) -> list[str]:
    if manifest is None or len(manifest.tasks) != 1:
        return []
    return [p for p in manifest.tasks[0].owned_paths if p and str(p).strip()]


def _format_strict_scope_file_boundary(owned_paths: list[str]) -> str:
    owned = ", ".join(owned_paths)
    return (
        "### Strict Scope & File Boundary\n"
        f"- **Allowed paths (`owned_paths`):** {owned}\n"
        "- Keep edits surgical and minimal; implement only what acceptance criteria require.\n"
        "- Do not modify files outside these `owned_paths` unless strictly required by a "
        "failing check or import; if you must, explain the exception in the PR description."
    )


def build_coder_prompt(
    plan_id: str,
    plan_path: str,
    merge_commit_sha: str,
    base_branch: str,
    config: FactoryConfig,
    factory_dir: Path,
    task: PlanTask | None = None,
    coder_provider: CoderProviderName = "cursor",
    target_dir: Path | None = None,
    *,
    full_plan_path: Path | None = None,
    pr_body: str = "",
) -> str:
    """Construct the Cursor Cloud Agent implementation prompt (single or task-scoped)."""
    bundle = load_prompts(factory_dir, config.archetype, "coder")
    test_rule = (
        f"run the full test suite (`{config.test_command}`) until all tests pass"
        if config.test_command
        else "verify all relevant tests and checks pass"
    )
    protected = ", ".join(dict.fromkeys([plan_path, *config.protected_paths]))

    if coder_provider in ("gemini_cli", "local_cli"):
        workflow_rules = (
            "Rules:\n"
            "1. Leave all file changes **uncommitted** in the working tree; do NOT run "
            "`git commit`, `git push`, `git checkout`, or `gh pr create`. The orchestrator "
            "creates the feature branch, commits, pushes, and opens the Pull Request.\n"
            f"2. Implement all tasks cleanly and {test_rule}.\n"
            f"3. Do NOT modify protected paths: {protected}.\n"
            f"4. Satisfy the specification at `{plan_path}` (approved at `{merge_commit_sha}`); "
            "the orchestrator attaches plan metadata when opening the PR."
        )
    else:
        feature_branch = git_ops.feature_branch_name(
            plan_id, task.id if task is not None else None
        )
        workflow_rules = (
            "Rules:\n"
            "1. Commit and push directly on the pre-checked-out branch provided by your "
            "environment; do NOT run `git checkout -b` or switch branches.\n"
            f"2. Work on branch `{feature_branch}`.\n"
            f"3. Implement all tasks cleanly and {test_rule}.\n"
            f"4. Do NOT modify protected paths: {protected}.\n"
            f"5. Let the environment's automatic PR creation open the Pull Request targeting "
            f"`{base_branch}` (do not run `gh pr create` manually); ensure the PR description "
            f"includes the line `Plan: {plan_id}`, references `{plan_path}`, commit "
            f"`{merge_commit_sha}`, and test results."
        )

    parts = [
        bundle.stage_prompt or "You are the Software Developer Agent for this repository.",
        (
            f"Implement the approved specification at `{plan_path}` "
            f"(approved on `{base_branch}` at commit `{merge_commit_sha}`)."
        ),
        workflow_rules,
    ]
    if bundle.archetype_skill:
        parts.append(f"### Archetype Guidelines ({config.archetype})\n{bundle.archetype_skill}")

    single_owned_paths: list[str] = []
    if task is None and full_plan_path is not None:
        try:
            sidecar = _load_companion_plan_manifest(full_plan_path, pr_body=pr_body)
            single_owned_paths = _single_task_owned_paths_from_manifest(sidecar)
        except (OSError, ValueError, json.JSONDecodeError):
            single_owned_paths = []

    primitives_block = ""
    if target_dir is not None:
        from factory_engine.primitives import render_primitives_context

        owned_for_primitives = (
            list(task.owned_paths)
            if task is not None and task.owned_paths
            else single_owned_paths
        )
        if owned_for_primitives:
            primitives_block = render_primitives_context(
                target_dir,
                match_paths=owned_for_primitives,
                match_mode="owned",
            )
        else:
            primitives_block = render_primitives_context(target_dir, match_mode="all")
    if primitives_block:
        insert_idx = len(parts)
        for i, part in enumerate(parts):
            if part.startswith("### deploy_mode: local"):
                insert_idx = i
                break
        else:
            for i, part in enumerate(parts):
                if part.startswith("### Assigned Task:"):
                    insert_idx = i
                    break
        parts.insert(insert_idx, primitives_block)

    if config.deploy_mode == "local":
        parts.append(
            "### deploy_mode: local\n"
            "This target uses `deploy_mode: local`. This override supersedes any cloud deployment "
            "guidance above. Do not add cloud deployment configs, managed-hosting deploy hooks, or "
            "live staging URL smoke tests. All automated tests must run offline/mocked in GitHub "
            "Actions without live cloud URLs."
        )

    if task is None and single_owned_paths:
        parts.append(_format_strict_scope_file_boundary(single_owned_paths))

    if task is not None:
        extra_skill_names: list[str] = []
        if task.type == "ui":
            extra_skill_names.append("frontend-ui")
        if task.type == "engine":
            extra_skill_names.append("engine-python")
        for skill_name in task.skills:
            if (
                skill_name
                and skill_name not in extra_skill_names
                and skill_name != config.archetype
            ):
                extra_skill_names.append(skill_name)
        for skill_name in extra_skill_names:
            skill_text = load_skill(factory_dir, skill_name)
            if skill_text:
                parts.append(f"### Task Skill ({skill_name})\n{skill_text}")

        criteria_block = (
            "\n".join(f"  - {item}" for item in task.acceptance_criteria)
            if task.acceptance_criteria
            else "  - Satisfy the task description and repository checks."
        )
        owned = ", ".join(task.owned_paths) if task.owned_paths else "(any non-protected path)"
        parts.append(
            f"### Assigned Task: {task.id} — {task.title}\n"
            f"- **Type:** `{task.type}`\n"
            f"- **Description:** {task.description}\n"
            f"- **Acceptance Criteria:**\n{criteria_block}\n"
            f"- **Strict File-Ownership Boundary:** Only modify files under: {owned}"
        )

    return "\n\n".join(parts)


def _load_plan_manifest_if_multi_task(
    full_plan_path: Path,
    *,
    pr_body: str = "",
) -> PlanManifest | None:
    """Load companion `<plan_id>.plan.json` if it exists and has > 1 task."""
    manifest = _load_companion_plan_manifest(full_plan_path, pr_body=pr_body)
    if manifest is None or len(manifest.tasks) <= 1:
        return None
    return manifest


def _check_parallel_eligibility(manifest: PlanManifest, max_parallel: int) -> str | None:
    """
    Verify all tasks can be safely fanned out in parallel without dropping or colliding.

    Returns `None` when eligible, or a human-readable reason to fall back to single-agent.
    """
    wave1_tasks = manifest.ready_tasks(set())
    if len(wave1_tasks) != len(manifest.tasks):
        return "manifest contains dependent Wave-2+ tasks"
    if len(manifest.tasks) > max_parallel:
        return f"task count ({len(manifest.tasks)}) exceeds max_parallel ({max_parallel})"
    if any(not task.owned_paths for task in manifest.tasks):
        return "one or more tasks omit owned_paths"
    overlaps = PlanManifest.find_overlapping_paths(manifest.tasks)
    if overlaps:
        return f"overlapping owned_paths detected: {overlaps}"
    return None


def run_trigger_coder(
    target_dir: Path,
    factory_dir: Path,
    cursor_api_key: str,
    repo: str,
    repo_url: str,
    merge_commit_sha: str,
    head_ref: str = "",
    base_branch: str = "main",
    pr_number: int | None = None,
    pr_body: str = "",
    cursor_model: str = "",
    requirement_id: str | None = None,
    run_url: str = "",
    gh_run_id: str | None = None,
    timeout_sec: float = 60.0,
    github_client: GitHubClient | None = None,
    http_client: httpx.Client | None = None,
    dry_run: bool = False,
    max_parallel: int = 3,
    use_router: bool = True,
    coder_router: CoderRouter | None = None,
) -> TriggerCoderResult:
    """
    Launch coding agent(s) for an approved plan and notify the orchestrator.

    When ``use_router`` is true (default), dispatch goes through ``coder_router``
    (``CoderRouter`` with Cursor then gemini_cli fallback). When false, the legacy
    ``CursorClient`` path is used directly. Pass a custom ``coder_router`` to
    override provider order or inject test doubles.

    Raises:
        CoderTriggerError: Coding dispatch failed after callbacks are updated.
        ValueError: Required inputs such as ``merge_commit_sha`` are missing.
        FileNotFoundError: The approved plan file cannot be resolved.
    """
    target_path = Path(target_dir).resolve()
    factory_path = Path(factory_dir).resolve()
    config = load_config(target_path)

    from factory_engine.primitives import validate_primitives

    validate_primitives(target_path)

    plan_id, full_plan_path, rel_plan_path = resolve_approved_plan(
        target_dir=target_path,
        plan_dir=config.plan_dir,
        head_ref=head_ref,
        pr_body=pr_body,
    )
    slug = extract_slug_from_plan_id(plan_id)
    merge_sha = merge_commit_sha.strip()
    if not merge_sha:
        raise ValueError("merge_commit_sha is required.")

    gh_token = (github_client or GitHubClient(repo=repo)).token
    stage_model = None
    stage_model_params: list[dict[str, str]] | None = None
    if config.stages and config.stages.code:
        if config.stages.code.model:
            stage_model = config.stages.code.model
        stage_model_params = model_params_as_dicts(config.stages.code.model_params)
    effective_cursor_model = stage_model or (cursor_model.strip() if cursor_model else "") or None

    router = coder_router
    if router is None:
        router = CoderRouter(routes=resolve_coder_routes(config, "code"))

    manifest = _load_plan_manifest_if_multi_task(full_plan_path, pr_body=pr_body)
    if manifest is not None:
        ineligible_reason = _check_parallel_eligibility(manifest, max_parallel)
        if ineligible_reason is not None:
            print(
                f"[trigger-coder] Falling back to single-agent dispatch ({ineligible_reason})."
            )
            manifest = None

    if manifest is not None:
        wave1_tasks = manifest.ready_tasks(set())
        if dry_run:
            return TriggerCoderResult(
                plan_id=plan_id,
                slug=slug,
                plan_path=rel_plan_path,
                branch_name=None,
                merge_commit_sha=merge_sha,
                cursor_agent_id=None,
                cursor_run_id=None,
                cursor_tracking_url=None,
                dispatched_tasks=[
                    {
                        "task_id": t.id,
                        "cursor_agent_id": None,
                        "cursor_run_id": None,
                        "cursor_tracking_url": None,
                        "branch_name": None,
                    }
                    for t in wave1_tasks
                ],
            )

        dispatched: list[dict[str, str | None]] = []
        for task in wave1_tasks:
            task_slug = f"{slug}-{task.id}"[:40]
            task_prompt = build_coder_prompt(
                plan_id=plan_id,
                plan_path=rel_plan_path,
                merge_commit_sha=merge_sha,
                base_branch=base_branch,
                config=config,
                factory_dir=factory_path,
                task=task,
                coder_provider="cursor",
                target_dir=target_path,
            )
            task_prompt_gemini = build_coder_prompt(
                plan_id=plan_id,
                plan_path=rel_plan_path,
                merge_commit_sha=merge_sha,
                base_branch=base_branch,
                config=config,
                factory_dir=factory_path,
                task=task,
                coder_provider="gemini_cli",
                target_dir=target_path,
            )
            try:
                launch = _dispatch_coder(
                    router=router,
                    use_router=use_router,
                    name=f"Implement {plan_id} [{task.id}]",
                    prompt=task_prompt,
                    prompt_gemini_cli=task_prompt_gemini,
                    repo=repo,
                    repo_url=repo_url,
                    starting_ref=merge_sha,
                    model=effective_cursor_model,
                    model_params=stage_model_params,
                    base_branch=base_branch,
                    plan_id=plan_id,
                    plan_path=rel_plan_path,
                    merge_commit_sha=merge_sha,
                    target_dir=target_path,
                    cursor_api_key=cursor_api_key,
                    timeout_sec=timeout_sec,
                    http_client=http_client,
                    github_token=gh_token,
                    protected_paths=config.protected_paths,
                    task_id=task.id,
                    plan_pr_number=pr_number,
                )
            except (CoderTriggerError, CursorClientError) as exc:
                err_msg = str(exc)
                _send_coding_callback(
                    repo=repo,
                    slug=task_slug,
                    status="FAILED",
                    plan_path=rel_plan_path,
                    merge_commit_sha=merge_sha,
                    requirement_id=requirement_id,
                    gh_run_id=gh_run_id,
                    gh_run_url=run_url or None,
                    failure_reason=err_msg,
                )
                raise CoderTriggerError(err_msg) from exc

            _guard_branch_name_or_fail(
                launch=launch,
                plan_id=plan_id,
                repo=repo,
                slug=task_slug,
                plan_path=rel_plan_path,
                merge_commit_sha=merge_sha,
                requirement_id=requirement_id,
                gh_run_id=gh_run_id,
                run_url=run_url,
            )

            _send_coding_callback(
                repo=repo,
                slug=task_slug,
                status="RUNNING",
                plan_path=rel_plan_path,
                feature_branch=launch.branch_name,
                merge_commit_sha=merge_sha,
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
            dispatched.append(
                {
                    "task_id": task.id,
                    "cursor_agent_id": launch.agent_id,
                    "cursor_run_id": launch.run_id,
                    "cursor_tracking_url": launch.tracking_url,
                    "branch_name": launch.branch_name,
                }
            )

        _comment_tracking_urls_on_plan_pr(
            pr_number=pr_number,
            entries=[
                (item.get("task_id"), item["cursor_tracking_url"])
                for item in dispatched
                if item.get("cursor_tracking_url")
            ],
            repo=repo,
            github_client=github_client,
        )

        first = dispatched[0] if dispatched else {}
        return TriggerCoderResult(
            plan_id=plan_id,
            slug=slug,
            plan_path=rel_plan_path,
            branch_name=first.get("branch_name"),
            merge_commit_sha=merge_sha,
            cursor_agent_id=first.get("cursor_agent_id"),
            cursor_run_id=first.get("cursor_run_id"),
            cursor_tracking_url=first.get("cursor_tracking_url"),
            dispatched_tasks=dispatched,
        )

    prompt_text = build_coder_prompt(
        plan_id=plan_id,
        plan_path=rel_plan_path,
        merge_commit_sha=merge_sha,
        base_branch=base_branch,
        config=config,
        factory_dir=factory_path,
        coder_provider="cursor",
        target_dir=target_path,
        full_plan_path=full_plan_path,
        pr_body=pr_body,
    )
    prompt_text_gemini = build_coder_prompt(
        plan_id=plan_id,
        plan_path=rel_plan_path,
        merge_commit_sha=merge_sha,
        base_branch=base_branch,
        config=config,
        factory_dir=factory_path,
        coder_provider="gemini_cli",
        target_dir=target_path,
        full_plan_path=full_plan_path,
        pr_body=pr_body,
    )

    if dry_run:
        return TriggerCoderResult(
            plan_id=plan_id,
            slug=slug,
            plan_path=rel_plan_path,
            branch_name=None,
            merge_commit_sha=merge_sha,
            cursor_agent_id=None,
            cursor_run_id=None,
            cursor_tracking_url=None,
        )

    try:
        launch = _dispatch_coder(
            router=router,
            use_router=use_router,
            name=f"Implement {plan_id}",
            prompt=prompt_text,
            prompt_gemini_cli=prompt_text_gemini,
            repo=repo,
            repo_url=repo_url,
            starting_ref=merge_sha,
            model=effective_cursor_model,
            model_params=stage_model_params,
            base_branch=base_branch,
            plan_id=plan_id,
            plan_path=rel_plan_path,
            merge_commit_sha=merge_sha,
            target_dir=target_path,
            cursor_api_key=cursor_api_key,
            timeout_sec=timeout_sec,
            http_client=http_client,
            github_token=gh_token,
            protected_paths=config.protected_paths,
            plan_pr_number=pr_number,
        )
    except (CoderTriggerError, CursorClientError) as exc:
        err_msg = str(exc)
        _send_coding_callback(
            repo=repo,
            slug=slug,
            status="FAILED",
            plan_path=rel_plan_path,
            merge_commit_sha=merge_sha,
            requirement_id=requirement_id,
            gh_run_id=gh_run_id,
            gh_run_url=run_url or None,
            failure_reason=err_msg,
        )
        raise CoderTriggerError(err_msg) from exc

    _guard_branch_name_or_fail(
        launch=launch,
        plan_id=plan_id,
        repo=repo,
        slug=slug,
        plan_path=rel_plan_path,
        merge_commit_sha=merge_sha,
        requirement_id=requirement_id,
        gh_run_id=gh_run_id,
        run_url=run_url,
    )

    if launch.tracking_url:
        _comment_tracking_urls_on_plan_pr(
            pr_number=pr_number,
            entries=[(None, launch.tracking_url)],
            repo=repo,
            github_client=github_client,
        )

    _send_coding_callback(
        repo=repo,
        slug=slug,
        status="RUNNING",
        plan_path=rel_plan_path,
        feature_branch=launch.branch_name,
        merge_commit_sha=merge_sha,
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

    return TriggerCoderResult(
        plan_id=plan_id,
        slug=slug,
        plan_path=rel_plan_path,
        branch_name=launch.branch_name,
        merge_commit_sha=merge_sha,
        cursor_agent_id=launch.agent_id,
        cursor_run_id=launch.run_id,
        cursor_tracking_url=launch.tracking_url,
    )


def _dispatch_coder(
    *,
    router: CoderRouter,
    use_router: bool,
    name: str,
    prompt: str,
    prompt_gemini_cli: str | None = None,
    repo: str,
    repo_url: str,
    starting_ref: str,
    model: str | None,
    model_params: list[dict[str, str]] | None,
    base_branch: str,
    plan_id: str,
    plan_path: str,
    merge_commit_sha: str,
    target_dir: Path | str,
    cursor_api_key: str,
    timeout_sec: float,
    http_client: httpx.Client | None,
    github_token: str,
    protected_paths: list[str],
    task_id: str | None = None,
    plan_pr_number: int | None = None,
) -> CoderResult:
    """Launch a coder via the router (default) or legacy Cursor client."""
    if not use_router:
        logger.info("Dispatching coder via legacy Cursor client (use_router=false)")
        client = CursorClient(
            api_key=cursor_api_key,
            timeout_sec=timeout_sec,
            http_client=http_client,
            base_url=CURSOR_AGENTS_URL,
        )
        spec = (
            parse_cursor_model(model.strip(), model_params)
            if isinstance(model, str) and model.strip()
            else None
        )
        launch = client.launch_feature_agent(
            name=name,
            prompt=prompt,
            repo_url=repo_url,
            starting_ref=starting_ref,
            model=spec,
            auto_create_pr=True,
        )
        legacy_model = spec.display_name() if spec else None
        return CoderResult(
            provider="cursor",
            agent_id=launch.agent_id,
            run_id=launch.run_id,
            tracking_url=launch.tracking_url,
            branch_name=launch.branch_name,
            model=legacy_model,
        )

    logger.info("Dispatching coder via CoderRouter (use_router=true)")
    task_context = {
        "name": name,
        "prompt": prompt,
        "prompt_gemini_cli": prompt_gemini_cli if prompt_gemini_cli is not None else prompt,
        "repo": repo,
        "repo_url": repo_url,
        "starting_ref": starting_ref,
        "model": model,
        "auto_create_pr": True,
        "base_branch": base_branch,
        "plan_id": plan_id,
        "plan_path": plan_path,
        "merge_commit_sha": merge_commit_sha,
        "target_dir": target_dir,
        "cursor_api_key": cursor_api_key,
        "timeout_sec": timeout_sec,
        "http_client": http_client,
        "github_token": github_token,
        "protected_paths": protected_paths,
        "gemini_cli_timeout_sec": CODER_CLI_TIMEOUT_SEC_TRIGGER,
        "cli_timeout_sec": CODER_CLI_TIMEOUT_SEC_TRIGGER,
        "prompt_local_cli": prompt_gemini_cli
        if prompt_gemini_cli is not None
        else prompt,
        "task_id": task_id,
        "plan_pr_number": plan_pr_number,
    }
    try:
        return router.dispatch(task_context)
    except RuntimeError as exc:
        err_text = str(exc)
        if "All coder providers failed" in err_text:
            plan_pr = task_context.get("plan_pr_number")
            token = str(task_context.get("github_token") or "").strip()
            repo_name = str(task_context.get("repo") or "")
            if plan_pr and token and repo_name:
                try:
                    gh = GitHubClient(repo=repo_name, token=token)
                    gh.comment_on_pr(
                        int(plan_pr),
                        "## Coder failed\n"
                        "All configured coder routes failed. Check the workflow logs for "
                        f"per-route SKIP/READY lines and the tail of CLI stderr.\n\n"
                        f"```\n{err_text[:1500]}\n```",
                    )
                except Exception as comment_exc:  # noqa: BLE001
                    logger.warning("Failed to post coder failure PR comment: %s", comment_exc)
        raise CoderTriggerError(err_text) from exc


def _guard_branch_name_or_fail(
    *,
    launch: CoderResult,
    plan_id: str,
    repo: str,
    slug: str,
    plan_path: str,
    merge_commit_sha: str,
    requirement_id: str | None,
    gh_run_id: str | None,
    run_url: str,
) -> None:
    branch = launch.branch_name
    if branch and str(branch).strip():
        if not git_ops.branch_references_plan(branch, plan_id):
            reason = (
                f"Coder returned branch {branch!r} without plan id {plan_id!r}"
            )
            _send_coding_callback(
                repo=repo,
                slug=slug,
                status="FAILED",
                plan_path=plan_path,
                merge_commit_sha=merge_commit_sha,
                requirement_id=requirement_id,
                gh_run_id=gh_run_id,
                gh_run_url=run_url or None,
                failure_reason=reason,
            )
            raise CoderTriggerError(reason)
        return
    logger.warning(
        "Cursor agent returned empty or missing branchName for plan %s; continuing",
        plan_id,
    )


def _comment_tracking_urls_on_plan_pr(
    pr_number: int | None,
    entries: list[tuple[str | None, str]],
    repo: str,
    github_client: GitHubClient | None,
) -> None:
    if pr_number is None or not entries:
        return
    gh = github_client or GitHubClient(repo=repo)
    if github_client is None and not gh.token:
        return

    if len(entries) == 1 and entries[0][0] is None:
        body = f"Cursor Cloud Agent started: {entries[0][1]}"
    else:
        lines = [
            f"- `{task_id}`: {url}" if task_id else f"- {url}"
            for task_id, url in entries
        ]
        body = "Cursor Cloud Agents started:\n" + "\n".join(lines)

    try:
        gh.comment_on_pr(pr_number, body)
    except Exception as exc:  # noqa: BLE001
        print(f"[trigger-coder] Warning: PR comment failed: {exc}")


def _send_coding_callback(
    repo: str,
    slug: str,
    status: str,
    plan_path: str,
    merge_commit_sha: str,
    feature_branch: str | None = None,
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
    payload = CallbackPayload(
        repoOwner=owner,
        repoName=repo_name,
        slug=slug[:40],
        requirementId=requirement_id or None,
        stage="coding",
        status=status,
        planPath=plan_path,
        branchName=feature_branch,
        mergeCommitSha=merge_commit_sha,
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
        print(f"[trigger-coder] Warning: callback failed: {exc}")
