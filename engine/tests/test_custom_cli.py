"""Tests for the CUSTOM_CODER_CMD provider."""

from __future__ import annotations

import logging
import os
import subprocess
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from factory_engine.coders.base import CoderError, CoderFallbackError, CoderResult
from factory_engine.coders.custom_cli import CustomCliCoder
from factory_engine.coders.router import CoderRouter
from factory_engine.github.api import GitHubClient


@pytest.fixture(autouse=True)
def _mock_pr_review_dispatch(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "factory_engine.coders.git_ops.resolve_and_dispatch_pr_review",
        lambda **_kwargs: None,
    )


def _git_stub_factory(
    *,
    head: str = "abc\n",
    status_stdout: str = " M README.md\n",
    head_after: str | None = None,
) -> Any:
    head_after_val = head if head_after is None else head_after
    rev_reads = {"count": 0}

    def _git(
        _cwd: Path,
        args: list[str],
        *,
        check: bool = True,
        capture: bool = False,
        github_token: str | None = None,
    ) -> subprocess.CompletedProcess[str]:
        if args[:2] == ["rev-parse", "HEAD"]:
            rev_reads["count"] += 1
            stdout = head if rev_reads["count"] == 1 else head_after_val
            return subprocess.CompletedProcess(args=args, returncode=0, stdout=stdout, stderr="")
        if capture:
            return subprocess.CompletedProcess(
                args=args, returncode=0, stdout=status_stdout, stderr=""
            )
        return subprocess.CompletedProcess(args=args, returncode=0, stdout="", stderr="")

    return _git


