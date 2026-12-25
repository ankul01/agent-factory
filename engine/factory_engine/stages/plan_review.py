"""Automated plan-document review stage (`factory-engine review-plan`)."""

from __future__ import annotations

import json
import os
import re
import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Literal

import yaml
from pydantic import ValidationError

from factory_engine.config import FactoryConfig, load_config
from factory_engine.github.api import GitHubClient
from factory_engine.llm.client import LLMClient, LLMError
from factory_engine.llm.telemetry import (
    StageTelemetry,
    append_pr_telemetry_footer,
    build_stage_telemetry,
)
from factory_engine.planning.dag import (
    PlanManifest,
    extract_plan_manifest,
    normalize_legacy_plan_manifest,
)
from factory_engine.prompts.loader import load_prompts
from factory_engine.security.secret_scan import (
    format_secret_findings_block,
    scan_added_diff_lines,
)
from factory_engine.stages.planner_revise import extract_slug_from_plan_id
from factory_engine.stages.pr_review import (
    MAX_DIFF_CHARS,
    ReviewMetrics,
    extract_changed_files_from_diff,
    extract_review_metrics,
    find_protected_path_violations,
    truncate_diff,
)

PlanReviewVerdict = Literal["PENDING", "APPROVED", "CHANGES_REQUESTED"]

PLAN_STUB_MARKER = "_Generating plan via Cursor Cloud Agent..._"

_PLAN_REVIEW_PROTECTED: tuple[str, ...] = (
    ".github/workflows/**",
    "src/db/schema.ts",
    "src/proxy.ts",
    ".agent-factory.yml",
)

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+)$")
_NEGATION_RE = re.compile(
    r"(?i)\b(do not|must not|never|untouched|no edits?|not include|not modify|forbidden)\b"
)
_NEW_FILE_RE = re.compile(r"(?i)\b(new file|create|add)\b")
_PLACEHOLDER_RE = re.compile(r"(?i)\b(TBD|TODO|FIXME|placeholder|to be determined)\b")
_PLACEHOLDER_NEGATION_RE = re.compile(r"(?i)\b(do not|must not|never)\b")
_AC_HEADING_RE = re.compile(r"(?i)acceptance criteria")
_VERIFICATION_HEADING_RE = re.compile(r"(?i)verification")
_NON_GOALS_HEADING_RE = re.compile(r"(?i)non-goals")
_BACKTICK_PATH_RE = re.compile(r"`([^`]+)`")
_INLINE_PATH_RE = re.compile(
    r"(?:^|[\s(,;])([a-zA-Z0-9][a-zA-Z0-9._*-]*(?:/[a-zA-Z0-9._*-]+)+)"
)
_BASE_REF_RE = re.compile(r"^[A-Za-z0-9._/-]+$")
_FENCE_LINE_RE = re.compile(r"^(```|~~~)")
_KNOWN_EXTENSION_RE = re.compile(r"\.[A-Za-z0-9]+$")
_PROSE_PATH_DENYLIST: frozenset[str] = frozenset(
    {
        "and/or",
        "read/write",
        "input/output",
        "plan/code/review",
        "ci/cd",
        "on/off",
        "yes/no",
        "client/server",
    }
)

_DEFAULT_PLAN_REVIEW_SYSTEM_PROMPT = """You are a staff software engineer reviewing a draft \
implementation plan for an automated software factory.

Review the plan document against the linked requirement text. Check completeness, scope creep, \
acceptance criteria, tests/verification, placeholders, and whether proposed edit paths are \
reasonable.

Human merge of the plan pull request is the only approval gate. Do not suggest `/revise`, \
`/fix`, auto-merge, or auto-approve.

Format your output strictly in this Markdown structure:

## Automated Plan Review Summary
- **Verdict:** `APPROVED` or `CHANGES_REQUESTED`

### Blocking Issues (Must Fix Before Merge)
- List critical gaps tagged with `[P0]`; write "None" if there are no blocking issues.

### Important Findings (Non-Blocking Unless Noted)
- List `[P1]` items for scope creep, missing tests, placeholders, or requirement drift.

### Notes
- Brief constructive notes; optional strengths."""


@dataclass(frozen=True)
class DeterministicFinding:
    """Single deterministic plan-review finding."""

    severity: Literal["P0", "P1"]
    message: str


