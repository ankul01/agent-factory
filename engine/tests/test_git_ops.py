"""Unit tests for shared git_ops helpers."""

from __future__ import annotations

import base64
import os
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


_PLAN_ID = "20261216-045512-fixed-plan-contract-for-insta-automation"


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
        plan_id=_PLAN_ID,
    )
    assert branch == f"feature/{_PLAN_ID}"
    assert calls[0] == ["fetch", "origin", "main"]
    assert calls[1][:3] == ["checkout", "-B", branch]


def test_prepare_branch_feature_with_task_id() -> None:
    def git_stub(*_args: object, **_kwargs: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr="")

    branch = git_ops.prepare_branch(
        git_stub,
        Path("/tmp/w"),
        mode="feature",
        base_branch="main",
        merge_sha="deadbeef",
        pr_head_ref="",
        plan_id=_PLAN_ID,
        task_id="task-plan-contract",
    )
    assert branch == f"feature/{_PLAN_ID}-task-task-plan-contract"


def test_prepare_branch_feature_uppercase_task_id_ignored() -> None:
    def git_stub(*_args: object, **_kwargs: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr="")

    branch = git_ops.prepare_branch(
        git_stub,
        Path("/tmp/w"),
        mode="feature",
        base_branch="main",
        merge_sha="deadbeef",
        pr_head_ref="",
        plan_id=_PLAN_ID,
        task_id="TaskUI",
    )
    assert branch == f"feature/{_PLAN_ID}"


def test_prepare_branch_feature_blank_plan_id_raises() -> None:
    def git_stub(*_args: object, **_kwargs: object) -> subprocess.CompletedProcess[str]:
        raise AssertionError("fetch should not run")

    with pytest.raises(RuntimeError, match="plan_id is required"):
        git_ops.prepare_branch(
            git_stub,
            Path("/tmp/w"),
            mode="feature",
            base_branch="main",
            merge_sha="deadbeef",
            pr_head_ref="",
        )


def test_prepare_branch_fix_mode_omits_plan_id() -> None:
    calls: list[list[str]] = []

    def git_stub(
        _cwd: Path,
        args: list[str],
        **_kwargs: object,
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


def test_branch_references_plan() -> None:
    assert git_ops.branch_references_plan(None, _PLAN_ID) is True
    assert git_ops.branch_references_plan("", _PLAN_ID) is True
    assert git_ops.branch_references_plan("feature/random-ai", _PLAN_ID) is False
    assert git_ops.branch_references_plan(f"feature/{_PLAN_ID}", _PLAN_ID) is True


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


def test_github_token_from_env_prefers_gh_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GH_TOKEN", "gh-preferred")
    monkeypatch.setenv("GITHUB_TOKEN", "gha-fallback")
    assert git_ops.github_token_from_env() == "gh-preferred"


def test_github_token_from_env_uses_github_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.setenv("GITHUB_TOKEN", "gha-only")
    assert git_ops.github_token_from_env() == "gha-only"


def test_github_token_from_env_missing_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    with pytest.raises(RuntimeError, match="Missing GH_TOKEN or GITHUB_TOKEN"):
        git_ops.github_token_from_env()


def test_push_origin_sets_extraheader_without_logging_token(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = "ghp_PUSH_SENTINEL_TOKEN"
    monkeypatch.setenv("GH_TOKEN", token)
    with patch("factory_engine.coders.git_ops.subprocess.run") as run_mock:
        run_mock.return_value = subprocess.CompletedProcess(
            args=["git", "push", "origin", "plan/x"], returncode=0, stdout="", stderr=""
        )
        git_ops.push_origin(Path("/tmp/w"), "plan/x")
    args = run_mock.call_args.args[0]
    env = run_mock.call_args.kwargs["env"]
    assert args == ["git", "push", "origin", "plan/x"]
    assert env["GIT_CONFIG_KEY_0"] == "http.https://github.com/.extraheader"
    decoded = base64.b64decode(env["GIT_CONFIG_VALUE_0"].split()[-1]).decode()
    assert decoded == f"x-access-token:{token}"
    for record in caplog.records:
        assert token not in record.getMessage()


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


def test_parse_pr_number_from_url() -> None:
    assert git_ops.parse_pr_number_from_url("https://github.com/o/r/pull/42") == 42
    assert git_ops.parse_pr_number_from_url("https://github.com/o/r/issues/42") is None
    assert git_ops.parse_pr_number_from_url("") is None


def test_open_feature_pr_returns_number() -> None:
    with patch("factory_engine.coders.git_ops.GitHubClient") as client_cls:
        client_cls.return_value.create_pull_request.return_value = {
            "html_url": "https://github.com/o/r/pull/11",
            "number": 11,
        }
        opened = git_ops.open_feature_pr(
            "o/r",
            "tok",
            branch="feature/x",
            base="main",
            plan_id="plan-1",
            plan_path="docs/plans/p.md",
            merge_sha="abc",
            provider="gemini_cli",
        )
    assert opened.number == 11
    assert opened.html_url == "https://github.com/o/r/pull/11"


def test_commit_and_push_sets_bot_identity(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cfg = tmp_path / "gitconfig"
    cfg.write_text("", encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(cfg))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for key in (
        "GIT_AUTHOR_NAME",
        "GIT_AUTHOR_EMAIL",
        "GIT_COMMITTER_NAME",
        "GIT_COMMITTER_EMAIL",
    ):
        monkeypatch.delenv(key, raising=False)

    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "--bare", str(remote)], check=True, capture_output=True)
    work = tmp_path / "work"
    work.mkdir()
    isolated = {
        **os.environ,
        "GIT_CONFIG_GLOBAL": str(cfg),
        "GIT_CONFIG_NOSYSTEM": "1",
    }
    subprocess.run(["git", "init"], cwd=work, check=True, capture_output=True, env=isolated)
    subprocess.run(
        ["git", "checkout", "-B", "main"],
        cwd=work,
        check=True,
        capture_output=True,
        env=isolated,
    )
    subprocess.run(
        ["git", "remote", "add", "origin", str(remote)],
        cwd=work,
        check=True,
        capture_output=True,
        env=isolated,
    )
    (work / "hello.txt").write_text("hi\n", encoding="utf-8")
    git_ops.commit_and_push(
        git_ops.run_git,
        work,
        branch="main",
        message="feat: bot identity",
        token="",
    )
    log = subprocess.run(
        ["git", "log", "-1", "--format=%an <%ae>"],
        cwd=work,
        check=True,
        capture_output=True,
        text=True,
        env=isolated,
    )
    assert (
        log.stdout.strip()
        == "github-actions[bot] <41898282+github-actions[bot]@users.noreply.github.com>"
    )