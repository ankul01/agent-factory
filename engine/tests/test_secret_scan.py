"""Offline tests for secret scanning, scrubbed callbacks, and PR review integration."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch

import httpx
import pytest
import respx

from factory_engine.llm import LLMClient, LLMProfilesConfig, RouteConfig
from factory_engine.llm.models import ProfileRoutes
from factory_engine.security.secret_scan import (
    format_secret_findings_block,
    redact_secret_patterns,
    scan_added_diff_lines,
)

_RAW_LEAK_MSG = "raw secret appeared in scanner or review output"


def _import_pr_review():
    from factory_engine.stages.pr_review import MAX_DIFF_CHARS, run_pr_review

    return MAX_DIFF_CHARS, run_pr_review


def _assert_no_raw_secret(text: str, raw: str) -> None:
    if raw in text:
        raise AssertionError(_RAW_LEAK_MSG)


def _diff_adding(path: str, added_line: str, line_no: int = 1) -> str:
    return (
        f"diff --git a/{path} b/{path}\n"
        f"@@ -0,0 +{line_no},1 @@\n"
        f"+{added_line}\n"
    )


def _build_github_pat() -> str:
    return "ghp_" + ("a" * 36)


def _build_openai_key() -> str:
    return "sk-" + ("x" * 20)


def _build_anthropic_key() -> str:
    return "sk-ant-" + ("a" * 20)


def _build_cursor_crsr() -> str:
    return "crsr_" + ("Z" * 20)


def _build_cursor_hex_key() -> str:
    return "key_" + ("a" * 64)


def _reviewer_client() -> LLMClient:
    route = RouteConfig(
        name="gemini-reviewer",
        adapter="gemini",
        base_url="https://generativelanguage.googleapis.com/v1beta",
        model="gemini-4-hydrogen",
        api_key_env="GEMINI_API_KEY",
        retries=0,
    )
    cfg = LLMProfilesConfig(
        global_timeout_sec=60.0,
        profiles={"reviewer": ProfileRoutes(routes=[route])},
    )
    return LLMClient(config=cfg)


def _planner_llm_client() -> LLMClient:
    route = RouteConfig(
        name="gemini-planner",
        adapter="gemini",
        base_url="https://generativelanguage.googleapis.com/v1beta",
        model="gemini-4-hydrogen",
        api_key_env="GEMINI_API_KEY",
        retries=0,
    )
    cfg = LLMProfilesConfig(
        global_timeout_sec=60.0,
        profiles={"planner": ProfileRoutes(routes=[route])},
    )
    return LLMClient(config=cfg)


def _init_git_repo(repo_dir: Path) -> None:
    subprocess.run(["git", "init"], cwd=repo_dir, check=True, capture_output=True)
    subprocess.run(
        ["git", "config", "user.email", "test@example.com"],
        cwd=repo_dir,
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "config", "user.name", "Test"],
        cwd=repo_dir,
        check=True,
        capture_output=True,
    )
    subprocess.run(["git", "commit", "--allow-empty", "-m", "init"], cwd=repo_dir, check=True)


@pytest.mark.parametrize(
    ("token_builder", "pattern_name"),
    [
        (_build_github_pat, "github_pat"),
        (lambda: "github_pat_" + ("x" * 20), "github_fine_grained_pat"),
        (_build_anthropic_key, "anthropic_api_key"),
        (_build_openai_key, "openai_api_key"),
        (_build_cursor_crsr, "cursor_api_key"),
        (_build_cursor_hex_key, "cursor_api_key"),
        (lambda: "AKIA" + ("A" * 16), "aws_access_key_id"),
        (lambda: "AIza" + ("x" * 35), "google_api_key"),
        (lambda: "gsk_" + ("a" * 40), "groq_api_key"),
        (lambda: "nvapi-" + ("x" * 20), "nvidia_api_key"),
        (lambda: "-----BEGIN " + "RSA PRIVATE KEY-----", "private_key_header"),
        (
            lambda: "postgres" + "://user:" + "secret@db.example.com/db",
            "postgres_url_with_password",
        ),
    ],
)
def test_scan_positive_per_pattern(token_builder, pattern_name: str) -> None:
    token = token_builder()
    diff = _diff_adding("src/config.py", f"API_KEY = {token}")
    findings = scan_added_diff_lines(diff)
    assert len(findings) == 1
    assert findings[0].pattern_name == pattern_name
    block = format_secret_findings_block(findings)
    assert "[P0]" in block
    assert findings[0].masked_prefix
    _assert_no_raw_secret(block, token)


def test_scan_anthropic_not_labeled_openai() -> None:
    token = _build_anthropic_key()
    findings = scan_added_diff_lines(_diff_adding("src/a.py", token))
    names = {f.pattern_name for f in findings}
    assert names == {"anthropic_api_key"}


def test_scan_hyphenated_slug_not_openai_key() -> None:
    slug = "task-os-03-pr-templates-secret-guards"
    assert scan_added_diff_lines(_diff_adding("docs/task.md", slug)) == []


def test_scan_ignores_sixty_five_hex_cursor_key() -> None:
    almost = "key_" + ("a" * 65)
    assert scan_added_diff_lines(_diff_adding("src/a.py", almost)) == []


def test_scan_ignores_postgres_url_without_host() -> None:
    assert scan_added_diff_lines(_diff_adding("src/a.py", "postgres://user:pass@")) == []
    assert (
        scan_added_diff_lines(_diff_adding("src/a.py", 'url = "postgres://user:pass@"'))
        == []
    )


def test_scan_malformed_diff_without_git_header_returns_empty() -> None:
    token = _build_github_pat()
    diff = f"+{token}\n"
    assert scan_added_diff_lines(diff) == []


def test_scan_ignores_cursor_identifier_and_short_key_prefix() -> None:
    diff = (
        "diff --git a/src/a.py b/src/a.py\n"
        "@@ -0,0 +1,2 @@\n"
        "+cursor_agent_id = 1\n"
        "+key_short = abc\n"
    )
    assert scan_added_diff_lines(diff) == []


def test_scan_ignores_deleted_lines_and_plus_plus_headers() -> None:
    token = _build_github_pat()
    diff = (
        "diff --git a/src/a.py b/src/a.py\n"
        "+++ b/src/a.py\n"
        f"-{token}\n"
        f" {token}\n"
    )
    assert scan_added_diff_lines(diff) == []


def test_scan_placeholder_suppression_in_tests_and_env_example() -> None:
    token = _build_github_pat()
    marked_tests = _diff_adding(
        "tests/test_fixture.py",
        f"# example token {token}",
    )
    assert scan_added_diff_lines(marked_tests) == []

    marked_env = _diff_adding(
        ".env.example",
        f"KEY=changeme {token}",
    )
    assert scan_added_diff_lines(marked_env) == []

    unmarked = _diff_adding("tests/live.py", token)
    assert len(scan_added_diff_lines(unmarked)) == 1


def test_scan_flags_placeholder_marked_line_under_src() -> None:
    token = _build_github_pat()
    diff = _diff_adding("src/app.ts", f"// example {token}")
    assert len(scan_added_diff_lines(diff)) == 1


def test_redact_secret_patterns_replaces_matches() -> None:
    token = _build_github_pat()
    out = redact_secret_patterns(f"failed: {token}")
    assert "[REDACTED:github_pat]" in out
    _assert_no_raw_secret(out, token)


def test_redact_secret_patterns_redacts_authorization_headers() -> None:
    bearer_tok = "super_secret_token_999"
    standalone_tok = "another_secret_123"
    x_access_tok = "tok_abc123"
    basic_tok = "YmFzaWM5OTk="
    token_scheme_tok = "legacy_token_abc"
    raw_auth_tok = "naked_auth_tok"
    blob = "\n".join(
        [
            f"Authorization: Bearer {bearer_tok}",
            f"Bearer {standalone_tok}",
            f"x-access-token: {x_access_tok}",
            f"Authorization: Basic {basic_tok}",
            f"Authorization: Token {token_scheme_tok}",
            f"Authorization: {raw_auth_tok}",
        ]
    )
    out = redact_secret_patterns(blob)
    assert "[REDACTED:http_authorization_header]" in out
    for secret in (
        bearer_tok,
        standalone_tok,
        x_access_tok,
        basic_tok,
        token_scheme_tok,
        raw_auth_tok,
    ):
        _assert_no_raw_secret(out, secret)


@respx.mock
def test_run_pr_review_blocks_leaked_credential_skips_llm(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, run_pr_review = _import_pr_review()
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    (tmp_path / ".agent-factory.yml").write_text("archetype: general\n", encoding="utf-8")
    (tmp_path / "skills").mkdir()
    (tmp_path / "skills" / "general.md").write_text("rules", encoding="utf-8")
    token = _build_github_pat()
    gh = MagicMock()
    gh.repo = "owner/repo"
    gh.get_pr_diff.return_value = _diff_adding("src/leak.py", token)
    gh.get_pull_request.return_value = {"body": ""}
    gh.comment_on_pr.return_value = {"html_url": "https://example.com/c"}

    llm = MagicMock()
    summary_file = tmp_path / "review-summary.md"
    with (
        patch("factory_engine.stages.pr_review.build_review_prompts") as build_prompts,
        patch(
            "factory_engine.llm.stage_orchestrator.run_configured_llm_stage"
        ) as run_stage,
    ):
        result = run_pr_review(
            target_dir=tmp_path,
            factory_dir=tmp_path,
            pr_number=1,
            github_client=gh,
            llm_client=llm,
            summary_out=summary_file,
        )

    build_prompts.assert_not_called()
    run_stage.assert_not_called()
    llm.generate.assert_not_called()
    if summary_file.exists():
        _assert_no_raw_secret(summary_file.read_text(encoding="utf-8"), token)
    assert result.verdict == "CHANGES_REQUESTED"
    assert result.p0_count == 1
    assert "### Secret Leak" in result.comment_body
    assert "[P0]" in result.comment_body
    assert result.model_used is None
    _assert_no_raw_secret(result.comment_body, token)


@respx.mock
def test_run_pr_review_secret_dry_run_no_comment(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, run_pr_review = _import_pr_review()
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    token = _build_github_pat()
    gh = MagicMock()
    gh.repo = "owner/repo"
    gh.get_pr_diff.return_value = _diff_adding("src/leak.py", token)
    gh.get_pull_request.return_value = {"body": ""}

    result = run_pr_review(
        target_dir=tmp_path,
        factory_dir=tmp_path,
        pr_number=1,
        github_client=gh,
        llm_client=_reviewer_client(),
        dry_run=True,
    )
    gh.comment_on_pr.assert_not_called()
    assert result.verdict == "CHANGES_REQUESTED"
    _assert_no_raw_secret(result.comment_body, token)


@respx.mock
def test_run_pr_review_secret_past_truncation_limit(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    MAX_DIFF_CHARS, run_pr_review = _import_pr_review()
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    (tmp_path / ".agent-factory.yml").write_text("archetype: general\n", encoding="utf-8")
    (tmp_path / "skills").mkdir()
    (tmp_path / "skills" / "general.md").write_text("rules", encoding="utf-8")
    token = _build_github_pat()
    lines = ["diff --git a/src/big.py b/src/big.py", "@@ -0,0 +1,5000 @@"]
    while len("\n".join(lines)) < MAX_DIFF_CHARS:
        lines.append("+" + ("x" * 80))
    lines.append(f"+LEAK={token}")
    body = "\n".join(lines) + "\n"

    gh = MagicMock()
    gh.repo = "owner/repo"
    gh.get_pr_diff.return_value = body
    gh.get_pull_request.return_value = {"body": ""}
    gh.comment_on_pr.return_value = {"html_url": "https://example.com/c"}

    result = run_pr_review(
        target_dir=tmp_path,
        factory_dir=tmp_path,
        pr_number=1,
        github_client=gh,
        llm_client=_reviewer_client(),
    )
    assert result.verdict == "CHANGES_REQUESTED"
    assert result.p0_count >= 1


@respx.mock
def test_run_pr_review_clean_diff_still_calls_llm(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, run_pr_review = _import_pr_review()
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    gh = MagicMock()
    gh.repo = "owner/repo"
    gh.get_pr_diff.return_value = _diff_adding("src/ok.py", "export const ok = true;")
    gh.get_pull_request.return_value = {"body": ""}
    gh.comment_on_pr.return_value = {"html_url": "https://example.com/c"}

    respx.post(
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-4-hydrogen:generateContent"
    ).mock(
        return_value=httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": "- **Verdict:** `APPROVED`"}]}}]},
        )
    )

    llm = _reviewer_client()
    result = run_pr_review(
        target_dir=tmp_path,
        factory_dir=tmp_path,
        pr_number=1,
        github_client=gh,
        llm_client=llm,
    )
    assert result.verdict == "APPROVED"
    assert result.model_used is not None


@pytest.mark.parametrize("test_status", ["PASSED", "FAILED"])
@respx.mock
def test_secret_only_sets_needs_fix_false(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    test_status: str,
) -> None:
    _, run_pr_review = _import_pr_review()
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    token = _build_github_pat()
    gh = MagicMock()
    gh.repo = "owner/repo"
    gh.get_pr_diff.return_value = _diff_adding("src/leak.py", token)
    gh.get_pull_request.return_value = {"body": ""}
    gh.comment_on_pr.return_value = {"html_url": "https://example.com/c"}

    result = run_pr_review(
        target_dir=tmp_path,
        factory_dir=tmp_path,
        pr_number=1,
        test_status=test_status,
        github_client=gh,
        llm_client=_reviewer_client(),
    )
    assert result.needs_fix is False
    assert result.verdict == "CHANGES_REQUESTED"


@respx.mock
def test_run_pr_review_secret_and_protected_path(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, run_pr_review = _import_pr_review()
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    token = _build_github_pat()
    (tmp_path / ".agent-factory.yml").write_text(
        'protected_paths:\n  - ".github/workflows/**"\n  - ".agent-factory.yml"\n',
        encoding="utf-8",
    )
    gh = MagicMock()
    gh.repo = "owner/repo"
    gh.get_pr_diff.return_value = (
        "diff --git a/.github/workflows/ci.yml b/.github/workflows/ci.yml\n"
        "+on: push\n"
        "diff --git a/.agent-factory.yml b/.agent-factory.yml\n"
        "+x: 1\n"
        + _diff_adding("src/k.py", token)
    )
    gh.get_pull_request.return_value = {"body": ""}
    gh.comment_on_pr.return_value = {"html_url": "https://example.com/c"}

    result = run_pr_review(
        target_dir=tmp_path,
        factory_dir=tmp_path,
        pr_number=1,
        github_client=gh,
        llm_client=_reviewer_client(),
    )
    assert result.needs_fix is False
    assert result.verdict == "CHANGES_REQUESTED"
    assert "### Secret Leak" in result.comment_body
    assert "### Protected Path Violation" in result.comment_body
    assert result.p0_count == 3


def test_scrubbed_failure_reason_redacts_known_values_and_patterns(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from factory_engine.stages.planner import _scrubbed_failure_reason

    monkeypatch.setenv("ANTHROPIC_API_KEY", "anthropic-env-secret")
    token = _build_github_pat()
    cursor_key = "cursor-sentinel-value"
    message = f"err {cursor_key} gh {token} anthropic-env-secret"
    out = _scrubbed_failure_reason(message, cursor_key, None)
    assert "[REDACTED]" in out
    assert "[REDACTED:github_pat]" in out
    _assert_no_raw_secret(out, token)
    _assert_no_raw_secret(out, cursor_key)
    _assert_no_raw_secret(out, "anthropic-env-secret")
    assert len(out) <= 500


def test_scrubbed_failure_reason_redacts_xai_api_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from factory_engine.stages.planner import _scrubbed_failure_reason

    monkeypatch.setenv("XAI_API_KEY", "xai-env-secret-value")
    message = "provider failed with xai-env-secret-value in body"
    out = _scrubbed_failure_reason(message)
    assert "[REDACTED]" in out
    _assert_no_raw_secret(out, "xai-env-secret-value")


def test_failure_callbacks_use_scrubber() -> None:
    import re

    engine_root = Path(__file__).resolve().parents[1]
    failure_reason_re = re.compile(r"failure_reason\s*=\s*(.+?)(?:,|\))", re.DOTALL)
    for name in ("planner.py", "planner_revise.py"):
        src = (engine_root / "factory_engine" / "stages" / name).read_text(encoding="utf-8")
        assert "failure_reason=str(exc)" not in src
        assert "failure_reason=safe_err" not in src
        assert "_scrubbed_failure_reason" in src
        for match in failure_reason_re.finditer(src):
            rhs = match.group(1).strip()
            if rhs == "None":
                continue
            assert rhs.startswith("_scrubbed_failure_reason("), (
                f"failure_reason assignment must use _scrubbed_failure_reason in {name}: {rhs}"
            )


@respx.mock
def test_run_plan_and_run_revise_scrub_failure_callback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from factory_engine.stages.planner import run_plan
    from factory_engine.stages.planner_revise import run_revise

    monkeypatch.setenv("GEMINI_API_KEY", "gemini-test-key")
    callback_url = "https://factory.example.com/api/callbacks/workflow"
    monkeypatch.setenv("FACTORY_CALLBACK_URL", callback_url)
    monkeypatch.setenv("ORCHESTRATOR_CALLBACK_SECRET", "cb-secret")
    monkeypatch.setenv("CUSTOM_CODER_CMD", "sentinel-custom-cmd")
    monkeypatch.setenv("GH_TOKEN", "test-gh-push-token")

    target_dir = tmp_path / "target"
    target_dir.mkdir()
    _init_git_repo(target_dir)
    (target_dir / ".agent-factory.yml").write_text(
        "archetype: general\nplan_dir: docs/plans\n",
        encoding="utf-8",
    )
    factory_dir = tmp_path / "factory"
    (factory_dir / "skills").mkdir(parents=True)
    (factory_dir / "skills" / "general.md").write_text("General.", encoding="utf-8")

    token = _build_github_pat()
    err_message = (
        f"plan failed gh-secret-token-value sentinel-custom-cmd {token}"
    )

    original_run = subprocess.run

    def fake_run(cmd: list[str], *args: object, **kwargs: object) -> subprocess.CompletedProcess:
        if cmd[:2] == ["git", "push"]:
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        return original_run(cmd, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(subprocess, "run", fake_run)

    llm = MagicMock()
    llm.generate.side_effect = RuntimeError(err_message)
    llm.build_stage_telemetry.return_value = None
    llm.last_telemetry = None

    cb_route = respx.post(callback_url).mock(return_value=httpx.Response(200, json={"ok": True}))

    gh = MagicMock()
    gh.repo = "ankul01/task-manager"
    gh.token = "gh-secret-token-value"

    with pytest.raises(RuntimeError):
        run_plan(
            target_dir=target_dir,
            factory_dir=factory_dir,
            requirement="fail",
            raw_slug="fail-plan",
            requirement_id="req-1",
            gh_run_id="1",
            github_client=gh,
            llm_client=llm,
        )

    payload = json.loads(cb_route.calls[-1].request.content.decode("utf-8"))
    reason = payload["failureReason"]
    assert "[REDACTED]" in reason
    assert "[REDACTED:github_pat]" in reason
    _assert_no_raw_secret(reason, "gh-secret-token-value")
    _assert_no_raw_secret(reason, "sentinel-custom-cmd")
    _assert_no_raw_secret(reason, token)
    assert len(reason) <= 500

    plan_id = "20261207-120000-revise-scrub"
    head_ref = f"plan/{plan_id}"
    subprocess.run(
        ["git", "checkout", "-b", head_ref], cwd=target_dir, check=True, capture_output=True
    )
    plan_rel = f"docs/plans/{plan_id}.md"
    (target_dir / "docs" / "plans").mkdir(parents=True)
    (target_dir / plan_rel).write_text(
        f"---\nplan_id: {plan_id}\n---\n# Plan\n",
        encoding="utf-8",
    )
    subprocess.run(["git", "add", plan_rel], cwd=target_dir, check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-m", "plan"], cwd=target_dir, check=True, capture_output=True
    )

    llm.generate.side_effect = RuntimeError(err_message)
    cb_route.calls.clear()
    with pytest.raises(RuntimeError):
        run_revise(
            target_dir=target_dir,
            factory_dir=factory_dir,
            pr_number=2,
            head_ref=head_ref,
            comment_body="/revise update scope",
            requirement_id="req-2",
            gh_run_id="2",
            github_client=gh,
            llm_client=llm,
        )

    payload2 = json.loads(cb_route.calls[-1].request.content.decode("utf-8"))
    reason2 = payload2["failureReason"]
    assert "[REDACTED]" in reason2
    assert "[REDACTED:github_pat]" in reason2
    _assert_no_raw_secret(reason2, "gh-secret-token-value")
    _assert_no_raw_secret(reason2, "sentinel-custom-cmd")
    _assert_no_raw_secret(reason2, token)
    assert len(reason2) <= 500


@respx.mock
def test_callback_failure_print_scrubs_secrets_planner(
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from factory_engine.stages.planner import _send_plan_callback

    monkeypatch.setenv("ORCHESTRATOR_CALLBACK_SECRET", "cb-leak-secret")
    token = _build_github_pat()
    gh = MagicMock()
    gh.repo = "owner/repo"
    gh.token = "gh-secret-token-value"

    with patch(
        "factory_engine.stages.planner.post_workflow_callback",
        side_effect=RuntimeError(
            f"callback failed {token} cb-leak-secret {gh.token}"
        ),
    ):
        _send_plan_callback(gh, slug="x", status="failed")

    captured = capsys.readouterr().out
    assert "Warning: callback failed" in captured
    _assert_no_raw_secret(captured, token)
    _assert_no_raw_secret(captured, "gh-secret-token-value")
    _assert_no_raw_secret(captured, "cb-leak-secret")


@respx.mock
def test_callback_failure_print_scrubs_secrets_planner_revise(
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from factory_engine.stages.planner_revise import _send_revise_callback

    monkeypatch.setenv("ORCHESTRATOR_CALLBACK_SECRET", "cb-leak-secret")
    token = _build_github_pat()
    gh = MagicMock()
    gh.repo = "owner/repo"
    gh.token = "gh-secret-token-value"

    with patch(
        "factory_engine.stages.planner_revise.post_workflow_callback",
        side_effect=RuntimeError(
            f"callback failed {token} cb-leak-secret {gh.token}"
        ),
    ):
        _send_revise_callback(gh, slug="x", status="failed")

    captured = capsys.readouterr().out
    assert "Warning: callback failed" in captured
    _assert_no_raw_secret(captured, token)
    _assert_no_raw_secret(captured, "gh-secret-token-value")
    _assert_no_raw_secret(captured, "cb-leak-secret")