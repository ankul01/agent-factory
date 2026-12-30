"""Shared git and protected-path helpers for local CLI coder providers."""

from __future__ import annotations

import base64
import json
import logging
import os
import re
import subprocess
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from factory_engine.coders.base import CoderError
from factory_engine.github.api import GitHubClient

logger = logging.getLogger(__name__)

IMMUTABLE_PROTECTED = (".github/workflows/**", ".agent-factory.yml")

BOT_NAME = "github-actions[bot]"
BOT_EMAIL = "41898282+github-actions[bot]@users.noreply.github.com"

CLI_PASSTHROUGH_ENV = ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "USER")

SECRET_ENV_KEYS = (
    "CURSOR_API_KEY",
    "GEMINI_API_KEY",
    "GROQ_API_KEY",
    "OPENAI_API_KEY",
    "NVIDIA_API_KEY",
    "OPENROUTER_API_KEY",
    "XAI_API_KEY",
    "OPENAI_COMPATIBLE_API_KEY",
    "GITHUB_TOKEN",
    "GH_TOKEN",
    "ORCHESTRATOR_CALLBACK_SECRET",
)

_PR_NUMBER_RE = re.compile(r"/pull/(\d+)(?:/|$|\?)")

GitRunner = Callable[..., subprocess.CompletedProcess[str]]


@dataclass(frozen=True)
class OpenedPullRequest:
    """Result of opening a feature pull request."""

    html_url: str | None
    number: int | None = None


def parse_pr_number_from_url(url: str | None) -> int | None:
    """Parse ``/pull/<n>`` from a GitHub pull request URL."""
    if not url or not str(url).strip():
        return None
    match = _PR_NUMBER_RE.search(str(url).strip())
    if not match:
        return None
    return int(match.group(1))


def sanitized_cli_env(extra: Mapping[str, str] | None = None) -> dict[str, str]:
    """Build a CLI child environment without GitHub or unrelated provider secrets."""
    env: dict[str, str] = {}
    for key in CLI_PASSTHROUGH_ENV:
        val = os.environ.get(key)
        if val is not None:
            env[key] = val
    if extra:
        for key, val in extra.items():
            if val is not None:
                env[str(key)] = str(val)
    return env


def custom_cli_extra_env() -> dict[str, str]:
    """Allowlisted extra env vars for custom CLI cmd and CUSTOM_CODER_ENV_KEYS."""
    extra: dict[str, str] = {}
    cmd = (os.getenv("CUSTOM_CODER_CMD") or "").strip()
    if cmd:
        extra["CUSTOM_CODER_CMD"] = cmd
    raw_keys = (os.getenv("CUSTOM_CODER_ENV_KEYS") or "").strip()
    if not raw_keys:
        return extra
    blocked = {"GH_TOKEN", "GITHUB_TOKEN", "ORCHESTRATOR_CALLBACK_SECRET"}
    for part in raw_keys.split(","):
        name = part.strip()
        if not name or name in blocked:
            continue
        val = os.environ.get(name)
        if val is not None:
            extra[name] = val
    return extra


def dispatch_pr_review(
    *,
    repo: str,
    token: str,
    pr_number: int,
    base_ref: str,
) -> None:
    """Dispatch ``pr-review.yml`` on the trusted base ref."""
    gh = GitHubClient(repo=repo, token=token)
    ref = (base_ref or "").strip() or "main"
    gh.dispatch_workflow(
        "pr-review.yml",
        inputs={"pr_number": str(pr_number)},
        ref=ref,
    )


def resolve_and_dispatch_pr_review(
    *,
    repo: str,
    token: str,
    base_ref: str,
    mode: str,
    opened: OpenedPullRequest | None,
    task_context: dict[str, Any],
) -> None:
    """Resolve the PR number and dispatch review; fail the coder step on error."""
    pr_number: int | None = None
    if mode == "fix":
        pr_number = parse_pr_number_from_url(str(task_context.get("pr_url") or ""))
    elif opened is not None:
        if opened.number is not None:
            pr_number = int(opened.number)
        else:
            pr_number = parse_pr_number_from_url(opened.html_url)
    if pr_number is None:
        logger.error("Unable to resolve PR number for pr-review.yml dispatch")
        raise CoderError("Unable to resolve PR number for pr-review.yml dispatch")
    try:
        dispatch_pr_review(
            repo=repo,
            token=token,
            pr_number=pr_number,
            base_ref=base_ref,
        )
    except CoderError:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.error("Failed to dispatch pr-review.yml: %s", type(exc).__name__)
        raise CoderError("Failed to dispatch pr-review.yml") from exc


