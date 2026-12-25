"""Native QA stage (`factory-engine qa-test`)."""

from __future__ import annotations

import json
import os
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import yaml

from factory_engine.config import FactoryConfig, QaConfig, load_config
from factory_engine.github.api import GitHubClient
from factory_engine.github.callback import post_qa_complete
from factory_engine.llm.client import LLMClient, LLMError
from factory_engine.llm.telemetry import StageTelemetry, build_stage_telemetry
from factory_engine.prompts.loader import load_prompts
from factory_engine.security.qa_scan import (
    format_qa_security_block,
    redact_qa_text,
    scan_qa_security,
)
from factory_engine.security.secret_scan import redact_secret_patterns
from factory_engine.stages.pr_review import (
    MAX_DIFF_CHARS,
    extract_plan_reference,
    extract_review_metrics,
    strip_lockfile_diffs,
    truncate_diff,
)

QaVerdict = Literal["PENDING", "PASSED", "FAILED", "ESCALATED"]
QaTestStatus = Literal["PENDING", "PASSED", "FAILED"]
QaSecurityStatus = Literal["PENDING", "PASS", "FLAGGED"]

QA_COMMAND_TIMEOUT_SEC = 600
LABEL_READY = "ready-for-human-review"
LABEL_FAILED = "qa-failed"
LABEL_ESCALATED = "qa-escalated"
CODE_FIX_WORKFLOW = "code-fix.yml"

QA_MARKER_RE = re.compile(
    r"<!--\s*agent-factory:qa\s+attempt=(?P<attempt>\d+)\s+verdict=(?P<verdict>[A-Z_]+)\s*-->",
    re.IGNORECASE,
)
QA_FIX_DISPATCH_RE = re.compile(
    r"<!--\s*agent-factory:qa-fix-dispatch\s+attempt=(?P<n>\d+)/(?P<max>\d+)\s*-->",
    re.IGNORECASE,
)

_DEFAULT_QA_SYSTEM = (
    "You are a principal QA engineer. Compare the diff and test output to "
    "Acceptance Criteria. Verdict must be PASSED or FAILED. Never echo secrets."
)


@dataclass(frozen=True)
class QaTestResult:
    """Outcome of executing the `qa_test` stage."""

    pr_number: int
    verdict: QaVerdict
    attempt: int
    max_fix_attempts: int
    test_status: QaTestStatus
    security_status: QaSecurityStatus
    p0_count: int
    p1_count: int
    comment_body: str
    comment_url: str | None
    dispatched_fix: bool
    skipped: bool = False
    model_used: str | None = None
    route_name: str | None = None
    labels_applied: list[str] = field(default_factory=list)
    stage_telemetry: StageTelemetry | None = None


def _load_trusted_config(
    target_path: Path,
    pr_config: FactoryConfig,
    base_ref: str | None,
) -> FactoryConfig:
    refs_to_try: list[str] = []
    if base_ref and base_ref.strip():
        clean_ref = base_ref.strip()
        refs_to_try.extend(
            [f"origin/{clean_ref}:.agent-factory.yml", f"{clean_ref}:.agent-factory.yml"]
        )
    refs_to_try.extend(["origin/main:.agent-factory.yml", "HEAD:.agent-factory.yml"])
    for git_spec in refs_to_try:
        try:
            proc = subprocess.run(
                ["git", "show", git_spec],
                cwd=target_path,
                check=True,
                text=True,
                capture_output=True,
                timeout=15,
            )
            data = yaml.safe_load(proc.stdout)
            if isinstance(data, dict):
                return FactoryConfig.model_validate(data)
        except (subprocess.SubprocessError, ValueError, OSError):
            continue
    return pr_config


def _run_qa_command(
    command: str,
    cwd: Path,
    timeout_sec: int = QA_COMMAND_TIMEOUT_SEC,
) -> tuple[QaTestStatus, str]:
    stripped = command.strip()
    if not stripped:
        return "PENDING", ""
    try:
        proc = subprocess.run(
            ["bash", "-lc", stripped],
            cwd=cwd,
            check=False,
            text=True,
            capture_output=True,
            timeout=timeout_sec,
        )
    except subprocess.TimeoutExpired as exc:
        out = f"{exc.stdout or ''}{exc.stderr or ''}"
        return "FAILED", redact_secret_patterns(out[-8000:])
    combined = f"{proc.stdout or ''}{proc.stderr or ''}"
    redacted = redact_secret_patterns(combined[-8000:])
    if proc.returncode == 0:
        return "PASSED", redacted
    return "FAILED", redacted


