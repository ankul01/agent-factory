"""Deterministic secret pattern scanning on unified git diffs (added lines only)."""

from __future__ import annotations

import re
from dataclasses import dataclass

_DIFF_GIT_HEADER_RE = re.compile(
    r'^diff --git (?:"a/(.+?)"|a/(\S+)) (?:"b/(.+?)"|b/(\S+))\s*$'
)
_HUNK_HEADER_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")

_PLACEHOLDER_MARKERS_RE = re.compile(
    r"REDACTED|example|test_key|placeholder|changeme",
    re.IGNORECASE,
)

_PATTERN_SPECS: list[tuple[str, re.Pattern[str]]] = [
    (
        "github_pat",
        re.compile(r"(?<![A-Za-z0-9_])ghp_[A-Za-z0-9]{36}(?![A-Za-z0-9])"),
    ),
    (
        "github_fine_grained_pat",
        re.compile(r"(?<![A-Za-z0-9_])github_pat_[A-Za-z0-9_]{20,}"),
    ),
    (
        "anthropic_api_key",
        re.compile(r"(?<![A-Za-z0-9_-])sk-ant-[A-Za-z0-9_-]{20,}"),
    ),
    (
        "openai_api_key",
        re.compile(r"(?<![A-Za-z0-9_-])sk-(?!ant-)[A-Za-z0-9_-]{20,}"),
    ),
    (
        "cursor_api_key",
        re.compile(r"(?<![A-Za-z0-9_])crsr_[A-Za-z0-9]{20,}"),
    ),
    (
        "cursor_api_key",
        re.compile(r"(?<![A-Za-z0-9_])key_[0-9a-fA-F]{64}(?![0-9a-fA-F])"),
    ),
    (
        "aws_access_key_id",
        re.compile(r"(?<![A-Za-z0-9_])AKIA[0-9A-Z]{16}(?![0-9A-Z])"),
    ),
    (
        "google_api_key",
        re.compile(r"(?<![A-Za-z0-9_])AIza[0-9A-Za-z_-]{35}(?![A-Za-z0-9_-])"),
    ),
    (
        "groq_api_key",
        re.compile(r"(?<![A-Za-z0-9_])gsk_[0-9A-Za-z]{40,}"),
    ),
    (
        "nvidia_api_key",
        re.compile(r"(?<![A-Za-z0-9_-])nvapi-[0-9A-Za-z_-]{20,}"),
    ),
    (
        "private_key_header",
        re.compile(
            r"-----BEGIN(?: [A-Z0-9]+)? PRIVATE KEY-----",
            re.IGNORECASE,
        ),
    ),
    (
        "postgres_url_with_password",
        re.compile(
            r"postgres(?:ql)?://[^\s:@/]+:[^\s@]+@[A-Za-z0-9\[][A-Za-z0-9._:\-\]]*",
            re.IGNORECASE,
        ),
    ),
    (
        "http_authorization_header",
        re.compile(
            r"(?i)(authorization\s*:\s*(?:bearer|basic|token)\s+\S+"
            r"|(?:authorization|bearer|x-access-token)[:\s]+\S+)"
        ),
    ),
]


@dataclass(frozen=True)
class SecretFinding:
    """A high-confidence secret match on an added diff line (no raw secret stored)."""

    path: str
    line_number: int | None
    pattern_name: str
    masked_prefix: str


def _normalize_diff_path(raw_path: str) -> str:
    return raw_path.replace("\\", "/").removeprefix("./")


def _path_allows_placeholder_suppression(path: str) -> bool:
    norm = _normalize_diff_path(path)
    base = norm.rsplit("/", 1)[-1]
    if base == ".env.example":
        return True
    return norm.startswith("tests/") or "/tests/" in f"/{norm}"


def _line_has_placeholder_marker(line: str) -> bool:
    return _PLACEHOLDER_MARKERS_RE.search(line) is not None


def _mask_match(pattern_name: str, match: re.Match[str]) -> str:
    text = match.group(0)
    if pattern_name == "private_key_header":
        return "-----BEGIN … PRIVATE KEY-----"
    if pattern_name == "postgres_url_with_password":
        scheme = text.split(":", 1)[0].lower()
        if scheme.startswith("postgresql"):
            return "postgresql://…"
        return "postgres://…"
    prefix = text[:4]
    return f"{prefix}…"


def _findings_on_line(
    path: str,
    line_number: int | None,
    line: str,
) -> list[SecretFinding]:
    suppress = _path_allows_placeholder_suppression(path) and _line_has_placeholder_marker(line)
    if suppress:
        return []

    findings: list[SecretFinding] = []
    seen_names: set[str] = set()
    for pattern_name, regex in _PATTERN_SPECS:
        if pattern_name in seen_names:
            continue
        match = regex.search(line)
        if not match:
            continue
        seen_names.add(pattern_name)
        findings.append(
            SecretFinding(
                path=path,
                line_number=line_number,
                pattern_name=pattern_name,
                masked_prefix=_mask_match(pattern_name, match),
            )
        )
    return findings


def scan_added_diff_lines(diff_text: str) -> list[SecretFinding]:
    """Scan added (`+`) diff lines for high-confidence credential patterns."""
    if not diff_text:
        return []

    current_path = ""
    current_line: int | None = None
    all_findings: list[SecretFinding] = []

    for line in diff_text.splitlines():
        header_match = _DIFF_GIT_HEADER_RE.match(line)
        if header_match:
            dst = header_match.group(3) or header_match.group(4) or ""
            src = header_match.group(1) or header_match.group(2) or ""
            current_path = _normalize_diff_path(dst or src)
            current_line = None
            continue

        hunk_match = _HUNK_HEADER_RE.match(line)
        if hunk_match:
            current_line = int(hunk_match.group(1))
            continue

        if not line.startswith("+") or line.startswith("+++"):
            if line.startswith(" ") and current_line is not None:
                current_line += 1
            continue

        if not current_path:
            continue

        content = line[1:]
        all_findings.extend(_findings_on_line(current_path, current_line, content))
        if current_line is not None:
            current_line += 1

    return all_findings


def redact_secret_patterns(text: str) -> str:
    """Replace high-confidence secret patterns with ``[REDACTED:<pattern_name>]``."""
    if not text:
        return text

    redacted = text
    for pattern_name, regex in _PATTERN_SPECS:
        redacted = regex.sub(f"[REDACTED:{pattern_name}]", redacted)
    return redacted


def format_secret_findings_block(findings: list[SecretFinding]) -> str:
    """Markdown block listing secret findings without echoing raw matches."""
    if not findings:
        return ""
    lines = ["### Secret Leak ([P0] — Remove Before Merge)"]
    for finding in findings:
        line_no = str(finding.line_number) if finding.line_number is not None else "unknown"
        lines.append(
            f"- `[P0]` `{finding.path}` (line {line_no}): "
            f"`{finding.pattern_name}` — prefix `{finding.masked_prefix}`"
        )
    return "\n".join(lines)