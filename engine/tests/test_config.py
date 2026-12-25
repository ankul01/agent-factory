"""Offline unit tests for factory_engine.config."""

from __future__ import annotations

from pathlib import Path

import pytest

from factory_engine.config import FactoryConfig, load_config


def test_load_config_defaults_when_missing(tmp_path: Path) -> None:
    cfg = load_config(tmp_path)
    assert cfg == FactoryConfig()
    assert cfg.archetype == "general"
    assert cfg.deploy_mode == "cloud"
    assert cfg.deploy_lane is None
    assert cfg.health_path is None
    assert cfg.test_command is None
    assert cfg.protected_paths == [".github/workflows/**"]
    assert cfg.plan_dir == "docs/plans"


def test_load_config_defaults_when_empty(tmp_path: Path) -> None:
    (tmp_path / ".agent-factory.yml").write_text("   \n", encoding="utf-8")
    cfg = load_config(tmp_path)
    assert cfg == FactoryConfig()


def test_load_config_partial_override(tmp_path: Path) -> None:
    (tmp_path / ".agent-factory.yml").write_text(
        "archetype: frontend-next\nhealth_path: /api/health\n",
        encoding="utf-8",
    )
    cfg = load_config(tmp_path)
    assert cfg.archetype == "frontend-next"
    assert cfg.health_path == "/api/health"
    assert cfg.deploy_lane is None
    assert cfg.test_command is None
    assert cfg.protected_paths == [".github/workflows/**"]
    assert cfg.plan_dir == "docs/plans"


def test_load_config_full_override(tmp_path: Path) -> None:
    (tmp_path / ".agent-factory.yml").write_text(
        """
archetype: python-fastapi
deploy_lane: fly
health_path: /healthz
test_command: pytest -q
protected_paths:
  - docs/plans/**
  - .github/workflows/**
plan_dir: specs/plans
""".lstrip(),
        encoding="utf-8",
    )
    cfg = load_config(tmp_path)
    assert cfg.archetype == "python-fastapi"
    assert cfg.deploy_lane == "fly"
    assert cfg.health_path == "/healthz"
    assert cfg.test_command == "pytest -q"
    assert cfg.protected_paths == ["docs/plans/**", ".github/workflows/**"]
    assert cfg.plan_dir == "specs/plans"


def test_load_config_deploy_mode_local(tmp_path: Path) -> None:
    (tmp_path / ".agent-factory.yml").write_text("deploy_mode: local\n", encoding="utf-8")
    cfg = load_config(tmp_path)
    assert cfg.deploy_mode == "local"


def test_load_config_rejects_non_mapping(tmp_path: Path) -> None:
    (tmp_path / ".agent-factory.yml").write_text("- item1\n- item2\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Expected YAML mapping"):
        load_config(tmp_path)


def test_factory_config_extra_keys_ignored(tmp_path: Path) -> None:
    (tmp_path / ".agent-factory.yml").write_text(
        "archetype: general\nunknown_future_key: true\n",
        encoding="utf-8",
    )
    cfg = load_config(tmp_path)
    assert cfg.archetype == "general"


def test_qa_config_defaults_and_yaml_override(tmp_path: Path) -> None:
    cfg = FactoryConfig()
    assert cfg.qa.enabled is True
    assert cfg.qa.max_fix_attempts == 2
    assert cfg.qa.command is None
    (tmp_path / ".agent-factory.yml").write_text(
        "qa:\n  enabled: true\n  max_fix_attempts: 2\n  command: pytest -q\n",
        encoding="utf-8",
    )
    loaded = load_config(tmp_path)
    assert loaded.qa.enabled is True
    assert loaded.qa.max_fix_attempts == 2
    assert loaded.qa.command == "pytest -q"


def test_setup_command_defaults_to_none_and_loads_from_yaml(tmp_path: Path) -> None:
    assert FactoryConfig().setup_command is None
    (tmp_path / ".agent-factory.yml").write_text(
        "setup_command: sudo apt-get update && sudo apt-get install -y ffmpeg\n",
        encoding="utf-8",
    )
    cfg = load_config(tmp_path)
    assert cfg.setup_command == "sudo apt-get update && sudo apt-get install -y ffmpeg"