def _qa_history(comments: list[dict[str, Any]]) -> tuple[int, int]:
    attempts: list[int] = []
    dispatch_count = 0
    for comment in comments:
        body = str(comment.get("body") or "")
        for match in QA_MARKER_RE.finditer(body):
            attempts.append(int(match.group("attempt")))
        dispatch_count += len(QA_FIX_DISPATCH_RE.findall(body))
    next_attempt = (max(attempts) if attempts else 0) + 1
    return next_attempt, dispatch_count


def _latest_review_verdict(comments: list[dict[str, Any]]) -> str:
    latest = "PENDING"
    for comment in comments:
        body = str(comment.get("body") or "")
        if QA_MARKER_RE.search(body):
            continue
        if (
            "Automated Code Review" in body
            or re.search(r"Verdict:", body, re.IGNORECASE)
            or "AI Code Review" in body
        ):
            latest = extract_review_metrics(body).verdict
    return latest


def _load_plan_json(target_dir: Path, plan_path: str | None) -> str:
    if not plan_path:
        return ""
    json_path = (target_dir / plan_path).with_suffix(".json")
    resolved = json_path.resolve()
    if not resolved.is_relative_to(target_dir.resolve()) or not resolved.is_file():
        return ""
    try:
        raw = resolved.read_text(encoding="utf-8")
        json.loads(raw)
        return raw[:20000]
    except (OSError, ValueError):
        return ""


def _count_tags(text: str, tag: str) -> int:
    return len(re.findall(rf"\[{tag}\]", text, re.IGNORECASE))


def _parse_qa_llm_verdict(text: str) -> tuple[QaVerdict, QaSecurityStatus, int, int]:
    verdict: QaVerdict = "FAILED"
    explicit = re.search(r"Verdict:\**\s*`?(PASSED|FAILED)`?", text, re.IGNORECASE)
    if explicit:
        verdict = "PASSED" if explicit.group(1).upper() == "PASSED" else "FAILED"
    security: QaSecurityStatus = "PASS"
    sec = re.search(r"Security:\**\s*`?(PASS|FLAGGED|PENDING)`?", text, re.IGNORECASE)
    if sec:
        token = sec.group(1).upper()
        if token == "FLAGGED":
            security = "FLAGGED"
        elif token == "PENDING":
            security = "PENDING"
    p0 = _count_tags(text, "P0")
    p1 = _count_tags(text, "P1")
    return verdict, security, p0, p1


def _apply_labels(
    gh: GitHubClient,
    pr_number: int,
    verdict: QaVerdict,
    dry_run: bool,
) -> list[str]:
    applied: list[str] = []
    if dry_run:
        if verdict == "PASSED":
            return [LABEL_READY]
        if verdict == "ESCALATED":
            return [LABEL_ESCALATED]
        if verdict == "FAILED":
            return [LABEL_FAILED]
        return []
    try:
        for name, color, desc in (
            (LABEL_READY, "0e8a16", "QA and review passed; humans merge"),
            (LABEL_FAILED, "d93f0b", "QA failed; auto-fix may run"),
            (LABEL_ESCALATED, "b60205", "QA exhausted auto-fix attempts"),
        ):
            gh.ensure_label(name, color=color, description=desc)
    except Exception as exc:  # noqa: BLE001
        print(f"[qa-test] Warning: ensure_label failed: {exc}")

    def _add(label: str) -> None:
        try:
            gh.add_labels(pr_number, [label])
            applied.append(label)
        except Exception as exc:  # noqa: BLE001
            print(f"[qa-test] Warning: add_labels {label} failed: {exc}")

    def _remove(label: str) -> None:
        try:
            gh.remove_label(pr_number, label)
        except Exception as exc:  # noqa: BLE001
            print(f"[qa-test] Warning: remove_label {label} failed: {exc}")

    if verdict == "PASSED":
        _add(LABEL_READY)
        _remove(LABEL_FAILED)
        _remove(LABEL_ESCALATED)
    elif verdict == "ESCALATED":
        _add(LABEL_ESCALATED)
        _add(LABEL_FAILED)
        _remove(LABEL_READY)
    elif verdict == "FAILED":
        _add(LABEL_FAILED)
        _remove(LABEL_READY)
    return applied


