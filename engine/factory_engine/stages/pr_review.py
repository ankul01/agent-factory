"""Automated PR code review stage (`factory-engine review`)."""

from __future__ import annotations

import json
import os
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import yaml

from factory_engine.config import FactoryConfig, load_config
from factory_engine.github.api import GitHubClient
from factory_engine.github.callback import CallbackPayload, post_workflow_callback
from factory_engine.llm.client import LLMClient, LLMError
from factory_engine.llm.telemetry import (
    StageTelemetry,
    append_pr_telemetry_footer,
    build_stage_telemetry,
)
from factory_engine.planning.dag import PlanManifest, load_plan_manifest_dict
from factory_engine.prompts.loader import load_prompts
from factory_engine.security.secret_scan import (
    format_secret_findings_block,
    scan_added_diff_lines,
)
from factory_engine.stages.planner_revise import extract_slug_from_plan_id

ReviewVerdict = Literal["PENDING", "APPROVED", "CHANGES_REQUESTED"]
TestStatus = Literal["PENDING", "PASSED", "FAILED"]

MAX_DIFF_CHARS = 100_000

_DEFAULT_REVIEW_SYSTEM_PROMPT = """You are a senior software engineer code reviewer for an \
automated software factory.
Review the PR diff against the approved plan (if provided).
Provide a balanced, thorough, and constructive review.

Always include positive feedback highlighting what was done well (architecture, clean code, \
best practices, test coverage, validation, etc.).
Even if all things look fine and there are no blocking issues, always provide detailed positive \
review comments and appreciation for what is well implemented.
Tag any critical blocking issues with `[P0]` and important non-blocking issues with `[P1]`.

Format your output strictly in this Markdown structure (put Required Changes / Blocking Issues \
FIRST, and keep Key Strengths concise with at most 3 short bullets):

## Automated Code Review Summary
- **Approved Plan Checked:** <path or "None referenced">
- **Verdict:** `APPROVED` or `CHANGES_REQUESTED`

### Blocking Issues (Must Fix Before Merge)
- <Only list critical bugs or violated requirements tagged with `[P0]` or `[P1]`. \
Else write "None - ready to merge.">

### Minor Feedback & Suggestions (Optional / Non-Blocking)
- <Constructive suggestions, code style tips, future improvements, or "None">

### What Looks Good (Key Strengths)
- <Up to 3 short bullets referencing specific files and classes in the diff>"""


@dataclass(frozen=True)
class ReviewMetrics:
    """Parsed verdict and severity counts from a review comment."""

    verdict: ReviewVerdict
    p0_count: int
    p1_count: int


@dataclass(frozen=True)
class PRReviewResult:
    """Outcome of executing the `pr_review` stage."""

    pr_number: int
    has_diff: bool
    comment_body: str
    comment_url: str | None
    verdict: ReviewVerdict
    p0_count: int
    p1_count: int
    model_used: str | None
    route_name: str | None
    plan_path: str | None
    needs_fix: bool = False
    protected_violations: list[str] = field(default_factory=list)
    stage_telemetry: StageTelemetry | None = None


_DIFF_GIT_HEADER_RE = re.compile(
    r'^diff --git (?:"a/(.+?)"|a/(\S+)) (?:"b/(.+?)"|b/(\S+))\s*$'
)


def extract_changed_files_from_diff(diff_text: str) -> list[str]:
    """Extract unique changed file paths (both `a/` and `b/`, in order) from `diff --git`."""
    files: list[str] = []
    seen: set[str] = set()
    for line in diff_text.splitlines():
        match = _DIFF_GIT_HEADER_RE.match(line)
        if not match:
            continue
        src_path = match.group(1) or match.group(2) or ""
        dst_path = match.group(3) or match.group(4) or ""
        for raw_path in (src_path, dst_path):
            norm = raw_path.replace("\\", "/").removeprefix("./")
            if norm and norm not in seen:
                seen.add(norm)
                files.append(norm)
    return files


_IMMUTABLE_PROTECTED_PATHS: tuple[str, ...] = (
    ".github/workflows/**",
    ".agent-factory.yml",
)


