"""Pure helpers mapping stage YAML providers to HTTP ``RouteConfig`` chains."""

from __future__ import annotations

import os
from typing import Literal
from urllib.parse import urlparse

from factory_engine.config import CursorModelParamEntry, ResolvedStageRoute, StageRouteConfig
from factory_engine.llm.models import DEFAULT_PROFILES_CONFIG, RouteConfig

StageProfileLabel = Literal["planner", "reviewer", "qa"]

_PROVIDER_DEFAULT_MODELS: dict[str, str] = {
    "gemini": "gemini-3.8-flash",
    "groq": "openai/gpt-oss-120b",
    "nvidia": "z-ai/glm-5.3-flash",
    "openai": "gpt-6-luna",
    "openrouter": "openai/gpt-4o",
    "openai_compat": "gpt-4o",
    "xai": "grok-3-mini",
    "ollama": "qwen2.5-coder:14b",
}


def _default_model_for_provider(provider: str, profile_label: StageProfileLabel) -> str:
    profiles = DEFAULT_PROFILES_CONFIG.profiles
    lookup = profile_label
    if lookup not in profiles:
        lookup = "reviewer" if profile_label == "qa" else "planner"
    routes = profiles[lookup].routes
    for route in routes:
        if provider == "gemini" and route.adapter == "gemini":
            return route.model
        if provider == "groq" and "groq" in route.name:
            return route.model
        if provider == "nvidia" and "nvidia" in route.name:
            return route.model
        if provider == "openai" and route.adapter == "openai_responses":
            return route.model
    return _PROVIDER_DEFAULT_MODELS.get(provider, "unknown")


def llm_provider_to_route(
    provider: str,
    model: str | None,
    *,
    profile_label: StageProfileLabel = "planner",
) -> RouteConfig | None:
    """Map a declarative stage provider id to a single HTTP route (``None`` for ``cursor``)."""
    if provider == "cursor":
        return None

    resolved_model = model or _default_model_for_provider(provider, profile_label)

    if provider == "gemini":
        return RouteConfig(
            name="stage-gemini",
            adapter="gemini",
            base_url="https://generativelanguage.googleapis.com/v1beta",
            model=resolved_model,
            api_key_env="GEMINI_API_KEY",
            max_tokens=8192 if profile_label == "planner" else 8192,
            timeout_sec=120.0 if profile_label == "planner" else 60.0,  # reviewer + qa
            retries=1,
            backoff_sec=10.0,
        )
    if provider == "groq":
        return RouteConfig(
            name="stage-groq",
            adapter="openai_compat",
            base_url="https://api.groq.com/openai/v1",
            model=resolved_model,
            api_key_env="GROQ_API_KEY",
            max_input_chars=36000,
            max_tokens=8192,
        )
    if provider == "nvidia":
        return RouteConfig(
            name="stage-nvidia",
            adapter="openai_compat",
            base_url="https://integrate.api.nvidia.com/v1",
            model=resolved_model,
            api_key_env="NVIDIA_API_KEY",
            max_tokens=8192,
            timeout_sec=45.0,
            retries=0,
        )
    if provider == "openrouter":
        return RouteConfig(
            name="stage-openrouter",
            adapter="openai_compat",
            base_url="https://openrouter.ai/api/v1",
            model=resolved_model,
            api_key_env="OPENROUTER_API_KEY",
            max_tokens=8192,
        )
    if provider == "xai":
        return RouteConfig(
            name="stage-xai",
            adapter="openai_compat",
            base_url="https://api.x.ai/v1",
            model=resolved_model,
            api_key_env="XAI_API_KEY",
            max_tokens=8192,
        )
    if provider == "openai":
        return RouteConfig(
            name="stage-openai",
            adapter="openai_responses",
            base_url="https://api.openai.com/v1",
            model=resolved_model,
            api_key_env="OPENAI_API_KEY",
            max_tokens=8192,
        )
    if provider == "openai_compat":
        base_url = os.environ.get("OPENAI_COMPATIBLE_BASE_URL", "").strip()
        if not base_url:
            return None
        return RouteConfig(
            name="stage-openai-compat",
            adapter="openai_compat",
            base_url=base_url,
            model=resolved_model,
            api_key_env="OPENAI_COMPATIBLE_API_KEY",
            max_tokens=8192,
        )
    if provider == "ollama":
        raw_base = os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434/v1")
        stripped_base = raw_base.strip() or "http://localhost:11434/v1"
        parsed = urlparse(stripped_base)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            return None
        return RouteConfig(
            name="stage-ollama",
            adapter="openai_compat",
            base_url=stripped_base.rstrip("/"),
            model=resolved_model,
            api_key_env="",
            api_key_optional=True,
            max_tokens=8192,
            timeout_sec=180.0,
            retries=0,
            backoff_sec=10.0,
        )
    return None