def _default_run_url() -> str:
    server = os.environ.get("GITHUB_SERVER_URL", "https://github.com").rstrip("/")
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    run_id = os.environ.get("GITHUB_RUN_ID", "")
    if repo and run_id:
        return f"{server}/{repo}/actions/runs/{run_id}"
    return server


def run_qa_test(
    target_dir: Path,
    factory_dir: Path,
    pr_number: int,
    pr_body: str = "",
    run_url: str = "",
    model_override: str | None = None,
    head_ref: str = "",
    gh_run_id: str | None = None,
    requirement_id: str | None = None,
    github_client: GitHubClient | None = None,
    llm_client: LLMClient | None = None,
    dry_run: bool = False,
    base_ref: str | None = None,
    telemetry_holder: list[StageTelemetry] | None = None,
    command_runner: Any = None,
) -> QaTestResult:
    """Execute the native QA stage for ``pr_number``."""
    target_path = Path(target_dir).resolve()
    factory_path = Path(factory_dir).resolve()
    pr_config = load_config(target_path)
    config = _load_trusted_config(target_path, pr_config, base_ref)
    qa_cfg: QaConfig = config.qa
    gh = github_client or GitHubClient()
    llm = llm_client or LLMClient()
    telemetry = build_stage_telemetry("qa_test", [], wall_clock_ms=0, status_override="success")

    if not qa_cfg.enabled:
        print("::notice::QA skipped because qa.enabled is false")
        result = QaTestResult(
            pr_number=pr_number,
            verdict="PENDING",
            attempt=0,
            max_fix_attempts=qa_cfg.max_fix_attempts,
            test_status="PENDING",
            security_status="PENDING",
            p0_count=0,
            p1_count=0,
            comment_body="",
            comment_url=None,
            dispatched_fix=False,
            skipped=True,
            stage_telemetry=telemetry,
        )
        if telemetry_holder is not None:
            telemetry_holder.append(telemetry)
        return result

    comments: list[dict[str, Any]] = []
    try:
        comments = gh.list_pr_comments(pr_number)
    except Exception as exc:  # noqa: BLE001
        print(f"[qa-test] Warning: list_pr_comments failed: {exc}")

    attempt, prior_dispatches = _qa_history(comments)
    review_verdict = _latest_review_verdict(comments)
    max_fixes = qa_cfg.max_fix_attempts

    pr_meta: dict[str, Any] = {}
    try:
        pr_meta = gh.get_pull_request(pr_number)
    except Exception as exc:  # noqa: BLE001
        print(f"[qa-test] Warning: get_pull_request failed: {exc}")
    if not pr_body:
        pr_body = str(pr_meta.get("body") or "")
    resolved_base = base_ref or str(pr_meta.get("base", {}).get("ref") or "")
    if not head_ref:
        head_ref = str(pr_meta.get("head", {}).get("ref") or "")

    command = (qa_cfg.command or config.test_command or "").strip()
    if command_runner is not None:
        test_status, test_output = command_runner(command, target_path, QA_COMMAND_TIMEOUT_SEC)
    else:
        test_status, test_output = _run_qa_command(command, target_path)

    diff_text = ""
    try:
        diff_text = gh.get_pr_diff(pr_number)
    except Exception as exc:  # noqa: BLE001
        print(f"[qa-test] Warning: get_pr_diff failed: {exc}")

    truncated = len(diff_text) > MAX_DIFF_CHARS
    security_findings = scan_qa_security(diff_text)
    security_status: QaSecurityStatus = "FLAGGED" if security_findings else "PASS"
    security_p0 = len(security_findings)

    plan_path, plan_context = extract_plan_reference(
        pr_body=pr_body,
        target_dir=target_path,
        plan_dir=config.plan_dir,
    )
    plan_json = _load_plan_json(target_path, plan_path)

    bundle = load_prompts(factory_path, config.archetype, "qa")
    system_prompt = bundle.stage_prompt or _DEFAULT_QA_SYSTEM
    if bundle.archetype_skill:
        system_prompt = (
            f"{system_prompt}\n\n### Archetype Guidelines ({config.archetype})\n"
            f"{bundle.archetype_skill}"
        )

    cleaned_diff = strip_lockfile_diffs(diff_text)
    diff_for_llm = truncate_diff(cleaned_diff or "(empty diff)")
    user_prompt = (
        f"{plan_context}\n\n"
        f"{plan_json and ('### Plan JSON\n' + plan_json + chr(10)) or ''}"
        f"### Test status\n`{test_status}`\n\n"
        f"### Test output\n```\n{test_output or '(no output)'}\n```\n\n"
        f"### Pull Request Diff\n```diff\n{diff_for_llm}\n```\n"
    )

    review_text: str | None = None
    model_used: str | None = None
    route_name: str | None = None
    llm_verdict: QaVerdict = "PENDING"
    llm_security: QaSecurityStatus = security_status
    llm_p0 = 0
    llm_p1 = 0

    try:
        from factory_engine.llm.stage_orchestrator import run_configured_llm_stage

        staged = run_configured_llm_stage(
            config=config,
            stage="qa",
            llm=llm,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            telemetry_stage_name="qa_test",
            model_override=model_override or None,
        )
        if staged is not None:
            review_text = staged.text
            model_used = staged.model
            route_name = staged.route_name
            telemetry = staged.stage_telemetry
        else:
            response = llm.generate(
                profile="qa",
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                model_override=model_override or None,
            )
            review_text = response.text
            model_used = response.model
            route_name = response.route_name
            telemetry = llm.build_stage_telemetry("qa_test")
        if review_text:
            llm_verdict, llm_security, llm_p0, llm_p1 = _parse_qa_llm_verdict(review_text)
    except LLMError as exc:
        telemetry = llm.build_stage_telemetry("qa_test", status_override="failed")
        print(f"[qa-test] LLM waterfall failed; fail-closed: {exc}")
        llm_verdict = "PENDING"

    if telemetry_holder is not None:
        telemetry_holder.append(telemetry)

    p0_count = llm_p0 + security_p0
    p1_count = llm_p1
    if security_findings:
        security_status = "FLAGGED"
    elif llm_security == "FLAGGED":
        security_status = "FLAGGED"

    verdict: QaVerdict = llm_verdict
    if test_status == "FAILED":
        verdict = "FAILED"
    if test_status == "PENDING":
        if verdict == "PASSED":
            verdict = "PENDING"
    if truncated and verdict == "PASSED":
        verdict = "PENDING"
    if p0_count > 0 or p1_count > 0 or security_status == "FLAGGED":
        if verdict == "PASSED":
            verdict = "FAILED"
    if review_verdict != "APPROVED" and verdict == "PASSED":
        verdict = "PENDING"
    if not review_text and verdict == "PASSED":
        verdict = "PENDING"

    dispatched_fix = False
    dispatch_marker = ""
    escalate_note = ""
    if verdict == "FAILED" and prior_dispatches >= max_fixes:
        verdict = "ESCALATED"
        owner = gh.repo.split("/", 1)[0] if "/" in gh.repo else "owner"
        author = str((pr_meta.get("user") or {}).get("login") or "author")
        escalate_note = (
            f"\n\nQA auto-fix exhausted ({prior_dispatches}/{max_fixes} `code-fix.yml` "
            f"dispatches). Tagging @{owner} @{author} for human review.\n"
        )
    elif verdict == "FAILED" and prior_dispatches < max_fixes:
        fix_n = prior_dispatches + 1
        dispatch_marker = f"<!-- agent-factory:qa-fix-dispatch attempt={fix_n}/{max_fixes} -->\n"
        if not dry_run:
            feedback = redact_qa_text(
                "QA FAILED. Failing tests / repro / security findings:\n\n"
                f"Test status: {test_status}\n\n{test_output}\n\n"
                f"{format_qa_security_block(security_findings)}\n\n"
                f"{review_text or ''}\n"
            )[:8000]
            try:
                gh.dispatch_workflow(
                    CODE_FIX_WORKFLOW,
                    inputs={
                        "pr_number": str(pr_number),
                        "comment_body": feedback,
                        "cursor_model": os.environ.get("CURSOR_MODEL", ""),
                    },
                    ref=resolved_base or "main",
                )
                dispatched_fix = True
            except Exception as exc:  # noqa: BLE001
                print(f"[qa-test] Warning: dispatch_workflow failed: {exc}")
        else:
            dispatched_fix = True

    marker = f"<!-- agent-factory:qa attempt={attempt} verdict={verdict} -->"
    effective_run_url = run_url or _default_run_url()
    security_block = format_qa_security_block(security_findings)
    llm_section = redact_qa_text(review_text.strip()) if review_text else (
        "> Automated QA LLM output was unavailable; verdict is fail-closed.\n"
    )
    comment_body = redact_qa_text(
        f"{marker}\n"
        f"{dispatch_marker}"
        "## QA Report\n"
        f"- **Attempt:** `{attempt}` (fix cap `{max_fixes}`)\n"
        f"- **Verdict:** `{verdict}`\n"
        f"- **Security:** `{security_status}`\n"
        f"- **Tests:** `{test_status}`\n"
        f"- **Latest review:** `{review_verdict}`\n"
        f"- **P0 / P1:** `{p0_count}` / `{p1_count}`\n\n"
        f"{security_block + chr(10) + chr(10) if security_block else ''}"
        f"{llm_section}\n"
        f"{escalate_note}"
        f"---\n"
        f"*Model: `{model_used}` · Route: `{route_name}` · "
        f"[Workflow Run]({effective_run_url})*\n"
    )

    labels = _apply_labels(gh, pr_number, verdict, dry_run=dry_run)
    comment_url: str | None = None
    if not dry_run and not qa_cfg.enabled:
        comment_url = None
    elif not dry_run:
        try:
            created = gh.comment_on_pr(pr_number, comment_body)
            comment_url = created.get("html_url")
        except Exception as exc:  # noqa: BLE001
            print(f"[qa-test] Warning: comment_on_pr failed: {exc}")
        _send_qa_callback(
            gh=gh,
            pr_number=pr_number,
            run_url=effective_run_url,
            attempt=attempt,
            test_status=test_status,
            security_status=security_status,
            verdict=verdict,
            p0_count=p0_count,
            p1_count=p1_count,
            model_used=model_used,
            comment_url=comment_url,
            head_ref=head_ref,
            gh_run_id=gh_run_id,
            requirement_id=requirement_id,
        )

    return QaTestResult(
        pr_number=pr_number,
        verdict=verdict,
        attempt=attempt,
        max_fix_attempts=max_fixes,
        test_status=test_status,
        security_status=security_status,
        p0_count=p0_count,
        p1_count=p1_count,
        comment_body=comment_body,
        comment_url=comment_url,
        dispatched_fix=dispatched_fix,
        skipped=False,
        model_used=model_used,
        route_name=route_name,
        labels_applied=labels,
        stage_telemetry=telemetry,
    )


