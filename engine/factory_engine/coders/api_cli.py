"""Multi-provider API coding agent via pinned Aider (api_cli coder routes)."""

from __future__ import annotations

import logging
import os
import shlex
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from factory_engine.coders import git_ops
from factory_engine.coders.base import CoderFallbackError, CoderResult
from factory_engine.coders.cli_output import tail_snippet
from factory_engine.coders.cli_timeout import resolve_cli_timeout
from factory_engine.preflight_llm_secrets import coder_secret_env_for_provider, is_valid_api_key
from factory_engine.stage_routing import aider_model_name, api_cli_env_for_llm_provider

logger = logging.getLogger(__name__)

AIDER_PACKAGE = "aider-chat==0.82.2"


def _resolve_aider_argv(model: str) -> list[str]:
    return [
        "uv",
        "run",
        "--with",
        AIDER_PACKAGE,
        "aider",
        "--yes",
        "--no-auto-commits",
        "--message-file",
        "{prompt_file}",
        "--model",
        model,
    ]


class ApiCliCoder:
    """Run Aider locally against OpenAI-compatible APIs (Groq, NVIDIA, OpenRouter, …)."""

    name = "api_cli"
    prompt_style = "local_cli"

    def __init__(
        self,
        model: str | None = None,
        timeout_sec: int | None = None,
        *,
        llm_provider: str | None = None,
    ) -> None:
        self.model = model
        self.route_timeout_sec = timeout_sec
        self.llm_provider = (llm_provider or "").strip() or None

    def skip_reason(self, task_context: dict[str, Any]) -> str | None:
        provider = self.llm_provider or str(task_context.get("api_llm_provider") or "")
        if not provider:
            return "no LLM provider configured for api_cli route"
        env_name = coder_secret_env_for_provider("api_cli", llm_provider=provider)
        if env_name is None:
            return None
        value = os.getenv(env_name)
        if not is_valid_api_key(value):
            return f"missing or placeholder {env_name}"
        return None

    def skip_log_message(self, reason: str) -> str:
        return f"api_cli ({self.llm_provider or '?'}) skipped – {reason}"

    def dispatch(self, task_context: dict[str, Any]) -> CoderResult:
        token = str(task_context.get("github_token") or "").strip()
        if not token:
            raise RuntimeError("GITHUB_TOKEN is required for api_cli coder dispatch.")

        llm_provider = self.llm_provider or str(task_context.get("api_llm_provider") or "")
        if not llm_provider:
            raise CoderFallbackError("api_cli route missing api_llm_provider")

        target_dir = task_context.get("target_dir")
        if target_dir is None:
            raise RuntimeError("target_dir is required for api_cli coder dispatch.")
        work_dir = Path(target_dir).resolve()
        if not work_dir.is_dir():
            raise RuntimeError(f"target_dir is not a directory: {work_dir}")

        model = task_context.get("model")
        if not (isinstance(model, str) and model.strip()):
            model = self.model
        model_str = model.strip() if isinstance(model, str) and model.strip() else None
        aider_model = aider_model_name(llm_provider, model_str)
        timeout_sec, timeout_source = resolve_cli_timeout(task_context)
        logger.info(
            "api_cli dispatch: provider=%s model=%s aider_model=%s timeout_sec=%.0f source=%s",
            llm_provider,
            model_str or "—",
            aider_model,
            timeout_sec,
            timeout_source,
        )

        prompt = str(
            task_context.get("prompt_local_cli")
            or task_context.get("prompt_gemini_cli")
            or task_context["prompt"]
        )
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

        fd, prompt_path = tempfile.mkstemp(prefix="af-api-cli-prompt-", suffix=".md")
        os.close(fd)
        prompt_file = Path(prompt_path)
        argv_template = _resolve_aider_argv(aider_model)
        try:
            if prompt_file.resolve().is_relative_to(work_dir):
                raise RuntimeError("prompt file must be outside target_dir")
            prompt_file.write_text(prompt, encoding="utf-8")
            argv = [
                t.replace("{prompt_file}", str(prompt_file.resolve())) for t in argv_template
            ]

            extra_env = api_cli_env_for_llm_provider(llm_provider)
            child_env = git_ops.sanitized_cli_env(extra_env)
            try:
                proc = subprocess.run(
                    argv,
                    cwd=work_dir,
                    capture_output=True,
                    text=True,
                    timeout=timeout_sec,
                    check=False,
                    env=child_env,
                )
            except subprocess.TimeoutExpired as exc:
                raise CoderFallbackError("api_cli (aider) timed out") from exc
            except FileNotFoundError as exc:
                raise CoderFallbackError("uv not available for api_cli (aider)") from exc

            if proc.returncode != 0:
                raw_out = proc.stderr or proc.stdout or ""
                scrubbed = git_ops.scrub_cli_secrets(
                    raw_out,
                    task_context=task_context,
                    extra_literals=(" ".join(argv), shlex.join(argv)),
                )
                snippet = tail_snippet(scrubbed)
                raise CoderFallbackError(
                    f"api_cli ({llm_provider}) failed (exit {proc.returncode}): {snippet}"
                )

            changed_file_list = git_ops.changed_files(self._git, work_dir)
            git_ops.enforce_protected_paths(
                changed_file_list,
                list(protected_paths),
                provider=self.name,
            )
            if not changed_file_list:
                raise CoderFallbackError("api_cli produced no file changes to commit.")

            if mode == "fix":
                commit_msg = f"fix: address PR feedback via api_cli/{llm_provider} ({plan_id})"
            else:
                commit_msg = f"feat: implement {plan_id} via api_cli/{llm_provider}"
            git_ops.commit_and_push(
                self._git,
                work_dir,
                branch=branch_name,
                message=commit_msg,
                token=token,
            )
        finally:
            prompt_file.unlink(missing_ok=True)

        pr_url: str | None = None
        opened: git_ops.OpenedPullRequest | None = None
        if mode == "fix":
            pr_url = str(task_context.get("pr_url") or "").strip() or None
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
            model=aider_model,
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
        return git_ops.run_git(
            cwd,
            args,
            check=check,
            capture=capture,
            github_token=github_token,
        )