@dataclass(frozen=True)
class PlanReviewResult:
    """Outcome of executing the `review-plan` stage."""

    pr_number: int
    skipped: bool
    skip_reason: str
    comment_body: str
    comment_url: str | None
    verdict: PlanReviewVerdict
    p0_count: int
    p1_count: int
    model_used: str | None
    route_name: str | None
    stage_telemetry: StageTelemetry | None = None
    deterministic_findings: list[DeterministicFinding] = field(default_factory=list)


def _normalize_plan_dir(plan_dir: str) -> str:
    return plan_dir.strip().strip("/").replace("\\", "/")


def _is_under_plan_dir(path: str, plan_dir: str) -> bool:
    norm_plan = _normalize_plan_dir(plan_dir)
    norm_path = path.replace("\\", "/").removeprefix("./")
    if not norm_plan:
        return False
    return norm_path == norm_plan or norm_path.startswith(f"{norm_plan}/")


def _safe_read_plan_file(target_root: Path, rel_path: str) -> str:
    plan_file = (target_root / rel_path).resolve()
    if not plan_file.is_relative_to(target_root):
        raise ValueError(f"Plan path escapes target_dir: {rel_path}")
    return plan_file.read_text(encoding="utf-8")


def _parse_frontmatter(plan_text: str) -> dict[str, object]:
    if not plan_text.startswith("---"):
        return {}
    end = plan_text.find("\n---", 3)
    if end < 0:
        return {}
    block = plan_text[3:end]
    parsed = yaml.safe_load(block)
    return parsed if isinstance(parsed, dict) else {}


def extract_requirement_text(plan_text: str, pr_body: str | None) -> str:
    """Requirement from YAML frontmatter `requirement:` or PR body."""
    frontmatter = _parse_frontmatter(plan_text)
    raw_req = frontmatter.get("requirement")
    if raw_req is not None:
        if isinstance(raw_req, str):
            stripped = raw_req.strip()
            if stripped.startswith(('"', "'")):
                try:
                    decoded = json.loads(stripped)
                    if isinstance(decoded, str) and decoded.strip():
                        return decoded.strip()
                except json.JSONDecodeError:
                    pass
            if stripped:
                return stripped
        elif isinstance(raw_req, (int, float, bool)):
            return str(raw_req)
    body = (pr_body or "").strip()
    return body


def _list_base_tree_files(
    target_path: Path,
    base_ref: str,
    lister: Callable[[str], list[str]] | None = None,
) -> list[str]:
    clean_ref = base_ref.strip()
    if not clean_ref:
        return []
    if not _BASE_REF_RE.fullmatch(clean_ref):
        raise ValueError(f"Unsafe base_ref: {base_ref!r}")
    if lister is not None:
        return list(lister(clean_ref))

    candidates: list[str] = [clean_ref]
    if not clean_ref.startswith("origin/"):
        candidates.append(f"origin/{clean_ref}")
    candidates.append(f"refs/remotes/origin/{clean_ref}")

    resolved_ref: str | None = None
    for candidate in candidates:
        verify = subprocess.run(
            ["git", "rev-parse", "--verify", "--quiet", f"{candidate}^{{tree}}"],
            cwd=target_path,
            capture_output=True,
        )
        if verify.returncode == 0:
            resolved_ref = candidate
            break

    if resolved_ref is None:
        tried = ", ".join(candidates)
        raise ValueError(
            f"Base ref {clean_ref!r} not found locally or as origin/{clean_ref} "
            f"in {target_path}. Candidates tried: {tried}. "
            f"Fetch it (git fetch origin {clean_ref}) or pass --base-ref."
        )

    proc = subprocess.run(
        ["git", "ls-tree", "-r", "--name-only", resolved_ref],
        cwd=target_path,
        check=True,
        text=True,
        capture_output=True,
    )
    return [line.strip() for line in proc.stdout.splitlines() if line.strip()]


@dataclass(frozen=True)
class CompanionManifestResult:
    """Outcome of loading one companion ``.plan.json`` file."""

    rel_path: str
    manifest: PlanManifest | None = None
    warnings: list[str] = field(default_factory=list)
    errors: list[dict[str, str]] = field(default_factory=list)


def _companion_markdown_path(companion_rel: str) -> str:
    if companion_rel.endswith(".plan.json"):
        return companion_rel[: -len(".plan.json")] + ".md"
    return companion_rel


