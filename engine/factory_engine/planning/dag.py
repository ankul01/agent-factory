"""Multi-task plan DAG schema, topological validation, and manifest extraction."""

from __future__ import annotations

import json
import re
from collections import deque
from typing import Literal

from pydantic import BaseModel, Field, model_validator

TaskType = Literal["ui", "api", "db", "engine", "infra", "general"]

_PLAN_MANIFEST_BLOCK_RE = re.compile(
    r"```json\s+plan-manifest\s*\r?\n(.*?)\r?\n```",
    re.DOTALL | re.IGNORECASE,
)


def _normalize_owned_prefix(raw_path: str) -> tuple[str, list[str]]:
    """Normalize an owned path or glob prefix into `(clean_str, segments)`."""
    cleaned = raw_path.strip().replace("\\", "/").removeprefix("./").rstrip("/")
    while cleaned.endswith("/**") or cleaned.endswith("/*"):
        cleaned = cleaned.rsplit("/", 1)[0]
    cleaned = cleaned.rstrip("/")
    segments = [seg for seg in cleaned.split("/") if seg]
    return cleaned, segments


class PlanTask(BaseModel):
    """Single atomic implementation task within a multi-task plan DAG."""

    id: str
    title: str
    type: TaskType = "general"
    description: str
    depends_on: list[str] = Field(default_factory=list)
    owned_paths: list[str] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    acceptance_criteria: list[str] = Field(default_factory=list)


class PlanManifest(BaseModel):
    """Validated DAG manifest for multi-task plan execution."""

    plan_id: str
    slug: str
    requirement: str
    tasks: list[PlanTask]

    @model_validator(mode="after")
    def _validate_dag(self) -> PlanManifest:
        seen_ids: set[str] = set()
        for task in self.tasks:
            if not task.id.strip():
                raise ValueError("Task id must not be empty.")
            if task.id in seen_ids:
                raise ValueError(f"Duplicate task id: {task.id!r}")
            seen_ids.add(task.id)

        for task in self.tasks:
            for dep_id in task.depends_on:
                if dep_id not in seen_ids:
                    raise ValueError(
                        f"Task {task.id!r} depends on unknown task id {dep_id!r}."
                    )
                if dep_id == task.id:
                    raise ValueError(f"Task {task.id!r} cannot depend on itself.")

        # Kahn's topological sort for deterministic cycle detection
        in_degree: dict[str, int] = {task.id: 0 for task in self.tasks}
        dependents: dict[str, list[str]] = {task.id: [] for task in self.tasks}
        for task in self.tasks:
            unique_deps = dict.fromkeys(task.depends_on)
            in_degree[task.id] = len(unique_deps)
            for dep_id in unique_deps:
                dependents[dep_id].append(task.id)

        queue: deque[str] = deque(
            task_id for task_id, degree in in_degree.items() if degree == 0
        )
        visited_count = 0
        while queue:
            current = queue.popleft()
            visited_count += 1
            for nxt in dependents[current]:
                in_degree[nxt] -= 1
                if in_degree[nxt] == 0:
                    queue.append(nxt)

        if visited_count != len(self.tasks):
            cycle_nodes = sorted(
                task_id for task_id, degree in in_degree.items() if degree > 0
            )
            raise ValueError(
                f"Cycle detected in plan task dependencies: {', '.join(cycle_nodes)}"
            )

        return self

    def ready_tasks(self, completed_ids: set[str] | None = None) -> list[PlanTask]:
        """Return tasks whose dependencies are all in `completed_ids` (default: Wave 1)."""
        done = completed_ids or set()
        return [
            task
            for task in self.tasks
            if task.id not in done and all(dep in done for dep in task.depends_on)
        ]

    @staticmethod
    def find_overlapping_paths(tasks: list[PlanTask]) -> list[tuple[str, str, str]]:
        """Detect pairs of tasks claiming the same or overlapping `owned_paths` prefix."""
        overlaps: list[tuple[str, str, str]] = []
        seen_pairs: set[tuple[str, str, str]] = set()

        for idx, task_a in enumerate(tasks):
            for task_b in tasks[idx + 1 :]:
                for raw_a in task_a.owned_paths:
                    clean_a, segs_a = _normalize_owned_prefix(raw_a)
                    if not segs_a:
                        continue
                    for raw_b in task_b.owned_paths:
                        clean_b, segs_b = _normalize_owned_prefix(raw_b)
                        if not segs_b:
                            continue
                        if (
                            segs_a == segs_b[: len(segs_a)]
                            or segs_b == segs_a[: len(segs_b)]
                        ):
                            overlap_path = (
                                clean_b if len(segs_b) >= len(segs_a) else clean_a
                            )
                            key = (task_a.id, task_b.id, overlap_path)
                            if key not in seen_pairs:
                                seen_pairs.add(key)
                                overlaps.append(key)

        return overlaps


def extract_plan_manifest(
    markdown_text: str,
    plan_id: str,
    slug: str,
    requirement: str,
) -> PlanManifest | None:
    """
    Parse an optional fenced ```json plan-manifest``` block from planner Markdown.

    Returns `None` when no `json plan-manifest` block is present.
    Raises `ValueError` if the block contains invalid JSON or an invalid DAG.
    """
    match = _PLAN_MANIFEST_BLOCK_RE.search(markdown_text)
    if not match:
        return None

    raw_json = match.group(1).strip()
    try:
        parsed = json.loads(raw_json)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON in plan-manifest block: {exc}") from exc

    if isinstance(parsed, list):
        payload: dict[str, object] = {"tasks": parsed}
    elif isinstance(parsed, dict):
        payload = dict(parsed)
    else:
        raise ValueError("plan-manifest block must be a JSON object or task array.")

    payload["plan_id"] = plan_id
    payload["slug"] = slug
    payload["requirement"] = requirement
    return PlanManifest.model_validate(payload)
