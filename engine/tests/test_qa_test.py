"""Offline tests for factory-engine qa-test."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

from factory_engine.config import FactoryConfig, load_config, resolve_llm_stage
from factory_engine.llm.telemetry import build_stage_telemetry
from factory_engine.stages.pr_review import MAX_DIFF_CHARS
from factory_engine.stages.qa_test import run_qa_test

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
        {"body": "## Automated Code Review Summary\n- **Verdict:** `APPROVED`\n"},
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
    assert "agent-factory:qa-fix-dispatch attempt=1/2" in result.comment_body
    gh.add_labels.assert_any_call(8, ["qa-failed"])


def test_qa_fail_run2_dispatches_fix_2_of_2(tmp_path: Path) -> None:
    comments = [
        {"body": "## Automated Code Review Summary\n- **Verdict:** `APPROVED`\n"},
        {
            "body": (
                "<!-- agent-factory:qa attempt=1 verdict=FAILED -->\n"
                "<!-- agent-factory:qa-fix-dispatch attempt=1/2 -->\n"
            )
        },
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
        {"body": "## Automated Code Review Summary\n- **Verdict:** `APPROVED`\n"},
        {
            "body": (
                "<!-- agent-factory:qa attempt=1 verdict=FAILED -->\n"
                "<!-- agent-factory:qa-fix-dispatch attempt=1/2 -->\n"
            )
        },
        {
            "body": (
                "<!-- agent-factory:qa attempt=2 verdict=FAILED -->\n"
                "<!-- agent-factory:qa-fix-dispatch attempt=2/2 -->\n"
            )
        },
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
    (tmp_path / ".agent-factory.yml").write_text("qa:\n  enabled: false\n", encoding="utf-8")
    gh = _gh()
    result = run_qa_test(
        target_dir=tmp_path,
        factory_dir=tmp_path,
        pr_number=8,
        github_client=gh,
        llm_client=_llm(PASS_LLM),
        command_runner=lambda *_args: ("PASSED", "ok"),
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