def _scrub_validation_error(exc: ValidationError) -> list[dict[str, str]]:
    return [
        {"loc": ".".join(str(part) for part in err.get("loc", ())), "msg": str(err.get("msg", ""))}
        for err in exc.errors()
    ]


def _scrub_normalizer_value_error(exc: ValueError) -> dict[str, str]:
    message = str(exc)
    if ":" in message:
        loc, msg = message.split(":", 1)
        return {"loc": loc.strip(), "msg": msg.strip()}
    return {"loc": "manifest", "msg": message}


def _load_companion_manifest(
    target_root: Path,
    rel_path: str,
    *,
    plan_text: str,
    pr_body: str,
) -> CompanionManifestResult:
    requirement_override = extract_requirement_text(plan_text, pr_body)
    try:
        raw_text = _safe_read_plan_file(target_root, rel_path)
        parsed = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        return CompanionManifestResult(
            rel_path=rel_path,
            errors=[{"loc": rel_path, "msg": exc.msg}],
        )
    except OSError as exc:
        return CompanionManifestResult(
            rel_path=rel_path,
            errors=[{"loc": rel_path, "msg": str(exc)}],
        )
    if not isinstance(parsed, dict):
        return CompanionManifestResult(
            rel_path=rel_path,
            errors=[{"loc": rel_path, "msg": "Companion manifest must be a JSON object."}],
        )

    normalized_rel = rel_path.replace("\\", "/")
    base_name = normalized_rel.rsplit("/", 1)[-1]
    if base_name.endswith(".plan.json"):
        plan_id = base_name[: -len(".plan.json")]
    else:
        plan_id = PurePosixPath(normalized_rel).stem
    slug = extract_slug_from_plan_id(plan_id)
    try:
        normalized_payload, warnings = normalize_legacy_plan_manifest(
            parsed, requirement_override=requirement_override
        )
        from factory_engine.planning.dag import _log_manifest_warnings

        _log_manifest_warnings(warnings)
        json_plan_id = normalized_payload.get("plan_id")
        if not isinstance(json_plan_id, str) or not json_plan_id.strip():
            normalized_payload["plan_id"] = plan_id
        json_slug = normalized_payload.get("slug")
        if not isinstance(json_slug, str) or not json_slug.strip():
            normalized_payload["slug"] = slug
        manifest = PlanManifest.model_validate(normalized_payload)
    except ValidationError as exc:
        return CompanionManifestResult(
            rel_path=rel_path, errors=_scrub_validation_error(exc)
        )
    except ValueError as exc:
        return CompanionManifestResult(
            rel_path=rel_path, errors=[_scrub_normalizer_value_error(exc)]
        )
    return CompanionManifestResult(rel_path=rel_path, manifest=manifest, warnings=warnings)


def _collect_owned_paths(
    plan_text: str,
    companion_manifests: list[PlanManifest],
    *,
    plan_id: str,
    slug: str,
    requirement: str,
) -> list[str]:
    owned: list[str] = []
    try:
        manifest = extract_plan_manifest(
            plan_text,
            plan_id=plan_id,
            slug=slug,
            requirement=requirement,
        )
        if manifest is not None:
            for task in manifest.tasks:
                owned.extend(task.owned_paths)
    except ValueError:
        pass

    for manifest in companion_manifests:
        for task in manifest.tasks:
            owned.extend(task.owned_paths)
    return list(dict.fromkeys(p.strip() for p in owned if p and p.strip()))


def _collect_companion_rel_paths(
    *,
    plan_dir: str,
    changed_files: list[str],
    review_md_files: list[str],
    target_root: Path,
) -> list[str]:
    paths: set[str] = set()
    for path in changed_files:
        norm = path.replace("\\", "/").removeprefix("./")
        if norm.endswith(".plan.json") and _is_under_plan_dir(norm, plan_dir):
            paths.add(norm)
    for md_path in review_md_files:
        companion = md_path[: -len(".md")] + ".plan.json" if md_path.endswith(".md") else ""
        if companion and (target_root / companion).is_file():
            paths.add(companion.replace("\\", "/"))
    return sorted(paths)


