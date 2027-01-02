"""Shared pytest fixtures for engine unit tests."""

from __future__ import annotations

from typing import Any

import pytest


def factory_bot_comment(body: str) -> dict[str, Any]:
    """PR issue comment as posted by GitHub Actions in production."""
    return {"body": body, "user": {"login": "github-actions[bot]", "type": "Bot"}}


@pytest.fixture
def default_task_context(tmp_path: Any) -> dict[str, Any]:
    """Minimal task_context for coder provider tests."""
    target = tmp_path / "target"
    target.mkdir(parents=True, exist_ok=True)
    return {
        "prompt": "implement feature",
        "target_dir": str(target),
        "repo": "o/r",
        "github_token": "ghp_test",
        "protected_paths": [],
        "mode": "feature",
        "base_branch": "main",
        "merge_commit_sha": "abc123",
        "plan_id": "plan-fixture",
    }