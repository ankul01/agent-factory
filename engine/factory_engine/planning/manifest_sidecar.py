"""Load and normalize companion `.plan.json` sidecars for ``PlanManifest``."""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from factory_engine.planning.dag import PlanManifest, PlanTask

logger = logging.getLogger(__name__)

PLAN_MANIFEST_SIDECAR_ERROR_PREFIX = "Invalid plan manifest sidecar"

_PLAN_MANIFEST_TOP_KEYS = frozenset({"plan_id", "slug", "requirement", "tasks"})
_PLAN_TASK_KEYS = frozenset(PlanTask.model_fields.keys())
_REQUIREMENT_REF_LABEL_RE = re.compile(r"^[A-Z]+-\d+$")


def deprecation_warning(message: str) -> str:
    return f"[plan-manifest] deprecation: {message}"


def _scrub_validation_errors(exc: ValidationError) -> str:
    parts: list[str] = []
    for err in exc.errors():
        loc = ".".join(str(segment) for segment in err.get("loc", ()))
        msg = str(err.get("msg", ""))
        if loc:
            parts.append(f"{loc}: {msg}")
        elif msg:
            parts.append(msg)
    return "; ".join(parts) if parts else "Sidecar JSON does not match PlanManifest."


def _format_sidecar_error(
    manifest_path: Path | str,
    *,
    validation_detail: str | None = None,
) -> str:
    lines = [
        f"{PLAN_MANIFEST_SIDECAR_ERROR_PREFIX}: {manifest_path}",
        "Expected top-level fields: plan_id, slug, requirement, tasks (PlanManifest).",
    ]
    if validation_detail:
        lines.append(validation_detail)
    lines.append(
        "Regenerate the plan (planner stage) or fix the sidecar JSON on the target repository."
    )
    return "\n".join(lines)


def _merge_depends_on(existing: Any, add_ids: list[str]) -> list[str]:
    merged: list[str] = []
    if isinstance(existing, list):
        for item in existing:
            if isinstance(item, str) and item.strip():
                merged.append(item.strip())
    for dep_id in add_ids:
        if dep_id and dep_id not in merged:
            merged.append(dep_id)
    return merged


def _flatten_waves_to_tasks(
    waves: Any,
    warnings: list[str],
) -> list[dict[str, Any]]:
    if not isinstance(waves, list) or not waves:
        warnings.append(deprecation_warning("empty or invalid `waves` array; no tasks extracted"))
        return []

    wave_entries: list[tuple[int, list[dict[str, Any]]]] = []
    for idx, wave in enumerate(waves):
        if not isinstance(wave, dict):
            warnings.append(
                deprecation_warning(f"dropped non-object waves[{idx}] during flatten")
            )
            continue
        raw_tasks = wave.get("tasks")
        if not isinstance(raw_tasks, list):
            continue
        wave_num = wave.get("wave", idx + 1)
        try:
            sort_key = int(wave_num)
        except (TypeError, ValueError):
            sort_key = idx + 1
        tasks = [t for t in raw_tasks if isinstance(t, dict)]
        if tasks:
            wave_entries.append((sort_key, tasks))

    wave_entries.sort(key=lambda item: item[0])
    if not wave_entries:
        return []

    if len(wave_entries) == 1:
        warnings.append(
            deprecation_warning("flattened legacy `waves` envelope into top-level `tasks`")
        )
        return [dict(task) for task in wave_entries[0][1]]

    flattened: list[dict[str, Any]] = []
    prev_wave_ids: list[str] = []
    for wave_idx, (_, wave_tasks) in enumerate(wave_entries):
        current_ids: list[str] = []
        for task in wave_tasks:
            task_copy = dict(task)
            task_id = str(task_copy.get("id") or "").strip()
            if wave_idx >= 1 and prev_wave_ids:
                task_copy["depends_on"] = _merge_depends_on(
                    task_copy.get("depends_on"), prev_wave_ids
                )
            flattened.append(task_copy)
            if task_id:
                current_ids.append(task_id)
        prev_wave_ids = current_ids
    warnings.append(
        deprecation_warning(
            "flattened multi-wave legacy `waves` into top-level `tasks` "
            "and merged depends_on from prior wave task ids"
        )
    )
    return flattened


def _strip_unknown_task_keys(
    task: dict[str, Any],
    task_index: int,
    warnings: list[str],
) -> dict[str, Any]:
    cleaned: dict[str, Any] = {}
    for key, value in task.items():
        if key in _PLAN_TASK_KEYS:
            cleaned[key] = value
        else:
            warnings.append(
                deprecation_warning(f"dropped unknown key {key!r} from tasks[{task_index}]")
            )
    owned = cleaned.get("owned_paths")
    has_owned = isinstance(owned, list) and any(str(p).strip() for p in owned)
    if not has_owned and "protected_paths" in task:
        warnings.append(
            deprecation_warning(
                f"tasks[{task_index}] has protected_paths but empty owned_paths; "
                "not copying protected_paths into owned_paths"
            )
        )
    return cleaned


def _should_prefer_requirement_hint(sidecar_requirement: str, requirement_ref: str | None) -> bool:
    if not sidecar_requirement.strip():
        return False
    if requirement_ref is not None and sidecar_requirement == requirement_ref:
        return True
    return bool(_REQUIREMENT_REF_LABEL_RE.match(sidecar_requirement.strip()))