def _send_qa_callback(
    *,
    gh: GitHubClient,
    pr_number: int,
    run_url: str,
    attempt: int,
    test_status: QaTestStatus,
    security_status: QaSecurityStatus,
    verdict: QaVerdict,
    p0_count: int,
    p1_count: int,
    model_used: str | None,
    comment_url: str | None,
    head_ref: str,
    gh_run_id: str | None,
    requirement_id: str | None,
) -> None:
    if "/" not in gh.repo:
        return
    from factory_engine.stages.planner_revise import extract_slug_from_plan_id

    owner, repo_name = gh.repo.split("/", 1)
    raw_tail = head_ref.split("/", 1)[-1]
    slug = extract_slug_from_plan_id(raw_tail) if raw_tail else f"pr-{pr_number}"
    run_id = (gh_run_id or "").strip()
    if not run_id:
        return
    payload = {
        "repoOwner": owner,
        "repoName": repo_name,
        "slug": slug[:40],
        "requirementId": (requirement_id or "").strip() or None,
        "prNumber": pr_number,
        "ghRunId": run_id,
        "ghRunUrl": run_url or None,
        "attempt": attempt,
        "testStatus": test_status,
        "securityStatus": security_status,
        "verdict": verdict,
        "p0Count": p0_count,
        "p1Count": p1_count,
        "commentUrl": comment_url,
        "modelUsed": model_used,
    }
    body = {k: v for k, v in payload.items() if v is not None}
    try:
        post_qa_complete(body)
    except Exception as exc:  # noqa: BLE001
        print(f"[qa-test] Warning: qa-complete callback failed: {exc}")
