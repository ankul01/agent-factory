"""Generic local coding CLI provider driven by ``CUSTOM_CODER_CMD``."""

from __future__ import annotations

import logging
import os
import shlex
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from factory_engine.coders import git_ops
from factory_engine.coders.base import CoderError, CoderFallbackError, CoderResult
from factory_engine.coders.cli_output import tail_snippet
from factory_engine.coders.cli_timeout import resolve_cli_timeout

logger = logging.getLogger(__name__)

_CUSTOM_CMD_ENV = "CUSTOM_CODER_CMD"


def _scrub_value_literals(tokens: list[str]) -> list[str]:
    literals: list[str] = []
    for token in tokens:
        if "=" in token:
            _, rhs = token.split("=", 1)
            if rhs:
                literals.append(rhs)
        elif len(token) >= 6 and not token.startswith("-"):
            literals.append(token)
    return literals


def _scrub_text(
    text: str,
    task_context: dict[str, Any],
    *,
    raw_cmd: str,
    argv: list[str] | None = None,
    tokenized_tail: list[str] | None = None,
) -> str:
    extra: list[str] = []
    if raw_cmd:
        extra.append(raw_cmd)
    if argv:
        extra.append(" ".join(argv))
        extra.append(shlex.join(argv))
        extra.extend(_scrub_value_literals(argv))
    if tokenized_tail:
        extra.extend(_scrub_value_literals(tokenized_tail))
    return git_ops.scrub_cli_secrets(
        text,
        task_context=task_context,
        extra_literals=tuple(dict.fromkeys(extra)),
    )


def _validate_template(template: str, model: str | None) -> list[str]:
    if not template.strip():
        logger.warning("CUSTOM_CODER_CMD is blank or invalid; will not dispatch")
        raise CoderFallbackError("CUSTOM_CODER_CMD is not set")
    try:
        tokens = shlex.split(template)
    except ValueError as exc:
        logger.warning("CUSTOM_CODER_CMD failed shell tokenization; will not dispatch")
        raise CoderFallbackError("CUSTOM_CODER_CMD is not valid shell tokenization") from exc
    if not any("{prompt_file}" in t for t in tokens):
        logger.warning("CUSTOM_CODER_CMD missing {prompt_file}; will not dispatch")
        raise CoderFallbackError("CUSTOM_CODER_CMD must include {prompt_file} placeholder")
    if any("{model}" in t for t in tokens) and not (model and model.strip()):
        logger.warning("CUSTOM_CODER_CMD uses {model} without a configured model")
        raise CoderFallbackError("CUSTOM_CODER_CMD uses {model} but no model is configured")
    return tokens


def _substitute_tokens(tokens: list[str], *, prompt_file: str, model: str | None) -> list[str]:
    out: list[str] = []
    model_val = model.strip() if isinstance(model, str) and model.strip() else ""
    for token in tokens:
        replaced = token.replace("{prompt_file}", prompt_file)
        if "{model}" in replaced:
            if not model_val:
                raise CoderFallbackError("CUSTOM_CODER_CMD uses {model} but no model is configured")
            replaced = replaced.replace("{model}", model_val)
        out.append(replaced)
    return out


class CustomCliCoder:
    """Run an owner-configured local CLI, then commit/push like other local coders."""

    name = "custom_cli"
    prompt_style = "local_cli"

    def __init__(self, model: str | None = None, timeout_sec: int | None = None) -> None:
        self.model = model
        self.route_timeout_sec = timeout_sec

    def dispatch(self, task_context: dict[str, Any]) -> CoderResult:
        token = str(task_context.get("github_token") or "").strip()
        if not token:
            raise RuntimeError("GITHUB_TOKEN is required for custom_cli coder dispatch.")

        target_dir = task_context.get("target_dir")
        if target_dir is None:
            raise RuntimeError("target_dir is required for custom_cli coder dispatch.")
        work_dir = Path(target_dir).resolve()
        if not work_dir.is_dir():
            raise RuntimeError(f"target_dir is not a directory: {work_dir}")

        mode = str(task_context.get("mode") or "feature")
        if mode == "fix" and not str(task_context.get("pr_head_ref") or "").strip():
            raise RuntimeError("pr_head_ref is required for custom_cli fix mode.")

        raw_cmd = (os.getenv(_CUSTOM_CMD_ENV) or "").strip()

        model = task_context.get("model")
        if not (isinstance(model, str) and model.strip()):
            model = self.model
        model_str = model.strip() if isinstance(model, str) and model.strip() else None

        tokenized = _validate_template(raw_cmd, model_str)
        timeout_sec, timeout_source = resolve_cli_timeout(task_context)
        logger.info(
            "custom_cli dispatch: cli=%s model=%s timeout_sec=%.0f source=%s",
            os.path.basename(tokenized[0]) if tokenized else "custom",
            model_str or "—",
            timeout_sec,
            timeout_source,
        )

        repo = str(task_context.get("repo") or "")
        base_branch = str(task_context.get("base_branch") or "main")
        plan_path = str(task_context.get("plan_path") or "")
        merge_sha = str(task_context.get("merge_commit_sha") or "")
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
        head_before = git_ops.read_head(self._git, work_dir)

        prompt = str(
            task_context.get("prompt_local_cli")
            or task_context.get("prompt_gemini_cli")
            or task_context["prompt"]
        )

        fd, prompt_path = tempfile.mkstemp(prefix="af-coder-prompt-", suffix=".md")
        os.close(fd)
        prompt_file = Path(prompt_path)
        try:
            if prompt_file.resolve().is_relative_to(work_dir):
                raise RuntimeError("prompt file must be outside target_dir")
            prompt_file.write_text(prompt, encoding="utf-8")
            argv = _substitute_tokens(
                tokenized, prompt_file=str(prompt_file.resolve()), model=model_str
            )
            try:
                proc = subprocess.run(
                    argv,
                    cwd=work_dir,
                    capture_output=True,
                    text=True,
                    timeout=timeout_sec,
                    check=False,
                    env=git_ops.sanitized_cli_env(git_ops.custom_cli_extra_env()),
                )
            except subprocess.TimeoutExpired as exc:
                raise CoderFallbackError("custom CLI timed out") from exc
            except FileNotFoundError as exc:
                raise CoderFallbackError(
                    f"custom CLI executable not found: {os.path.basename(argv[0])}"
                ) from exc

            if proc.returncode != 0:
                raw_out = proc.stderr or proc.stdout or ""
                snippet = tail_snippet(
                    _scrub_text(
                        raw_out,
                        task_context,
                        raw_cmd=raw_cmd,
                        argv=argv,
                        tokenized_tail=tokenized[1:],
                    )
                )
                raise CoderFallbackError(f"custom CLI failed (exit {proc.returncode}): {snippet}")

            head_after = git_ops.read_head(self._git, work_dir)
            if head_after != head_before:
                raise CoderError("custom CLI must leave changes uncommitted")

            changed_file_list = git_ops.changed_files(self._git, work_dir)
            git_ops.enforce_protected_paths(
                changed_file_list,
                list(protected_paths),
                provider=self.name,
            )

            if not changed_file_list:
                raise CoderFallbackError("custom CLI produced no file changes to commit.")

            if mode == "fix":
                commit_msg = f"fix: address PR feedback via custom_cli ({plan_id})"
            else:
                commit_msg = f"feat: implement {plan_id} via custom_cli"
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
            logger.info("custom_cli pushed fix commits to branch %s", branch_name)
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
            logger.info("custom_cli opened PR for branch %s", branch_name)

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