def scrub_cli_secrets(
    text: str,
    *,
    task_context: dict[str, Any],
    extra_literals: tuple[str, ...] = (),
) -> str:
    """Redact secrets and configured CLI literals from user-visible error snippets."""
    out = text
    for literal in extra_literals:
        if literal:
            out = out.replace(literal, "[redacted]")
    custom_cmd = (os.getenv("CUSTOM_CODER_CMD") or "").strip()
    if custom_cmd:
        out = out.replace(custom_cmd, "[redacted]")
    for key in SECRET_ENV_KEYS:
        val = (os.getenv(key) or "").strip()
        if val:
            out = out.replace(val, "[redacted]")
    token = str(task_context.get("github_token") or "").strip()
    if token:
        out = out.replace(token, "[redacted]")
    ctx_token = str(task_context.get("cursor_api_key") or "").strip()
    if ctx_token:
        out = out.replace(ctx_token, "[redacted]")
    return out


def github_token_from_env() -> str:
    """Return ``GH_TOKEN`` or ``GITHUB_TOKEN`` for one-shot git extraheader auth."""
    for key in ("GH_TOKEN", "GITHUB_TOKEN"):
        val = (os.environ.get(key) or "").strip()
        if val:
            return val
    raise RuntimeError(
        "Missing GH_TOKEN or GITHUB_TOKEN; cannot authenticate git push when "
        "checkout credentials are not persisted."
    )


def push_origin(cwd: Path, refspec: str) -> subprocess.CompletedProcess[str]:
    """Push ``refspec`` to origin using per-command extraheader auth only."""
    token = github_token_from_env()
    return run_git(cwd, ["push", "origin", refspec], check=True, github_token=token)