def test_custom_cli_unset_cmd_raises_without_subprocess(
    default_task_context: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("CUSTOM_CODER_CMD", raising=False)
    with patch("factory_engine.coders.custom_cli.subprocess.run") as run_mock:
        with pytest.raises(CoderFallbackError, match="CUSTOM_CODER_CMD"):
            CustomCliCoder().dispatch(default_task_context)
    run_mock.assert_not_called()


def test_custom_cli_argv_list_no_shell(
    default_task_context: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CUSTOM_CODER_CMD", "echo {prompt_file}")

    def _git(
        _cwd: Path,
        args: list[str],
        *,
        check: bool = True,
        capture: bool = False,
        github_token: str | None = None,
    ) -> subprocess.CompletedProcess[str]:
        if args[:2] == ["rev-parse", "HEAD"]:
            return subprocess.CompletedProcess(args=args, returncode=0, stdout="abc\n", stderr="")
        if capture:
            return subprocess.CompletedProcess(
                args=args, returncode=0, stdout=" M README.md\n", stderr=""
            )
        return subprocess.CompletedProcess(args=args, returncode=0, stdout="", stderr="")

    with patch.object(CustomCliCoder, "_git", side_effect=_git):
        with patch.object(GitHubClient, "create_pull_request", return_value={"html_url": "https://pr"}):
            with patch("factory_engine.coders.custom_cli.subprocess.run") as run_mock:
                run_mock.return_value = subprocess.CompletedProcess(
                    args=[], returncode=0, stdout="", stderr=""
                )
                CustomCliCoder().dispatch(default_task_context)
    assert "shell" not in run_mock.call_args.kwargs
    argv = run_mock.call_args.args[0]
    assert isinstance(argv, list)
    assert argv[0] == "echo"


def test_custom_cli_protected_workflow_blocked(
    default_task_context: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    work_dir = Path(default_task_context["target_dir"])
    (work_dir / ".github" / "workflows").mkdir(parents=True)
    (work_dir / ".github" / "workflows" / "ci.yml").write_text("x\n", encoding="utf-8")
    monkeypatch.setenv("CUSTOM_CODER_CMD", "python -c 'pass' {prompt_file}")

    def _git(
        _cwd: Path,
        args: list[str],
        *,
        check: bool = True,
        capture: bool = False,
        github_token: str | None = None,
    ) -> subprocess.CompletedProcess[str]:
        if args[:2] == ["rev-parse", "HEAD"]:
            return subprocess.CompletedProcess(args=args, returncode=0, stdout="same\n", stderr="")
        if capture:
            return subprocess.CompletedProcess(
                args=args, returncode=0, stdout=" M .github/workflows/ci.yml\n", stderr=""
            )
        return subprocess.CompletedProcess(args=args, returncode=0, stdout="", stderr="")

    with patch.object(CustomCliCoder, "_git", side_effect=_git):
        with patch(
            "factory_engine.coders.custom_cli.subprocess.run",
            return_value=subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr=""),
        ):
            with pytest.raises(CoderError, match="protected path"):
                CustomCliCoder().dispatch(default_task_context)


def test_router_custom_cli_fallback_to_gemini() -> None:
    calls: list[str] = []

    class _FailCustom:
        name = "custom_cli"
        prompt_style = "local_cli"

        def dispatch(self, ctx: dict[str, Any]) -> CoderResult:
            calls.append("custom")
            raise CoderFallbackError("custom failed")

    class _OkGemini:
        name = "gemini_cli"
        prompt_style = "local_cli"

        def dispatch(self, ctx: dict[str, Any]) -> CoderResult:
            calls.append("gemini")
            return CoderResult(provider="gemini_cli", branch_name="b")

    router = CoderRouter(providers=[_FailCustom(), _OkGemini()])
    router.dispatch(
        {
            "prompt": "p",
            "name": "n",
            "repo_url": "https://github.com/o/r",
            "starting_ref": "a",
        }
    )
    assert calls == ["custom", "gemini"]
    assert router.fallback_from == "custom_cli"


@pytest.mark.parametrize(
    "template,model,match",
    [
        ("", None, "CUSTOM_CODER_CMD"),
        ("echo only", None, "prompt_file"),
        ('bad"quote', None, "tokenization"),
        ("tool --model {model} {prompt_file}", None, "no model"),
    ],
)
def test_custom_cli_invalid_templates_raise_without_subprocess(
    default_task_context: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    template: str,
    model: str | None,
    match: str,
) -> None:
    sentinel = "sentinel-template-secret-xyzzy"
    if template:
        monkeypatch.setenv("CUSTOM_CODER_CMD", f"{template} {sentinel}")
    else:
        monkeypatch.setenv("CUSTOM_CODER_CMD", template)
    ctx = {**default_task_context, "model": model}
    with caplog.at_level(logging.WARNING):
        with patch("factory_engine.coders.custom_cli.subprocess.run") as run_mock:
            with pytest.raises(CoderFallbackError, match=match) as exc_info:
                CustomCliCoder(model=model).dispatch(ctx)
    run_mock.assert_not_called()
    if template:
        assert sentinel not in str(exc_info.value)
    assert sentinel not in caplog.text


def test_custom_cli_feature_commit_message_and_pr_body(
    default_task_context: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CUSTOM_CODER_CMD", "tool {prompt_file}")
    ctx = {**default_task_context, "plan_id": "my-plan"}
    git_calls: list[list[str]] = []
    pr_kwargs: dict[str, str] = {}

    def _git(
        _cwd: Path,
        args: list[str],
        *,
        check: bool = True,
        capture: bool = False,
        github_token: str | None = None,
    ) -> subprocess.CompletedProcess[str]:
        git_calls.append(args)
        if args[:2] == ["rev-parse", "HEAD"]:
            return subprocess.CompletedProcess(args=args, returncode=0, stdout="abc\n", stderr="")
        if capture:
            return subprocess.CompletedProcess(
                args=args, returncode=0, stdout=" M README.md\n", stderr=""
            )
        return subprocess.CompletedProcess(args=args, returncode=0, stdout="", stderr="")

    def _create_pr(**kwargs: object) -> dict[str, str]:
        pr_kwargs.update({k: str(v) for k, v in kwargs.items()})
        return {"html_url": "https://github.com/o/r/pull/9"}

    with patch.object(CustomCliCoder, "_git", side_effect=_git):
        with patch.object(GitHubClient, "create_pull_request", side_effect=_create_pr):
            proc_ok = subprocess.CompletedProcess(
                args=[], returncode=0, stdout="", stderr=""
            )
            with patch("factory_engine.coders.custom_cli.subprocess.run", return_value=proc_ok):
                CustomCliCoder().dispatch(ctx)

    commit_msgs = [c for c in git_calls if c[:2] == ["commit", "-m"]]
    assert commit_msgs
    assert commit_msgs[0][2] == "feat: implement my-plan via custom_cli"
    assert "custom_cli" in pr_kwargs.get("body", "")


def test_custom_cli_substitutes_prompt_file_and_model(
    default_task_context: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(
        "CUSTOM_CODER_CMD",
        "mytool --file {prompt_file} --model {model}",
    )
    with patch.object(CustomCliCoder, "_git", side_effect=_git_stub_factory()):
        with patch.object(GitHubClient, "create_pull_request", return_value={"html_url": "https://pr"}):
            with patch("factory_engine.coders.custom_cli.subprocess.run") as run_mock:
                run_mock.return_value = subprocess.CompletedProcess(
                    args=[], returncode=0, stdout="", stderr=""
                )
                CustomCliCoder(model="gpt-4o").dispatch(default_task_context)
    argv = run_mock.call_args.args[0]
    assert argv[0] == "mytool"
    assert argv[1] == "--file"
    assert Path(argv[2]).is_absolute()
    assert argv[3] == "--model"
    assert argv[4] == "gpt-4o"


def test_custom_cli_prompt_path_with_spaces_single_argv(
    default_task_context: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CUSTOM_CODER_CMD", "tool {prompt_file}")
    spaced = tmp_path / "spaced dir"
    spaced.mkdir()
    created: list[str] = []

    def fake_mkstemp(**_kwargs: object) -> tuple[int, str]:
        prompt = spaced / "prompt file.md"
        prompt.write_text("x", encoding="utf-8")
        created.append(str(prompt))
        fd = os.open(prompt, os.O_CREAT | os.O_RDWR)
        return fd, str(prompt)

    with patch("factory_engine.coders.custom_cli.tempfile.mkstemp", side_effect=fake_mkstemp):
        with patch.object(CustomCliCoder, "_git", side_effect=_git_stub_factory()):
            with patch.object(
                GitHubClient, "create_pull_request", return_value={"html_url": "https://pr"}
            ):
                with patch("factory_engine.coders.custom_cli.subprocess.run") as run_mock:
                    run_mock.return_value = subprocess.CompletedProcess(
                        args=[], returncode=0, stdout="", stderr=""
                    )
                    CustomCliCoder().dispatch(default_task_context)
    argv = run_mock.call_args.args[0]
    assert argv == ["tool", str(Path(created[0]).resolve())]


def test_custom_cli_prompt_file_outside_target_and_unlinked(
    default_task_context: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CUSTOM_CODER_CMD", "tool {prompt_file}")
    work_dir = Path(default_task_context["target_dir"])
    prompt_paths: list[Path] = []

    original_mkstemp = __import__("tempfile").mkstemp

    def tracking_mkstemp(*args: object, **kwargs: object) -> tuple[int, str]:
        fd, path = original_mkstemp(*args, **kwargs)  # type: ignore[misc]
        prompt_paths.append(Path(path))
        return fd, path

    with patch("factory_engine.coders.custom_cli.tempfile.mkstemp", side_effect=tracking_mkstemp):
        with patch.object(CustomCliCoder, "_git", side_effect=_git_stub_factory()):
            with patch.object(
                GitHubClient, "create_pull_request", return_value={"html_url": "https://pr"}
            ):
                with patch(
                    "factory_engine.coders.custom_cli.subprocess.run",
                    return_value=subprocess.CompletedProcess(
                        args=[], returncode=0, stdout="", stderr=""
                    ),
                ):
                    CustomCliCoder().dispatch(default_task_context)
    assert prompt_paths
    assert not prompt_paths[0].resolve().is_relative_to(work_dir.resolve())
    assert not prompt_paths[0].exists()


def test_custom_cli_head_moved_raises_before_commit(
    default_task_context: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CUSTOM_CODER_CMD", "tool {prompt_file}")
    git_calls: list[list[str]] = []

    def _git(
        _cwd: Path,
        args: list[str],
        *,
        check: bool = True,
        capture: bool = False,
        github_token: str | None = None,
    ) -> subprocess.CompletedProcess[str]:
        git_calls.append(args)
        if args[:2] == ["rev-parse", "HEAD"]:
            stdout = "before\n" if len(git_calls) == 3 else "after\n"
            return subprocess.CompletedProcess(args=args, returncode=0, stdout=stdout, stderr="")
        if capture:
            return subprocess.CompletedProcess(
                args=args, returncode=0, stdout=" M README.md\n", stderr=""
            )
        return subprocess.CompletedProcess(args=args, returncode=0, stdout="", stderr="")

    with patch.object(CustomCliCoder, "_git", side_effect=_git):
        with patch(
            "factory_engine.coders.custom_cli.subprocess.run",
            return_value=subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr=""),
        ):
            with pytest.raises(CoderError, match="uncommitted"):
                CustomCliCoder().dispatch(default_task_context)
    assert not any(c[:2] == ["commit", "-m"] for c in git_calls)


def test_custom_cli_no_changes_raises_fallback(
    default_task_context: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CUSTOM_CODER_CMD", "tool {prompt_file}")
    with patch.object(
        CustomCliCoder, "_git", side_effect=_git_stub_factory(status_stdout="")
    ):
        with patch(
            "factory_engine.coders.custom_cli.subprocess.run",
            return_value=subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr=""),
        ):
            with pytest.raises(CoderFallbackError, match="no file changes"):
                CustomCliCoder().dispatch(default_task_context)


def test_custom_cli_stderr_scrubs_secrets(
    default_task_context: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    cmd_secret = "cmd-only-secret-abcdef"
    secret_cmd = f"mycli --key {cmd_secret} {{prompt_file}}"
    monkeypatch.setenv("CUSTOM_CODER_CMD", secret_cmd)
    monkeypatch.setenv("OPENAI_API_KEY", "openai-key-openai-key-open")
    with caplog.at_level(logging.INFO):
        with patch.object(CustomCliCoder, "_git", side_effect=_git_stub_factory()):
            with patch(
                "factory_engine.coders.custom_cli.subprocess.run",
                return_value=subprocess.CompletedProcess(
                    args=[],
                    returncode=1,
                    stdout="",
                    stderr=f"failed {cmd_secret}",
                ),
            ):
                with pytest.raises(CoderFallbackError) as exc:
                    CustomCliCoder().dispatch(default_task_context)
    assert cmd_secret not in str(exc.value)
    assert secret_cmd not in str(exc.value)
    assert "[redacted]" in str(exc.value)
    assert cmd_secret not in caplog.text
    assert secret_cmd not in caplog.text


def test_custom_cli_fix_mode_no_pr(
    default_task_context: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CUSTOM_CODER_CMD", "tool {prompt_file}")
    ctx = {
        **default_task_context,
        "mode": "fix",
        "pr_head_ref": "cursor/fix-branch",
        "pr_url": "https://github.com/o/r/pull/1",
    }
    git_calls: list[list[str]] = []

    def _git(
        _cwd: Path,
        args: list[str],
        *,
        check: bool = True,
        capture: bool = False,
        github_token: str | None = None,
    ) -> subprocess.CompletedProcess[str]:
        git_calls.append(args)
        if args[:2] == ["rev-parse", "HEAD"]:
            return subprocess.CompletedProcess(args=args, returncode=0, stdout="h\n", stderr="")
        if capture:
            return subprocess.CompletedProcess(
                args=args, returncode=0, stdout=" M README.md\n", stderr=""
            )
        return subprocess.CompletedProcess(args=args, returncode=0, stdout="", stderr="")

    with patch.object(CustomCliCoder, "_git", side_effect=_git):
        with patch.object(GitHubClient, "create_pull_request") as create_pr:
            proc_ok = subprocess.CompletedProcess(
                args=[], returncode=0, stdout="", stderr=""
            )
            with patch("factory_engine.coders.custom_cli.subprocess.run", return_value=proc_ok):
                result = CustomCliCoder().dispatch(ctx)
    assert ["fetch", "origin", "cursor/fix-branch"] in git_calls
    assert result.branch_name == "cursor/fix-branch"
    create_pr.assert_not_called()


def test_custom_cli_agent_factory_blocked_with_empty_protected_paths(
    default_task_context: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CUSTOM_CODER_CMD", "tool {prompt_file}")
    work_dir = Path(default_task_context["target_dir"])
    (work_dir / ".agent-factory.yml").write_text("x: 1\n", encoding="utf-8")
    ctx = {**default_task_context, "protected_paths": []}

    with patch.object(
        CustomCliCoder,
        "_git",
        side_effect=_git_stub_factory(status_stdout=" M .agent-factory.yml\n"),
    ):
        with patch(
            "factory_engine.coders.custom_cli.subprocess.run",
            return_value=subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr=""),
        ):
            with pytest.raises(CoderError, match="protected path"):
                CustomCliCoder().dispatch(ctx)


def test_custom_cli_rename_workflow_blocked(
    default_task_context: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CUSTOM_CODER_CMD", "tool {prompt_file}")
    status = "R  .github/workflows/ci.yml -> elsewhere.txt\n"
    git_calls: list[list[str]] = []

    def _git(
        _cwd: Path,
        args: list[str],
        *,
        check: bool = True,
        capture: bool = False,
        github_token: str | None = None,
    ) -> subprocess.CompletedProcess[str]:
        git_calls.append(args)
        if args[:2] == ["rev-parse", "HEAD"]:
            return subprocess.CompletedProcess(args=args, returncode=0, stdout="h\n", stderr="")
        if capture:
            return subprocess.CompletedProcess(args=args, returncode=0, stdout=status, stderr="")
        return subprocess.CompletedProcess(args=args, returncode=0, stdout="", stderr="")

    with patch.object(CustomCliCoder, "_git", side_effect=_git):
        with patch(
            "factory_engine.coders.custom_cli.subprocess.run",
            return_value=subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr=""),
        ):
            with pytest.raises(CoderError, match="protected path"):
                CustomCliCoder().dispatch(default_task_context)
    assert not any(c[:2] == ["commit", "-m"] for c in git_calls)


@pytest.mark.parametrize("exc_factory", ["timeout", "missing", "nonzero"])
def test_custom_cli_prompt_unlinked_on_failure(
    default_task_context: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    exc_factory: str,
) -> None:
    monkeypatch.setenv("CUSTOM_CODER_CMD", "tool {prompt_file}")
    prompt_paths: list[Path] = []
    original_mkstemp = __import__("tempfile").mkstemp

    def tracking_mkstemp(*args: object, **kwargs: object) -> tuple[int, str]:
        fd, path = original_mkstemp(*args, **kwargs)  # type: ignore[misc]
        prompt_paths.append(Path(path))
        return fd, path

    def run_side_effect(*_a: object, **_k: object) -> subprocess.CompletedProcess[str]:
        if exc_factory == "nonzero":
            return subprocess.CompletedProcess(args=[], returncode=2, stdout="", stderr="fail")
        raise subprocess.TimeoutExpired(cmd="tool", timeout=1)

    with patch("factory_engine.coders.custom_cli.tempfile.mkstemp", side_effect=tracking_mkstemp):
        with patch.object(CustomCliCoder, "_git", side_effect=_git_stub_factory()):
            if exc_factory == "missing":
                run_mock_target = patch(
                    "factory_engine.coders.custom_cli.subprocess.run",
                    side_effect=FileNotFoundError("missing"),
                )
            else:
                run_mock_target = patch(
                    "factory_engine.coders.custom_cli.subprocess.run",
                    side_effect=run_side_effect,
                )
            with run_mock_target:
                with pytest.raises(CoderFallbackError):
                    CustomCliCoder().dispatch(default_task_context)
    assert prompt_paths and not prompt_paths[0].exists()