def normalize_legacy_plan_manifest_dict(
    data: dict[str, Any],
) -> tuple[dict[str, Any], list[str]]:
    """Normalize legacy drifted sidecar dicts toward ``PlanManifest`` shape."""
    warnings: list[str] = []
    working = dict(data)

    requirement_ref = working.pop("requirement_ref", None)
    if requirement_ref is not None:
        ref_str = str(requirement_ref).strip()
        if "requirement" not in working or not str(working.get("requirement", "")).strip():
            working["requirement"] = ref_str
            warnings.append(
                deprecation_warning("mapped legacy `requirement_ref` to top-level `requirement`")
            )
        else:
            warnings.append(deprecation_warning("dropped legacy top-level key `requirement_ref`"))

    waves = working.pop("waves", None)
    top_tasks = working.get("tasks")
    has_top_tasks = isinstance(top_tasks, list) and len(top_tasks) > 0
    if waves is not None:
        if has_top_tasks:
            warnings.append(
                deprecation_warning(
                    "dropped legacy top-level key `waves` in favor of existing top-level `tasks`"
                )
            )
        else:
            working["tasks"] = _flatten_waves_to_tasks(waves, warnings)

    stripped_top: dict[str, Any] = {}
    for key, value in working.items():
        if key in _PLAN_MANIFEST_TOP_KEYS:
            stripped_top[key] = value
        else:
            warnings.append(deprecation_warning(f"dropped unknown top-level key {key!r}"))

    raw_tasks = stripped_top.get("tasks")
    if not isinstance(raw_tasks, list):
        stripped_top["tasks"] = []
    else:
        stripped_top["tasks"] = [
            _strip_unknown_task_keys(task, idx, warnings)
            for idx, task in enumerate(raw_tasks)
            if isinstance(task, dict)
        ]

    return stripped_top, warnings


def apply_requirement_hint(
    normalized: dict[str, Any],
    *,
    requirement_hint: str,
    original_requirement_ref: str | None,
    warnings: list[str],
) -> dict[str, Any]:
    """Prefer plan frontmatter requirement over short legacy labels when rules match."""
    hint = requirement_hint.strip()
    if not hint:
        return normalized
    current = str(normalized.get("requirement") or "")
    if _should_prefer_requirement_hint(current, original_requirement_ref):
        updated = dict(normalized)
        updated["requirement"] = hint
        warnings.append(
            deprecation_warning(
                "replaced short sidecar `requirement` with plan frontmatter requirement text"
            )
        )
        return updated
    return normalized


def load_plan_manifest_from_sidecar_dict(
    data: dict[str, Any],
    *,
    plan_id: str | None = None,
    slug: str | None = None,
    requirement_hint: str = "",
    manifest_path: Path | str | None = None,
) -> tuple[PlanManifest, list[str]]:
    original_ref = data.get("requirement_ref")
    if isinstance(original_ref, str):
        ref_label: str | None = original_ref.strip() or None
    else:
        ref_label = None

    normalized, warnings = normalize_legacy_plan_manifest_dict(data)
    if plan_id:
        normalized.setdefault("plan_id", plan_id)
    if slug:
        normalized.setdefault("slug", slug)
    normalized = apply_requirement_hint(
        normalized,
        requirement_hint=requirement_hint,
        original_requirement_ref=ref_label,
        warnings=warnings,
    )

    try:
        manifest = PlanManifest.model_validate(normalized)
    except ValidationError as exc:
        detail = _scrub_validation_errors(exc)
        path_label = manifest_path or "<sidecar>"
        raise ValueError(_format_sidecar_error(path_label, validation_detail=detail)) from exc

    return manifest, warnings


def load_plan_manifest_from_sidecar_file(
    path: Path,
    *,
    plan_id: str | None = None,
    slug: str | None = None,
    requirement_hint: str = "",
) -> tuple[PlanManifest, list[str]]:
    raw = path.read_text(encoding="utf-8")
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(
            _format_sidecar_error(path, validation_detail=f"Sidecar is not valid JSON ({exc.msg}).")
        ) from exc
    if not isinstance(parsed, dict):
        raise ValueError(
            _format_sidecar_error(path, validation_detail="Sidecar JSON must be an object.")
        )
    return load_plan_manifest_from_sidecar_dict(
        parsed,
        plan_id=plan_id,
        slug=slug,
        requirement_hint=requirement_hint,
        manifest_path=path,
    )


def emit_deprecation_warnings(warnings: list[str]) -> None:
    for message in warnings:
        logger.warning(message)
        print(message, flush=True)


def try_load_multi_task_manifest(
    full_plan_path: Path,
    *,
    requirement_hint: str = "",
) -> PlanManifest | None:
    """Load companion sidecar when present; return manifest only when ``len(tasks) > 1``."""
    manifest_path = full_plan_path.with_suffix(".plan.json")
    if not manifest_path.is_file():
        return None

    plan_id = full_plan_path.stem
    slug = plan_id.rsplit("-", 1)[-1] if plan_id else "plan"
    manifest, warnings = load_plan_manifest_from_sidecar_file(
        manifest_path,
        plan_id=plan_id,
        slug=slug,
        requirement_hint=requirement_hint,
    )
    if warnings:
        emit_deprecation_warnings(warnings)
    if len(manifest.tasks) <= 1:
        return None
    return manifest