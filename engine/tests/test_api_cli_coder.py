"""Offline tests for api_cli (Aider) coder routes and provider normalization."""

from __future__ import annotations

from unittest.mock import patch

import pytest

from factory_engine.coders.api_cli import ApiCliCoder
from factory_engine.coders.router import CoderRouter
from factory_engine.config import (
    FactoryConfig,
    StageRouteConfig,
    StagesConfig,
    resolve_coder_routes,
)
from factory_engine.preflight_llm_secrets import evaluate_preflight, is_valid_api_key
from factory_engine.stage_routing import aider_model_name, normalize_coder_route_provider


def test_normalize_groq_to_api_cli() -> None:
    impl, slug = normalize_coder_route_provider("groq")
    assert impl == "api_cli"
    assert slug == "groq"


def test_resolve_coder_routes_groq_chain() -> None:
    cfg = FactoryConfig(
        stages=StagesConfig(
            code=StageRouteConfig(
                provider="groq",
                model="openai/gpt-oss-120b",
                fallback=["gemini_cli", "cursor"],
            )
        )
    )
    routes = resolve_coder_routes(cfg, "code")
    assert routes[0].provider == "api_cli"
    assert routes[0].api_llm_provider == "groq"
    assert routes[1].provider == "gemini_cli"


def test_aider_model_name_groq_prefix() -> None:
    assert aider_model_name("groq", "openai/gpt-oss-120b").startswith("groq/")


def test_preflight_groq_only_code_route(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "gsk_live")
    cfg = FactoryConfig(
        stages=StagesConfig(code=StageRouteConfig(provider="groq", fallback=["gemini_cli"]))
    )
    decision = evaluate_preflight(cfg, "code", {"GROQ_API_KEY": "gsk_live"})
    assert decision.ok is True


def test_preflight_placeholder_skips_route() -> None:
    cfg = FactoryConfig(stages=StagesConfig(code=StageRouteConfig(provider="groq")))
    assert (
        evaluate_preflight(cfg, "code", {"GROQ_API_KEY": "REPLACE_ME_abcd"}).ok is False
    )


def test_api_cli_skip_reason_missing_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    coder = ApiCliCoder(llm_provider="groq")
    assert coder.skip_reason({}) is not None


def test_router_mocked_429_retries_then_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "gem-key")
    calls = {"n": 0}

    class _FlakyGemini:
        name = "gemini_cli"
        prompt_style = "local_cli"
        model = None
        route_timeout_sec = None

        def skip_reason(self, _ctx):  # noqa: ANN001
            return None

        def dispatch(self, _ctx):  # noqa: ANN001
            calls["n"] += 1
            from factory_engine.coders.base import CoderFallbackError

            raise CoderFallbackError("gemini CLI failed (exit 173): rate limit")

    class _GroqOk:
        name = "api_cli"
        prompt_style = "local_cli"
        model = "openai/gpt-oss-120b"
        route_timeout_sec = None
        llm_provider = "groq"

        def skip_reason(self, _ctx):  # noqa: ANN001
            if not is_valid_api_key(__import__("os").environ.get("GROQ_API_KEY")):
                return "missing key"
            return None

        def dispatch(self, _ctx):  # noqa: ANN001
            from factory_engine.coders.base import CoderResult

            return CoderResult(provider="api_cli", branch_name="feature/x", model="groq/m")

    monkeypatch.setenv("GROQ_API_KEY", "gsk_live")
    router = CoderRouter(
        providers=[_FlakyGemini(), _GroqOk()],
    )
    with patch("factory_engine.coders.router.time.sleep"):
        result = router.dispatch(
            {
                "prompt": "work",
                "prompt_local_cli": "work",
                "github_token": "ghs_test",
                "target_dir": "/tmp",
                "repo": "o/r",
                "mode": "feature",
                "base_branch": "main",
                "plan_id": "p1",
            }
        )
    assert result.provider == "api_cli"
    assert calls["n"] == 1