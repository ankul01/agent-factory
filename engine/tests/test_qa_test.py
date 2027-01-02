"""Offline tests for factory-engine qa-test."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from factory_engine.cli import main as _cli_main  # noqa: F401 — load cli before stages (import cycle)
from factory_engine.config import FactoryConfig, QaConfig, load_config, resolve_llm_stage
from factory_engine.llm.telemetry import build_stage_telemetry
from factory_engine.stages.pr_review import MAX_DIFF_CHARS
from factory_engine.stages.qa_test import _load_trusted_config, run_qa_test
from tests.conftest import factory_bot_comment

SECRET_FIXTURE = "ghp_" + ("a" * 36)


def _llm(text: str) -> MagicMock:
    llm = MagicMock()
    resp = MagicMock()
    resp.text = text
    resp.model = "test-model"
    resp.route_name = "test-route"
    llm.generate.return_value = resp
    llm.build_stage_telemetry.return_value = build_stage_telemetry(
        "qa_test", [], wall_clock_ms=0, status_override="success"
    )
    return llm


def _gh(*, comments: list[dict[str, str]] | None = None, diff: str = "") -> MagicMock:
    gh = MagicMock()
    gh.repo = "acme/demo"
    gh.list_pr_comments.return_value = comments or [
        factory_bot_comment("## Automated Code Review Summary\n- **Verdict:** `APPROVED`\n"),
    ]
    gh.get_pr_diff.return_value = diff or (
        "diff --git a/app.py b/app.py\n"
        "--- a/app.py\n"
        "+++ b/app.py\n"
        "@@ -0,0 +1 @@\n"
        "+print('ok')\n"
    )
    gh.get_pull_request.return_value = {
        "body": "",
        "base": {"ref": "main"},
        "head": {"ref": "feat/demo"},
        "user": {"login": "alice"},
    }
    gh.comment_on_pr.return_value = {"html_url": "https://example.com/c1"}
    return gh


PASS_LLM = """## QA Report
- **Verdict:** `PASSED`
- **Security:** `PASS`
- **Tests:** `PASSED`

### Blocking Issues (Must Fix)
- None
"""

FAIL_LLM = """## QA Report
- **Verdict:** `FAILED`
- **Security:** `PASS`
- **Tests:** `FAILED`

