"""Shared helpers for redacted CLI failure output."""

from __future__ import annotations


def tail_snippet(text: str, *, max_len: int = 300) -> str:
    """Return the last ``max_len`` characters of scrubbed CLI output (not the head)."""
    if max_len <= 0:
        return ""
    stripped = text.strip()
    if len(stripped) <= max_len:
        return stripped
    return stripped[-max_len:]