def _format_companion_failure_comment(
    results: list[CompanionManifestResult],
) -> str:
    lines = ["### Deterministic Plan Checks", ""]
    for result in results:
        if not result.errors:
            continue
        lines.append(f"- **[P0]** `{result.rel_path}`:")
        for err in result.errors:
            loc = err.get("loc", "")
            msg = err.get("msg", "")
            lines.append(f"  - `{loc}`: {msg}")
    lines.append("")
    lines.append("## Automated Plan Review Summary")
    lines.append("- **Verdict:** `CHANGES_REQUESTED`")
    lines.append("")
    lines.append("### Blocking Issues (Must Fix Before Merge)")
    lines.append("- Companion plan manifest validation failed (see above).")
    return "\n".join(lines)


def _normalize_repo_path_candidate(candidate: str) -> str:
    return candidate.strip().strip("*").rstrip(".,:").replace("\\", "/").removeprefix("./")


def _has_known_file_extension(path: str) -> bool:
    last = path.rstrip("/").rsplit("/", 1)[-1]
    return bool(_KNOWN_EXTENSION_RE.search(last))


def _first_posix_segment(path: str) -> str:
    norm = path.replace("\\", "/").removeprefix("./").strip("/")
    if not norm:
        return ""
    return norm.split("/", 1)[0]


def _top_level_names_from_tree(base_tree_files: list[str]) -> set[str]:
    names: set[str] = set()
    for path in base_tree_files:
        segment = _first_posix_segment(path)
        if segment:
            names.add(segment)
    return names


def _looks_like_repo_path(
    candidate: str,
    *,
    from_backticks: bool = False,
    top_level_names: set[str] | None = None,
) -> bool:
    cleaned = candidate.strip().strip("*").rstrip(".,;:")
    if not cleaned or "://" in cleaned or cleaned.startswith("http"):
        return False
    if cleaned.startswith("*"):
        return False
    norm = _normalize_repo_path_candidate(candidate)
    if norm == ".agent-factory.yml":
        return True
    if "/" not in cleaned:
        return False
    if norm.casefold() in _PROSE_PATH_DENYLIST:
        return False
    if not re.match(r"^[a-zA-Z0-9._-]+/", cleaned):
        return False
    first_segment = _first_posix_segment(norm)
    in_tree = bool(top_level_names) and first_segment in top_level_names
    return (
        from_backticks
        or _has_known_file_extension(norm)
        or cleaned.endswith("/")
        or cleaned.endswith("/**")
        or cleaned.endswith("/*")
        or in_tree
    )


def _advance_fence_state(line: str, in_fence: bool) -> tuple[bool, bool]:
    """Return (new_in_fence, is_fence_line). Fence delimiter lines are not prose."""
    if _FENCE_LINE_RE.match(line.lstrip()):
        return not in_fence, True
    return in_fence, False


def _extract_paths_from_line(
    line: str,
    *,
    top_level_names: set[str] | None = None,
) -> list[str]:
    paths: list[str] = []
    seen: set[str] = set()
    for match in _BACKTICK_PATH_RE.finditer(line):
        candidate = match.group(1).strip()
        if (
            _looks_like_repo_path(
                candidate, from_backticks=True, top_level_names=top_level_names
            )
            and candidate not in seen
        ):
            seen.add(candidate)
            paths.append(candidate.replace("\\", "/").removeprefix("./"))
    for match in _INLINE_PATH_RE.finditer(line):
        candidate = match.group(1).strip()
        if (
            _looks_like_repo_path(
                candidate, from_backticks=False, top_level_names=top_level_names
            )
            and candidate not in seen
        ):
            seen.add(candidate)
            paths.append(candidate.replace("\\", "/").removeprefix("./"))
    return paths


def _in_scope_lines(plan_text: str) -> list[str]:
    lines = plan_text.splitlines()
    in_skip = False
    skip_level = 0
    in_fence = False
    in_scope: list[str] = []
    for line in lines:
        in_fence, is_fence_line = _advance_fence_state(line, in_fence)
        if is_fence_line or in_fence:
            continue
        heading = _HEADING_RE.match(line)
        if heading:
            level = len(heading.group(1))
            title = heading.group(2)
            if _NON_GOALS_HEADING_RE.search(title) or _VERIFICATION_HEADING_RE.search(title):
                in_skip = True
                skip_level = level
                continue
            if in_skip and level <= skip_level:
                in_skip = False
        if in_skip:
            continue
        if _NEGATION_RE.search(line):
            continue
        in_scope.append(line)
    return in_scope