def resolve_plan_model_override(workflow_model: str | None) -> str | None:
    """Workflow ``model`` input, then ``PLAN_MODEL``, else None."""
    workflow = (workflow_model or "").strip()
    if workflow:
        return workflow
    env_model = (os.environ.get("PLAN_MODEL") or "").strip()
    return env_model or None


def expand_llm_stage_chain(
    stage_route: StageRouteConfig,
    *,
    profile_label: StageProfileLabel = "planner",
) -> list[ResolvedStageRoute]:
    """Expand primary + fallback entries into ordered resolved routes."""
    entries: list[tuple[str, str | None, list[CursorModelParamEntry] | None, int | None]] = [
        (stage_route.provider, stage_route.model, stage_route.model_params, stage_route.timeout_sec)
    ]
    for fb in stage_route.fallback or []:
        entries.append((fb.provider, fb.model, fb.model_params, fb.timeout_sec))

    resolved: list[ResolvedStageRoute] = []
    for provider, model, model_params, timeout_sec in entries:
        http_route = llm_provider_to_route(provider, model, profile_label=profile_label)
        if http_route is not None and timeout_sec is not None:
            http_route = http_route.model_copy(update={"timeout_sec": float(timeout_sec)})
        resolved.append(
            ResolvedStageRoute(
                provider=provider,
                model=model,
                model_params=model_params,
                http_route=http_route,
            )
        )
    return resolved


# LLM slugs that map to the api_cli (Aider) coder implementation in code/fix stages.
CODER_API_LLM_PROVIDERS: frozenset[str] = frozenset(
    {
        "gemini",
        "groq",
        "nvidia",
        "openai",
        "openrouter",
        "openai_compat",
        "xai",
        "ollama",
    }
)


def normalize_coder_route_provider(provider: str) -> tuple[str, str | None]:
    """Map declarative stage providers to concrete coder implementations."""
    if provider == "gemini_cli":
        return "gemini_cli", None
    if provider in ("cursor", "custom_cli", "api_cli"):
        return provider, None
    if provider in CODER_API_LLM_PROVIDERS:
        return "api_cli", provider
    return provider, None


def aider_model_name(llm_provider: str, model: str | None) -> str:
    """Build an Aider/LiteLLM model id for a configured LLM provider slug."""
    resolved = (model or _default_model_for_provider(llm_provider, "planner")).strip()
    if llm_provider == "groq":
        return resolved if resolved.startswith("groq/") else f"groq/{resolved}"
    if llm_provider == "openrouter":
        return resolved if resolved.startswith("openrouter/") else f"openrouter/{resolved}"
    if llm_provider == "nvidia":
        return resolved if "/" in resolved else f"nvidia_nim/{resolved}"
    if llm_provider == "xai":
        return resolved if resolved.startswith("xai/") else f"xai/{resolved}"
    if llm_provider == "openai":
        return resolved
    if llm_provider == "gemini":
        return resolved if resolved.startswith("gemini/") else f"gemini/{resolved}"
    if llm_provider == "openai_compat":
        return resolved
    if llm_provider == "ollama":
        return resolved if resolved.startswith("ollama/") else f"ollama/{resolved}"
    return resolved


def api_cli_env_for_llm_provider(llm_provider: str) -> dict[str, str]:
    """Provider API keys and base URLs passed to the Aider child process."""
    route = llm_provider_to_route(llm_provider, None, profile_label="planner")
    env: dict[str, str] = {}
    if route is None:
        return env
    if route.api_key_env:
        value = (os.environ.get(route.api_key_env) or "").strip()
        if value:
            env[route.api_key_env] = value
    if llm_provider == "openai_compat" and route.base_url:
        env["OPENAI_API_BASE"] = route.base_url.rstrip("/")
    if llm_provider == "ollama" and route.base_url:
        env["OLLAMA_API_BASE"] = route.base_url.rstrip("/")
    return env