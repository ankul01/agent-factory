"""Headless Gemini CLI fallback coder provider.

Resolves ``gemini`` on PATH or falls back to ``npx @google/gemini-cli``.
Subprocess timeout defaults to 600s and is overridden by ``GEMINI_CLI_TIMEOUT_SEC``.
Protected-path patterns in ``task_context`` are enforced before commit.

Never log ``github_token``, env values from ``GIT_CONFIG_*``, or other credentials.
"""

from __future__ import annotations

import logging
import os
import shlex
import shutil
import subprocess
from pathlib import Path
from typing import Any

from factory_engine.coders import git_ops
from factory_engine.coders.base import CoderFallbackError, CoderResult
from factory_engine.coders.cli_output import tail_snippet
from factory_engine.coders.cli_timeout import resolve_cli_timeout
from factory_engine.preflight_llm_secrets import is_valid_api_key

logger = logging.getLogger(__name__)

_DEFAULT_TIMEOUT_SEC = 600.0


GEMINI_CLI_NPX_PACKAGE = "@google/gemini-cli@0.74.1"


def _resolve_cli_cmd() -> list[str]:
    """Return argv prefix for the Gemini CLI (global binary or npx fallback)."""
    if shutil.which("gemini") is not None:
        return ["gemini"]
    if shutil.which("npx") is not None:
        return ["npx", "--yes", GEMINI_CLI_NPX_PACKAGE]
    raise CoderFallbackError("Gemini CLI not available")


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
    """Resolve CLI timeout using shared precedence (env, config, stage, default)."""
    return resolve_cli_timeout(
        task_context, env_aliases=("GEMINI_CLI_TIMEOUT_SEC",)
    )[0]


class GeminiCliCoder:
    """Run Gemini CLI locally, commit on a feature or PR branch, and optionally open a PR."""

    name = "gemini_cli"
    prompt_style = "local_cli"

    def __init__(self, model: str | None = None, timeout_sec: int | None = None) -> None:
        self.model = model
        self.route_timeout_sec = timeout_sec

    def skip_reason(self, task_context: dict[str, Any]) -> str | None:
        key = (os.getenv("GEMINI_API_KEY") or "").strip()
        if not is_valid_api_key(key):
            return "missing or placeholder GEMINI_API_KEY"
        return None

    def skip_log_message(self, reason: str) -> str:
        return f"gemini_cli skipped – {reason}"

    def dispatch(self, task_context: dict[str, Any]) -> CoderResult:
        token = str(task_context.get("github_token") or "").strip()
        if not token:
            raise RuntimeError("GITHUB_TOKEN is required for gemini_cli coder dispatch.")

        cli_cmd = _resolve_cli_cmd()
        timeout_sec, timeout_source = resolve_cli_timeout(
            task_context, env_aliases=("GEMINI_CLI_TIMEOUT_SEC",)
        )
        model = task_context.get("model")
        if not (isinstance(model, str) and model.strip()):
            model = self.model
        model_str = model.strip() if isinstance(model, str) and model.strip() else None
        logger.info(
            "gemini_cli dispatch: cli=%s model=%s timeout_sec=%.0f source=%s",
            " ".join(cli_cmd[:2]) if cli_cmd[0] == "npx" else cli_cmd[0],
            model_str or "—",
            timeout_sec,
            timeout_source,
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
        plan_id = str(task_context.get("plan_id") or "")

        branch_name = git_ops.prepare_branch(
            self._git,
            work_dir,
            mode=mode,
            base_branch=base_branch,
            merge_sha=merge_sha,
            pr_head_ref=str(task_context.get("pr_head_ref") or ""),
            plan_id=plan_id,
            task_id=task_context.get("task_id"),
            github_token=token,
        )

        argv: list[str] = list(cli_cmd)
        if model_str:
            argv.extend(["-m", model_str])
        argv.extend(["-p", prompt, "--yolo", "--output-format", "json"])

        gemini_key = (os.getenv("GEMINI_API_KEY") or "").strip()
        gemini_env = git_ops.sanitized_cli_env(
            {
                "GEMINI_CLI_TRUST_WORKSPACE": "true",
                **({"GEMINI_API_KEY": gemini_key} if gemini_key else {}),
            }
        )
        try:
            proc = subprocess.run(
                argv,
                cwd=work_dir,
                capture_output=True,
                text=True,
                timeout=timeout_sec,
                check=False,
                env=gemini_env,
            )
        except subprocess.TimeoutExpired as exc:
            raise CoderFallbackError("gemini CLI timed out") from exc

        if proc.returncode != 0:
            raw_out = proc.stderr or proc.stdout or ""
            scrubbed = git_ops.scrub_cli_secrets(
                raw_out,
                task_context=task_context,
                extra_literals=(" ".join(argv), shlex.join(argv)),
            )
            stderr_snippet = tail_snippet(scrubbed)
            raise CoderFallbackError(
                f"gemini CLI failed (exit {proc.returncode}): {stderr_snippet}"
            )

        self._apply_gemini_output(work_dir, proc.stdout or "")

        changed_file_list = git_ops.changed_files(self._git, work_dir)
        git_ops.enforce_protected_paths(
            changed_file_list,
            list(protected_paths),
            provider=self.name,
        )

        if not changed_file_list:
            raise CoderFallbackError("gemini CLI produced no file changes to commit.")

        if mode == "fix":
            commit_msg = f"fix: address PR feedback via gemini_cli ({plan_id})"
        else:
            commit_msg = f"feat: implement {plan_id} via gemini_cli"
        git_ops.commit_and_push(
            self._git,
            work_dir,
            branch=branch_name,
            message=commit_msg,
            token=token,
        )

        pr_url: str | None = None
        opened: git_ops.OpenedPullRequest | None = None
        if mode == "fix":
            pr_url = str(task_context.get("pr_url") or "").strip() or None
            logger.info("gemini_cli pushed fix commits to branch %s", branch_name)
        else:
            opened = git_ops.open_feature_pr(
                repo,
                token,
                branch=branch_name,
                base=base_branch,
                plan_id=plan_id,
                plan_path=plan_path,
                merge_sha=merge_sha,
                provider=self.name,
            )
            pr_url = opened.html_url
            logger.info("gemini_cli opened PR for branch %s", branch_name)

        git_ops.resolve_and_dispatch_pr_review(
            repo=repo,
            token=token,
            base_ref=base_branch,
            mode=mode,
            opened=opened,
            task_context=task_context,
        )

        return CoderResult(
            provider=self.name,
            agent_id=None,
            run_id=None,
            tracking_url=pr_url,
            branch_name=branch_name,
        )

    @staticmethod
    def _porcelain_paths(line: str) -> list[str]:
        return git_ops.porcelain_paths(line)

    @staticmethod
    def _git(
        cwd: Path,
        args: list[str],
        *,
        check: bool = True,
        capture: bool = False,
        github_token: str | None = None,
    ) -> subprocess.CompletedProcess[str]:
        return git_ops.run_git(
            cwd,
            args,
            check=check,
            capture=capture,
            github_token=github_token,
        )

    @staticmethod
    def _apply_gemini_output(work_dir: Path, stdout: str) -> None:
        git_ops.apply_json_file_payload(work_dir, stdout)