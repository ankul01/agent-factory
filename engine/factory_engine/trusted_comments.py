"""Identify PR comments from Factory automation (ignore arbitrary user text)."""

from __future__ import annotations

from typing import Any

_TRUSTED_LOGINS = frozenset(
    {
        "github-actions[bot]",
        "cursor[bot]",
    }
)


def is_trusted_factory_comment(comment: dict[str, Any]) -> bool:
    """True for GitHub Actions bot posts and other trusted Factory automation users."""
    user = comment.get("user")
    if not isinstance(user, dict):
        return False
    login = str(user.get("login") or "").strip()
    if login in _TRUSTED_LOGINS:
        return True
    if str(user.get("type") or "").strip().lower() == "bot" and login.endswith("[bot]"):
        return "factory" in (str(comment.get("body") or "").lower())
    return False