def _load_trusted_protected_paths(
    target_path: Path,
    pr_config: FactoryConfig,
    base_ref: str | None = None,
) -> list[str]:
    """
    Build the protected-path list from immutable baselines, the trusted base ref's
    `.agent-factory.yml` (when available), and `pr_config.protected_paths`.
    """
    base_paths: list[str] = []
    refs_to_try: list[str] = []
    if base_ref and base_ref.strip():
        clean_ref = base_ref.strip()
        refs_to_try.extend(
            [f"origin/{clean_ref}:.agent-factory.yml", f"{clean_ref}:.agent-factory.yml"]
        )
    refs_to_try.extend(["origin/main:.agent-factory.yml", "HEAD:.agent-factory.yml"])

    for git_spec in refs_to_try:
        try:
            proc = subprocess.run(
                ["git", "show", git_spec],
                cwd=target_path,
                check=True,
                text=True,
                capture_output=True,
            )
            data = yaml.safe_load(proc.stdout)
            if isinstance(data, dict):
                base_paths = FactoryConfig.model_validate(data).protected_paths
            break
        except (subprocess.SubprocessError, ValueError, OSError):
            continue

    return list(
        dict.fromkeys([*_IMMUTABLE_PROTECTED_PATHS, *base_paths, *pr_config.protected_paths])
    )


def _glob_to_regex(pattern: str) -> re.Pattern[str]:
    """Compile a POSIX glob pattern (supporting `**`) into an anchored regex."""
    norm = pattern.strip().replace("\\", "/").removeprefix("./")
    parts: list[str] = ["^"]
    i = 0
    n = len(norm)
    while i < n:
        ch = norm[i]
        if ch == "*":
            if i + 1 < n and norm[i + 1] == "*":
                if i + 2 < n and norm[i + 2] == "/":
                    parts.append("(?:.*/)?")
                    i += 3
                    continue
                parts.append(".*")
                i += 2
                continue
            parts.append("[^/]*")
        elif ch == "?":
            parts.append("[^/]")
        else:
            parts.append(re.escape(ch))
        i += 1
    parts.append("$")
    return re.compile("".join(parts))


def _normalize_repo_path(path: str) -> str:
    return path.replace("\\", "/").removeprefix("./")


def _changed_file_is_lockfile(path: str) -> bool:
    basename = _normalize_repo_path(path).rsplit("/", 1)[-1]
    return basename in _LOCKFILE_NAMES


def _file_matches_owned_path(file_path: str, owned_pattern: str) -> bool:
    """Return whether `file_path` is allowed under an `owned_paths` entry."""
    norm_file = _normalize_repo_path(file_path)
    norm_owned = owned_pattern.strip().replace("\\", "/").removeprefix("./")
    if not norm_owned:
        return False
    if norm_owned.endswith("/"):
        prefix = norm_owned.rstrip("/")
        return norm_file == prefix or norm_file.startswith(f"{prefix}/")
    if "*" in norm_owned or "?" in norm_owned:
        from factory_engine.primitives import compile_glob

        return compile_glob(norm_owned).match(norm_file) is not None
    return norm_file == norm_owned.rstrip("/")


def find_out_of_scope_files(
    changed_files: list[str],
    owned_paths: list[str],
) -> list[str]:
    """
    Return changed files not covered by any `owned_paths` entry.

    Supports exact paths, trailing-`/` directory prefixes, and POSIX globs (`**`).
    Lockfiles such as `package-lock.json` and `uv.lock` are ignored.
    """
    cleaned_owned = [p.strip() for p in owned_paths if p and p.strip()]
    if not cleaned_owned or not changed_files:
        return []
    out_of_scope: list[str] = []
    seen: set[str] = set()
    for raw_path in changed_files:
        norm = _normalize_repo_path(raw_path)
        if not norm or _changed_file_is_lockfile(norm):
            continue
        if any(_file_matches_owned_path(norm, pattern) for pattern in cleaned_owned):
            continue
        if norm not in seen:
            seen.add(norm)
            out_of_scope.append(norm)
    return out_of_scope


