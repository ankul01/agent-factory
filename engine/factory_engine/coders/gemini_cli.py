"""Headless Gemini CLI fallback coder provider.

Never log ``github_token``, env values from ``GIT_CONFIG_*``, or other credentials.
"""

from __future__ import annotations

import json
import logging
import shutil
import subprocess
import uuid
from pathlib import Path
from typing import Any

from factory_engine.coders.base import CoderResult
from factory_engine.github.api import GitHubClient

logger = logging.getLogger(__name__)

_GEMINI_TIMEOUT_SEC = 120.0


class GeminiCliCoder:
    """Run Gemini CLI locally, commit on a feature branch, and open a GitHub PR."""

    name = "gemini_cli"

    def dispatch(self, task_context: dict[str, Any]) -> CoderResult:
        token = str(task_context.get("github_token") or "").strip()
        if not token:
            raise RuntimeError("GITHUB_TOKEN is required for gemini_cli coder dispatch.")

        if shutil.which("gemini") is None:
            raise RuntimeError("gemini CLI is not available on PATH.")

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
        branch_name = f"feature/ai-{uuid.uuid4().hex[:12]}"

        self._git(work_dir, ["fetch", "origin", base_branch], check=False)
        self._git(work_dir, ["checkout", "-B", branch_name, merge_sha or f"origin/{base_branch}"])

        proc = subprocess.run(
            [
                "gemini",
                "-p",
                prompt,
                "--yolo",
                "--output-format",
                "json",
            ],
            cwd=work_dir,
            capture_output=True,
            text=True,
            timeout=_GEMINI_TIMEOUT_SEC,
            check=False,
        )
        if proc.returncode != 0:
            stderr_snippet = (proc.stderr or proc.stdout or "")[:300]
            raise RuntimeError(f"gemini CLI failed (exit {proc.returncode}): {stderr_snippet}")

        self._apply_gemini_output(work_dir, proc.stdout or "")

        self._git(work_dir, ["add", "-A"])
        status = self._git(work_dir, ["status", "--porcelain"], capture=True)
        if not status.stdout.strip():
            raise RuntimeError("gemini CLI produced no file changes to commit.")

        plan_id = str(task_context.get("plan_id") or "implementation")
        commit_msg = f"feat: implement {plan_id} via gemini_cli"
        self._git(work_dir, ["commit", "-m", commit_msg])
        self._git(work_dir, ["push", "-u", "origin", branch_name], github_token=token)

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
    def _git(
        cwd: Path,
        args: list[str],
        *,
        check: bool = True,
        capture: bool = False,
        github_token: str | None = None,
    ) -> subprocess.CompletedProcess[str]:
        import base64
        import os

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