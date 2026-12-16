"""Multi-task plan DAG schema, topological validation, and manifest extraction."""

from __future__ import annotations

import json
import logging
import re
from collections import deque
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

logger = logging.getLogger(__name__)

_RF_REQUIREMENT_RE = re.compile(r"^RF-\d+$")
_KNOWN_TOP_LEVEL_KEYS = frozenset(
    {"plan_id", "slug", "requirement", "tasks", "waves", "requirement_ref"}
)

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


def _task_id_or_index(task: dict[str, Any], index: int) -> str:
    raw_id = task.get("id")
    if isinstance(raw_id, str) and raw_id.strip():
        return raw_id.strip()
    return str(index)


def _normalize_task_entries(
    tasks: list[dict[str, Any]], warnings: list[str]
) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for index, task in enumerate(tasks):
        if "protected_paths" in task:
            task_id = _task_id_or_index(task, index)
            warnings.append(f"task '{task_id}' protected_paths ignored")
            task = {k: v for k, v in task.items() if k != "protected_paths"}
        owned = task.get("owned_paths")
        if owned is None or not isinstance(owned, list):
            task_id = _task_id_or_index(task, index)
            warnings.append(f"task '{task_id}' owned_paths missing; left empty")
            task = {**task, "owned_paths": []}
        normalized.append(task)
    return normalized


def _flatten_waves_to_tasks(
    waves: list[Any], warnings: list[str]
) -> list[dict[str, Any]]:
    if not isinstance(waves, list):
        raise ValueError("waves: value is empty or not a list")
    if len(waves) == 0:
        raise ValueError("waves: value is empty or not a list")

    flattened: list[dict[str, Any]] = []
    previous_wave_ids: list[str] = []
    flattened_from_waves = False

    for wave_index, wave in enumerate(waves):
        if not isinstance(wave, dict):
            raise ValueError(f"waves[{wave_index}]: tasks is missing or empty")
        wave_tasks = wave.get("tasks")
        if not isinstance(wave_tasks, list) or len(wave_tasks) == 0:
            raise ValueError(f"waves[{wave_index}]: tasks is missing or empty")

        current_wave_ids: list[str] = []
        for task_index, task in enumerate(wave_tasks):
            if not isinstance(task, dict):
                raise ValueError(
                    f"waves[{wave_index}].tasks: element {task_index} is not an object"
                )
            task_copy = dict(task)
            task_id = task_copy.get("id")
            if not isinstance(task_id, str) or not task_id.strip():
                raise ValueError(
                    f"tasks[{len(flattened)}]: missing id, title, or description"
                )
            current_wave_ids.append(task_id.strip())

            if wave_index > 0:
                depends_on = task_copy.get("depends_on")
                if depends_on is None:
                    depends_on_list: list[str] = []
                elif isinstance(depends_on, list):
                    depends_on_list = [str(d) for d in depends_on]
                else:
                    depends_on_list = []
                for prev_id in previous_wave_ids:
                    if prev_id not in depends_on_list:
                        depends_on_list.append(prev_id)
                        warnings.append(f"added dependencies: {task_id.strip()}->{prev_id}")
                task_copy["depends_on"] = depends_on_list

            title = task_copy.get("title")
            description = task_copy.get("description")
            if not isinstance(title, str) or not title.strip():
                raise ValueError(
                    f"tasks[{len(flattened)}]: missing id, title, or description"
                )
            if not isinstance(description, str) or not description.strip():
                raise ValueError(
                    f"tasks[{len(flattened)}]: missing id, title, or description"
                )
            flattened.append(task_copy)

        previous_wave_ids = current_wave_ids
        flattened_from_waves = True

    if flattened_from_waves:
        warnings.append("flattened legacy waves into tasks")
    return flattened