_TASK_ID_IN_PR_TEXT_RE = re.compile(
    r"Implement\s+\S+\s+\[([a-z][a-z0-9_-]*)\]",
    re.IGNORECASE,
)
_BRANCH_TASK_HEX_SUFFIX_RE = re.compile(r"-[a-f0-9]{4,}$", re.IGNORECASE)


def _union_all_task_owned_paths(manifest: PlanManifest) -> list[str]:
    owned: list[str] = []
    for task in manifest.tasks:
        owned.extend(task.owned_paths)
    return list(dict.fromkeys(p.strip() for p in owned if p and p.strip()))


def _task_marker_suffix_valid(tail: str, marker_end_index: int) -> bool:
    rest = tail[marker_end_index:]
    if not rest:
        return True
    return _BRANCH_TASK_HEX_SUFFIX_RE.fullmatch(rest) is not None


def _extract_task_id_from_head_ref(
    head_ref: str,
    plan_id: str,
    task_ids: list[str],
) -> str | None:
    """
    Parse dispatched task id from feature/Cursor branch names.

    Matches `<plan_id>-task-<task.id>` or `-task-<task.id>` (longest task id first),
    optionally followed by a Cursor hex suffix such as `-c47b`.
    """
    tail = (head_ref or "").strip().split("/")[-1]
    if not tail:
        return None
    tail_lower = tail.lower()
    plan_lower = plan_id.strip().lower()
    candidates = sorted({tid for tid in task_ids if tid}, key=len, reverse=True)
    for task_id in candidates:
        tid_lower = task_id.lower()
        markers = (
            f"{plan_lower}-task-{tid_lower}",
            f"-task-{tid_lower}",
            f"-{tid_lower}",
        )
        for marker in markers:
            pos = tail_lower.rfind(marker)
            if pos == -1:
                continue
            if _task_marker_suffix_valid(tail_lower, pos + len(marker)):
                return task_id
    return None


def _extract_task_id_from_pr_text(*texts: str) -> str | None:
    """Parse task id from Cursor dispatch titles like `Implement <plan> [task-ui]`."""
    for text in texts:
        match = _TASK_ID_IN_PR_TEXT_RE.search(text or "")
        if match:
            return match.group(1)
    return None


def resolve_plan_owned_paths_for_review(
    manifest: PlanManifest,
    *,
    head_ref: str = "",
    pr_body: str = "",
    pr_title: str = "",
) -> list[str]:
    """
    Return `owned_paths` for scope review, scoped to the dispatched task when possible.

    Single-task manifests use that task's paths. Multi-task manifests match on branch
    markers, PR title/body, then fall back to the union of all task `owned_paths`.
    """
    if not manifest.tasks:
        return []
    if len(manifest.tasks) == 1:
        return [p.strip() for p in manifest.tasks[0].owned_paths if p and p.strip()]
    task_ids = [task.id for task in manifest.tasks]
    task_id = _extract_task_id_from_head_ref(
        head_ref,
        manifest.plan_id,
        task_ids,
    ) or _extract_task_id_from_pr_text(pr_title, pr_body)
    if task_id:
        for task in manifest.tasks:
            if task.id == task_id:
                return [p.strip() for p in task.owned_paths if p and p.strip()]
    return _union_all_task_owned_paths(manifest)


def _sanitize_plan_rel_path(plan_rel_path: str) -> str | None:
    norm = plan_rel_path.replace("\\", "/").removeprefix("./").strip()
    if not norm or norm.startswith("/") or ".." in norm.split("/"):
        return None
    return norm


_UNTRUSTED_GIT_REFS = frozenset({"HEAD", "FETCH_HEAD", "ORIG_HEAD", "MERGE_HEAD"})


def _git_ref_candidates(base_ref: str | None) -> list[str]:
    """Trusted refs only: origin/<base_ref>, <base_ref>, origin/main. Never HEAD."""
    refs: list[str] = []
    if base_ref and base_ref.strip():
        clean = base_ref.strip()
        if clean not in _UNTRUSTED_GIT_REFS and not clean.startswith("-"):
            refs.extend([f"origin/{clean}", clean])
    refs.append("origin/main")
    return list(dict.fromkeys(refs))