### Blocking Issues (Must Fix)
- `[P0]` tests fail — run `pytest` locally
"""


def test_qa_pass_applies_ready_for_human_review(tmp_path: Path) -> None:
    gh = _gh()
    result = run_qa_test(
        target_dir=tmp_path,
        factory_dir=tmp_path,
        pr_number=8,
        github_client=gh,
        llm_client=_llm(PASS_LLM),
        command_runner=lambda *_args: ("PASSED", "ok"),
        gh_run_id="101",
    )
    assert result.verdict == "PASSED"
    assert result.skipped is False
    assert LABEL_READY_IN(result)
    gh.add_labels.assert_any_call(8, ["ready-for-human-review"])
    gh.dispatch_workflow.assert_not_called()
    assert "agent-factory:qa attempt=1 verdict=PASSED" in result.comment_body


def LABEL_READY_IN(result: object) -> bool:
    labels = getattr(result, "labels_applied", [])
    return "ready-for-human-review" in labels


def test_qa_fail_run1_dispatches_fix_1_of_2(tmp_path: Path) -> None:
    gh = _gh()
    result = run_qa_test(
        target_dir=tmp_path,
        factory_dir=tmp_path,
        pr_number=8,
        github_client=gh,
        llm_client=_llm(FAIL_LLM),
        command_runner=lambda *_args: ("FAILED", "boom"),
        gh_run_id="102",
    )
    assert result.verdict == "FAILED"
    assert result.dispatched_fix is True
    gh.dispatch_workflow.assert_called_once()
    args, kwargs = gh.dispatch_workflow.call_args
    assert args[0] == "code-fix.yml" or kwargs.get("workflow_file") == "code-fix.yml" or (
        args and args[0] == "code-fix.yml"
    )
    inputs = kwargs.get("inputs") or {}
    assert inputs.get("pr_number") == "8"
    assert inputs.get("trigger_source") == "auto"
    assert "agent-factory:qa-fix-dispatch attempt=1/2" in result.comment_body
    gh.add_labels.assert_any_call(8, ["qa-failed"])


def test_qa_fail_run2_dispatches_fix_2_of_2(tmp_path: Path) -> None:
    comments = [
        factory_bot_comment("## Automated Code Review Summary\n- **Verdict:** `APPROVED`\n"),
        factory_bot_comment(
            "<!-- agent-factory:qa attempt=1 verdict=FAILED -->\n"
            "<!-- agent-factory:qa-fix-dispatch attempt=1/2 -->\n"
        ),
    ]
    gh = _gh(comments=comments)
    result = run_qa_test(
        target_dir=tmp_path,
        factory_dir=tmp_path,
        pr_number=8,
        github_client=gh,
        llm_client=_llm(FAIL_LLM),
        command_runner=lambda *_args: ("FAILED", "still boom"),
        gh_run_id="103",
    )
    assert result.attempt == 2
    assert result.verdict == "FAILED"
    assert result.dispatched_fix is True
    assert "attempt=2/2" in result.comment_body
    gh.dispatch_workflow.assert_called_once()


def test_qa_fail_run3_escalates_without_dispatch(tmp_path: Path) -> None:
    comments = [
        factory_bot_comment("## Automated Code Review Summary\n- **Verdict:** `APPROVED`\n"),
        factory_bot_comment(
            "<!-- agent-factory:qa attempt=1 verdict=FAILED -->\n"
            "<!-- agent-factory:qa-fix-dispatch attempt=1/2 -->\n"
        ),
        factory_bot_comment(
            "<!-- agent-factory:qa attempt=2 verdict=FAILED -->\n"
            "<!-- agent-factory:qa-fix-dispatch attempt=2/2 -->\n"
        ),
    ]
    gh = _gh(comments=comments)
    result = run_qa_test(
        target_dir=tmp_path,
        factory_dir=tmp_path,
        pr_number=8,
        github_client=gh,
        llm_client=_llm(FAIL_LLM),
        command_runner=lambda *_args: ("FAILED", "still boom"),
        gh_run_id="104",
    )
    assert result.attempt == 3
    assert result.verdict == "ESCALATED"
    assert result.dispatched_fix is False
    gh.dispatch_workflow.assert_not_called()
    gh.add_labels.assert_any_call(8, ["qa-escalated"])
    assert "@acme" in result.comment_body
    assert "@alice" in result.comment_body


def test_security_flag_redacts_secret_and_blocks_pass(tmp_path: Path) -> None:
    diff = (
        "diff --git a/app.py b/app.py\n"
        "--- a/app.py\n"
        "+++ b/app.py\n"
        "@@ -0,0 +1 @@\n"
        f'+TOKEN = "{SECRET_FIXTURE}"\n'
    )
    gh = _gh(diff=diff)
    result = run_qa_test(
        target_dir=tmp_path,
        factory_dir=tmp_path,
        pr_number=8,
        github_client=gh,
        llm_client=_llm(PASS_LLM),
        command_runner=lambda *_args: ("PASSED", "ok"),
        gh_run_id="105",
    )
    assert result.verdict != "PASSED"
    assert result.security_status == "FLAGGED"
    assert result.p0_count >= 1
    assert SECRET_FIXTURE not in result.comment_body
    redacted = (
        "github_pat" in result.comment_body
        or "REDACTED" in result.comment_body
        or "ghp_…" in result.comment_body
    )
    assert redacted
    gh.dispatch_workflow.assert_called()


def test_omitted_stages_qa_falls_back_to_review(tmp_path: Path) -> None:
    (tmp_path / ".agent-factory.yml").write_text(
        """
stages:
  review:
    provider: groq
    model: openai/gpt-oss-120b
