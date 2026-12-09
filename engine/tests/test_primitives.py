"""Offline unit tests for factory_engine.primitives and prompt wiring."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import pytest
import respx

from factory_engine.cli import main
from factory_engine.config import FactoryConfig
from factory_engine.llm import LLMClient, LLMProfilesConfig, RouteConfig
from factory_engine.llm.models import ProfileRoutes
from factory_engine.planning.dag import PlanTask
from factory_engine.primitives import (
    TRUNCATION_MARKER,
    PrimitivesValidationError,
    compile_glob,
    render_primitives_context,
    validate_primitives,
)
from factory_engine.stages.planner import build_planner_prompts
from factory_engine.stages.planner_revise import build_revise_prompts
from factory_engine.stages.pr_review import (
    _glob_to_regex,
    build_review_prompts,
    extract_changed_files_from_diff,
    run_pr_review,
)
from factory_engine.stages.trigger_coder import build_coder_prompt, run_trigger_coder

REPO_ROOT = Path(__file__).resolve().parents[2]

_SAMPLE_ADR = """---
status: active
---

# Sample

## Decision

- Decision bullet one.

## Constraints

- Constraint bullet.

## Do Not

- Do not bullet.

## Context

- Context bullet should be excluded.
"""

_FIXTURE_YAML = """domains:
  - id: state-machine
    name: Requirement state machine
    description: Monotonic status transitions.
    paths:
      - src/lib/status.ts
      - engine/factory_engine/stages/**
    invariants:
      - Write requirements.status only through nextRequirementStatus.
    adrs:
      - docs/decisions/0001-sample.md

  - id: backlog-queue
    name: Backlog queue
    description: Backlog API and UI.
    paths:
      - src/components/BacklogClient.tsx
    invariants:
      - Do not mark BACKLOG as FAILED from an out-of-order workflow event.
    adrs: []
"""


def _write_fixture_tree(root: Path) -> None:
    (root / ".agent-factory").mkdir(parents=True, exist_ok=True)
    (root / "docs" / "decisions").mkdir(parents=True, exist_ok=True)
    (root / ".agent-factory" / "primitives.yaml").write_text(_FIXTURE_YAML, encoding="utf-8")
    (root / "docs" / "decisions" / "0001-sample.md").write_text(_SAMPLE_ADR, encoding="utf-8")


def _reviewer_client() -> LLMClient:
    route = RouteConfig(
        name="gemini-reviewer",
        adapter="gemini",
        base_url="https://generativelanguage.googleapis.com/v1beta",
        model="gemini-4-hydrogen",
        api_key_env="GEMINI_API_KEY",
        retries=0,
    )
    cfg = LLMProfilesConfig(
        global_timeout_sec=60.0,
        profiles={"reviewer": ProfileRoutes(routes=[route])},
    )
    return LLMClient(config=cfg)


def test_missing_file_returns_none_and_empty_render(tmp_path: Path) -> None:
    assert validate_primitives(tmp_path) is None
    assert render_primitives_context(tmp_path) == ""


def test_build_prompts_omit_heading_without_catalog(tmp_path: Path) -> None:
    config = FactoryConfig()
    _, planner_user = build_planner_prompts(
        requirement="Add auth",
        config=config,
        factory_dir=tmp_path,
        target_dir=tmp_path,
    )
    assert "### Repository Primitives and ADR Constraints" not in planner_user

    _, revise_user = build_revise_prompts(
        current_plan="# Plan",
        feedback="fix it",
        revised_at="2026-01-01T00:00:00Z",
        config=config,
        factory_dir=tmp_path,
        target_dir=tmp_path,
    )
    assert "### Repository Primitives and ADR Constraints" not in revise_user

    coder_prompt = build_coder_prompt(
        plan_id="20260101-test",
        plan_path="docs/plans/x.md",
        merge_commit_sha="abc",
        base_branch="main",
        config=config,
        factory_dir=tmp_path,
        target_dir=tmp_path,
    )
    assert "### Repository Primitives and ADR Constraints" not in coder_prompt


def test_schema_rejects_invalid_catalog(tmp_path: Path) -> None:
    primitives = tmp_path / ".agent-factory" / "primitives.yaml"
    primitives.parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / "docs" / "decisions").mkdir(parents=True)

    cases = [
        "not: [a, mapping]",
        "domains:\n  - id: BAD_ID\n    name: n\n    description: d\n    paths: [a.py]",
        "domains:\n  - id: a\n    name: n\n    description: d\n    paths: []\n    extra: x",
        "domains:\n  - id: a\n    name: n\n    description: d\n    paths: ['']",
        "domains:\n  - id: a\n    name: ' '\n    description: d\n    paths: [x.py]",
        "domains:\n  - id: a\n    name: n\n    description: d\n    paths: ['~/.ssh/id']",
        "domains:\n  - id: a\n    name: n\n    description: d\n    paths: ['/etc/passwd']",
        "domains:\n  - id: a\n    name: n\n    description: d\n    paths: ['../x.py']",
        "domains:\n  - id: dup\n    name: one\n    description: d\n    paths: [a.py]\n"
        "  - id: dup\n    name: two\n    description: d\n    paths: [b.py]",
    ]
    adr = tmp_path / "docs" / "decisions" / "0001-sample.md"
    adr.write_text(_SAMPLE_ADR, encoding="utf-8")

    for yaml_text in cases:
        primitives.write_text(yaml_text, encoding="utf-8")
        with pytest.raises(PrimitivesValidationError):
            validate_primitives(tmp_path)


def test_empty_catalog_documents_are_valid(tmp_path: Path) -> None:
    path = tmp_path / ".agent-factory" / "primitives.yaml"
    path.parent.mkdir(parents=True)
    for content in ("", "null", "{}", "domains: []"):
        path.write_text(content, encoding="utf-8")
        catalog = validate_primitives(tmp_path)
        assert catalog is not None
        assert catalog.domains == []


def test_duplicate_adr_prefix_without_yaml(tmp_path: Path) -> None:
    decisions = tmp_path / "docs" / "decisions"
    decisions.mkdir(parents=True)
    (decisions / "0002-a.md").write_text("---\nstatus: active\n---\n", encoding="utf-8")
    (decisions / "0002-b.md").write_text("---\nstatus: active\n---\n", encoding="utf-8")
    with pytest.raises(PrimitivesValidationError, match="0002"):
        validate_primitives(tmp_path)


def test_adr_prefix_scan_ignores_non_matching_names(tmp_path: Path) -> None:
    decisions = tmp_path / "docs" / "decisions"
    decisions.mkdir(parents=True)
    (decisions / "README.md").write_text("# readme", encoding="utf-8")
    (decisions / "001-a.md").write_text("x", encoding="utf-8")
    (decisions / "00001-a.md").write_text("x", encoding="utf-8")
    (decisions / "0001-only.md").write_text(
        "---\nstatus: active\n---\n\n## Decision\n\n- ok\n",
        encoding="utf-8",
    )
    assert validate_primitives(tmp_path) is None


def test_missing_adr_and_traversal(tmp_path: Path) -> None:
    _write_fixture_tree(tmp_path)
    yaml_path = tmp_path / ".agent-factory" / "primitives.yaml"
    yaml_path.write_text(
        yaml_path.read_text(encoding="utf-8").replace(
            "docs/decisions/0001-sample.md",
            "docs/decisions/missing.md",
        ),
        encoding="utf-8",
    )
    with pytest.raises(PrimitivesValidationError, match="missing.md"):
        validate_primitives(tmp_path)

    yaml_path.write_text(
        "domains:\n  - id: x\n    name: n\n    description: d\n    paths: [a.py]\n"
        "    adrs: [docs/decisions/../outside.md]\n",
        encoding="utf-8",
    )
    with pytest.raises(PrimitivesValidationError):
        validate_primitives(tmp_path)


def test_adr_h3_decision_heading_excluded(tmp_path: Path) -> None:
    decisions = tmp_path / "docs" / "decisions"
    decisions.mkdir(parents=True)
    (decisions / "0001-h3.md").write_text(
        "---\nstatus: active\n---\n\n"
        "### Decision\n\n- must not appear\n\n"
        "## Decision\n\n- level two appears\n",
        encoding="utf-8",
    )
    (tmp_path / ".agent-factory").mkdir()
    (tmp_path / ".agent-factory" / "primitives.yaml").write_text(
        "domains:\n  - id: d\n    name: n\n    description: d\n    paths: [a.py]\n"
        "    adrs: [docs/decisions/0001-h3.md]\n",
        encoding="utf-8",
    )
    block = render_primitives_context(tmp_path, match_mode="all")
    assert "level two appears" in block
    assert "must not appear" not in block


def test_adr_symlink_escape_raises(tmp_path: Path) -> None:
    outside = tmp_path.parent / f"outside-{tmp_path.name}.md"
    outside.write_text(
        "---\nstatus: active\n---\n\n## Decision\n\n- outside\n",
        encoding="utf-8",
    )
    decisions = tmp_path / "docs" / "decisions"
    decisions.mkdir(parents=True)
    link = decisions / "0001-link.md"
    link.symlink_to(outside)
    (tmp_path / ".agent-factory").mkdir()
    (tmp_path / ".agent-factory" / "primitives.yaml").write_text(
        "domains:\n  - id: d\n    name: n\n    description: d\n    paths: [a.py]\n"
        "    adrs: [docs/decisions/0001-link.md]\n",
        encoding="utf-8",
    )
    with pytest.raises(PrimitivesValidationError, match="escapes target_dir"):
        validate_primitives(tmp_path)


def test_adr_status_and_superseded_rendering(tmp_path: Path) -> None:
    _write_fixture_tree(tmp_path)
    superseded = tmp_path / "docs" / "decisions" / "0002-super.md"
    superseded.write_text(
        "---\nstatus: superseded\n---\n\n## Decision\n\n- hidden\n",
        encoding="utf-8",
    )
    yaml_path = tmp_path / ".agent-factory" / "primitives.yaml"
    yaml_path.write_text(
        yaml_path.read_text(encoding="utf-8")
        + "\n  - id: extra\n    name: Extra\n    description: Extra domain.\n"
        "    paths: [extra.py]\n    adrs: [docs/decisions/0002-super.md]\n",
        encoding="utf-8",
    )
    block = render_primitives_context(tmp_path, match_mode="all")
    assert "Decision bullet one." in block
    assert "hidden" not in block

    bad = tmp_path / "docs" / "decisions" / "0003-draft.md"
    bad.write_text("---\nstatus: draft\n---\n", encoding="utf-8")
    yaml_path.write_text(
        "domains:\n  - id: x\n    name: n\n    description: d\n    paths: [a.py]\n"
        "    adrs: [docs/decisions/0003-draft.md]\n",
        encoding="utf-8",
    )
    with pytest.raises(PrimitivesValidationError):
        validate_primitives(tmp_path)


def test_crlf_adr_frontmatter(tmp_path: Path) -> None:
    _write_fixture_tree(tmp_path)
    adr = tmp_path / "docs" / "decisions" / "0001-sample.md"
    adr.write_bytes(adr.read_text(encoding="utf-8").replace("\n", "\r\n").encode("utf-8"))
    validate_primitives(tmp_path)


def test_compile_glob_matches_glob_to_regex() -> None:
    patterns = ("engine/**/*.py", "src/lib/**", "src/lib/status.ts", "*")
    paths = (
        "engine/factory_engine/stages/planner.py",
        "src/lib/status.ts",
        "src/proxy.ts",
    )
    for pattern in patterns:
        compiled = compile_glob(pattern)
        legacy = _glob_to_regex(pattern)
        for path in paths:
            assert bool(compiled.match(path)) == bool(legacy.match(path))


def test_render_file_and_owned_modes(tmp_path: Path) -> None:
    _write_fixture_tree(tmp_path)
    files_block = render_primitives_context(
        tmp_path,
        match_paths=["src/lib/status.ts"],
        match_mode="files",
    )
    assert "state-machine" in files_block
    assert "backlog-queue" not in files_block

    diff = (
        'diff --git a/src/lib/status.ts b/src/lib/other.ts\n'
        "--- a/src/lib/status.ts\n+++ b/src/lib/other.ts\n"
    )
    changed = extract_changed_files_from_diff(diff)
    assert "src/lib/status.ts" in changed
    assert "src/lib/other.ts" in changed

    owned_block = render_primitives_context(
        tmp_path,
        match_paths=["engine/factory_engine/stages/planner.py"],
        match_mode="owned",
    )
    assert "state-machine" in owned_block

    no_overlap = render_primitives_context(
        tmp_path,
        match_paths=["src/components/Other.tsx"],
        match_mode="owned",
    )
    assert no_overlap == ""


def test_truncation_marker_for_long_catalog(tmp_path: Path) -> None:
    decisions = tmp_path / "docs" / "decisions"
    decisions.mkdir(parents=True)
    (decisions / "0001-only.md").write_text(
        "---\nstatus: active\n---\n\n## Decision\n\n- x\n",
        encoding="utf-8",
    )
    long_desc = "word " * 900
    (tmp_path / ".agent-factory").mkdir()
    (tmp_path / ".agent-factory" / "primitives.yaml").write_text(
        "domains:\n"
        "  - id: long\n    name: Long domain\n"
        f"    description: {long_desc}\n"
        "    paths: [a.py]\n    adrs: [docs/decisions/0001-only.md]\n",
        encoding="utf-8",
    )
    block = render_primitives_context(tmp_path, match_mode="all")
    assert len(block) <= 4000
    assert block.endswith(TRUNCATION_MARKER)

    short = render_primitives_context(tmp_path, match_paths=["no-match.ts"], match_mode="files")
    assert short == ""


def test_prompt_builders_include_fixture_heading(tmp_path: Path) -> None:
    _write_fixture_tree(tmp_path)
    config = FactoryConfig()
    _, planner_user = build_planner_prompts(
        requirement="Req",
        config=config,
        factory_dir=tmp_path,
        target_dir=tmp_path,
    )
    assert "### Repository Primitives and ADR Constraints" in planner_user
    assert "state-machine" in planner_user

    _, revise_user = build_revise_prompts(
        current_plan="plan",
        feedback="fb",
        revised_at="2026-01-01T00:00:00Z",
        config=config,
        factory_dir=tmp_path,
        target_dir=tmp_path,
    )
    assert "### Repository Primitives and ADR Constraints" in revise_user

    task = PlanTask(
        id="t1",
        title="Task",
        type="engine",
        description="Do work",
        owned_paths=["src/lib/status.ts"],
    )
    coder_prompt = build_coder_prompt(
        plan_id="p",
        plan_path="docs/plans/p.md",
        merge_commit_sha="sha",
        base_branch="main",
        config=config,
        factory_dir=tmp_path,
        task=task,
        target_dir=tmp_path,
    )
    assert "state-machine" in coder_prompt
    assert "backlog-queue" not in coder_prompt
    assert "### Assigned Task:" in coder_prompt

    full_map_prompt = build_coder_prompt(
        plan_id="p",
        plan_path="docs/plans/p.md",
        merge_commit_sha="sha",
        base_branch="main",
        config=config,
        factory_dir=tmp_path,
        target_dir=tmp_path,
    )
    assert "backlog-queue" in full_map_prompt


def test_build_review_prompts_filters_changed_files(tmp_path: Path) -> None:
    _write_fixture_tree(tmp_path)
    config = FactoryConfig()
    _, user = build_review_prompts(
        diff_text="diff --git a/src/lib/status.ts b/src/lib/status.ts\n+x",
        plan_context="ctx",
        config=config,
        factory_dir=tmp_path,
        target_dir=tmp_path,
        changed_files=["src/lib/status.ts"],
    )
    assert "### Repository Primitives and ADR Constraints" in user
    assert "nextRequirementStatus" in user

    _, empty = build_review_prompts(
        diff_text="diff --git a/other.ts b/other.ts\n+x",
        plan_context="ctx",
        config=config,
        factory_dir=tmp_path,
        target_dir=tmp_path,
        changed_files=["other.ts"],
    )
    assert "### Repository Primitives and ADR Constraints" not in empty


@respx.mock
def test_run_pr_review_injects_primitives_once(tmp_path: Path) -> None:
    _write_fixture_tree(tmp_path)
    base = "https://generativelanguage.googleapis.com/v1beta/models/gemini-4-hydrogen:generateContent"
    respx.post(base).mock(
        return_value=respx.MockResponse(
            200,
            json={
                "candidates": [
                    {"content": {"parts": [{"text": "Verdict: APPROVED"}]}}
                ]
            },
        )
    )
    captured: dict[str, str] = {}

    def _capture_generate(**kwargs: object) -> MagicMock:
        captured["user_prompt"] = str(kwargs.get("user_prompt", ""))
        response = MagicMock()
        response.text = "Verdict: APPROVED"
        response.model = "gemini-4-hydrogen"
        response.route_name = "gemini-reviewer"
        return response

    llm = _reviewer_client()
    llm.generate = MagicMock(side_effect=_capture_generate)  # type: ignore[method-assign]

    gh = MagicMock()
    gh.repo = None
    gh.get_pr_diff.return_value = (
        "diff --git a/src/lib/status.ts b/src/lib/status.ts\n"
        "--- a/src/lib/status.ts\n+++ b/src/lib/status.ts\n"
        "+const x = 1;\n"
    )
    gh.comment_on_pr.return_value = "https://example.com/comment"

    result = run_pr_review(
        target_dir=tmp_path,
        factory_dir=tmp_path,
        pr_number=1,
        pr_body="No plan",
        github_client=gh,
        llm_client=llm,
        dry_run=True,
    )
    assert result.has_diff is True
    assert captured["user_prompt"].count("nextRequirementStatus") == 1


def test_run_pr_review_broken_catalog_on_clean_diff(tmp_path: Path) -> None:
    (tmp_path / ".agent-factory").mkdir()
    (tmp_path / ".agent-factory" / "primitives.yaml").write_text("domains: [bad", encoding="utf-8")
    diff = (
        "diff --git a/src/lib/status.ts b/src/lib/status.ts\n"
        "--- a/src/lib/status.ts\n+++ b/src/lib/status.ts\n"
        "+const x = 1;\n"
    )
    gh = MagicMock()
    gh.repo = None
    gh.get_pr_diff.return_value = diff
    llm = MagicMock()

    with pytest.raises(PrimitivesValidationError):
        run_pr_review(
            target_dir=tmp_path,
            factory_dir=tmp_path,
            pr_number=3,
            pr_body="No plan",
            github_client=gh,
            llm_client=llm,
            dry_run=True,
        )
    llm.generate.assert_not_called()


def test_run_pr_review_secret_skips_broken_catalog(tmp_path: Path) -> None:
    (tmp_path / ".agent-factory").mkdir()
    (tmp_path / ".agent-factory" / "primitives.yaml").write_text("domains: [bad", encoding="utf-8")
    token = "AKIA" + ("A" * 16)
    diff = (
        "diff --git a/src/config.py b/src/config.py\n"
        "--- a/src/config.py\n+++ b/src/config.py\n"
        f"+API_KEY = {token}\n"
    )
    gh = MagicMock()
    gh.repo = None
    gh.get_pr_diff.return_value = diff
    gh.comment_on_pr.return_value = "https://example.com/c"

    llm = MagicMock()
    result = run_pr_review(
        target_dir=tmp_path,
        factory_dir=tmp_path,
        pr_number=2,
        pr_body="No plan",
        github_client=gh,
        llm_client=llm,
        dry_run=True,
    )
    assert result.needs_fix is False
    assert "[P0]" in result.comment_body
    llm.generate.assert_not_called()


def test_check_primitives_cli_exit_codes(tmp_path: Path) -> None:
    assert main(["check-primitives", "--target-dir", str(tmp_path)]) == 0
    assert main(["check-primitives", "--target-dir", str(REPO_ROOT)]) == 0
    decisions = tmp_path / "docs" / "decisions"
    decisions.mkdir(parents=True)
    (decisions / "0002-a.md").write_text("x", encoding="utf-8")
    (decisions / "0002-b.md").write_text("y", encoding="utf-8")
    assert main(["check-primitives", "--target-dir", str(tmp_path)]) == 1


def test_repo_self_check_catalog_length() -> None:
    validate_primitives(REPO_ROOT)
    render = render_primitives_context(REPO_ROOT, match_mode="all")
    for domain_id in (
        "control-plane-webhooks",
        "state-machine",
        "backlog-queue",
        "bootstrap-templates",
        "engine-stage-routing",
        "engine-coder-router",
        "engine-pr-review",
    ):
        assert domain_id in render
    for adr in (
        "docs/decisions/0001-zero-dollar-free-tier-first.md",
        "docs/decisions/0002-protected-paths-boundary.md",
        "docs/decisions/0003-monotonic-state-machine.md",
    ):
        assert adr in render
    assert 3200 <= len(render) <= 3500
    assert len(render) <= 4000
    assert TRUNCATION_MARKER not in render


def test_trigger_coder_dry_run_fails_on_duplicate_prefix(tmp_path: Path) -> None:
    plan_dir = tmp_path / "docs" / "plans"
    plan_dir.mkdir(parents=True)
    plan_file = plan_dir / "20260101-test.md"
    plan_file.write_text("# plan\n", encoding="utf-8")
    decisions = tmp_path / "docs" / "decisions"
    decisions.mkdir(parents=True)
    (decisions / "0002-a.md").write_text("---\nstatus: active\n---\n", encoding="utf-8")
    (decisions / "0002-b.md").write_text("---\nstatus: active\n---\n", encoding="utf-8")

    with pytest.raises(PrimitivesValidationError):
        run_trigger_coder(
            target_dir=tmp_path,
            factory_dir=tmp_path,
            cursor_api_key="key",
            repo="o/r",
            repo_url="https://github.com/o/r",
            merge_commit_sha="sha1234567890123456789012345678901234567890",
            pr_body=f"Plan: docs/plans/{plan_file.name}",
            dry_run=True,
        )