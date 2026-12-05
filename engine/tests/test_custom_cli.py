"""Tests for the CUSTOM_CODER_CMD provider."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from factory_engine.coders.base import CoderError, CoderFallbackError, CoderResult
from factory_engine.coders.custom_cli import CustomCliCoder
from factory_engine.coders.router import CoderRouter
from factory_engine.github.api import GitHubClient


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
        if capture:
            return subprocess.CompletedProcess(
                args=args, returncode=0, stdout=" M README.md\n", stderr=""
            )
        if args[:2] == ["rev-parse", "HEAD"]:
            return subprocess.CompletedProcess(args=args, returncode=0, stdout="abc\n", stderr="")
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
        if capture:
            return subprocess.CompletedProcess(
                args=args, returncode=0, stdout=" M .github/workflows/ci.yml\n", stderr=""
            )
        if args[:2] == ["rev-parse", "HEAD"]:
            return subprocess.CompletedProcess(args=args, returncode=0, stdout="same\n", stderr="")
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