def _git_show_text(target_path: Path, git_spec: str) -> str | None:
    try:
        proc = subprocess.run(
            ["git", "show", git_spec],
            cwd=target_path,
            check=True,
            text=True,
            capture_output=True,
            timeout=15,
        )
    except (subprocess.SubprocessError, OSError):
        return None
    return proc.stdout


def _load_plan_manifest_from_trusted_ref(
    target_path: Path,
    plan_rel_path: str,
    *,
    base_ref: str | None,
    pr_body: str,
) -> PlanManifest | None:
    """Load companion `.plan.json` from trusted base refs only (never PR-head working tree)."""
    rel_md = _sanitize_plan_rel_path(plan_rel_path)
    if not rel_md:
        return None
    rel_json = str(Path(rel_md).with_suffix(".plan.json")).replace("\\", "/")
    plan_id = Path(rel_md).stem

    parsed: dict[str, Any] | None = None
    plan_md_text = ""
    for ref in _git_ref_candidates(base_ref):
        json_text = _git_show_text(target_path, f"{ref}:{rel_json}")
        if not json_text:
            continue
        try:
            loaded = json.loads(json_text)
        except json.JSONDecodeError:
            continue
        if not isinstance(loaded, dict):
            continue
        parsed = loaded
        md_text = _git_show_text(target_path, f"{ref}:{rel_md}")
        plan_md_text = md_text or ""
        break

    if parsed is None:
        return None

    from factory_engine.stages.plan_review import extract_requirement_text

    requirement_override = extract_requirement_text(plan_md_text, pr_body)
    slug = extract_slug_from_plan_id(plan_id)
    try:
        return load_plan_manifest_dict(
            parsed,
            plan_id=plan_id,
            slug=slug,
            requirement=requirement_override,
        )
    except (ValueError, TypeError):
        return None


def _load_plan_owned_paths_from_sidecar(
    target_dir: Path,
    plan_rel_path: str | None,
    *,
    pr_body: str = "",
    head_ref: str = "",
    pr_title: str = "",
    base_ref: str | None = None,
) -> list[str]:
    if not plan_rel_path:
        return []
    target_root = target_dir.resolve()
    rel_md = _sanitize_plan_rel_path(plan_rel_path)
    if not rel_md:
        return []
    resolved_md = (target_root / rel_md).resolve()
    if not resolved_md.is_relative_to(target_root):
        return []

    try:
        manifest = _load_plan_manifest_from_trusted_ref(
            target_root,
            rel_md,
            base_ref=base_ref,
            pr_body=pr_body,
        )
    except OSError:
        return []
    if manifest is None:
        return []
    return resolve_plan_owned_paths_for_review(
        manifest,
        head_ref=head_ref,
        pr_body=pr_body,
        pr_title=pr_title,
    )


def find_protected_path_violations(
    changed_files: list[str],
    protected_paths: list[str],
) -> list[str]:
    """Return changed files that match any glob pattern in `protected_paths`."""
    if not changed_files or not protected_paths:
        return []
    compiled = [_glob_to_regex(pat) for pat in protected_paths if pat.strip()]
    violations: list[str] = []
    for path in changed_files:
        norm = path.replace("\\", "/").removeprefix("./")
        if any(regex.match(norm) for regex in compiled):
            violations.append(norm)
    return violations


def extract_plan_reference(
    pr_body: str | None,
    target_dir: Path,
    plan_dir: str = "docs/plans",
) -> tuple[str | None, str]:
    """Find an approved plan file referenced in `pr_body` and load its contents."""
    if not pr_body:
        return None, "No approved plan file referenced in PR body."

    clean_dir = plan_dir.strip("/")
    pattern = re.compile(rf"({re.escape(clean_dir)}/[A-Za-z0-9._-]+\.md)")
    match = pattern.search(pr_body)
    if not match:
        return None, "No approved plan file referenced in PR body."

    rel_path = match.group(1)
    plan_file = (target_dir / rel_path).resolve()
    target_root = target_dir.resolve()
    if not plan_file.is_relative_to(target_root) or not plan_file.is_file():
        return None, "No approved plan file referenced in PR body."

    content = plan_file.read_text(encoding="utf-8")
    return rel_path, f"Approved Plan ({rel_path}):\n\n{content}"


