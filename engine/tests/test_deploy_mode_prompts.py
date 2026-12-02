"""Prompt-builder coverage for deploy_mode local vs cloud."""

from __future__ import annotations

from pathlib import Path

from factory_engine.config import FactoryConfig
from factory_engine.stages.planner import build_planner_prompts
from factory_engine.stages.trigger_coder import build_coder_prompt


def test_coder_prompt_includes_archetype_and_local_override(tmp_path: Path) -> None:
    factory_dir = tmp_path / "factory"
    prompts_dir = factory_dir / ".agent-factory" / "prompts"
    skills_dir = factory_dir / "skills"
    prompts_dir.mkdir(parents=True)
    skills_dir.mkdir(parents=True)
    (prompts_dir / "coder.md").write_text("Coder stage base prompt.", encoding="utf-8")
    (skills_dir / "general.md").write_text(
        "Use Render staging and render.yaml for deployments.",
        encoding="utf-8",
    )

    local_config = FactoryConfig(archetype="general", deploy_mode="local")
    prompt = build_coder_prompt(
        plan_id="20261129-200403-test",
        plan_path="docs/plans/20261129-200403-test.md",
        merge_commit_sha="abc123",
        base_branch="main",
        config=local_config,
        factory_dir=factory_dir,
    )
    lowered = prompt.lower()
    assert "archetype guidelines" in lowered
    assert "render.yaml" in lowered
    assert "deploy_mode: local" in lowered
    assert "supersedes" in lowered


def test_planner_prompt_keeps_archetype_skill_in_local_mode(tmp_path: Path) -> None:
    factory_dir = tmp_path / "factory"
    prompts_dir = factory_dir / ".agent-factory" / "prompts"
    skills_dir = factory_dir / "skills"
    prompts_dir.mkdir(parents=True)
    skills_dir.mkdir(parents=True)
    (prompts_dir / "planner.md").write_text("Planner stage.", encoding="utf-8")
    (skills_dir / "general.md").write_text("General stack guidelines.", encoding="utf-8")

    target_dir = tmp_path / "target"
    target_dir.mkdir()
    (target_dir / "package.json").write_text("{}", encoding="utf-8")

    config = FactoryConfig(archetype="general", deploy_mode="local")
    system, user = build_planner_prompts(
        "Add offline CLI",
        config,
        factory_dir,
        target_dir=target_dir,
    )
    assert "Archetype Guidelines" in system
    assert "General stack guidelines." in system
    assert "deploy_mode: local" in user
    assert "supersedes" in user