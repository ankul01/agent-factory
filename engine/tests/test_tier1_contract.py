"""Contract tests for rendered Tier-1 release YAML assets."""

from __future__ import annotations

from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
TIER1 = REPO_ROOT / "release" / "tier1"


def _load(name: str) -> dict:
    data = yaml.safe_load((TIER1 / name).read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def test_pr_review_run_name_survives_yaml_parse() -> None:
    doc = _load("pr-review.yml")
    run_name = doc.get("run-name")
    assert isinstance(run_name, str)
    assert "PR Tests and AI Code Review PR #" in run_name
    assert "${{" in run_name


def test_tier1_callers_include_factory_ref() -> None:
    for name in (
        "planner.yml",
        "planner-revise.yml",
        "trigger-coder.yml",
        "pr-review.yml",
        "qa-test.yml",
        "code-fix.yml",
        "plan-review.yml",
    ):
        doc = _load(name)
        jobs = doc.get("jobs") or {}
        assert jobs, f"{name} must declare jobs"
        reusable_job = None
        for job in jobs.values():
            if isinstance(job, dict) and "uses" in job:
                reusable_job = job
                break
        assert reusable_job is not None, f"{name} must call a reusable workflow"
        uses = str(reusable_job.get("uses", ""))
        assert "reusable-" in uses
        with_block = reusable_job.get("with") or {}
        assert with_block.get("factory_ref"), f"{name} must pass factory_ref"


def test_plan_review_workflow_present() -> None:
    assert (TIER1 / "plan-review.yml").is_file()