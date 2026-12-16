"""Draft plan generation stage (`factory-engine plan`)."""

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
from factory_engine.planning.repo_context import build_planner_repo_context
from factory_engine.prompts.loader import load_prompts

logger = logging.getLogger(__name__)

_BOT_NAME = "github-actions[bot]"
_BOT_EMAIL = "41898282+github-actions[bot]@users.noreply.github.com"

_DEFAULT_PLANNER_SYSTEM_PROMPT = """You are a software planning assistant.

Produce a concise plan for the requirement below. Include:
1. Clarifying questions and assumptions (with ### Clarifying Questions and ### Assumptions):
   - Use ### Clarifying Questions for 1-4 concise questions on any open product, UX,
     edge-case, auth/permission, integration, or scope trade-off, each with a
     *(Recommended default: ...)* in parentheses. Write - None ONLY if zero ambiguity exists.
   - Use ### Assumptions ONLY for low-risk technical defaults dictated by codebase/skills.
2. Scope and non-goals
3. Testable acceptance criteria
4. Proposed implementation steps
5. Test cases, risks, and a rollback approach

Do not claim to have inspected a repository.
Do not write or execute code."""

_DEDICATED_QUESTIONS_HEADING_RE = re.compile(
    r"^(#{1,6})\s*(?:\d+\.\s*)?(?:Clarifying Questions|Open Questions)"
    r"(?!\s+and\s+Assumptions)\b.*$",
    re.IGNORECASE | re.MULTILINE,
)
_COMBINED_QUESTIONS_HEADING_RE = re.compile(
    r"^(#{1,6})\s*(?:\d+\.\s*)?Clarifying Questions\s+and\s+Assumptions\b.*$",
    re.IGNORECASE | re.MULTILINE,
)
_LIST_ITEM_RE = re.compile(r"^\s*(?:[-*+]|\d+\.)\s+(.+)$")
_NONE_ITEM_RE = re.compile(r"^(?:none|n/?a|no\s+(?:open\s+)?questions?)\.?$", re.IGNORECASE)


@dataclass(frozen=True)
class PlanResult:
    """Outcome of executing the `planner` stage."""

    plan_id: str
    slug: str
    plan_path: str
    branch_name: str
    pr_number: int | None
    pr_url: str | None
    open_questions_count: int
    model_used: str
    route_name: str
    stage_telemetry: StageTelemetry | None = None


def sanitize_slug(raw_slug: str | None, requirement: str) -> str:
    """Build a safe, ASCII-only kebab-case slug (<= 40 chars)."""
    source = (raw_slug or "").strip()
    if not source:
        source = " ".join(requirement.split()[:5])
    slug = re.sub(r"[^a-z0-9]+", "-", source.lower()).strip("-")[:40].strip("-")
    return slug or "plan"


def resolve_plan_path(target_dir: Path, plan_dir: str, plan_id: str) -> tuple[Path, str]:
    """Resolve `<plan_dir>/<plan_id>.md` safely inside `target_dir`."""
    if not re.fullmatch(r"[A-Za-z0-9._-]+", plan_id):
        raise ValueError(f"Unsafe plan_id: {plan_id!r}")
    clean_dir = plan_dir.strip("/") or "docs/plans"
    rel_path = f"{clean_dir}/{plan_id}.md"
    target_root = target_dir.resolve()
    full_path = (target_root / rel_path).resolve()
    if not full_path.is_relative_to(target_root):
        raise ValueError(f"Plan path escapes target_dir: {rel_path}")
    return full_path, rel_path


def count_open_questions(plan_markdown: str) -> int:
    """
    Count items strictly inside an anchored Clarifying/Open Questions heading.

    Prefers a dedicated `Clarifying Questions` / `Open Questions` heading over
    a combined `Clarifying Questions and Assumptions` heading, and stops only at
    a heading of equal or higher level. Prose mentioning 'question' outside that
    section is ignored.
    """
    heading_match = (
        _DEDICATED_QUESTIONS_HEADING_RE.search(plan_markdown)
        or _COMBINED_QUESTIONS_HEADING_RE.search(plan_markdown)
    )
    if not heading_match:
        return 0

    level = len(heading_match.group(1))
    section_start = heading_match.end()
    stop_re = re.compile(rf"^#{{1,{level}}}\s+\S", re.MULTILINE)
    next_heading = stop_re.search(plan_markdown, section_start)
    section = (
        plan_markdown[section_start:next_heading.start()]
        if next_heading
        else plan_markdown[section_start:]
    )

    count = 0
    for line in section.splitlines():
        item_match = _LIST_ITEM_RE.match(line)
        if not item_match:
            continue
        item_text = item_match.group(1).strip()
        if item_text and not _NONE_ITEM_RE.match(item_text):
            count += 1
    return count


