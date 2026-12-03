"""Headless Gemini CLI fallback coder provider.

Resolves ``gemini`` on PATH or falls back to ``npx @google/gemini-cli``.
Subprocess timeout defaults to 600s and is overridden by ``GEMINI_CLI_TIMEOUT_SEC``.
Protected-path patterns in ``task_context`` are enforced before commit.

Never log ``github_token``, env values from ``GIT_CONFIG_*``, or other credentials.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import uuid
from pathlib import Path
from typing import Any

from factory_engine.coders.base import CoderError, CoderResult
from factory_engine.github.api import GitHubClient
from factory_engine.stages.pr_review import find_protected_path_violations

logger = logging.getLogger(__name__)

_DEFAULT_TIMEOUT_SEC = 600.0


def _resolve_cli_cmd() -> list[str]:
    """Return argv prefix for the Gemini CLI (global binary or npx fallback)."""
    if shutil.which("gemini") is not None:
        return ["gemini"]
    if shutil.which("npx") is not None:
        return ["npx", "--yes", "@google/gemini-cli"]
    raise RuntimeError("Gemini CLI not available")


def _get_timeout() -> float:
    """Read ``GEMINI_CLI_TIMEOUT_SEC`` or return the 600s default."""
    raw = (os.getenv("GEMINI_CLI_TIMEOUT_SEC") or "").strip()
    if not raw:
        return _DEFAULT_TIMEOUT_SEC
    try:
        parsed = float(int(raw))
    except ValueError:
        logger.info(
            "Invalid GEMINI_CLI_TIMEOUT_SEC=%r; using default %.0fs",
            raw,
            _DEFAULT_TIMEOUT_SEC,
        )
        return _DEFAULT_TIMEOUT_SEC
    if parsed <= 0:
        logger.info(
            "GEMINI_CLI_TIMEOUT_SEC=%r is non-positive; using default %.0fs",
            raw,
            _DEFAULT_TIMEOUT_SEC,
        )
        return _DEFAULT_TIMEOUT_SEC
    return parsed


def _resolve_dispatch_timeout(task_context: dict[str, Any]) -> float:
    """Prefer per-dispatch ``gemini_cli_timeout_sec``, else env/default."""
    ctx_raw = task_context.get("gemini_cli_timeout_sec")
    if ctx_raw is not None and str(ctx_raw).strip():
        try:
            parsed = float(int(ctx_raw))
            if parsed > 0:
                return parsed
        except (TypeError, ValueError):
            logger.info(
                "Invalid gemini_cli_timeout_sec=%r; using env/default",
                ctx_raw,
            )
    return _get_timeout()


class GeminiCliCoder:
    """Run Gemini CLI locally, commit on a feature or PR branch, and optionally open a PR."""

    name = "gemini_cli"

    def dispatch(self, task_context: dict[str, Any]) -> CoderResult:
        token = str(task_context.get("github_token") or "").strip()
        if not token:
            raise RuntimeError("GITHUB_TOKEN is required for gemini_cli coder dispatch.")

        cli_cmd = _resolve_cli_cmd()
        timeout_sec = _resolve_dispatch_timeout(task_context)
        logger.info(
            "gemini_cli dispatch: cli=%s timeout_sec=%.0f",
            " ".join(cli_cmd[:2]) if cli_cmd[0] == "npx" else cli_cmd[0],
            timeout_sec,
        )

        target_dir = task_context.get("target_dir")
        if target_dir is None:
            raise RuntimeError("target_dir is required for gemini_cli coder dispatch.")
        work_dir = Path(target_dir).resolve()
        if not work_dir.is_dir():
            raise RuntimeError(f"target_dir is not a directory: {work_dir}")

        prompt = str(task_context["prompt"])
        repo = str(task_context.get("repo") or "")
        base_branch = str(task_context.get("base_branch") or "main")
        plan_path = str(task_context.get("plan_path") or "")
        merge_sha = str(task_context.get("merge_commit_sha") or "")
        mode = str(task_context.get("mode") or "feature")
        protected_paths = task_context.get("protected_paths") or []

        if mode == "fix":
            branch_name = str(task_context.get("pr_head_ref") or "").strip()
            if not branch_name:
                raise RuntimeError("pr_head_ref is required for gemini_cli fix mode.")
            self._git(work_dir, ["fetch", "origin", branch_name], check=True)
            self._git(work_dir, ["checkout", "-B", branch_name, "FETCH_HEAD"])
        else:
            branch_name = f"feature/ai-{uuid.uuid4().hex[:12]}"
            self._git(work_dir, ["fetch", "origin", base_branch], check=False)
            start_ref = merge_sha or f"origin/{base_branch}"
            self._git(work_dir, ["checkout", "-B", branch_name, start_ref])

        gemini_env = {**os.environ, "GEMINI_CLI_TRUST_WORKSPACE": "true"}
        proc = subprocess.run(
            [
                *cli_cmd,
                "-p",
                prompt,
                "--yolo",
                "--output-format",
                "json",
            ],
            cwd=work_dir,
            capture_output=True,
            text=True,
            timeout=timeout_sec,
            check=False,
            env=gemini_env,
        )
        if proc.returncode != 0:
            stderr_snippet = (proc.stderr or proc.stdout or "")[:300]
            raise RuntimeError(f"gemini CLI failed (exit {proc.returncode}): {stderr_snippet}")

        self._apply_gemini_output(work_dir, proc.stdout or "")

        status = self._git(
            work_dir,
            ["-c", "core.quotePath=false", "status", "--porcelain", "-uall"],
            capture=True,
        )
        changed_lines = [ln for ln in status.stdout.splitlines() if ln.strip()]
        changed_files: list[str] = []
        for ln in changed_lines:
            changed_files.extend(self._porcelain_paths(ln))
        violations = find_protected_path_violations(changed_files, list(protected_paths))
        if violations:
            joined = ", ".join(violations[:5])
            logger.warning("gemini_cli blocked commit: protected path violation(s): %s", joined)
            raise CoderError(f"Refusing to commit protected path changes: {joined}")

        if not changed_lines:
            raise RuntimeError("gemini CLI produced no file changes to commit.")

        self._git(work_dir, ["add", "-A"])
        plan_id = str(task_context.get("plan_id") or "implementation")
        if mode == "fix":
            commit_msg = f"fix: address PR feedback via gemini_cli ({plan_id})"
        else:
            commit_msg = f"feat: implement {plan_id} via gemini_cli"
        self._git(work_dir, ["commit", "-m", commit_msg])
        self._git(work_dir, ["push", "-u", "origin", branch_name], github_token=token)

        pr_url: str | None = None
        if mode == "fix":
            pr_url = str(task_context.get("pr_url") or "").strip() or None
            logger.info("gemini_cli pushed fix commits to branch %s", branch_name)
        else:
            gh = GitHubClient(repo=repo, token=token)
            pr_body_parts = [
                f"Implements `{plan_path}`"
                if plan_path
                else "Automated implementation via Gemini CLI.",
            ]
            if merge_sha:
                pr_body_parts.append(f"Approved merge commit: `{merge_sha}`")
            pr_body_parts.append(f"Coder provider: `{self.name}`")
            pr = gh.create_pull_request(
                title=f"feat: {plan_id}",
                body="\n\n".join(pr_body_parts),
                head=branch_name,
                base=base_branch,
            )
            pr_url = pr.get("html_url")
            logger.info("gemini_cli opened PR for branch %s", branch_name)

        return CoderResult(
            provider=self.name,
            agent_id=None,
            run_id=None,
            tracking_url=pr_url,
            branch_name=branch_name,
        )

    @staticmethod
    def _porcelain_paths(line: str) -> list[str]:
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

    @staticmethod
    def _git(
        cwd: Path,
        args: list[str],
        *,
        check: bool = True,
        capture: bool = False,
        github_token: str | None = None,
    ) -> subprocess.CompletedProcess[str]:
        import base64

        # Do not log github_token or GIT_CONFIG_* values (credential-bearing).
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

    @staticmethod
    def _apply_gemini_output(work_dir: Path, stdout: str) -> None:
        """Apply file payloads from gemini JSON output when present."""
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