_LOCKFILE_NAMES = frozenset({
    "package-lock.json",
    "uv.lock",
    "pnpm-lock.yaml",
    "yarn.lock",
})


def strip_lockfile_diffs(diff_text: str) -> str:
    """Exclude noisy auto-generated lockfile sections from a unified git diff."""
    if not diff_text:
        return diff_text
    sections = re.split(r"(?m)^(?=diff --git )", diff_text)
    kept: list[str] = []
    for section in sections:
        if not section:
            continue
        first_line = section.splitlines()[0]
        match = re.match(r"^diff --git a/.+? b/(.+)$", first_line)
        if match:
            filename = match.group(1).rsplit("/", 1)[-1]
            if filename in _LOCKFILE_NAMES:
                continue
        kept.append(section)
    return "".join(kept)


def truncate_diff(diff_text: str, max_chars: int = MAX_DIFF_CHARS) -> str:
    """Keep diff within a safe size for single-pass LLM review."""
    if len(diff_text) > max_chars:
        return diff_text[:max_chars] + "\n\n... [DIFF TRUNCATED]"
    return diff_text


def extract_review_metrics(comment_body: str) -> ReviewMetrics:
    """Extract verdict and `[P0]`/`[P1]` counts matching orchestrator webhook rules."""
    verdict: ReviewVerdict = "PENDING"
    explicit = re.search(
        r"Verdict:\**\s*`?(CHANGES_REQUESTED|APPROVED)`?",
        comment_body,
        re.IGNORECASE,
    )
    if explicit:
        matched_verdict = explicit.group(1).upper()
        verdict = "CHANGES_REQUESTED" if matched_verdict == "CHANGES_REQUESTED" else "APPROVED"
    elif re.search(r"\bCHANGES_REQUESTED\b", comment_body, re.IGNORECASE):
        verdict = "CHANGES_REQUESTED"
    elif re.search(r"\bAPPROVED\b", comment_body, re.IGNORECASE):
        verdict = "APPROVED"

    p0_count = len(re.findall(r"\[P0\]", comment_body, re.IGNORECASE))
    p1_count = len(re.findall(r"\[P1\]", comment_body, re.IGNORECASE))
    return ReviewMetrics(verdict=verdict, p0_count=p0_count, p1_count=p1_count)


def build_review_prompts(
    diff_text: str,
    plan_context: str,
    config: FactoryConfig,
    factory_dir: Path,
    target_dir: Path | None = None,
    changed_files: list[str] | None = None,
) -> tuple[str, str]:
    """Construct `(system_prompt, user_prompt)` for PR code review."""
    bundle = load_prompts(factory_dir, config.archetype, "reviewer")
    system_prompt = bundle.stage_prompt or _DEFAULT_REVIEW_SYSTEM_PROMPT
    if bundle.archetype_skill:
        system_prompt = (
            f"{system_prompt}\n\n"
            f"### Archetype Guidelines ({config.archetype})\n"
            f"{bundle.archetype_skill}"
        )

    cleaned_diff = strip_lockfile_diffs(diff_text)
    truncated = truncate_diff(cleaned_diff or "(Only lockfile changes in diff.)")
    primitives_block = ""
    if target_dir is not None:
        from factory_engine.primitives import render_primitives_context

        primitives_block = render_primitives_context(
            target_dir,
            match_paths=list(changed_files or []),
            match_mode="files",
        )
    if primitives_block:
        user_prompt = (
            f"{plan_context}\n\n"
            f"{primitives_block}\n"
            f"---\n"
            f"### Pull Request Diff\n"
            f"```diff\n"
            f"{truncated}\n"
            f"```"
        )
    else:
        user_prompt = (
            f"{plan_context}\n\n"
            f"---\n"
            f"### Pull Request Diff\n"
            f"```diff\n"
            f"{truncated}\n"
            f"```"
        )
    return system_prompt, user_prompt