def run_git(
    cwd: Path,
    args: list[str],
    *,
    check: bool = True,
    capture: bool = False,
    github_token: str | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run git in ``cwd``; never log ``github_token`` or ``GIT_CONFIG_*`` values."""
    env = os.environ.copy()
    if github_token:
        basic = base64.b64encode(f"x-access-token:{github_token}".encode()).decode()
        env["GIT_CONFIG_COUNT"] = "1"
        env["GIT_CONFIG_KEY_0"] = "http.https://github.com/.extraheader"
        env["GIT_CONFIG_VALUE_0"] = f"AUTHORIZATION: basic {basic}"
    proc = subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=60.0,
        check=False,
        env=env,
    )
    if check and proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "")[:300]
        raise RuntimeError(f"git {' '.join(args)} failed: {err}")
    if capture:
        return proc
    return proc


def porcelain_paths(line: str) -> list[str]:
    """Extract file path(s) from a ``git status --porcelain`` line (both rename ends)."""
    text = line.rstrip("\n")
    if len(text) < 4:
        stripped = text.strip()
        return [stripped] if stripped else []
    path_part = text[3:].strip()
    if " -> " in path_part:
        old_path, new_path = path_part.split(" -> ", 1)
        return [old_path.strip(), new_path.strip()]
    return [path_part]


_TASK_ID_BRANCH_RE = re.compile(r"^[a-z0-9_-]+$")


def feature_branch_name(plan_id: str, task_id: str | None = None) -> str:
    branch = f"feature/{plan_id}"
    if task_id and _TASK_ID_BRANCH_RE.fullmatch(task_id):
        branch = f"{branch}-task-{task_id}"
    return branch


def branch_references_plan(branch_name: str | None, plan_id: str) -> bool:
    """Return whether ``branch_name`` carries ``plan_id`` (empty/missing is intentional)."""
    if branch_name is None or not str(branch_name).strip():
        return True
    return plan_id in str(branch_name)


def prepare_branch(
    git: GitRunner,
    work_dir: Path,
    *,
    mode: str,
    base_branch: str,
    merge_sha: str,
    pr_head_ref: str,
    plan_id: str = "",
    task_id: str | None = None,
    github_token: str | None = None,
) -> str:
    """Create feature branch or checkout PR head; return branch name."""
    if mode == "fix":
        branch_name = pr_head_ref.strip()
        if not branch_name:
            raise RuntimeError("pr_head_ref is required for fix mode.")
        git(work_dir, ["fetch", "origin", branch_name], check=True, github_token=github_token)
        git(work_dir, ["checkout", "-B", branch_name, "FETCH_HEAD"])
        return branch_name

    if not plan_id.strip():
        raise RuntimeError("plan_id is required for feature mode branch preparation.")

    branch_name = feature_branch_name(plan_id.strip(), task_id)
    git(work_dir, ["fetch", "origin", base_branch], check=False, github_token=github_token)
    start_ref = merge_sha or f"origin/{base_branch}"
    git(work_dir, ["checkout", "-B", branch_name, start_ref])
    return branch_name


def changed_files(git: GitRunner, work_dir: Path) -> list[str]:
    status = git(
        work_dir,
        ["-c", "core.quotePath=false", "status", "--porcelain", "-uall"],
        capture=True,
    )
    changed_lines = [ln for ln in status.stdout.splitlines() if ln.strip()]
    files: list[str] = []
    for ln in changed_lines:
        files.extend(porcelain_paths(ln))
    return files


def enforce_protected_paths(
    files: list[str],
    protected_paths: list[str],
    *,
    provider: str,
) -> None:
    from factory_engine.stages.pr_review import find_protected_path_violations  # noqa: PLC0415

    merged = list(dict.fromkeys([*protected_paths, *IMMUTABLE_PROTECTED]))
    violations = find_protected_path_violations(files, merged)
    if violations:
        joined = ", ".join(violations[:5])
        logger.warning(
            "%s blocked commit: protected path violation(s): %s",
            provider,
            joined,
        )
        raise CoderError(f"Refusing to commit protected path changes: {joined}")


def commit_and_push(
    git: GitRunner,
    work_dir: Path,
    *,
    branch: str,
    message: str,
    token: str,
) -> None:
    git(work_dir, ["add", "-A"])
    git(work_dir, ["config", "user.name", BOT_NAME])
    git(work_dir, ["config", "user.email", BOT_EMAIL])
    git(work_dir, ["commit", "-m", message])
    git(work_dir, ["push", "-u", "origin", branch], github_token=token)


def open_feature_pr(
    repo: str,
    token: str,
    *,
    branch: str,
    base: str,
    plan_id: str,
    plan_path: str,
    merge_sha: str,
    provider: str,
) -> OpenedPullRequest:
    gh = GitHubClient(repo=repo, token=token)
    pr_body_parts = [
        f"Implements `{plan_path}`" if plan_path else "Automated implementation via CLI coder.",
        f"Plan: {plan_id}",
    ]
    if merge_sha:
        pr_body_parts.append(f"Approved merge commit: `{merge_sha}`")
    pr_body_parts.append(f"Coder provider: `{provider}`")
    pr = gh.create_pull_request(
        title=f"feat: {plan_id}",
        body="\n\n".join(pr_body_parts),
        head=branch,
        base=base,
    )
    html_url = pr.get("html_url")
    raw_number = pr.get("number")
    number: int | None
    if isinstance(raw_number, int):
        number = raw_number
    elif isinstance(raw_number, str) and raw_number.isdigit():
        number = int(raw_number)
    else:
        number = parse_pr_number_from_url(str(html_url or ""))
    return OpenedPullRequest(
        html_url=str(html_url) if html_url else None,
        number=number,
    )


def apply_json_file_payload(work_dir: Path, stdout: str) -> None:
    """Apply file payloads from gemini-style JSON output when present."""
    text = stdout.strip()
    if not text:
        return
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        return
    files = payload.get("files") if isinstance(payload, dict) else None
    if not isinstance(files, dict):
        return
    for rel_path, content in files.items():
        if not isinstance(rel_path, str) or not isinstance(content, str):
            continue
        dest = (work_dir / rel_path).resolve()
        if not dest.is_relative_to(work_dir):
            raise RuntimeError(f"refusing to write outside target_dir: {rel_path}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(content, encoding="utf-8")


def read_head(git: GitRunner, work_dir: Path) -> str:
    proc = git(work_dir, ["rev-parse", "HEAD"], capture=True)
    return proc.stdout.strip()