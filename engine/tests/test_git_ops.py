"""Unit tests for shared git_ops helpers."""

from __future__ import annotations

import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest

from factory_engine.coders import git_ops
from factory_engine.coders.base import CoderError


def test_porcelain_paths_rename() -> None:
    paths = git_ops.porcelain_paths("R  .github/workflows/ci.yml -> ci.txt\n")
    assert paths == [".github/workflows/ci.yml", "ci.txt"]


def test_porcelain_paths_modified() -> None:
    assert git_ops.porcelain_paths(" M README.md\n") == ["README.md"]


def test_enforce_protected_paths_immutable_baseline() -> None:
    with pytest.raises(CoderError, match="protected path"):
        git_ops.enforce_protected_paths(
            [".agent-factory.yml"],
            [],
            provider="custom_cli",
        )


def test_prepare_branch_feature_sequence() -> None:
    calls: list[list[str]] = []

    def git_stub(
        _cwd: Path,
        args: list[str],
        *,
        check: bool = True,
        capture: bool = False,
        github_token: str | None = None,
    ) -> subprocess.CompletedProcess[str]:
        calls.append(args)
        return subprocess.CompletedProcess(args=args, returncode=0, stdout="", stderr="")

    branch = git_ops.prepare_branch(
        git_stub,
        Path("/tmp/w"),
        mode="feature",
        base_branch="main",
        merge_sha="deadbeef",
        pr_head_ref="",
    )
    assert branch.startswith("feature/ai-")
    assert calls[0] == ["fetch", "origin", "main"]
    assert calls[1][:3] == ["checkout", "-B", branch]


def test_apply_json_file_payload_containment(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    with pytest.raises(RuntimeError, match="outside target_dir"):
        git_ops.apply_json_file_payload(
            outside,
            '{"files": {"../escape.txt": "x"}}',
        )


def test_prepare_branch_fix_mode() -> None:
    calls: list[list[str]] = []

    def git_stub(
        _cwd: Path,
        args: list[str],
        *,
        check: bool = True,
        capture: bool = False,
        github_token: str | None = None,
    ) -> subprocess.CompletedProcess[str]:
        calls.append(args)
        return subprocess.CompletedProcess(args=args, returncode=0, stdout="", stderr="")

    branch = git_ops.prepare_branch(
        git_stub,
        Path("/tmp/w"),
        mode="fix",
        base_branch="main",
        merge_sha="",
        pr_head_ref="cursor/fix-branch",
    )
    assert branch == "cursor/fix-branch"
    assert calls == [
        ["fetch", "origin", "cursor/fix-branch"],
        ["checkout", "-B", "cursor/fix-branch", "FETCH_HEAD"],
    ]


def test_enforce_protected_paths_rename_end_blocked() -> None:
    with pytest.raises(CoderError, match="protected path"):
        git_ops.enforce_protected_paths(
            [".github/workflows/ci.yml", "ci.txt"],
            [],
            provider="gemini_cli",
        )


def test_run_git_sets_git_config_without_logging_token(caplog: pytest.LogCaptureFixture) -> None:
    token = "ghp_SENTINEL_TOKEN_VALUE"
    with patch("factory_engine.coders.git_ops.subprocess.run") as run_mock:
        run_mock.return_value = subprocess.CompletedProcess(
            args=["git", "status"], returncode=0, stdout="", stderr=""
        )
        git_ops.run_git(Path("/tmp/w"), ["status"], github_token=token)
    env = run_mock.call_args.kwargs["env"]
    assert "AUTHORIZATION" in env["GIT_CONFIG_VALUE_0"]
    for record in caplog.records:
        assert token not in record.getMessage()


def test_scrub_cli_secrets_redacts_xai_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XAI_API_KEY", "xai-cli-secret-value")
    out = git_ops.scrub_cli_secrets(
        "stderr mentioned xai-cli-secret-value",
        task_context={},
    )
    assert "xai-cli-secret-value" not in out
    assert "[redacted]" in out