def build_planner_prompts(
    requirement: str,
    config: FactoryConfig,
    factory_dir: Path,
    target_dir: Path | None = None,
) -> tuple[str, str]:
    """Construct `(system_prompt, user_prompt)` using skill + `"planner"` stage prompt."""
    bundle = load_prompts(factory_dir, config.archetype, "planner")
    system_prompt = bundle.stage_prompt or _DEFAULT_PLANNER_SYSTEM_PROMPT
    if bundle.archetype_skill:
        system_prompt = (
            f"{system_prompt}\n\n"
            f"### Archetype Guidelines ({config.archetype})\n"
            f"{bundle.archetype_skill}"
        )
    req_text = requirement.strip()
    user_prompt = f"Requirement:\n{req_text}\n"
    if target_dir is not None:
        user_prompt += (
            f"\n{build_planner_repo_context(target_dir, req_text)}\n"
        )
        from factory_engine.primitives import render_primitives_context

        primitives_block = render_primitives_context(target_dir, match_mode="all")
        if primitives_block:
            user_prompt += f"\n{primitives_block}"
    if config.deploy_mode == "local":
        user_prompt += (
            "\n### deploy_mode: local\n"
            "Repository deploy_mode is `local` (local-first, no cloud deploy). "
            "This override supersedes any cloud deployment guidance in archetype skills. "
            "Omit managed-hosting deployment steps and live staging URL smoke tests from the plan "
            "unless explicitly requested.\n"
        )
    return system_prompt, user_prompt


def _scrub_secrets(text: str, *secrets: str) -> str:
    """Remove any non-empty secret values from error or log strings."""
    cleaned = text
    for secret in secrets:
        if secret and secret.strip():
            cleaned = cleaned.replace(secret.strip(), "[REDACTED]")
    return cleaned


_KNOWN_SECRET_ENV_NAMES: tuple[str, ...] = (
    "CURSOR_API_KEY",
    "GH_TOKEN",
    "GITHUB_TOKEN",
    "GEMINI_API_KEY",
    "NVIDIA_API_KEY",
    "GROQ_API_KEY",
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "OPENROUTER_API_KEY",
    "XAI_API_KEY",
    "OPENAI_COMPATIBLE_API_KEY",
    "ORCHESTRATOR_CALLBACK_SECRET",
    "FACTORY_WEBHOOK_SECRET",
    "RENDER_DEPLOY_HOOK_URL",
    "CUSTOM_CODER_CMD",
)


def _scrubbed_failure_reason(text: str, *extra_secrets: str | None) -> str:
    """Scrub known env secrets and high-confidence patterns before truncating."""
    from factory_engine.security.secret_scan import redact_secret_patterns

    kept_extras = [s.strip() for s in extra_secrets if s and s.strip()]
    env_values = [
        value
        for name in _KNOWN_SECRET_ENV_NAMES
        if (value := (os.getenv(name) or "").strip())
    ]
    scrubbed = _scrub_secrets(text, *kept_extras, *env_values)
    return redact_secret_patterns(scrubbed)[:500]


_CURSOR_PLAN_MANIFEST_TASK_EXAMPLE = """{
  "plan_id": "<plan_id>",
  "slug": "<slug>",
  "requirement": "<full requirement text>",
  "tasks": [
    {
      "id": "task-api",
      "title": "Add API endpoint and validation",
      "type": "api",
      "description": "Implement the backend route and Zod validation.",
      "depends_on": [],
      "owned_paths": ["src/app/api/example/"],
      "skills": [],
      "acceptance_criteria": ["Returns 200 on valid payload and 400 on invalid input."]
    },
    {
      "id": "task-ui",
      "title": "Build responsive UI view",
      "type": "ui",
      "description": "Create the client view with loading, empty, and error states.",
      "depends_on": [],
      "owned_paths": ["src/components/example/"],
      "skills": ["frontend-ui"],
      "acceptance_criteria": ["Renders cleanly on mobile and desktop viewports."]
    }
  ]
}"""


