"""Pydantic models and default waterfall profiles for the LLM client."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

AdapterName = Literal["gemini", "openai_compat", "openai_responses"]


class RouteConfig(BaseModel):
    """Single provider route configuration in an LLM waterfall."""

    name: str
    adapter: AdapterName
    base_url: str
    model: str
    api_key_env: str
    api_key_optional: bool = False
    timeout_sec: float = Field(default=120.0, gt=0)
    retries: int = Field(default=1, ge=0)
    backoff_sec: float = Field(default=10.0, ge=0)
    max_input_chars: int | None = Field(default=None, gt=0)
    max_tokens: int | None = Field(default=None, gt=0)


class LLMResponse(BaseModel):
    """Result returned by a successful LLM invocation."""

    text: str
    route_name: str
    adapter: str
    model: str
    tier_index: int
    elapsed_sec: float
    attempts: int


class ProfileRoutes(BaseModel):
    """Wrapper matching `llm_profiles.json` profile structure."""

    routes: list[RouteConfig]
    global_timeout_sec: float | None = Field(default=None, gt=0)


class LLMProfilesConfig(BaseModel):
    """Top-level LLM waterfall configuration."""

    global_timeout_sec: float = Field(default=540.0, gt=0)
    profiles: dict[str, ProfileRoutes]


def _default_routes(
    max_tokens: int,
    *,
    gemini_timeout_sec: float = 120.0,
    gemini_retries: int = 1,
    gemini_flash_timeout_sec: float | None = None,
    gemini_flash_retries: int | None = None,
    gemini_flash_backoff_sec: float = 10.0,
) -> list[RouteConfig]:
    flash_timeout = (
        gemini_flash_timeout_sec if gemini_flash_timeout_sec is not None else gemini_timeout_sec
    )
    flash_retries = (
        gemini_flash_retries if gemini_flash_retries is not None else gemini_retries
    )
    return [
        RouteConfig(
            name="gemini-hydrogen",
            adapter="gemini",
            base_url="https://generativelanguage.googleapis.com/v1beta",
            model="gemini-4-hydrogen",
            api_key_env="GEMINI_API_KEY",
            max_tokens=16384,
            timeout_sec=gemini_timeout_sec,
            retries=gemini_retries,
            backoff_sec=15.0,
        ),
        RouteConfig(
            name="gemini-flash",
            adapter="gemini",
            base_url="https://generativelanguage.googleapis.com/v1beta",
            model="gemini-3.8-flash",
            api_key_env="GEMINI_API_KEY",
            max_tokens=max_tokens,
            timeout_sec=flash_timeout,
            retries=flash_retries,
            backoff_sec=gemini_flash_backoff_sec,
        ),
        RouteConfig(
            name="groq-oss",
            adapter="openai_compat",
            base_url="https://api.groq.com/openai/v1",
            model="openai/gpt-oss-120b",
            api_key_env="GROQ_API_KEY",
            max_input_chars=36000,
            max_tokens=max_tokens,
            timeout_sec=120.0,
            retries=1,
            backoff_sec=10.0,
        ),
        RouteConfig(
            name="nvidia-glm",
            adapter="openai_compat",
            base_url="https://integrate.api.nvidia.com/v1",
            model="z-ai/glm-5.3-flash",
            api_key_env="NVIDIA_API_KEY",
            max_tokens=max_tokens,
            timeout_sec=75.0,
            retries=0,
            backoff_sec=10.0,
        ),
        RouteConfig(
            name="nvidia-minimax",
            adapter="openai_compat",
            base_url="https://integrate.api.nvidia.com/v1",
            model="minimaxai/minimax-m3.1-flash",
            api_key_env="NVIDIA_API_KEY",
            max_tokens=max_tokens,
            timeout_sec=75.0,
            retries=0,
            backoff_sec=10.0,
        ),
        RouteConfig(
            name="nvidia-nemotron",
            adapter="openai_compat",
            base_url="https://integrate.api.nvidia.com/v1",
            model="nvidia/nemotron-3-ultra-550b-a55b",
            api_key_env="NVIDIA_API_KEY",
            max_tokens=max_tokens,
            timeout_sec=75.0,
            retries=0,
            backoff_sec=10.0,
        ),
        RouteConfig(
            name="openai-fallback",
            adapter="openai_responses",
            base_url="https://api.openai.com/v1",
            model="gpt-6-luna",
            api_key_env="OPENAI_API_KEY",
            max_tokens=max_tokens,
            timeout_sec=120.0,
            retries=1,
            backoff_sec=10.0,
        ),
    ]


_REVIEWER_PROFILE = ProfileRoutes(
    routes=_default_routes(
        8192,
        gemini_timeout_sec=60.0,
        gemini_retries=0,
        gemini_flash_timeout_sec=45.0,
        gemini_flash_retries=1,
        gemini_flash_backoff_sec=5.0,
    ),
    global_timeout_sec=300.0,
)

DEFAULT_PROFILES_CONFIG = LLMProfilesConfig(
    global_timeout_sec=540.0,
    profiles={
        "planner": ProfileRoutes(routes=_default_routes(8192)),
        "reviewer": _REVIEWER_PROFILE,
        "qa": _REVIEWER_PROFILE.model_copy(deep=True),
        "default": ProfileRoutes(routes=_default_routes(8192)),
    },
)
