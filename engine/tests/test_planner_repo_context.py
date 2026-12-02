"""Tests for planner repository context grounding."""

from __future__ import annotations

from pathlib import Path

from factory_engine.config import FactoryConfig
from factory_engine.planning.repo_context import build_planner_repo_context
from factory_engine.stages.planner import build_planner_prompts


def test_build_planner_repo_context_includes_anchors_and_requirement_path(tmp_path: Path) -> None:
    (tmp_path / "package.json").write_text('{"name": "demo-app"}', encoding="utf-8")
    schema_dir = tmp_path / "src" / "db"
    schema_dir.mkdir(parents=True)
    (schema_dir / "schema.ts").write_text(
        'export const users = { id: "users" } as const;\n',
        encoding="utf-8",
    )
    target_file = tmp_path / "src" / "lib" / "status.ts"
    target_file.parent.mkdir(parents=True)
    target_file.write_text("export function nextStatus() {}\n", encoding="utf-8")

    requirement = "Extend `src/lib/status.ts` with deploy_mode handling."
    context = build_planner_repo_context(tmp_path, requirement)

    assert "demo-app" in context
    assert "users" in context
    assert "nextStatus" in context
    assert "Repository Context" in context


def test_build_planner_repo_context_rejects_path_traversal(tmp_path: Path) -> None:
    outside = tmp_path.parent / "outside.txt"
    outside.write_text("secret\n", encoding="utf-8")
    context = build_planner_repo_context(tmp_path, "Use `../outside.txt`")
    assert "secret" not in context


def test_build_planner_repo_context_skips_secret_and_disallowed_files(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("API_KEY=super-secret-env\n", encoding="utf-8")
    (tmp_path / ".env.local").write_text("DB_PASS=super-secret-local\n", encoding="utf-8")
    certs_dir = tmp_path / "certs"
    certs_dir.mkdir()
    (certs_dir / "server.key").write_text("PRIVATE-KEY-DATA\n", encoding="utf-8")
    (certs_dir / "ca.pem").write_text("PEM-CERT-DATA\n", encoding="utf-8")
    (tmp_path / "data.bin").write_text("BINARY-DATA\n", encoding="utf-8")

    requirement = (
        "Read `.env`, `.env.local`, `certs/server.key`, `certs/ca.pem`, and `data.bin`."
    )
    context = build_planner_repo_context(tmp_path, requirement)

    assert "super-secret-env" not in context
    assert "super-secret-local" not in context
    assert "PRIVATE-KEY-DATA" not in context
    assert "PEM-CERT-DATA" not in context
    assert "BINARY-DATA" not in context
    assert "...[skipped confidential file]..." in context


def test_shallow_tree_listing_filters_secrets_and_disallowed_extensions(tmp_path: Path) -> None:
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    (src_dir / "main.py").write_text("print('ok')\n", encoding="utf-8")
    (src_dir / ".env.production").write_text("SECRET=1\n", encoding="utf-8")
    (src_dir / "private.key").write_text("KEY=1\n", encoding="utf-8")
    (src_dir / "notes.secret").write_text("NOTE=1\n", encoding="utf-8")
    (src_dir / "archive.zip").write_text("ZIP\n", encoding="utf-8")

    context = build_planner_repo_context(tmp_path, "Inspect `src/main.py`.")

    assert "src/main.py" in context
    assert ".env.production" not in context
    assert "private.key" not in context
    assert "notes.secret" not in context
    assert "archive.zip" not in context


def test_build_planner_prompts_appends_repo_context(tmp_path: Path) -> None:
    factory_dir = tmp_path / "factory"
    target_dir = tmp_path / "target"
    prompts_dir = factory_dir / ".agent-factory" / "prompts"
    prompts_dir.mkdir(parents=True)
    (prompts_dir / "planner.md").write_text("Planner.", encoding="utf-8")
    target_dir.mkdir()
    (target_dir / "package.json").write_text('{"dependencies": {"zod": "4"}}', encoding="utf-8")

    config = FactoryConfig()
    _, user = build_planner_prompts(
        "Add API route",
        config,
        factory_dir,
        target_dir=target_dir,
    )
    assert "Repository Context" in user
    assert '"zod"' in user

    _, user_without = build_planner_prompts("Add API route", config, factory_dir)
    assert "Repository Context" not in user_without