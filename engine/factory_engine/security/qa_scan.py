"""Deterministic QA security scan on unified diffs (added lines only)."""

from __future__ import annotations

import re
from dataclasses import dataclass

from factory_engine.security.secret_scan import (
    SecretFinding,
    redact_secret_patterns,
    scan_added_diff_lines,
)

_DIFF_GIT_HEADER_RE = re.compile(
    r'^diff --git (?:"a/(.+?)"|a/(\S+)) (?:"b/(.+?)"|b/(\S+))\s*$'
)
_HUNK_HEADER_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")


def _normalize_diff_path(raw_path: str) -> str:
    return raw_path.replace("\\", "/").removeprefix("./")

_NEXT_PUBLIC_SECRET_RE = re.compile(
    r"""NEXT_PUBLIC_([A-Z0-9_]*(?:SECRET|TOKEN|API_KEY|PASSWORD|PRIVATE|KEY)[A-Z0-9_]*)"""
    r"""\s*[:=]\s*(?:['"]([^'"]+)['"]|([^\s,;]+))""",
    re.IGNORECASE,
)

_EVAL_RE = re.compile(r"\beval\s*\(")
_EXEC_RE = re.compile(r"(?:^|[^.\w])exec\s*\(")
_OS_SYSTEM_RE = re.compile(r"\bos\.system\s*\(")
_SUBPROCESS_SHELL_RE = re.compile(
    r"subprocess\.(?:run|Popen|call|check_call|check_output)\s*\([^)]*shell\s*=\s*True",
    re.IGNORECASE | re.DOTALL,
)
_INTERPOLATED_RE = re.compile(r"""(?:f["']|["'].*\+|%\s*\(|\.format\s*\()""")
_SQL_INTERP_RE = re.compile(
    r"""(?:execute|query|raw)\s*\(\s*(?:f["']|["'][^"']*(?:SELECT|INSERT|UPDATE|DELETE).*(?:\+|%|{))""",
    re.IGNORECASE,
)
_WEBHOOK_PATH_RE = re.compile(r"(?:^|/)(?:api/)?webhooks/.+", re.IGNORECASE)
_AUTH_PRIMITIVE_RE = re.compile(
    r"timingSafeEqual|verifyGitHubWebhookSignature|safeEqual",
)
_REQUEST_PARSE_RE = re.compile(r"request\.(?:json|text|formData|body)|JSON\.parse", re.IGNORECASE)


@dataclass(frozen=True)
class QaSecurityFinding:
    """A P0 security finding without storing raw secret material."""

    path: str
    line_number: int | None
    pattern_name: str
    detail: str


def _secret_like_assignment(value: str) -> bool:
    stripped = value.strip().strip("'\"")
    if not stripped:
        return False
    lower = stripped.lower()
    placeholders = ("redacted", "placeholder", "example", "changeme", "replace_me")
    if any(marker in lower for marker in placeholders):
        return False
    return len(stripped) >= 8