def format_review_comment(
    review_text: str | None,
    model: str | None,
    route_name: str | None,
    run_url: str,
    test_status: TestStatus = "PASSED",
) -> str:
    """Format the final PR review comment or fallback service-unavailable notice."""
    if review_text and review_text.strip():
        return (
            f"{review_text.strip()}\n\n"
            f"---\n"
            f"*Model: `{model}` · Route: `{route_name}` · [Workflow Run]({run_url})*\n"
        )

    status_sentence = (
        "All automated test suites passed."
        if test_status == "PASSED"
        else f"Automated test suite status: `{test_status}`."
    )
    return (
        "## Automated Code Review Notice\n\n"
        "> **Notice:** Automated code review could not be generated "
        f"due to temporary AI service unavailability. {status_sentence}\n\n"
        f"---\n*[Workflow Run]({run_url})*\n"
    )


def _normalize_test_status(raw: str | None) -> TestStatus:
    upper = (raw or "PASSED").strip().upper()
    if upper in ("PASSED", "SUCCESS"):
        return "PASSED"
    if upper in ("FAILED", "FAILURE"):
        return "FAILED"
    return "PENDING"


def run_pr_review(
    target_dir: Path,
    factory_dir: Path,
    pr_number: int,
    pr_body: str = "",
    run_url: str = "",
    test_status: str | None = None,
    model_override: str | None = None,
    head_ref: str = "",
    gh_run_id: str | None = None,
    requirement_id: str | None = None,
    github_client: GitHubClient | None = None,
    llm_client: LLMClient | None = None,
    dry_run: bool = False,
    summary_out: Path | None = None,
    base_ref: str | None = None,
    telemetry_holder: list[StageTelemetry] | None = None,
) -> PRReviewResult:
    """Execute the automated PR review stage for `pr_number`."""
    target_path = Path(target_dir).resolve()
    factory_path = Path(factory_dir).resolve()
    resolved_summary: Path | None = None
    if summary_out is not None:
        raw_summary = Path(summary_out)
        resolved_summary = (
            raw_summary.resolve()
            if raw_summary.is_absolute()
            else (target_path / raw_summary).resolve()
        )
        if not resolved_summary.is_relative_to(target_path):
            raise ValueError(
                f"summary_out must be inside target_dir ({target_path}): {summary_out}"
            )
    config = load_config(target_path)

    gh = github_client or GitHubClient()
    llm = llm_client or LLMClient()
    normalized_test_status = _normalize_test_status(test_status)

    diff_text = gh.get_pr_diff(pr_number)
    if not diff_text.strip():
        return PRReviewResult(
            pr_number=pr_number,
            has_diff=False,
            comment_body="",
            comment_url=None,
            verdict="PENDING",
            p0_count=0,
            p1_count=0,
            model_used=None,
            route_name=None,
            plan_path=None,
            stage_telemetry=build_stage_telemetry(
                "pr_review", [], wall_clock_ms=0, status_override="success"
            ),
        )

    pr_title = ""
    if gh.repo:
        try:
            pr_meta = gh.get_pull_request(pr_number)
            if not pr_body:
                pr_body = pr_meta.get("body") or ""
            pr_title = str(pr_meta.get("title") or "")
        except Exception:  # noqa: BLE001
            if not pr_body:
                pr_body = ""

    plan_path, plan_context = extract_plan_reference(
        pr_body=pr_body,
        target_dir=target_path,
        plan_dir=config.plan_dir,
    )

    secret_findings = scan_added_diff_lines(diff_text)
    effective_run_url = run_url or _default_run_url()

    review_text: str | None = None
    model_used: str | None = None
    route_name: str | None = None
    stage_telemetry: StageTelemetry | None = None

    if secret_findings:
        stage_telemetry = build_stage_telemetry(
            "pr_review", [], wall_clock_ms=0, status_override="success"
        )
        comment_body = (
            f"{format_secret_findings_block(secret_findings)}\n\n"
            f"---\n*[Workflow Run]({effective_run_url})*\n"
        )
        metrics = ReviewMetrics(
            verdict="CHANGES_REQUESTED",
            p0_count=len(secret_findings),
            p1_count=0,
        )
    else:
        from factory_engine.primitives import validate_primitives

        validate_primitives(target_path)
        changed_for_primitives = extract_changed_files_from_diff(diff_text)
        system_prompt, user_prompt = build_review_prompts(
            diff_text=diff_text,
            plan_context=plan_context,
            config=config,
            factory_dir=factory_path,
            target_dir=target_path,
            changed_files=changed_for_primitives,
        )

        try:
            from factory_engine.llm.stage_orchestrator import run_configured_llm_stage

            staged = run_configured_llm_stage(
                config=config,
                stage="review",
                llm=llm,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                telemetry_stage_name="pr_review",
                model_override=model_override or None,
            )
            if staged is not None:
                review_text = staged.text
                model_used = staged.model
                route_name = staged.route_name
                stage_telemetry = staged.stage_telemetry
            else:
                response = llm.generate(
                    profile="reviewer",
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                    model_override=model_override or None,
                )
                review_text = response.text
                model_used = response.model
                route_name = response.route_name
                stage_telemetry = llm.build_stage_telemetry("pr_review")
        except LLMError as exc:
            stage_telemetry = llm.build_stage_telemetry("pr_review", status_override="failed")
            if telemetry_holder is not None:
                telemetry_holder.append(stage_telemetry)
            print(f"[pr-review] LLM waterfall failed; posting fallback notice: {exc}")

        is_truncated = len(diff_text) > MAX_DIFF_CHARS
        comment_body = format_review_comment(
            review_text=review_text,
            model=model_used,
            route_name=route_name,
            run_url=effective_run_url,
            test_status=normalized_test_status,
        )
        metrics = (
            extract_review_metrics(comment_body)
            if review_text
            else ReviewMetrics(verdict="PENDING", p0_count=0, p1_count=0)
        )
        incomplete_requested = (
            metrics.verdict == "CHANGES_REQUESTED"
            and metrics.p0_count == 0
            and metrics.p1_count == 0
        )
        if incomplete_requested:
            print(
                "[pr-review] Warning: review verdict is CHANGES_REQUESTED "
                "with 0 [P0]/[P1] findings; "
                "treating as incomplete review and downgrading verdict to PENDING."
            )
            metrics = ReviewMetrics(verdict="PENDING", p0_count=0, p1_count=0)
            incomplete_note = (
                "> **Warning:** Automated review returned `CHANGES_REQUESTED` without any "
                "`[P0]` or `[P1]` findings (likely incomplete); verdict downgraded to `PENDING` "
                "for human review.\n\n"
            )
            comment_body = incomplete_note + comment_body
        if is_truncated and metrics.verdict == "APPROVED":
            metrics = ReviewMetrics(
                verdict="PENDING",
                p0_count=metrics.p0_count,
                p1_count=metrics.p1_count,
            )
            warning_note = (
                "> **Warning:** PR diff exceeded 100,000 characters and was truncated; "
                "automated approval has been downgraded to `PENDING` for human review.\n\n"
            )
            comment_body = warning_note + comment_body

    changed_files = extract_changed_files_from_diff(diff_text)
    trusted_protected_paths = _load_trusted_protected_paths(
        target_path=target_path,
        pr_config=config,
        base_ref=base_ref,
    )
    plan_owned_paths = _load_plan_owned_paths_from_sidecar(
        target_path,
        plan_path,
        pr_body=pr_body,
        head_ref=head_ref,
        pr_title=pr_title,
        base_ref=base_ref,
    )
    out_of_scope = find_out_of_scope_files(changed_files, plan_owned_paths)
    if out_of_scope:
        scope_lines = "\n".join(
            f"- [P1] Out-of-scope file modified outside plan owned_paths: `{path}`"
            for path in out_of_scope
        )
        scope_block = f"### Scope Discipline ([P1] — Non-Blocking)\n{scope_lines}\n\n"
        comment_body = scope_block + comment_body
        metrics = ReviewMetrics(
            verdict=metrics.verdict,
            p0_count=metrics.p0_count,
            p1_count=metrics.p1_count + len(out_of_scope),
        )

    violations = find_protected_path_violations(changed_files, trusted_protected_paths)
    if violations:
        violation_lines = "\n".join(f"- `{path}`" for path in violations)
        violation_block = (
            "### Protected Path Violation ([P0] — Human Approval Required)\n"
            "This PR modifies protected paths that require explicit human review "
            "(auto-fix is disabled):\n"
            f"{violation_lines}\n\n"
        )
        comment_body = violation_block + comment_body
        metrics = ReviewMetrics(
            verdict="CHANGES_REQUESTED",
            p0_count=metrics.p0_count + len(violations),
            p1_count=metrics.p1_count,
        )
        needs_fix = False
    elif secret_findings:
        needs_fix = False
    else:
        needs_fix = normalized_test_status == "FAILED" or metrics.p0_count > 0

    comment_body = append_pr_telemetry_footer(comment_body, stage_telemetry)

    if resolved_summary is not None and needs_fix:
        resolved_summary.parent.mkdir(parents=True, exist_ok=True)
        resolved_summary.write_text(
            f"Test Status: {normalized_test_status}\n\n{comment_body}",
            encoding="utf-8",
        )

    comment_url: str | None = None
    if not dry_run:
        created = gh.comment_on_pr(pr_number, comment_body)
        comment_url = created.get("html_url")
        _send_review_callback(
            gh=gh,
            pr_number=pr_number,
            run_url=effective_run_url,
            test_status=normalized_test_status,
            metrics=metrics,
            model_used=model_used,
            comment_url=comment_url,
            head_ref=head_ref,
            gh_run_id=gh_run_id,
            requirement_id=requirement_id,
        )

    return PRReviewResult(
        pr_number=pr_number,
        has_diff=True,
        comment_body=comment_body,
        comment_url=comment_url,
        verdict=metrics.verdict,
        p0_count=metrics.p0_count,
        p1_count=metrics.p1_count,
        model_used=model_used,
        route_name=route_name,
        plan_path=plan_path,
        needs_fix=needs_fix,
        protected_violations=violations,
        stage_telemetry=stage_telemetry,
    )