""".lstrip(),
        encoding="utf-8",
    )
    cfg = load_config(tmp_path)
    assert cfg.stages is not None
    assert cfg.stages.qa is None
    qa_routes = resolve_llm_stage(cfg, "qa")
    review_routes = resolve_llm_stage(cfg, "review")
    assert qa_routes
    assert review_routes
    assert qa_routes[0].provider == review_routes[0].provider
    assert qa_routes[0].model == review_routes[0].model
    defaults = FactoryConfig()
    assert defaults.qa.enabled is True
    assert defaults.qa.max_fix_attempts == 2


def test_qa_enabled_false_is_noop(tmp_path: Path) -> None:
    gh = _gh()
    result = run_qa_test(
        target_dir=tmp_path,
        factory_dir=tmp_path,
        pr_number=8,
        github_client=gh,
        llm_client=_llm(PASS_LLM),
        command_runner=lambda *_args: ("PASSED", "ok"),
        trusted_config=FactoryConfig(qa=QaConfig(enabled=False)),
    )
    assert result.skipped is True
    assert result.verdict == "PENDING"
    gh.comment_on_pr.assert_not_called()
    gh.add_labels.assert_not_called()
    gh.dispatch_workflow.assert_not_called()


def test_empty_command_cannot_pass(tmp_path: Path) -> None:
    gh = _gh()
    result = run_qa_test(
        target_dir=tmp_path,
        factory_dir=tmp_path,
        pr_number=8,
        github_client=gh,
        llm_client=_llm(PASS_LLM),
        command_runner=lambda command, *_rest: (
            ("PENDING", "") if not command.strip() else ("PASSED", "ok")
        ),
        gh_run_id="106",
    )
    assert result.test_status == "PENDING"
    assert result.verdict != "PASSED"
    gh.dispatch_workflow.assert_not_called()


def test_truncated_diff_cannot_pass(tmp_path: Path) -> None:
    huge = "diff --git a/a.bin b/a.bin\n" + ("+" + ("x" * 80) + "\n") * 2000
    assert len(huge) > MAX_DIFF_CHARS
    gh = _gh(diff=huge)
    result = run_qa_test(
        target_dir=tmp_path,
        factory_dir=tmp_path,
        pr_number=8,
        github_client=gh,
        llm_client=_llm(PASS_LLM),
        command_runner=lambda *_args: ("PASSED", "ok"),
        gh_run_id="107",
    )
    assert result.verdict != "PASSED"
    gh.dispatch_workflow.assert_not_called()


def test_trusted_config_never_falls_back_to_head_or_pr_working_tree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / ".agent-factory.yml").write_text("qa:\n  enabled: false\n", encoding="utf-8")
    specs: list[str] = []

    def fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        specs.append(cmd[2] if len(cmd) > 2 else "")
        raise subprocess.CalledProcessError(128, cmd)

    monkeypatch.setattr("factory_engine.stages.qa_test.subprocess.run", fake_run)
    cfg = _load_trusted_config(tmp_path, "pr-branch")
    assert cfg.qa.enabled is True
    assert cfg.qa.max_fix_attempts == 2
    assert specs == [
        "origin/pr-branch:.agent-factory.yml",
        "origin/main:.agent-factory.yml",
    ]
    assert all(not spec.startswith("HEAD:") for spec in specs)


def test_trusted_config_loads_origin_main_when_present(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        spec = cmd[2] if len(cmd) > 2 else ""
        if spec == "origin/main:.agent-factory.yml":
            return subprocess.CompletedProcess(
                cmd, 0, stdout="qa:\n  max_fix_attempts: 1\n", stderr=""
            )
        raise subprocess.CalledProcessError(128, cmd)

    monkeypatch.setattr("factory_engine.stages.qa_test.subprocess.run", fake_run)
    cfg = _load_trusted_config(tmp_path, None)
    assert cfg.qa.max_fix_attempts == 1


def test_llm_prompt_redacts_secrets_and_skips_llm_for_diff_credentials(
    tmp_path: Path,
) -> None:
    gh = _gh()
    llm = _llm(PASS_LLM)
    leaked = run_qa_test(
        target_dir=tmp_path,
        factory_dir=tmp_path,
        pr_number=8,
        github_client=gh,
        llm_client=llm,
        command_runner=lambda *_args: ("PASSED", f"leaked {SECRET_FIXTURE}"),
        gh_run_id="108",
        trusted_config=FactoryConfig(),
    )
    assert leaked.verdict == "PASSED"
    assert llm.generate.called
    prompt = llm.generate.call_args.kwargs.get("user_prompt") or ""
    assert SECRET_FIXTURE not in prompt

    secret_diff = (
        "diff --git a/app.py b/app.py\n"
        "--- a/app.py\n"
        "+++ b/app.py\n"
        "@@ -0,0 +1 @@\n"
        f'+TOKEN = "{SECRET_FIXTURE}"\n'
    )
    gh_secret = _gh(diff=secret_diff)
    llm_secret = _llm(PASS_LLM)
    blocked = run_qa_test(
        target_dir=tmp_path,
        factory_dir=tmp_path,
        pr_number=8,
        github_client=gh_secret,
        llm_client=llm_secret,
        command_runner=lambda *_args: ("PASSED", "ok"),
        gh_run_id="109",
        trusted_config=FactoryConfig(),
    )
    llm_secret.generate.assert_not_called()
    assert blocked.verdict != "PASSED"
    assert SECRET_FIXTURE not in blocked.comment_body


def test_history_and_diff_errors_fail_closed(tmp_path: Path) -> None:
    gh_hist = _gh()
    gh_hist.list_pr_comments.side_effect = RuntimeError("comments down")
    hist = run_qa_test(
        target_dir=tmp_path,
        factory_dir=tmp_path,
        pr_number=8,
        github_client=gh_hist,
        llm_client=_llm(PASS_LLM),
        command_runner=lambda *_args: ("FAILED", "boom"),
        gh_run_id="110",
        trusted_config=FactoryConfig(),
    )
    assert hist.verdict == "PENDING"
    assert hist.dispatched_fix is False
    gh_hist.dispatch_workflow.assert_not_called()
    gh_hist.add_labels.assert_not_called()

    gh_diff = _gh()
    gh_diff.get_pr_diff.side_effect = RuntimeError("diff down")
    missing_diff = run_qa_test(
        target_dir=tmp_path,
        factory_dir=tmp_path,
        pr_number=8,
        github_client=gh_diff,
        llm_client=_llm(PASS_LLM),
        command_runner=lambda *_args: ("PASSED", "ok"),
        gh_run_id="111",
        trusted_config=FactoryConfig(),
    )
    assert missing_diff.verdict == "PENDING"
    assert missing_diff.security_status == "PENDING"
    assert missing_diff.dispatched_fix is False
    gh_diff.dispatch_workflow.assert_not_called()
    gh_diff.add_labels.assert_not_called()


def test_dispatch_marker_only_after_successful_dispatch(tmp_path: Path) -> None:
    gh = _gh()
    gh.dispatch_workflow.side_effect = RuntimeError("dispatch denied")
    result = run_qa_test(
        target_dir=tmp_path,
        factory_dir=tmp_path,
        pr_number=8,
        github_client=gh,
        llm_client=_llm(FAIL_LLM),
        command_runner=lambda *_args: ("FAILED", "boom"),
        gh_run_id="112",
        trusted_config=FactoryConfig(),
    )
    assert result.dispatched_fix is False
    assert "qa-fix-dispatch" not in result.comment_body


def test_callback_slug_strips_cursor_implement_prefix(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    captured: dict[str, Any] = {}

    def fake_post(body: dict[str, Any]) -> None:
        captured.update(body)

    monkeypatch.setattr("factory_engine.stages.qa_test.post_qa_complete", fake_post)
    run_qa_test(
        target_dir=tmp_path,
        factory_dir=tmp_path,
        pr_number=42,
        github_client=_gh(),
        llm_client=_llm(PASS_LLM),
        command_runner=lambda *_args: ("PASSED", "ok"),
        head_ref=(
            "cursor/implement-20261225-062336-add-native-qa-stage-qa-test-with-capped-9f10"
        ),
        gh_run_id="113",
        trusted_config=FactoryConfig(),
    )
    assert captured["slug"] == "add-native-qa-stage-qa-test-with-capped"
    assert captured["prNumber"] == 42


def test_github_actions_does_not_execute_qa_command(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GITHUB_ACTIONS", "true")

    def fake_run(*_args: object, **_kwargs: object) -> subprocess.CompletedProcess[str]:
        raise AssertionError("QA command must not run inside the secret-bearing step")

    monkeypatch.setattr("factory_engine.stages.qa_test.subprocess.run", fake_run)
    result = run_qa_test(
        target_dir=tmp_path,
        factory_dir=tmp_path,
        pr_number=8,
        github_client=_gh(),
        llm_client=_llm(PASS_LLM),
        gh_run_id="114",
        trusted_config=FactoryConfig(),
        precomputed_test_status="PASSED",
        precomputed_test_output="ok",
    )
    assert result.test_status == "PASSED"


def test_qa_missing_test_command_comment(tmp_path: Path) -> None:
    result = run_qa_test(
        target_dir=tmp_path,
        factory_dir=tmp_path,
        pr_number=8,
        github_client=_gh(),
        llm_client=_llm(PASS_LLM),
        command_runner=lambda *_args: ("PENDING", ""),
        gh_run_id="115",
        trusted_config=FactoryConfig(),
    )
    assert result.test_status == "PENDING"
    assert result.verdict != "PASSED"
    assert (
        'Set test_command in .agent-factory.yml, for example test_command: "npm test".'
        in result.comment_body
    )
    assert 'add `test_command: "<command>"` to `.agent-factory.yml`' in result.comment_body