def format_cursor_plan_manifest_instructions(
    rel_manifest_path: str,
    plan_id: str,
    slug: str,
    requirement: str,
) -> str:
    """Instructions for Cursor-written `.plan.json` sidecars (must match `PlanManifest`)."""
    req_hint = requirement.strip() or "(full requirement text — same substance as above)"
    return (
        f"**`.plan.json` must match `PlanManifest`** "
        f"(`engine/factory_engine/planning/dag.py`) exactly.\n"
        f"- **Required top-level keys:** `plan_id`, `slug`, `requirement`, `tasks`.\n"
        f"- **`plan_id`:** `{plan_id}`; **`slug`:** `{slug}`.\n"
        f"- **`requirement`:** full requirement text (not a short label alone), e.g. the "
        f"substance of the workflow requirement / plan frontmatter: {req_hint}\n"
        f"- **`tasks`:** flat array of `PlanTask` objects (one task is valid; use as many as "
        f"the plan needs); **no** top-level `waves` key. "
        f"Wave-1 scheduling uses `depends_on: []` on tasks, not a nested `waves` envelope.\n"
        f"- **Forbidden:** `requirement_ref`, top-level `waves`, or nesting tasks only under "
        f"`waves` instead of top-level `tasks`.\n"
        f"- **Valid `type` values:** `ui`, `api`, `db`, `engine`, `infra`, `general`.\n"
        f"- The sidecar at `{rel_manifest_path}` must validate against `PlanManifest` "
        f"(`PlanManifest.model_validate_json`).\n"
        f"Minimal shape (replace `<plan_id>`, `<slug>`, and `<full requirement text>` "
        f"with the real values above; include all four top-level fields):\n"
        f"```json\n{_CURSOR_PLAN_MANIFEST_TASK_EXAMPLE}\n```"
    )


def build_cursor_plan_prompt(
    system_prompt: str,
    user_prompt: str,
    rel_plan_path: str,
    rel_manifest_path: str,
    plan_id: str,
    slug: str,
    created_at: str,
    requirement: str,
) -> str:
    """Build the full planning instruction for Cursor Cloud Agent."""
    manifest_rules = format_cursor_plan_manifest_instructions(
        rel_manifest_path=rel_manifest_path,
        plan_id=plan_id,
        slug=slug,
        requirement=requirement,
    )
    return (
        f"{system_prompt}\n\n"
        f"{user_prompt}\n\n"
        f"### Cursor Planning Output Instructions\n"
        f"Create/update ONLY these two files:\n"
        f"1. `{rel_plan_path}` — Markdown draft plan with YAML frontmatter "
        f"(`plan_id: {plan_id}`, `status: draft`, `created_at: {created_at}`), "
        f"including Clarifying Questions (with `*(Recommended default: ...)*`), "
        f"Scope and Non-Goals, Acceptance Criteria, Proposed Implementation Steps, "
        f"and Verification, Risks & Rollback.\n"
        f"2. `{rel_manifest_path}` — committed JSON sidecar for `{plan_id}` (slug `{slug}`).\n"
        f"{manifest_rules}\n"
        f"Do not modify any other files in the repository."
    )


def assemble_plan_document(
    plan_id: str,
    created_at: str,
    model: str,
    route_name: str,
    run_url: str,
    requirement: str,
    plan_body: str,
) -> str:
    """Assemble the Markdown draft plan with YAML frontmatter."""
    safe_req = json.dumps(requirement)
    return (
        f"---\n"
        f"plan_id: {plan_id}\n"
        f"status: draft\n"
        f"created_at: {created_at}\n"
        f"model: {model}\n"
        f"route_name: {route_name}\n"
        f"workflow_run_url: {run_url}\n"
        f"requirement: {safe_req}\n"
        f"---\n\n"
        f"# Draft Plan: {plan_id}\n\n"
        f"> **Human Review Required:** Merging this Pull Request to the default branch "
        f"marks this exact file and commit SHA as approved for implementation.\n\n"
        f"{plan_body.strip()}\n"
    )


