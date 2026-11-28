"""Offline unit tests for factory_engine.planning.dag."""

from __future__ import annotations

import pytest

from factory_engine.planning.dag import (
    PlanManifest,
    PlanTask,
    extract_plan_manifest,
)


def test_extract_plan_manifest_valid_and_waves() -> None:
    markdown = """# Draft Plan

## 1. Clarifying Questions and Assumptions
- None

```json plan-manifest
{
  "tasks": [
    {
      "id": "task-db",
      "title": "Add schema column",
      "type": "db",
      "description": "Add status column.",
      "depends_on": [],
      "owned_paths": ["src/db/schema.ts"],
      "skills": [],
      "acceptance_criteria": ["Migration runs cleanly."]
    },
    {
      "id": "task-ui",
      "title": "Build status badge",
      "type": "ui",
      "description": "Render status badge.",
      "depends_on": [],
      "owned_paths": ["src/components/status-badge.tsx"],
      "skills": ["frontend-ui"],
      "acceptance_criteria": ["Accessible contrast and aria-label."]
    },
    {
      "id": "task-api",
      "title": "Wire API endpoint",
      "type": "api",
      "description": "Expose status in API.",
      "depends_on": ["task-db"],
      "owned_paths": ["src/app/api/status/route.ts"],
      "skills": [],
      "acceptance_criteria": ["Returns 200 JSON."]
    }
  ]
}
```
"""
    manifest = extract_plan_manifest(
        markdown,
        plan_id="20261128-status-badge",
        slug="status-badge",
        requirement="Add status badge",
    )
    assert manifest is not None
    assert manifest.plan_id == "20261128-status-badge"
    assert len(manifest.tasks) == 3

    wave1 = manifest.ready_tasks()
    assert [t.id for t in wave1] == ["task-db", "task-ui"]

    wave2 = manifest.ready_tasks({"task-db", "task-ui"})
    assert [t.id for t in wave2] == ["task-api"]


def test_extract_plan_manifest_returns_none_when_absent() -> None:
    assert (
        extract_plan_manifest(
            "# Simple Plan\nNo manifest block here.",
            plan_id="20261128-simple",
            slug="simple",
            requirement="Simple change",
        )
        is None
    )


def test_plan_manifest_rejects_cycles_and_missing_dependencies() -> None:
    with pytest.raises(ValueError, match="Cycle detected"):
        PlanManifest(
            plan_id="p1",
            slug="cycle",
            requirement="req",
            tasks=[
                PlanTask(id="a", title="A", description="A", depends_on=["b"]),
                PlanTask(id="b", title="B", description="B", depends_on=["a"]),
            ],
        )

    with pytest.raises(ValueError, match="unknown task id"):
        PlanManifest(
            plan_id="p2",
            slug="missing-dep",
            requirement="req",
            tasks=[
                PlanTask(id="a", title="A", description="A", depends_on=["nonexistent"]),
            ],
        )

    with pytest.raises(ValueError, match="Duplicate task id"):
        PlanManifest(
            plan_id="p3",
            slug="dup",
            requirement="req",
            tasks=[
                PlanTask(id="a", title="A1", description="A1"),
                PlanTask(id="a", title="A2", description="A2"),
            ],
        )


def test_find_overlapping_paths() -> None:
    tasks = [
        PlanTask(
            id="t1",
            title="T1",
            description="T1",
            owned_paths=["src/app", "src/lib/utils.ts"],
        ),
        PlanTask(
            id="t2",
            title="T2",
            description="T2",
            owned_paths=["src/app/page.tsx", "src/app-v2/page.tsx"],
        ),
        PlanTask(
            id="t3",
            title="T3",
            description="T3",
            owned_paths=["src/components/**"],
        ),
    ]
    overlaps = PlanManifest.find_overlapping_paths(tasks)
    assert overlaps == [("t1", "t2", "src/app/page.tsx")]