def scan_qa_security(diff_text: str) -> list[QaSecurityFinding]:
    """Scan added diff lines for secrets, NEXT_PUBLIC leaks, and unsafe patterns."""
    findings: list[QaSecurityFinding] = []
    for secret in scan_added_diff_lines(diff_text):
        findings.append(
            QaSecurityFinding(
                path=secret.path,
                line_number=secret.line_number,
                pattern_name=secret.pattern_name,
                detail=f"prefix `{secret.masked_prefix}`",
            )
        )

    if not diff_text:
        return findings

    current_paths: list[str] = []
    current_line: int | None = None
    webhook_added_auth = False
    webhook_added_parse = False
    webhook_paths: list[str] = []

    for line in diff_text.splitlines():
        header_match = _DIFF_GIT_HEADER_RE.match(line)
        if header_match:
            if webhook_paths and webhook_added_parse and not webhook_added_auth:
                for path in webhook_paths:
                    findings.append(
                        QaSecurityFinding(
                            path=path,
                            line_number=None,
                            pattern_name="webhook_auth_missing",
                            detail=(
                                "public webhook handler parses a request without "
                                "`timingSafeEqual` / `verifyGitHubWebhookSignature` / `safeEqual`"
                            ),
                        )
                    )
            src = header_match.group(1) or header_match.group(2) or ""
            dst = header_match.group(3) or header_match.group(4) or ""
            current_paths = []
            for raw in (src, dst):
                norm = _normalize_diff_path(raw)
                if norm and norm not in current_paths:
                    current_paths.append(norm)
            current_line = None
            webhook_paths = [p for p in current_paths if _WEBHOOK_PATH_RE.search(p)]
            webhook_added_auth = False
            webhook_added_parse = False
            continue

        hunk_match = _HUNK_HEADER_RE.match(line)
        if hunk_match:
            current_line = int(hunk_match.group(1))
            continue

        if not line.startswith("+") or line.startswith("+++"):
            if line.startswith(" ") and current_line is not None:
                current_line += 1
            continue

        if not current_paths:
            continue

        content = line[1:]
        path = current_paths[-1]
        if _AUTH_PRIMITIVE_RE.search(content):
            webhook_added_auth = True
        if _REQUEST_PARSE_RE.search(content):
            webhook_added_parse = True

        np_match = _NEXT_PUBLIC_SECRET_RE.search(content)
        if np_match:
            assigned = np_match.group(2) or np_match.group(3) or ""
            if _secret_like_assignment(assigned):
                findings.append(
                    QaSecurityFinding(
                        path=path,
                        line_number=current_line,
                        pattern_name="next_public_secret",
                        detail="[REDACTED:next_public_secret]",
                    )
                )

        for regex, name, detail in (
            (_EVAL_RE, "eval_call", "`eval(` on added code"),
            (_EXEC_RE, "exec_call", "`exec(` on added code"),
            (_OS_SYSTEM_RE, "os_system", "`os.system(` on added code"),
        ):
            if regex.search(content):
                findings.append(
                    QaSecurityFinding(
                        path=path,
                        line_number=current_line,
                        pattern_name=name,
                        detail=detail,
                    )
                )

        if _SUBPROCESS_SHELL_RE.search(content) and _INTERPOLATED_RE.search(content):
            findings.append(
                QaSecurityFinding(
                    path=path,
                    line_number=current_line,
                    pattern_name="subprocess_shell_true",
                    detail="`subprocess` with `shell=True` and interpolated input",
                )
            )

        if _SQL_INTERP_RE.search(content):
            findings.append(
                QaSecurityFinding(
                    path=path,
                    line_number=current_line,
                    pattern_name="sql_interpolation",
                    detail="SQL string interpolation",
                )
            )

        if current_line is not None:
            current_line += 1

    if webhook_paths and webhook_added_parse and not webhook_added_auth:
        for path in webhook_paths:
            findings.append(
                QaSecurityFinding(
                    path=path,
                    line_number=None,
                    pattern_name="webhook_auth_missing",
                    detail=(
                        "public webhook handler parses a request without "
                        "`timingSafeEqual` / `verifyGitHubWebhookSignature` / `safeEqual`"
                    ),
                )
            )

    return findings


def format_qa_security_block(findings: list[QaSecurityFinding]) -> str:
    """Markdown block for QA security findings (never echoes raw secrets)."""
    if not findings:
        return ""
    lines = ["### Security Findings ([P0])"]
    for finding in findings:
        line_no = str(finding.line_number) if finding.line_number is not None else "unknown"
        lines.append(
            f"- `[P0]` `{finding.path}` (line {line_no}): "
            f"`{finding.pattern_name}` — {finding.detail}"
        )
    return "\n".join(lines)


def redact_qa_text(text: str) -> str:
    """Redact secret patterns from QA comments and logs."""
    return redact_secret_patterns(text)


__all__ = [
    "QaSecurityFinding",
    "SecretFinding",
    "format_qa_security_block",
    "redact_qa_text",
    "scan_qa_security",
]
