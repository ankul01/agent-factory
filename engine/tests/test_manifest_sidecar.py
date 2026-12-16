"""Tests for legacy `.plan.json` normalization and loading."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from factory_engine.planning.dag import PlanManifest
from factory_engine.planning.manifest_sidecar import (
    PLAN_MANIFEST_SIDECAR_ERROR_PREFIX,
    load_plan_manifest_from_sidecar_dict,
    load_plan_manifest_from_sidecar_file,
    normalize_legacy_plan_manifest_dict,
    try_load_multi_task_manifest,
)

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "legacy_sidecars"
REPO_ROOT = Path(__file__).resolve().parents[2]


LEGACY_FIXTURES = [
    "rf-01-python-package-scaffold.plan.json",
    "rf-02-media-proxy.plan.json",
    "rf-03-local-analyzer.plan.json",
    "rf-04-motion-renderer.plan.json",
    "rf-05-visual-qa.plan.json",
    "rf-06-make-reel-skill.plan.json",
]


@pytest.mark.parametrize("fixture_name", LEGACY_FIXTURES)
def test_legacy_insta_sidecars_normalize_to_single_task(fixture_name: str, tmp_path: Path) -> None:
    src = FIXTURES / fixture_name
    raw = json.loads(src.read_text(encoding="utf-8"))
    manifest, warnings = load_plan_manifest_from_sidecar_dict(raw, manifest_path=src)
    assert len(manifest.tasks) == 1
    assert warnings
    plan_md = tmp_path / "docs" / "plans" / f"{manifest.plan_id}.md"
    plan_md.parent.mkdir(parents=True, exist_ok=True)
    plan_md.write_text("# Plan\n", encoding="utf-8")
    sidecar = plan_md.with_suffix(".plan.json")
    shutil.copy(src, sidecar)
    assert try_load_multi_task_manifest(plan_md) is None


def test_two_wave_legacy_merges_depends_on_from_prior_wave() -> None:
    raw = json.loads((FIXTURES / "two_wave_depends_on.json").read_text(encoding="utf-8"))
    normalized, _warnings = normalize_legacy_plan_manifest_dict(raw)
    manifest = PlanManifest.model_validate(normalized)
    assert len(manifest.tasks) == 2
    wave2 = next(t for t in manifest.tasks if t.id == "task-wave2")
    assert wave2.depends_on == ["task-wave1"]


def test_protected_paths_are_not_copied_to_owned_paths() -> None:
    raw = json.loads(
        (FIXTURES / "rf-01-python-package-scaffold.plan.json").read_text(encoding="utf-8")
    )
    manifest, warnings = load_plan_manifest_from_sidecar_dict(raw)
    task = manifest.tasks[0]
    assert ".github/workflows/**" not in task.owned_paths
    assert "pyproject.toml" in task.owned_paths
    assert any("protected_paths" in w for w in warnings)


def test_stripped_unknown_keys_emit_warnings() -> None:
    data = {
        "plan_id": "p",
        "slug": "s",
        "requirement": "RF-01",
        "depends_on_plan": "other-plan",
        "tasks": [
            {
                "id": "t1",
                "title": "T",
                "type": "general",
                "description": "d",
                "verification_commands": ["echo hi"],
                "depends_on": [],
                "owned_paths": ["src/"],
            }
        ],
    }
    _normalized, warnings = normalize_legacy_plan_manifest_dict(data)
    assert any("depends_on_plan" in w for w in warnings)
    assert any("verification_commands" in w for w in warnings)


def test_frontmatter_substitution_positive() -> None:
    data = {
        "plan_id": "p",
        "slug": "s",
        "requirement_ref": "RF-01",
        "waves": [
            {
                "wave": 1,
                "tasks": [
                    {
                        "id": "t1",
                        "title": "T",
                        "type": "general",
                        "description": "d",
                        "depends_on": [],
                        "owned_paths": ["src/"],
                    }
                ],
            }
        ],
    }
    hint = "Full requirement from plan frontmatter for RF-01 scaffold."
    manifest, warnings = load_plan_manifest_from_sidecar_dict(data, requirement_hint=hint)
    assert manifest.requirement == hint
    assert any("frontmatter" in w for w in warnings)


def test_frontmatter_substitution_negative_keeps_long_sidecar_requirement() -> None:
    long_req = "Keep this full sidecar requirement text unchanged."
    data = {
        "plan_id": "p",
        "slug": "s",
        "requirement": long_req,
        "tasks": [
            {
                "id": "t1",
                "title": "T",
                "type": "general",
                "description": "d",
                "depends_on": [],
                "owned_paths": ["src/"],
            }
        ],
    }
    manifest, warnings = load_plan_manifest_from_sidecar_dict(
        data,
        requirement_hint="Different frontmatter text",
    )
    assert manifest.requirement == long_req
    assert not any("frontmatter" in w for w in warnings)


def test_invalid_task_type_surfaces_scrubbed_field_error(tmp_path: Path) -> None:
    sidecar = tmp_path / "bad.plan.json"
    sidecar.write_text(
        json.dumps(
            {
                "plan_id": "bad",
                "slug": "bad",
                "requirement": "x",
                "tasks": [
                    {
                        "id": "t1",
                        "title": "T",
                        "type": "not-a-real-type",
                        "description": "d",
                        "depends_on": [],
                        "owned_paths": ["src/"],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError) as exc_info:
        load_plan_manifest_from_sidecar_file(sidecar)
    message = str(exc_info.value)
    assert PLAN_MANIFEST_SIDECAR_ERROR_PREFIX in message
    assert "tasks.0.type" in message


def test_malformed_json_rejected(tmp_path: Path) -> None:
    sidecar = tmp_path / "broken.plan.json"
    sidecar.write_text("{not json", encoding="utf-8")
    with pytest.raises(ValueError, match="not valid JSON"):
        load_plan_manifest_from_sidecar_file(sidecar)


def test_agent_factory_repo_plan_sidecars_validate_without_warnings() -> None:
    plan_dir = REPO_ROOT / "docs" / "plans"
    sidecars = sorted(plan_dir.glob("*.plan.json"))
    assert len(sidecars) == 16
    for path in sidecars:
        _manifest, warnings = load_plan_manifest_from_sidecar_file(path)
        assert warnings == [], path.name