def _default_run_url() -> str:
    server = os.environ.get("GITHUB_SERVER_URL", "https://github.com").rstrip("/")
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    run_id = os.environ.get("GITHUB_RUN_ID", "")
    if repo and run_id:
        return f"{server}/{repo}/actions/runs/{run_id}"
    return server


def _send_review_callback(
    gh: GitHubClient,
    pr_number: int,
    run_url: str,
    test_status: TestStatus,
    metrics: ReviewMetrics,
    model_used: str | None,
    comment_url: str | None,
    head_ref: str = "",
    gh_run_id: str | None = None,
    requirement_id: str | None = None,
) -> None:
    if "/" not in gh.repo:
        return
    owner, repo_name = gh.repo.split("/", 1)
    raw_tail = head_ref.split("/", 1)[-1]
    slug = extract_slug_from_plan_id(raw_tail) if raw_tail else f"pr-{pr_number}"
    payload = CallbackPayload(
        repoOwner=owner,
        repoName=repo_name,
        slug=slug[:40],
        stage="review",
        status="FAILED" if test_status == "FAILED" else "IN_REVIEW",
        prNumber=pr_number,
        requirementId=(requirement_id or "").strip() or None,
        ghRunId=(gh_run_id or "").strip() or None,
        ghRunUrl=run_url or None,
        testStatus=test_status,
        verdict=metrics.verdict,
        p0Count=metrics.p0_count,
        p1Count=metrics.p1_count,
        commentUrl=comment_url,
        modelUsed=model_used,
    )
    try:
        post_workflow_callback(payload)
    except Exception as exc:  # noqa: BLE001
        print(f"[pr-review] Warning: callback failed: {exc}")
