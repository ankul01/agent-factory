"""Tests for declarative stage routing helpers."""

from __future__ import annotations

from pathlib import Path

import pytest
import respx

from factory_engine.config import (
    FactoryConfig,
    StageRouteConfig,
    load_config,
    resolve_coder_stage,
    resolve_llm_stage,
)
from factory_engine.llm.client import LLMClient
from factory_engine.llm.cursor_cli import CursorCliUnavailable, invoke_cursor_cli_plan_review
from factory_engine.stage_routing import expand_llm_stage_chain, llm_provider_to_route


def test_load_config_stages_parses_providers(tmp_path: Path) -> None:
    (tmp_path / ".agent-factory.yml").write_text(
        """
stages:
  plan:
    provider: groq
    model: openai/gpt-oss-120b
    fallback:
      - provider: gemini
  code:
    provider: cursor
    model: composer-2.5
    fallback: [gemini_cli]
  review:
    provider: openai_compat
    model: gpt-4o
  fix:
    provider: cursor
""".lstrip(),
        encoding="utf-8",
    )
    cfg = load_config(tmp_path)
    assert cfg.stages is not None
    assert cfg.stages.plan is not None
    assert cfg.stages.plan.provider == "groq"
    assert cfg.stages.plan.fallback[0].provider == "gemini"
    assert cfg.stages.code is not None
    assert cfg.stages.code.fallback[0].provider == "gemini_cli"


def test_load_config_rejects_invalid_coder_provider(tmp_path: Path) -> None:
    (tmp_path / ".agent-factory.yml").write_text(
        "stages:\n  code:\n    provider: gemini\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="Invalid coder provider"):
        load_config(tmp_path)


def test_empty_stages_mapping_treated_as_unset(tmp_path: Path) -> None:
    (tmp_path / ".agent-factory.yml").write_text("stages: {}\n", encoding="utf-8")
    cfg = load_config(tmp_path)
    assert cfg.stages is None


def test_resolve_coder_stage_fix_inherits_code(tmp_path: Path) -> None:
    (tmp_path / ".agent-factory.yml").write_text(
        """
stages:
  code:
    provider: cursor
    model: composer-2.5
""".lstrip(),
        encoding="utf-8",
    )
    cfg = load_config(tmp_path)
    assert resolve_coder_stage(cfg, "fix") == [("cursor", "composer-2.5")]


def test_resolve_coder_stage_defaults_without_stages() -> None:
    cfg = FactoryConfig()
    assert resolve_coder_stage(cfg, "code") == [("cursor", None), ("gemini_cli", None)]


def test_expand_llm_stage_chain_string_fallback() -> None:
    route = StageRouteConfig(
        provider="groq",
        model="openai/gpt-oss-120b",
        fallback=["gemini"],
    )
    chain = expand_llm_stage_chain(route, profile_label="planner")
    assert len(chain) == 2
    assert chain[0].provider == "groq"
    assert chain[1].provider == "gemini"


@respx.mock
def test_openai_compat_requires_base_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENAI_COMPATIBLE_BASE_URL", raising=False)
    assert llm_provider_to_route("openai_compat", "gpt-4o") is None

    monkeypatch.setenv("OPENAI_COMPATIBLE_BASE_URL", "https://compat.example/v1")
    route = llm_provider_to_route("openai_compat", "gpt-4o")
    assert route is not None
    assert route.base_url == "https://compat.example/v1"

    monkeypatch.setenv("OPENAI_COMPATIBLE_API_KEY", "key_compat_test")
    respx.post("https://compat.example/v1/chat/completions").mock(
        return_value=respx.MockResponse(
            200,
            json={
                "choices": [{"message": {"content": '{"verdict":"APPROVED"}'}}],
            },
        )
    )
    client = LLMClient()
    response = client.generate_from_routes(
        [route],
        profile_label="reviewer",
        system_prompt="",
        user_prompt="review",
        provider_label="openai_compat",
    )
    assert response.text


def test_cursor_cli_unavailable_when_agent_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("factory_engine.llm.cursor_cli.shutil.which", lambda _: None)
    with pytest.raises(CursorCliUnavailable):
        invoke_cursor_cli_plan_review(
            mode="review",
            prompt="hello",
            model=None,
            timeout_sec=5.0,
        )


def test_cursor_cli_removes_config_dir(monkeypatch: pytest.MonkeyPatch) -> None:
    removed: list[str] = []

    def fake_rmtree(path: str, *, ignore_errors: bool) -> None:
        removed.append(path)

    monkeypatch.setattr("factory_engine.llm.cursor_cli.shutil.which", lambda _: "/bin/agent")
    monkeypatch.setattr(
        "factory_engine.llm.cursor_cli.tempfile.mkdtemp",
        lambda **_: "/tmp/af-cursor-test",
    )
    monkeypatch.setattr("factory_engine.llm.cursor_cli.shutil.rmtree", fake_rmtree)

    def fake_run(*_a, **_k):  # noqa: ANN002
        class _Proc:
            returncode = 0
            stdout = "plan output"
            stderr = ""

        return _Proc()

    monkeypatch.setattr("factory_engine.llm.cursor_cli.subprocess.run", fake_run)
    text = invoke_cursor_cli_plan_review(
        mode="plan",
        prompt="req",
        model="composer-2.5",
        timeout_sec=5.0,
    )
    assert text == "plan output"
    assert removed == ["/tmp/af-cursor-test"]


def test_resolve_llm_stage_empty_when_unset() -> None:
    cfg = FactoryConfig()
    assert resolve_llm_stage(cfg, "plan") == []