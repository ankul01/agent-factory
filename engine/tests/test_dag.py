"""Offline unit tests for factory_engine.planning.dag."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from factory_engine.planning.dag import (
    PlanManifest,
    PlanTask,
    extract_plan_manifest,
    load_plan_manifest_dict,
    normalize_legacy_plan_manifest,
)
from factory_engine.stages.planner_revise import extract_slug_from_plan_id
from factory_engine.stages.trigger_coder import _load_plan_manifest_if_multi_task

_FIXTURES = Path(__file__).resolve().parent / "fixtures" / "legacy-rf"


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


@pytest.mark.parametrize(
    ("fixture_name", "rf_token"),
    [(f"rf-0{i}.plan.json", f"RF-0{i}") for i in range(1, 7)],
)
def test_legacy_rf_fixtures_load_one_task(
    fixture_name: str,
    rf_token: str,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level("WARNING", logger="factory_engine.planning.dag")
    raw = json.loads((_FIXTURES / fixture_name).read_text(encoding="utf-8"))
    plan_id = f"20261216-030000-{fixture_name.removesuffix('.plan.json')}"
    slug = extract_slug_from_plan_id(plan_id)
    manifest = load_plan_manifest_dict(
        raw,
        plan_id=plan_id,
        slug=slug,
        requirement="Ship the normalizer",
    )
    assert len(manifest.tasks) == 1
    assert manifest.requirement == "Ship the normalizer"
    owned = manifest.tasks[0].owned_paths
    assert ".github/workflows/**" not in owned
    assert ".agent-factory.yml" not in owned
    dumped = manifest.tasks[0].model_dump()
    assert "protected_paths" not in dumped
    assert "verification_commands" not in dumped

    empty_override = load_plan_manifest_dict(
        raw,
        plan_id=plan_id,
        slug=slug,
        requirement="",
    )
    assert empty_override.requirement == rf_token

    plan_md = tmp_path / f"{plan_id}.md"
    plan_json = tmp_path / f"{plan_id}.plan.json"
    plan_md.write_text("# plan\n", encoding="utf-8")
    plan_json.write_text((_FIXTURES / fixture_name).read_text(encoding="utf-8"), encoding="utf-8")
    assert _load_plan_manifest_if_multi_task(plan_md) is None


def test_rf03_dropped_key_warning(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level("WARNING", logger="factory_engine.planning.dag")
    raw = json.loads((_FIXTURES / "rf-03.plan.json").read_text(encoding="utf-8"))
    _, warnings = normalize_legacy_plan_manifest(raw, requirement_override="")
    assert "depends_on_plan" in warnings[-1]


def test_rf06_integration_prerequisite_warning() -> None:
    raw = json.loads((_FIXTURES / "rf-06.plan.json").read_text(encoding="utf-8"))
    _, warnings = normalize_legacy_plan_manifest(raw, requirement_override="")
    dropped = [w for w in warnings if w.startswith("dropped top-level keys:")][0]
    assert "integration_prerequisite" in dropped


def test_normalize_two_wave_depends_on() -> None:
    payload = {
        "waves": [
            {
                "tasks": [
                    {"id": "task-a", "title": "A", "description": "a"},
                    {"id": "task-b", "title": "B", "description": "b"},
                ]
            },
            {
                "tasks": [
                    {
                        "id": "task-c",
                        "title": "C",
                        "description": "c",
                        "depends_on": [],
                    }
                ]
            },
        ]
    }
    normalized, _warnings = normalize_legacy_plan_manifest(payload, requirement_override="req")
    ids = [t["id"] for t in normalized["tasks"]]
    assert ids == ["task-a", "task-b", "task-c"]
    task_c = normalized["tasks"][2]
    assert task_c["depends_on"] == ["task-a", "task-b"]


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        ({"tasks": ["not-a-dict"]}, "tasks: element 0 is not an object"),
        ({"waves": []}, "waves: value is empty or not a list"),
        ({"waves": {}}, "waves: value is empty or not a list"),
        ({}, "tasks: normalized task list is empty"),
    ],
)
def test_normalizer_hard_errors(payload: dict, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        normalize_legacy_plan_manifest(payload, requirement_override="")


def test_requirement_rf_override_rules() -> None:
    normalized, warnings = normalize_legacy_plan_manifest(
        {"requirement": "RF-03", "tasks": [{"id": "t", "title": "T", "description": "d"}]},
        requirement_override="Ship the normalizer",
    )
    assert normalized["requirement"] == "Ship the normalizer"
    assert any("replaced from frontmatter" in w for w in warnings)


def test_requirement_both_rf_tokens_keep_json_value() -> None:
    normalized, _warnings = normalize_legacy_plan_manifest(
        {"requirement": "RF-03", "tasks": [{"id": "t", "title": "T", "description": "d"}]},
        requirement_override="RF-06",
    )
    assert normalized["requirement"] == "RF-03"


def test_non_string_requirement_without_requirement_ref_becomes_empty() -> None:
    normalized, _warnings = normalize_legacy_plan_manifest(
        {"requirement": 123, "tasks": [{"id": "t", "title": "T", "description": "d"}]},
        requirement_override="",
    )
    assert normalized["requirement"] == ""


def test_owned_paths_preserved_when_protected_paths_present() -> None:
    payload = {
        "requirement": "need",
        "tasks": [
            {
                "id": "t1",
                "title": "T",
                "description": "d",
                "owned_paths": ["engine/factory_engine/planning/dag.py"],
                "protected_paths": [".github/workflows/**"],
            }
        ],
    }
    normalized, warnings = normalize_legacy_plan_manifest(payload, requirement_override="")
    assert normalized["tasks"][0]["owned_paths"] == ["engine/factory_engine/planning/dag.py"]
    assert any("protected_paths ignored" in w for w in warnings)


def test_dropped_top_level_keys_lexicographic_warning() -> None:
    payload = {
        "requirement": "need",
        "zebra_key": 1,
        "alpha_key": 2,
        "middle_key": 3,
        "tasks": [{"id": "t", "title": "T", "description": "d"}],
    }
    _, warnings = normalize_legacy_plan_manifest(payload, requirement_override="")
    dropped = [w for w in warnings if w.startswith("dropped top-level keys:")]
    assert dropped
    assert dropped[0] == "dropped top-level keys: alpha_key, middle_key, zebra_key"


def test_extract_plan_manifest_normalizes_fenced_legacy_waves(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level("WARNING", logger="factory_engine.planning.dag")
    markdown = """```json plan-manifest
{
  "depends_on_plan": "legacy",
  "waves": [
    {"tasks": [{"id": "task-a", "title": "A", "description": "a"}]},
    {"tasks": [{"id": "task-b", "title": "B", "description": "b", "depends_on": []}]}
  ]
}
```"""
    manifest = extract_plan_manifest(
        markdown,
        plan_id="pid-1",
        slug="slug-1",
        requirement="req-1",
    )
    assert manifest is not None
    assert [t.id for t in manifest.tasks] == ["task-a", "task-b"]
    assert manifest.tasks[1].depends_on == ["task-a"]
    assert manifest.plan_id == "pid-1"
    assert manifest.slug == "slug-1"
    assert manifest.requirement == "req-1"
    assert any(
        "factory_engine.planning.dag" in r.name and r.levelname == "WARNING"
        for r in caplog.records
    )