def format_plan_pr_body(
    plan_id: str,
    plan_path: str,
    model: str,
    route_name: str,
    run_url: str,
) -> str:
    """Format the pull request body for a draft plan PR."""
    return (
        f"## Draft Plan Ready for Review\n\n"
        f"- **Plan ID:** `{plan_id}`\n"
        f"- **File:** `{plan_path}`\n"
        f"- **Model:** `{model}` (route: `{route_name}`)\n"
        f"- **Workflow Run:** {run_url}\n\n"
        f"### Approval Rule\n"
        f"Review the Markdown file in the **Files changed** tab. "
        f"Edit directly on this branch if needed. "
        f"Click **Merge pull request** only when you approve this exact version "
        f"for Phase 2 implementation.\n"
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


def run_plan(
    target_dir: Path,
    factory_dir: Path,
    requirement: str,
    raw_slug: str = "",
    requirement_id: str | None = None,
    model_override: str | None = None,
    run_url: str = "",
    gh_run_id: str | None = None,
    base_branch: str = "main",
    github_client: GitHubClient | None = None,
    llm_client: LLMClient | None = None,
    dry_run: bool = False,
    telemetry_holder: list[StageTelemetry] | None = None,
    cursor_coder: CursorCloudCoder | None = None,
) -> PlanResult:
    """Execute the `planner` stage: generate draft plan, commit to branch, open PR."""
    req_text = requirement.strip()
    if not req_text:
        raise ValueError("Requirement input is empty.")

    target_path = Path(target_dir).resolve()
    factory_path = Path(factory_dir).resolve()
    config = load_config(target_path)

    from factory_engine.primitives import validate_primitives

    validate_primitives(target_path)

    slug = sanitize_slug(raw_slug, req_text)
    now_utc = datetime.datetime.now(datetime.UTC)
    timestamp = now_utc.strftime("%Y%m%d-%H%M%S")
    created_at = now_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
    plan_id = f"{timestamp}-{slug}"
    branch_name = f"plan/{plan_id}"
    full_plan_path, rel_plan_path = resolve_plan_path(target_path, config.plan_dir, plan_id)

    gh = github_client or GitHubClient()
    llm = llm_client or LLMClient()

    system_prompt, user_prompt = build_planner_prompts(
        requirement=req_text,
        config=config,
        factory_dir=factory_path,
        target_dir=target_path,
    )

    stages_plan_cfg = config.stages.plan if config.stages else None
    staged_plan_text: str | None = None
    staged_model: str | None = None
    staged_route: str | None = None
    stages_telemetry: StageTelemetry | None = None

    branch_created = False
    seeded_pr_number: int | None = None
    seeded_pr_url: str | None = None

    plan_provider = os.getenv("PLAN_PROVIDER", "auto").strip().lower()
    cursor_key = os.getenv("CURSOR_API_KEY", "").strip()

    if stages_plan_cfg is not None:
        from factory_engine.llm.stage_orchestrator import (
            StageCloudDelegateSuccess,
            run_configured_llm_stage,
        )

        def _plan_cursor_cloud_bridge(plan_model: str | None) -> str:
            nonlocal branch_created, seeded_pr_number, seeded_pr_url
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
            cursor_prompt = build_cursor_plan_prompt(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                rel_plan_path=rel_plan_path,
                rel_manifest_path=rel_manifest_path,
                plan_id=plan_id,
                slug=slug,
                created_at=created_at,
                requirement=req_text,
            )
            server_url = os.environ.get("GITHUB_SERVER_URL", "https://github.com").rstrip(
                "/"
            )
            repo_url = os.environ.get("REPO_URL") or (
                f"{server_url}/{gh.repo}" if gh.repo else ""
            )

            if not branch_created:
                from factory_engine.stages.plan_review import PLAN_STUB_MARKER

                stub_doc = (
                    f"---\n"
                    f"plan_id: {plan_id}\n"
                    f"status: draft\n"
                    f"created_at: {created_at}\n"
                    f"---\n\n"
                    f"# Draft Plan: {plan_id}\n\n"
                    f"{PLAN_STUB_MARKER}\n"
                )
                full_plan_path.parent.mkdir(parents=True, exist_ok=True)
                full_plan_path.write_text(stub_doc, encoding="utf-8")
                _run_git(["config", "user.name", _BOT_NAME], cwd=target_path)
                _run_git(["config", "user.email", _BOT_EMAIL], cwd=target_path)
                _run_git(["checkout", "-b", branch_name], cwd=target_path)
                branch_created = True
                _run_git(["add", "--", rel_plan_path], cwd=target_path)
                _run_git(
                    [
                        "commit",
                        "--only",
                        rel_plan_path,
                        "-m",
                        f"plan: seed draft spec {plan_id}",
                    ],
                    cwd=target_path,
                )
                _run_git(["push", "origin", branch_name], cwd=target_path)
                seed_pr_body = format_plan_pr_body(
                    plan_id=plan_id,
                    plan_path=rel_plan_path,
                    model=effective_model or "cursor",
                    route_name="cursor",
                    run_url=run_url,
                )
                created_pr = gh.create_pull_request(
                    title=f"Plan: {plan_id}",
                    body=seed_pr_body,
                    head=branch_name,
                    base=base_branch,
                )
                seeded_pr_number = created_pr.get("number")
                seeded_pr_url = created_pr.get("html_url")

            coder = cursor_coder or CursorCloudCoder(model=effective_model)
            launch = coder.dispatch(
                {
                    "mode": "fix",
                    "name": f"Plan {plan_id}",
                    "prompt": cursor_prompt,
                    "repo_url": repo_url,
                    "pr_url": seeded_pr_url or "",
                    "starting_ref": branch_name,
                    "model": effective_model,
                    "cursor_api_key": cursor_key,
                }
            )
            if seeded_pr_number is not None and launch.tracking_url:
                gh.comment_on_pr(
                    seeded_pr_number,
                    f"Cursor Cloud Agent started: {launch.tracking_url}",
                )
            target_branch = launch.branch_name or branch_name
            _send_plan_callback(
                gh=gh,
                slug=slug,
                status="PR_OPEN",
                requirement_id=requirement_id,
                gh_run_id=gh_run_id,
                gh_run_url=run_url or None,
                plan_path=rel_plan_path,
                branch_name=target_branch,
                pr_number=seeded_pr_number,
                pr_url=seeded_pr_url,
                model_used=effective_model or "cursor",
                cursor_agent_id=launch.agent_id,
                cursor_run_id=launch.run_id,
                cursor_tracking_url=launch.tracking_url,
            )
            raise StageCloudDelegateSuccess(
                PlanResult(
                    plan_id=plan_id,
                    slug=slug,
                    plan_path=rel_plan_path,
                    branch_name=target_branch,
                    pr_number=seeded_pr_number,
                    pr_url=seeded_pr_url,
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
                telemetry_stage_name="planner",
                model_override=(model_override or "").strip() or None,
                cursor_cloud_bridge=_plan_cursor_cloud_bridge if not dry_run else None,
            )
        except StageCloudDelegateSuccess as delegated:
            return delegated.result
        except LLMError as exc:
            stages_telemetry = llm.last_telemetry
            if telemetry_holder is not None and stages_telemetry is not None:
                telemetry_holder.append(stages_telemetry)
            if not dry_run:
                _send_plan_callback(
                    gh=gh,
                    slug=slug,
                    status="FAILED",
                    requirement_id=requirement_id,
                    gh_run_id=gh_run_id,
                    gh_run_url=run_url or None,
                    plan_path=rel_plan_path,
                    branch_name=branch_name,
                    pr_number=seeded_pr_number,
                    pr_url=seeded_pr_url,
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
                _send_plan_callback(
                    gh=gh,
                    slug=slug,
                    status="FAILED",
                    requirement_id=requirement_id,
                    gh_run_id=gh_run_id,
                    gh_run_url=run_url or None,
                    plan_path=rel_plan_path,
                    branch_name=branch_name,
                    pr_number=seeded_pr_number,
                    pr_url=seeded_pr_url,
                    failure_reason=_scrubbed_failure_reason(str(exc), cursor_key, gh.token),
                )
            raise LLMError("Configured stage auth failure") from exc

        if staged is not None:
            staged_plan_text = staged.text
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
        cursor_prompt = build_cursor_plan_prompt(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            rel_plan_path=rel_plan_path,
            rel_manifest_path=rel_manifest_path,
            plan_id=plan_id,
            slug=slug,
            created_at=created_at,
            requirement=req_text,
        )
        server_url = os.environ.get("GITHUB_SERVER_URL", "https://github.com").rstrip("/")
        repo_url = os.environ.get("REPO_URL") or (f"{server_url}/{gh.repo}" if gh.repo else "")

        from factory_engine.stages.plan_review import PLAN_STUB_MARKER

        stub_doc = (
            f"---\n"
            f"plan_id: {plan_id}\n"
            f"status: draft\n"
            f"created_at: {created_at}\n"
            f"---\n\n"
            f"# Draft Plan: {plan_id}\n\n"
            f"{PLAN_STUB_MARKER}\n"
        )
        full_plan_path.parent.mkdir(parents=True, exist_ok=True)
        full_plan_path.write_text(stub_doc, encoding="utf-8")

        _run_git(["config", "user.name", _BOT_NAME], cwd=target_path)
        _run_git(["config", "user.email", _BOT_EMAIL], cwd=target_path)
        _run_git(["checkout", "-b", branch_name], cwd=target_path)
        branch_created = True
        _run_git(["add", "--", rel_plan_path], cwd=target_path)
        _run_git(
            ["commit", "--only", rel_plan_path, "-m", f"plan: seed draft spec {plan_id}"],
            cwd=target_path,
        )
        _run_git(["push", "origin", branch_name], cwd=target_path)

        seed_pr_body = format_plan_pr_body(
            plan_id=plan_id,
            plan_path=rel_plan_path,
            model=plan_model or "cursor",
            route_name="cursor",
            run_url=run_url,
        )
        created_pr = gh.create_pull_request(
            title=f"Plan: {plan_id}",
            body=seed_pr_body,
            head=branch_name,
            base=base_branch,
        )
        seeded_pr_number = created_pr.get("number")
        seeded_pr_url = created_pr.get("html_url")

        coder = cursor_coder or CursorCloudCoder(model=plan_model)
        try:
            launch = coder.dispatch(
                {
                    "mode": "fix",
                    "name": f"Plan {plan_id}",
                    "prompt": cursor_prompt,
                    "repo_url": repo_url,
                    "pr_url": seeded_pr_url or "",
                    "starting_ref": branch_name,
                    "model": plan_model,
                    "cursor_api_key": cursor_key,
                }
            )
        except Exception as exc:  # noqa: BLE001
            from factory_engine.coders.router import _is_fallback_error

            if plan_provider == "auto" and _is_fallback_error(exc):
                logger.warning(
                    "Cursor planner dispatch failed (%s); falling back to HTTP LLM waterfall.",
                    type(exc).__name__,
                )
            else:
                _send_plan_callback(
                    gh=gh,
                    slug=slug,
                    status="FAILED",
                    requirement_id=requirement_id,
                    gh_run_id=gh_run_id,
                    gh_run_url=run_url or None,
                    plan_path=rel_plan_path,
                    branch_name=branch_name,
                    pr_number=seeded_pr_number,
                    pr_url=seeded_pr_url,
                    failure_reason=_scrubbed_failure_reason(str(exc), cursor_key, gh.token),
                )
                raise
        else:
            if seeded_pr_number is not None and launch.tracking_url:
                gh.comment_on_pr(
                    seeded_pr_number,
                    f"Cursor Cloud Agent started: {launch.tracking_url}",
                )
            target_branch = launch.branch_name or branch_name
            _send_plan_callback(
                gh=gh,
                slug=slug,
                status="PR_OPEN",
                requirement_id=requirement_id,
                gh_run_id=gh_run_id,
                gh_run_url=run_url or None,
                plan_path=rel_plan_path,
                branch_name=target_branch,
                pr_number=seeded_pr_number,
                pr_url=seeded_pr_url,
                model_used=plan_model or "cursor",
                cursor_agent_id=launch.agent_id,
                cursor_run_id=launch.run_id,
                cursor_tracking_url=launch.tracking_url,
            )
            return PlanResult(
                plan_id=plan_id,
                slug=slug,
                plan_path=rel_plan_path,
                branch_name=target_branch,
                pr_number=seeded_pr_number,
                pr_url=seeded_pr_url,
                open_questions_count=0,
                model_used=plan_model or "cursor",
                route_name="cursor",
                stage_telemetry=None,
            )

    stage_telemetry: StageTelemetry | None = None
    if staged_plan_text is not None:
        stage_telemetry = stages_telemetry
        plan_body = strip_code_fences(staged_plan_text)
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
            stage_telemetry = llm.build_stage_telemetry("planner")
        except Exception as exc:
            stage_telemetry = llm.build_stage_telemetry("planner", status_override="failed")
            if telemetry_holder is not None:
                telemetry_holder.append(stage_telemetry)
            if not dry_run:
                _send_plan_callback(
                    gh=gh,
                    slug=slug,
                    status="FAILED",
                    requirement_id=requirement_id,
                    gh_run_id=gh_run_id,
                    gh_run_url=run_url or None,
                    plan_path=rel_plan_path,
                    branch_name=branch_name,
                    failure_reason=_scrubbed_failure_reason(str(exc), cursor_key, gh.token),
                )
            raise

        plan_body = strip_code_fences(response.text)
        llm_model = response.model
        llm_route = response.route_name
    open_questions = count_open_questions(plan_body)
    document = assemble_plan_document(
        plan_id=plan_id,
        created_at=created_at,
        model=llm_model,
        route_name=llm_route,
        run_url=run_url,
        requirement=req_text,
        plan_body=plan_body,
    )

    full_plan_path.parent.mkdir(parents=True, exist_ok=True)
    full_plan_path.write_text(document, encoding="utf-8")

    manifest: PlanManifest | None = None
    try:
        manifest = extract_plan_manifest(
            plan_body,
            plan_id=plan_id,
            slug=slug,
            requirement=req_text,
        )
    except ValueError as exc:
        print(f"[planner] Warning: ignoring invalid plan-manifest block: {exc}")

    files_to_commit = [rel_plan_path]
    if manifest is not None:
        rel_manifest_path = f"{rel_plan_path[:-3]}.plan.json"
        full_manifest_path = full_plan_path.with_suffix(".plan.json")
        full_manifest_path.write_text(
            manifest.model_dump_json(indent=2) + "\n",
            encoding="utf-8",
        )
        files_to_commit.append(rel_manifest_path)

    pr_number: int | None = None
    pr_url: str | None = None

    if not dry_run:
        if not branch_created:
            _run_git(["config", "user.name", _BOT_NAME], cwd=target_path)
            _run_git(["config", "user.email", _BOT_EMAIL], cwd=target_path)
            _run_git(["checkout", "-b", branch_name], cwd=target_path)
        _run_git(["add", "--", *files_to_commit], cwd=target_path)
        _run_git(
            ["commit", "--only", *files_to_commit, "-m", f"plan: add draft spec {plan_id}"],
            cwd=target_path,
        )
        _run_git(["push", "origin", branch_name], cwd=target_path)

        if seeded_pr_number is not None:
            pr_number = seeded_pr_number
            pr_url = seeded_pr_url
        else:
            pr_body = append_pr_telemetry_footer(
                format_plan_pr_body(
                    plan_id=plan_id,
                    plan_path=rel_plan_path,
                    model=llm_model,
                    route_name=llm_route,
                    run_url=run_url,
                ),
                stage_telemetry,
            )
            created_pr = gh.create_pull_request(
                title=f"Plan: {plan_id}",
                body=pr_body,
                head=branch_name,
                base=base_branch,
            )
            pr_number = created_pr.get("number")
            pr_url = created_pr.get("html_url")

        _send_plan_callback(
            gh=gh,
            slug=slug,
            status="PR_OPEN",
            requirement_id=requirement_id,
            gh_run_id=gh_run_id,
            gh_run_url=run_url or None,
            plan_path=rel_plan_path,
            branch_name=branch_name,
            pr_number=pr_number,
            pr_url=pr_url,
            open_questions_count=open_questions,
            model_used=llm_model,
        )

    return PlanResult(
        plan_id=plan_id,
        slug=slug,
        plan_path=rel_plan_path,
        branch_name=branch_name,
        pr_number=pr_number,
        pr_url=pr_url,
        open_questions_count=open_questions,
        model_used=llm_model,
        route_name=llm_route,
        stage_telemetry=stage_telemetry,
    )


def _send_plan_callback(
    gh: GitHubClient,
    slug: str,
    status: str,
    requirement_id: str | None = None,
    gh_run_id: str | None = None,
    gh_run_url: str | None = None,
    plan_path: str | None = None,
    branch_name: str | None = None,
    pr_number: int | None = None,
    pr_url: str | None = None,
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
        prUrl=pr_url,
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
            f"[planner] Warning: callback failed: "
            f"{_scrubbed_failure_reason(str(exc), gh.token)}"
        )