def _verification_section_text(plan_text: str) -> str:
    lines = plan_text.splitlines()
    collecting = False
    section_level = 0
    in_fence = False
    chunks: list[str] = []
    for line in lines:
        in_fence, is_fence_line = _advance_fence_state(line, in_fence)
        if not in_fence and not is_fence_line:
            heading = _HEADING_RE.match(line)
            if heading:
                level = len(heading.group(1))
                title = heading.group(2)
                if _VERIFICATION_HEADING_RE.search(title):
                    collecting = True
                    section_level = level
                    continue
                if collecting and level <= section_level:
                    break
        if collecting and not is_fence_line:
            chunks.append(line)
    return "\n".join(chunks)


def compute_deterministic_findings(
    plan_text: str,
    changed_files: list[str],
    plan_dir: str,
    owned_paths: list[str],
    base_tree_files: list[str],
    requirement_text: str,
) -> list[DeterministicFinding]:
    """Run offline plan checklist checks (no LLM)."""
    findings: list[DeterministicFinding] = []

    if not _AC_HEADING_RE.search(plan_text):
        findings.append(
            DeterministicFinding("P0", "Missing an Acceptance Criteria heading in the plan.")
        )

    verification_text = _verification_section_text(plan_text)
    if verification_text and not re.search(r"(?i)\btests?\b", verification_text):
        findings.append(
            DeterministicFinding(
                "P1",
                "Verification section does not mention tests.",
            )
        )

    for line in plan_text.splitlines():
        if _PLACEHOLDER_NEGATION_RE.search(line):
            continue
        if _PLACEHOLDER_RE.search(line):
            findings.append(
                DeterministicFinding(
                    "P1",
                    f"Placeholder or incomplete text on line: {line.strip()}",
                )
            )

    protected_list = list(_PLAN_REVIEW_PROTECTED)
    for owned in owned_paths:
        for violation in find_protected_path_violations([owned], protected_list):
            findings.append(
                DeterministicFinding(
                    "P0",
                    f"Protected path `{violation}` listed in plan owned_paths.",
                )
            )

    base_set = {p.replace("\\", "/").removeprefix("./") for p in base_tree_files}
    top_level_names = _top_level_names_from_tree(base_tree_files)
    for line in _in_scope_lines(plan_text):
        is_new = bool(_NEW_FILE_RE.search(line))
        for path in _extract_paths_from_line(line, top_level_names=top_level_names):
            prot_hits = find_protected_path_violations([path], protected_list)
            for violation in prot_hits:
                findings.append(
                    DeterministicFinding(
                        "P0",
                        f"Protected path `{violation}` proposed on an in-scope plan line.",
                    )
                )
            if is_new:
                continue
            if path.endswith("/**") or path.endswith("/*"):
                continue
            if path not in base_set:
                if not find_protected_path_violations([path], protected_list):
                    findings.append(
                        DeterministicFinding(
                            "P1",
                            f"Proposed edit path `{path}` is absent from the trusted base tree.",
                        )
                    )

    for path in changed_files:
        norm = path.replace("\\", "/").removeprefix("./")
        if _is_under_plan_dir(norm, plan_dir):
            continue
        findings.append(
            DeterministicFinding(
                "P0",
                f"Pull request changes a path outside plan_dir: `{norm}`.",
            )
        )

    if not requirement_text.strip():
        findings.append(
            DeterministicFinding(
                "P1",
                "Missing requirement text in plan frontmatter and pull request body.",
            )
        )

    deduped: list[DeterministicFinding] = []
    seen_msgs: set[tuple[str, str]] = set()
    for item in findings:
        key = (item.severity, item.message)
        if key in seen_msgs:
            continue
        seen_msgs.add(key)
        deduped.append(item)
    return deduped


def _format_deterministic_block(findings: list[DeterministicFinding]) -> str:
    if not findings:
        return ""
    lines = ["### Deterministic Plan Checks", ""]
    for finding in findings:
        tag = f"[{finding.severity}]"
        lines.append(f"- {tag} {finding.message}")
    return "\n".join(lines)


