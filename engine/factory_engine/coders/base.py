"""Shared coder provider protocol and result types."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable


class CoderError(RuntimeError):
    """Non-fallback coder failure (e.g. protected-path violation)."""


@dataclass(frozen=True)
class CoderResult:
    """Outcome of a successful coder provider dispatch."""

    provider: str
    agent_id: str | None = None
    run_id: str | None = None
    tracking_url: str | None = None
    branch_name: str | None = None


@runtime_checkable
class CoderProvider(Protocol):
    """Protocol for pluggable feature-implementation backends."""

    name: str

    def dispatch(self, task_context: dict[str, Any]) -> CoderResult:
        """Launch implementation work and return normalized metadata."""
        ...