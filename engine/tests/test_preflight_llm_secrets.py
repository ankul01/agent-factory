"""Offline tests for provider-aware LLM/coder secret preflight."""

from __future__ import annotations

from pathlib import Path

import pytest

from factory_engine.cli import main
from factory_engine.config import FactoryConfig, StageRouteConfig, StagesConfig
from factory_engine.preflight_llm_secrets import (
    evaluate_preflight,
    is_valid_api_key,
    required_secret_names,
    run_preflight,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = REPO_ROOT / ".github" / "workflows"
PREFLIGHT_ACTION = REPO_ROOT / ".github" / "actions" / "preflight-llm-secrets" / "action.yml"
REUSABLE_WITH_PREFLIGHT = (
    "reusable-planner.yml",
    "reusable-planner-revise.yml",
    "reusable-plan-review.yml",
    "reusable-pr-review.yml",
    "reusable-qa-test.yml",
    "reusable-trigger-coder.yml",
    "reusable-code-fix.yml",
)


def test_is_valid_api_key_rejects_empty_and_placeholder() -> None:
    assert is_valid_api_key("sk-live") is True
    assert is_valid_api_key("") is False
    assert is_valid_api_key("   ") is False
    assert is_valid_api_key(None) is False
    assert is_valid_api_key("REPLACE_ME_abcd") is False


def test_plan_preflight_requires_only_configured_provider_secret() -> None:
    config = FactoryConfig(
        stages=StagesConfig(plan=StageRouteConfig(provider="groq", model="openai/gpt-oss-120b"))
    )
    assert required_secret_names(config, "plan") == ("GROQ_API_KEY",)
    fail = evaluate_preflight(
        config,
        "plan",
        {"GEMINI_API_KEY": "gemini-real", "CURSOR_API_KEY": "cursor-real"},
        repository="acme/demo",
    )
    assert fail.ok is False
    assert "GROQ_API_KEY" in fail.message
    assert "CURSOR_API_KEY" not in fail.message
    ok = evaluate_preflight(config, "plan", {"GROQ_API_KEY": "gsk_live"})
    assert ok.ok is True


def test_review_preflight_uses_xai_not_unrelated_keys() -> None:
    config = FactoryConfig(
        stages=StagesConfig(
            plan=StageRouteConfig(provider="groq"),
            review=StageRouteConfig(provider="xai", model="grok-3-mini"),
        )
    )
    assert required_secret_names(config, "review") == ("XAI_API_KEY",)
    fail = evaluate_preflight(config, "review", {"GROQ_API_KEY": "gsk_live"})
    assert fail.ok is False
    ok = evaluate_preflight(config, "review", {"XAI_API_KEY": "xai-live"})
    assert ok.ok is True


_UNSET_PLAN_SECRETS = (
    "GEMINI_API_KEY",
    "GROQ_API_KEY",
    "NVIDIA_API_KEY",
    "OPENAI_API_KEY",
    "CURSOR_API_KEY",
)
_UNSET_REVIEW_SECRETS = (
    "GEMINI_API_KEY",
    "GROQ_API_KEY",
    "NVIDIA_API_KEY",
    "OPENAI_API_KEY",
)


def test_unset_stages_accepts_any_default_profile_secret() -> None:
    config = FactoryConfig()
    assert required_secret_names(config, "plan") == _UNSET_PLAN_SECRETS
    assert required_secret_names(config, "review") == _UNSET_REVIEW_SECRETS
    for name in _UNSET_PLAN_SECRETS:
        assert evaluate_preflight(config, "plan", {name: "live-key"}).ok is True
    for name in _UNSET_REVIEW_SECRETS:
        assert evaluate_preflight(config, "review", {name: "live-key"}).ok is True
    assert evaluate_preflight(config, "plan", {}).ok is False
    assert evaluate_preflight(config, "plan", {"GEMINI_API_KEY": "REPLACE_ME_abcd"}).ok is False
    assert evaluate_preflight(config, "review", {"CURSOR_API_KEY": "cursor-real"}).ok is False
    assert (
        evaluate_preflight(
            config,
            "plan",
            {"GEMINI_API_KEY": "REPLACE_ME_abcd", "GROQ_API_KEY": "gsk_live"},
        ).ok
        is True
    )


def test_ollama_with_gemini_fallback_passes_without_keys() -> None:
    config = FactoryConfig(
        stages=StagesConfig(
            plan=StageRouteConfig(provider="ollama", fallback=["gemini"]),
            review=StageRouteConfig(provider="ollama", fallback=["gemini"]),
        )
    )
    assert required_secret_names(config, "plan") == ("GEMINI_API_KEY",)
    assert evaluate_preflight(config, "plan", {}).ok is True
    assert evaluate_preflight(config, "review", {}).ok is True


def test_custom_cli_with_gemini_cli_fallback_passes_with_one_route() -> None:
    config = FactoryConfig(
        stages=StagesConfig(
            code=StageRouteConfig(provider="custom_cli", fallback=["gemini_cli"]),
            fix=StageRouteConfig(provider="custom_cli", fallback=["gemini_cli"]),
        )
    )
    names = required_secret_names(config, "code")
    assert set(names) == {"CUSTOM_CODER_CMD", "GEMINI_API_KEY"}
    assert evaluate_preflight(config, "code", {}).ok is False
    env = {
        "CUSTOM_CODER_CMD": "aider --yes --message-file {prompt_file}",
        "GEMINI_API_KEY": "gem-live",
    }
    assert evaluate_preflight(config, "code", env).ok is True
    assert evaluate_preflight(config, "fix", env).ok is True


def test_groq_primary_with_ollama_fallback_executable_via_ollama() -> None:
    config = FactoryConfig(
        stages=StagesConfig(plan=StageRouteConfig(provider="groq", fallback=["ollama"]))
    )
    assert required_secret_names(config, "plan") == ("GROQ_API_KEY",)
    assert evaluate_preflight(config, "plan", {}).ok is True
    assert evaluate_preflight(config, "plan", {"GROQ_API_KEY": "gsk_live"}).ok is True


def test_cursor_primary_with_custom_cli_fallback_requires_cursor_key() -> None:
    config = FactoryConfig(
        stages=StagesConfig(code=StageRouteConfig(provider="cursor", fallback=["custom_cli"]))
    )
    assert required_secret_names(config, "code") == ("CURSOR_API_KEY",)
    assert evaluate_preflight(config, "code", {}).ok is False
    assert evaluate_preflight(config, "code", {"CURSOR_API_KEY": "cur"}).ok is True


def test_code_preflight_default_order_accepts_cursor_or_gemini() -> None:
    config = FactoryConfig()
    names = required_secret_names(config, "code")
    assert names == ("CURSOR_API_KEY", "GEMINI_API_KEY")
    assert evaluate_preflight(config, "code", {"CURSOR_API_KEY": "cur"}).ok is True
    assert evaluate_preflight(config, "code", {"GEMINI_API_KEY": "gem"}).ok is True
    assert evaluate_preflight(config, "code", {}).ok is False


def test_code_preflight_gemini_cli_only() -> None:
    config = FactoryConfig(
        stages=StagesConfig(code=StageRouteConfig(provider="gemini_cli")),
    )
    assert required_secret_names(config, "code") == ("GEMINI_API_KEY",)
    assert evaluate_preflight(config, "code", {"CURSOR_API_KEY": "cur"}).ok is False
    assert evaluate_preflight(config, "code", {"GEMINI_API_KEY": "gem"}).ok is True


def test_run_preflight_reads_target_yaml(tmp_path: Path) -> None:
    (tmp_path / ".agent-factory.yml").write_text(
        "stages:\n  plan:\n    provider: openrouter\n    model: openai/gpt-4o\n",
        encoding="utf-8",
    )
    env = {"OPENROUTER_API_KEY": "or-live", "GITHUB_REPOSITORY": "acme/demo"}
    assert run_preflight(stage="plan", target_dir=tmp_path, factory_dir=tmp_path, environ=env) == 0
    assert (
        run_preflight(
            stage="plan",
            target_dir=tmp_path,
            factory_dir=tmp_path,
            environ={"GEMINI_API_KEY": "gem"},
        )
        == 1
    )


def test_cli_preflight_secrets_command(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / ".agent-factory.yml").write_text(
        "stages:\n  plan:\n    provider: openai\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("OPENAI_API_KEY", "sk-live")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    assert (
        main(
            [
                "preflight-secrets",
                "--stage",
                "plan",
                "--target-dir",
                str(tmp_path),
                "--factory-dir",
                str(tmp_path),
            ]
        )
        == 0
    )


def test_reusable_workflows_use_shared_preflight_action() -> None:
    assert PREFLIGHT_ACTION.is_file()
    action = PREFLIGHT_ACTION.read_text(encoding="utf-8")
    assert "factory-engine preflight-secrets" in action
    assert "valid_api_key" not in action
    needle = "uses: ./factory/.github/actions/preflight-llm-secrets"
    for name in REUSABLE_WITH_PREFLIGHT:
        text = (WORKFLOWS / name).read_text(encoding="utf-8")
        assert needle in text, f"{name} must call the shared preflight action"
        assert "valid_api_key()" not in text, f"{name} must not inline valid_api_key"
        assert ".github/actions/preflight-llm-secrets" in text
