"""Resolve Cursor Cloud Agents v1 API model objects from stage YAML."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

_EFFORT_LEVELS = frozenset({"low", "medium", "high", "xhigh"})
_CONTEXT_LEVELS = frozenset({"256k", "500k"})

# grok-4.6-{effort} or grok-4.7-{reasoning_effort|context}
_GROK_SHORTHAND = re.compile(
    r"^(grok-4\.6|grok-4\.7)-(?P<suffix>low|medium|high|xhigh|256k|500k)$"
)


@dataclass(frozen=True)
class CursorModelParam:
    """One Cursor model tuning parameter (e.g. effort, reasoning_effort)."""

    id: str
    value: str


@dataclass(frozen=True)
class CursorModelSpec:
    """Resolved Cursor Cloud Agents model id and optional params."""

    id: str
    params: tuple[CursorModelParam, ...] = ()

    def to_api_payload(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"id": self.id}
        if self.params:
            payload["params"] = [{"id": p.id, "value": p.value} for p in self.params]
        return payload

    def display_name(self) -> str:
        """Compact label for callbacks, logs, and CLI ``--model`` (when applicable)."""
        if not self.params:
            return self.id
        if self.id == "grok-4.6" and len(self.params) == 1 and self.params[0].id == "effort":
            return f"grok-4.6-{self.params[0].value}"
        if self.id == "grok-4.7" and len(self.params) == 1:
            p = self.params[0]
            if p.id == "context" and p.value in _CONTEXT_LEVELS:
                return f"grok-4.7-{p.value}"
            if p.id == "reasoning_effort" and p.value in _EFFORT_LEVELS:
                return f"grok-4.7-{p.value}"
        if len(self.params) > 1:
            return f"{self.id}({','.join(f'{p.id}={p.value}' for p in self.params)})"
        if len(self.params) == 1:
            p = self.params[0]
            if p.id in ("effort", "reasoning_effort", "context", "fast"):
                return f"{self.id}-{p.value}"
        return self.id


def _coerce_params(
    model_params: Sequence[Mapping[str, Any]] | None,
) -> tuple[CursorModelParam, ...]:
    if not model_params:
        return ()
    out: list[CursorModelParam] = []
    for entry in model_params:
        if not isinstance(entry, Mapping):
            continue
        param_id = str(entry.get("id") or "").strip()
        value = str(entry.get("value") or "").strip()
        if param_id and value:
            out.append(CursorModelParam(id=param_id, value=value))
    return tuple(out)


def _parse_grok_shorthand(model: str) -> CursorModelSpec | None:
    match = _GROK_SHORTHAND.match(model)
    if not match:
        return None
    base = match.group(1)
    suffix = match.group("suffix")
    if base == "grok-4.6" and suffix in _EFFORT_LEVELS:
        return CursorModelSpec("grok-4.6", (CursorModelParam("effort", suffix),))
    if base == "grok-4.7":
        if suffix in _EFFORT_LEVELS:
            return CursorModelSpec(
                "grok-4.7",
                (CursorModelParam("reasoning_effort", suffix),),
            )
        if suffix in _CONTEXT_LEVELS:
            return CursorModelSpec(
                "grok-4.7",
                (CursorModelParam("context", suffix),),
            )
    return None


def parse_cursor_model(
    model: str | None,
    model_params: Sequence[Mapping[str, Any]] | None = None,
) -> CursorModelSpec | None:
    """
    Build a ``CursorModelSpec`` from YAML ``model`` and optional ``model_params``.

    Shorthand ``grok-4.6-medium`` / ``grok-4.7-medium`` is expanded for the v1 API.
    When ``model_params`` is non-empty, it takes precedence over shorthand suffixes.
    """
    if model is None or not str(model).strip():
        return None
    trimmed = str(model).strip()
    explicit = _coerce_params(model_params)
    shorthand = _parse_grok_shorthand(trimmed)
    base_id = shorthand.id if shorthand is not None else trimmed
    if explicit:
        return CursorModelSpec(base_id, explicit)
    if shorthand is not None:
        return shorthand
    return CursorModelSpec(trimmed)


def cursor_model_for_cli(
    model: str | None,
    model_params: Sequence[Mapping[str, Any]] | None = None,
) -> str | None:
    """Model string for ``agent --model`` (never emits ``id(k=v,...)`` syntax)."""
    if model is None or not str(model).strip():
        return None
    trimmed = str(model).strip()
    explicit = _coerce_params(model_params)
    if not explicit:
        return trimmed
    spec = parse_cursor_model(trimmed, model_params)
    if spec is None:
        return trimmed
    has_fast_false = any(p.id == "fast" and p.value == "false" for p in spec.params)
    display = spec.display_name()
    if "(" in display or has_fast_false or len(spec.params) > 1:
        return spec.id
    return display