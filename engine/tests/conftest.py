"""Shared pytest fixtures for engine unit tests."""

from __future__ import annotations

from typing import Any

import pytest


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