def build_plan_review_prompts(
    requirement_text: str,
    plan_text: str,
    config: FactoryConfig,
    factory_dir: Path,
) -> tuple[str, str]:
    """Construct `(system_prompt, user_prompt)` for plan-document review."""
    bundle = load_prompts(factory_dir, config.archetype, "reviewer")
    system_prompt = _DEFAULT_PLAN_REVIEW_SYSTEM_PROMPT
    if bundle.archetype_skill:
        system_prompt = (
            f"{system_prompt}\n\n"
            f"### Archetype Guidelines ({config.archetype})\n"
            f"{bundle.archetype_skill}"
        )

    truncated_plan, was_truncated = _truncate_plan_text(plan_text)
    req_block = requirement_text.strip() or "(No requirement text provided.)"
    user_prompt = (
        f"### Linked Requirement\n{req_block}\n\n"
        f"---\n"
        f"### Plan Document\n"
        f"{truncated_plan}\n"
    )
    if was_truncated:
        user_prompt += "\n> Note: Plan text was truncated for model input.\n"
    return system_prompt, user_prompt


def _truncate_plan_text(plan_text: str) -> tuple[str, bool]:
    if len(plan_text) > MAX_DIFF_CHARS:
        return truncate_diff(plan_text, MAX_DIFF_CHARS), True
    return plan_text, False


def format_plan_review_comment(
    review_text: str | None,
    model: str | None,
    route_name: str | None,
    run_url: str,
) -> str:
    """Format plan review comment body or LLM-unavailable fallback."""
    if review_text and review_text.strip():
        footer_model = model or "unknown"
        footer_route = route_name or "unknown"
        return (
            f"{review_text.strip()}\n\n"
            f"---\n"
            f"*Model: `{footer_model}` · Route: `{footer_route}` · "
            f"[Workflow Run]({run_url})*\n"
        )
    return (
        "## Automated Plan Review Notice\n\n"
        "> **Notice:** Automated plan review could not be generated due to temporary AI "
        f"service unavailability.\n\n"
        f"---\n*[Workflow Run]({run_url})*\n"
    )


def _apply_verdict_rules(
    metrics: ReviewMetrics,
    *,
    plan_truncated: bool,
    missing_requirement: bool,
) -> ReviewMetrics:
    verdict = metrics.verdict
    p0 = metrics.p0_count
    p1 = metrics.p1_count

    if p0 > 0:
        verdict = "CHANGES_REQUESTED"
    if missing_requirement and verdict == "APPROVED":
        verdict = "PENDING"
    if plan_truncated and verdict == "APPROVED":
        verdict = "PENDING"
    if verdict == "CHANGES_REQUESTED" and p0 == 0 and p1 == 0:
        verdict = "PENDING"
    return ReviewMetrics(verdict=verdict, p0_count=p0, p1_count=p1)


def _default_run_url() -> str:
    server = os.environ.get("GITHUB_SERVER_URL", "https://github.com").rstrip("/")
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    run_id = os.environ.get("GITHUB_RUN_ID", "")
    if repo and run_id:
        return f"{server}/{repo}/actions/runs/{run_id}"
    return server


def _skip_result(pr_number: int, reason: str) -> PlanReviewResult:
    print(f"[review-plan] Skipped: {reason}")
    return PlanReviewResult(
        pr_number=pr_number,
        skipped=True,
        skip_reason=reason,
        comment_body="",
        comment_url=None,
        verdict="PENDING",
        p0_count=0,
        p1_count=0,
        model_used=None,
        route_name=None,
        stage_telemetry=build_stage_telemetry(
            "plan_review",
            [],
            wall_clock_ms=0,
            status_override="skipped",
            skip_reason=reason,
        ),
    )


