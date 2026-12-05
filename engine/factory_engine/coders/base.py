"""Shared coder provider protocol and result types."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable


class CoderError(RuntimeError):
    """Non-fallback coder failure (e.g. protected-path violation)."""


class CoderFallbackError(RuntimeError):
    """Provider could not complete; safe to try the next provider in the chain."""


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
    """Protocol for pluggable feature-implementation backends.

    Optional attributes (read via ``getattr`` in the router; not required on stubs):

    - ``model``: per-route model override set at construction.
    - ``route_timeout_sec``: optional per-route subprocess/HTTP config timeout.
    - ``prompt_style``: ``"cloud_agent"`` (default) or ``"local_cli"``.
    - ``accepts_default_model``: when True, inherits stage-level default model (Cursor).
    - ``skip_reason(task_context) -> str | None``: when set, provider is skipped.
    """

    name: str

    def dispatch(self, task_context: dict[str, Any]) -> CoderResult:
        """Launch implementation work and return normalized metadata."""
        ...