def normalize_legacy_plan_manifest(
    payload: dict[str, Any],
    *,
    requirement_override: str = "",
) -> tuple[dict[str, Any], list[str]]:
    """
    Normalize legacy plan manifest shapes at read time.

    Returns a dict suitable for ``PlanManifest.model_validate`` and warning messages.
    """
    warnings: list[str] = []
    data = dict(payload)
    dropped_keys: list[str] = []

    raw_waves = data.get("waves")
    raw_tasks = data.get("tasks")

    if raw_waves is not None:
        if not isinstance(raw_waves, list) or len(raw_waves) == 0:
            raise ValueError("waves: value is empty or not a list")

    normalized_tasks: list[dict[str, Any]] | None = None

    if raw_tasks is not None:
        if not isinstance(raw_tasks, list):
            raise ValueError("tasks: value is not a list")
        if len(raw_tasks) > 0:
            for index, element in enumerate(raw_tasks):
                if not isinstance(element, dict):
                    raise ValueError(f"tasks: element {index} is not an object")
            normalized_tasks = [dict(t) for t in raw_tasks]
            if raw_waves is not None:
                dropped_keys.append("waves")

    if normalized_tasks is None:
        if raw_waves is not None:
            normalized_tasks = _flatten_waves_to_tasks(raw_waves, warnings)
        else:
            normalized_tasks = []

    for index, task in enumerate(normalized_tasks):
        if not isinstance(task.get("id"), str) or not str(task.get("id")).strip():
            raise ValueError(f"tasks[{index}]: missing id, title, or description")
        title = task.get("title")
        description = task.get("description")
        if not isinstance(title, str) or not title.strip():
            raise ValueError(f"tasks[{index}]: missing id, title, or description")
        if not isinstance(description, str) or not description.strip():
            raise ValueError(f"tasks[{index}]: missing id, title, or description")

    if len(normalized_tasks) == 0:
        raise ValueError("tasks: normalized task list is empty")

    normalized_tasks = _normalize_task_entries(normalized_tasks, warnings)

    requirement = data.get("requirement")
    if not isinstance(requirement, str) or not requirement.strip():
        requirement_ref = data.get("requirement_ref")
        if isinstance(requirement_ref, str) and _RF_REQUIREMENT_RE.fullmatch(requirement_ref):
            requirement = requirement_ref
    elif isinstance(requirement, str):
        requirement = requirement.strip()
    else:
        requirement = ""

    override = requirement_override.strip()
    candidate = requirement.strip() if isinstance(requirement, str) else ""
    if _RF_REQUIREMENT_RE.fullmatch(candidate):
        if override and not _RF_REQUIREMENT_RE.fullmatch(override):
            warnings.append(f"requirement '{candidate}' replaced from frontmatter")
            requirement = override
        else:
            warnings.append(
                f"requirement '{candidate}' kept; no frontmatter or body text"
            )
            requirement = candidate
    elif candidate:
        requirement = candidate
    elif override:
        requirement = override

    for key in data:
        if key not in _KNOWN_TOP_LEVEL_KEYS:
            dropped_keys.append(key)

    if dropped_keys:
        dropped_keys.sort()
        warnings.append(f"dropped top-level keys: {', '.join(dropped_keys)}")

    result: dict[str, Any] = {
        "plan_id": data.get("plan_id"),
        "slug": data.get("slug"),
        "requirement": requirement,
        "tasks": normalized_tasks,
    }
    return result, warnings


def _log_manifest_warnings(warnings: list[str]) -> None:
    for message in warnings:
        logger.warning(message)


def load_plan_manifest_dict(
    raw: dict[str, Any],
    *,
    plan_id: str,
    slug: str,
    requirement: str,
) -> PlanManifest:
    """Load and validate a plan manifest dict with legacy normalization."""
    normalized, warnings = normalize_legacy_plan_manifest(
        raw, requirement_override=requirement
    )
    _log_manifest_warnings(warnings)

    json_plan_id = normalized.get("plan_id")
    if not isinstance(json_plan_id, str) or not json_plan_id.strip():
        normalized["plan_id"] = plan_id
    json_slug = normalized.get("slug")
    if not isinstance(json_slug, str) or not json_slug.strip():
        normalized["slug"] = slug

    return PlanManifest.model_validate(normalized)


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

    normalized, warnings = normalize_legacy_plan_manifest(
        payload, requirement_override=requirement
    )
    _log_manifest_warnings(warnings)
    normalized["plan_id"] = plan_id
    normalized["slug"] = slug
    normalized["requirement"] = requirement
    return PlanManifest.model_validate(normalized)