def run_plan_review(
    target_dir: Path,
    factory_dir: Path,
    pr_number: int,
    head_ref: str = "",
    base_ref: str = "",
    pr_body: str = "",
    run_url: str = "",
    model_override: str | None = None,
    dry_run: bool = False,
    github_client: GitHubClient | None = None,
    llm_client: LLMClient | None = None,
    base_tree_lister: Callable[[str], list[str]] | None = None,
) -> PlanReviewResult:
    """Execute automated review for a plan pull request."""
    target_path = Path(target_dir).resolve()
    factory_path = Path(factory_dir).resolve()
    config = load_config(target_path)
    plan_dir = config.plan_dir

    gh = github_client or GitHubClient()
    llm = llm_client or LLMClient()

    resolved_head = head_ref.strip()
    resolved_base = base_ref.strip()
    resolved_body = pr_body

    pr_meta_cache: dict[str, object] | None = None

    def _pull_request_meta() -> dict[str, object]:
        nonlocal pr_meta_cache
        if pr_meta_cache is None:
            try:
                pr_meta_cache = gh.get_pull_request(pr_number)
            except Exception:  # noqa: BLE001
                pr_meta_cache = {}
        return pr_meta_cache

    if not resolved_head or not resolved_body:
        pr_meta = _pull_request_meta()
        if not resolved_head:
            resolved_head = str((pr_meta.get("head") or {}).get("ref") or "")
        if not resolved_body:
            resolved_body = str(pr_meta.get("body") or "")

    head_repo = ""
    if gh.repo:
        pr_meta = _pull_request_meta()
        head_repo = str((pr_meta.get("head") or {}).get("repo", {}).get("full_name") or "")

    if not resolved_head.startswith("plan/"):
        return _skip_result(pr_number, f"head ref {resolved_head!r} does not start with plan/")
    if head_repo and gh.repo and head_repo != gh.repo:
        return _skip_result(pr_number, "pull request head repository is not the same as GH_REPO")

    diff_text = gh.get_pr_diff(pr_number)
    if not diff_text.strip():
        return _skip_result(pr_number, "pull request diff is empty")

    changed_files = extract_changed_files_from_diff(diff_text)
    plan_md_files = [
        path
        for path in changed_files
        if path.endswith(".md") and _is_under_plan_dir(path, plan_dir)
    ]
    companion_json = [
        path
        for path in changed_files
        if path.endswith(".plan.json") and _is_under_plan_dir(path, plan_dir)
    ]
    if not plan_md_files and not companion_json:
        return _skip_result(pr_number, f"no markdown files under {plan_dir!r} in PR diff")

    effective_run_url = run_url or _default_run_url()

    secret_findings = scan_added_diff_lines(diff_text)
    if secret_findings:
        comment_body = (
            f"{format_secret_findings_block(secret_findings)}\n\n"
            f"---\n*[Workflow Run]({effective_run_url})*\n"
        )
        metrics = ReviewMetrics(
            verdict="CHANGES_REQUESTED",
            p0_count=len(secret_findings),
            p1_count=0,
        )
        stage_telemetry = build_stage_telemetry(
            "plan_review", [], wall_clock_ms=0, status_override="success"
        )
        comment_url: str | None = None
        if not dry_run:
            created = gh.comment_on_pr(pr_number, comment_body)
            comment_url = created.get("html_url")
        return PlanReviewResult(
            pr_number=pr_number,
            skipped=False,
            skip_reason="",
            comment_body=comment_body,
            comment_url=comment_url,
            verdict=metrics.verdict,
            p0_count=metrics.p0_count,
            p1_count=metrics.p1_count,
            model_used=None,
            route_name=None,
            stage_telemetry=stage_telemetry,
        )

    review_md_files = list(plan_md_files)
    for companion_rel in companion_json:
        sibling_md = _companion_markdown_path(companion_rel)
        if sibling_md not in review_md_files:
            review_md_files.append(sibling_md)

    plan_text_parts: list[str] = []
    for rel_md in review_md_files:
        try:
            content = _safe_read_plan_file(target_path, rel_md)
        except OSError:
            continue
        if PLAN_STUB_MARKER in content:
            return _skip_result(pr_number, "plan file is still the seed stub")
        plan_text_parts.append(content)
    if not plan_text_parts:
        return _skip_result(pr_number, f"no markdown files under {plan_dir!r} in PR diff")

    combined_plan_text = "\n\n".join(plan_text_parts)

    if not resolved_base:
        pr_meta = _pull_request_meta()
        resolved_base = str((pr_meta.get("base") or {}).get("ref") or "main")

    requirement_text = extract_requirement_text(combined_plan_text, resolved_body)
    frontmatter = _parse_frontmatter(combined_plan_text)
    plan_id = str(frontmatter.get("plan_id") or "unknown")
    slug = extract_slug_from_plan_id(plan_id) if plan_id != "unknown" else "plan"

    companion_paths = _collect_companion_rel_paths(
        plan_dir=plan_dir,
        changed_files=changed_files,
        review_md_files=review_md_files,
        target_root=target_path,
    )
    companion_results: list[CompanionManifestResult] = []
    for rel_companion in companion_paths:
        companion_results.append(
            _load_companion_manifest(
                target_path,
                rel_companion,
                plan_text=combined_plan_text,
                pr_body=resolved_body,
            )
        )

    failed_companions = [r for r in companion_results if r.errors]
    if failed_companions:
        comment_body = (
            f"{_format_companion_failure_comment(failed_companions)}\n\n"
            f"---\n*[Workflow Run]({effective_run_url})*\n"
        )
        metrics = ReviewMetrics(
            verdict="CHANGES_REQUESTED",
            p0_count=sum(len(r.errors) for r in failed_companions),
            p1_count=0,
        )
        stage_telemetry = build_stage_telemetry(
            "plan_review", [], wall_clock_ms=0, status_override="success"
        )
        comment_url = None
        if not dry_run:
            created = gh.comment_on_pr(pr_number, comment_body)
            comment_url = created.get("html_url")
        return PlanReviewResult(
            pr_number=pr_number,
            skipped=False,
            skip_reason="",
            comment_body=comment_body,
            comment_url=comment_url,
            verdict=metrics.verdict,
            p0_count=metrics.p0_count,
            p1_count=metrics.p1_count,
            model_used=None,
            route_name=None,
            stage_telemetry=stage_telemetry,
            deterministic_findings=[
                DeterministicFinding("P0", f"{r.rel_path}: validation failed")
                for r in failed_companions
            ],
        )

    loaded_manifests = [r.manifest for r in companion_results if r.manifest is not None]
    owned_paths = _collect_owned_paths(
        combined_plan_text,
        loaded_manifests,
        plan_id=plan_id,
        slug=slug,
        requirement=requirement_text,
    )
    base_tree = _list_base_tree_files(target_path, resolved_base, lister=base_tree_lister)
    deterministic = compute_deterministic_findings(
        plan_text=combined_plan_text,
        changed_files=changed_files,
        plan_dir=plan_dir,
        owned_paths=owned_paths,
        base_tree_files=base_tree,
        requirement_text=requirement_text,
    )

    manifest_warning_lines: list[str] = []
    for result in companion_results:
        for warning in result.warnings:
            manifest_warning_lines.append(f"{result.rel_path}: {warning}")
    if manifest_warning_lines:
        deterministic.append(
            DeterministicFinding(
                "P1",
                "; ".join(manifest_warning_lines),
            )
        )

    system_prompt, user_prompt = build_plan_review_prompts(
        requirement_text=requirement_text,
        plan_text=combined_plan_text,
        config=config,
        factory_dir=factory_path,
    )

    review_text: str | None = None
    model_used: str | None = None
    route_name: str | None = None
    stage_telemetry: StageTelemetry | None = None
    _, plan_truncated_for_model = _truncate_plan_text(combined_plan_text)

    try:
        from factory_engine.llm.stage_orchestrator import run_configured_llm_stage

        staged = run_configured_llm_stage(
            config=config,
            stage="review",
            llm=llm,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            telemetry_stage_name="plan_review",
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
            stage_telemetry = llm.build_stage_telemetry("plan_review")
    except LLMError as exc:
        stage_telemetry = llm.build_stage_telemetry("plan_review", status_override="failed")
        print(f"[review-plan] LLM waterfall failed; posting fallback notice: {type(exc).__name__}")

    comment_body = format_plan_review_comment(
        review_text=review_text,
        model=model_used,
        route_name=route_name,
        run_url=effective_run_url,
    )

    det_block = _format_deterministic_block(deterministic)
    if det_block:
        comment_body = f"{det_block}\n\n{comment_body}"

    metrics = (
        extract_review_metrics(comment_body)
        if review_text or deterministic
        else ReviewMetrics(verdict="PENDING", p0_count=0, p1_count=0)
    )
    metrics = _apply_verdict_rules(
        metrics,
        plan_truncated=plan_truncated_for_model,
        missing_requirement=not requirement_text.strip(),
    )

    if metrics.verdict != extract_review_metrics(comment_body).verdict:
        comment_body = (
            f"> **Note:** Final verdict adjusted to `{metrics.verdict}` after deterministic "
            "checks.\n\n" + comment_body
        )

    comment_body = append_pr_telemetry_footer(comment_body, stage_telemetry)

    comment_url = None
    if not dry_run:
        created = gh.comment_on_pr(pr_number, comment_body)
        comment_url = created.get("html_url")

    return PlanReviewResult(
        pr_number=pr_number,
        skipped=False,
        skip_reason="",
        comment_body=comment_body,
        comment_url=comment_url,
        verdict=metrics.verdict,
        p0_count=metrics.p0_count,
        p1_count=metrics.p1_count,
        model_used=model_used,
        route_name=route_name,
        stage_telemetry=stage_telemetry,
        deterministic_findings=deterministic,
    )