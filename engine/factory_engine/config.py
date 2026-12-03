"""Configuration loader for target repositories (.agent-factory.yml)."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from factory_engine.llm.models import RouteConfig

CONFIG_FILENAME = ".agent-factory.yml"

StageProviderLLM = Literal[
    "gemini",
    "groq",
    "nvidia",
    "openai",
    "openrouter",
    "openai_compat",
    "cursor",
]
StageProviderCoder = Literal["cursor", "gemini_cli"]

_LLM_STAGE_KEYS = frozenset({"plan", "review"})
_CODER_STAGE_KEYS = frozenset({"code", "fix"})


class StageFallbackEntry(BaseModel):
    """One fallback provider entry in a stage route chain."""

    provider: str
    model: str | None = None


class StageRouteConfig(BaseModel):
    """Primary provider/model plus ordered fallback chain for one SDLC stage."""

    provider: str
    model: str | None = None
    fallback: list[StageFallbackEntry] = Field(default_factory=list)

    @field_validator("fallback", mode="before")
    @classmethod
    def _normalize_fallback(cls, value: object) -> object:
        if not isinstance(value, list):
            return value
        normalized: list[object] = []
        for item in value:
            if isinstance(item, str):
                normalized.append({"provider": item, "model": None})
            else:
                normalized.append(item)
        return normalized


class StagesConfig(BaseModel):
    """Optional per-stage routing block from ``.agent-factory.yml``."""

    plan: StageRouteConfig | None = None
    code: StageRouteConfig | None = None
    review: StageRouteConfig | None = None
    fix: StageRouteConfig | None = None

    @model_validator(mode="before")
    @classmethod
    def _reject_non_mapping(cls, value: object) -> object:
        if value is None:
            return {}
        return value


class ResolvedStageRoute(BaseModel):
    """One expanded stage route (HTTP and/or Cursor CLI)."""

    provider: str
    model: str | None = None
    http_route: RouteConfig | None = None


class FactoryConfig(BaseModel):
    """Schema for `.agent-factory.yml` with safe defaults."""

    model_config = ConfigDict(extra="ignore")

    archetype: str = "general"
    deploy_mode: Literal["cloud", "local"] = "cloud"
    deploy_lane: str | None = None
    health_path: str | None = None
    test_command: str | None = None
    protected_paths: list[str] = Field(default_factory=lambda: [".github/workflows/**"])
    plan_dir: str = "docs/plans"
    stages: StagesConfig | None = None

    @model_validator(mode="after")
    def _normalize_empty_stages(self) -> FactoryConfig:
        if self.stages is None:
            return self
        if (
            self.stages.plan is None
            and self.stages.code is None
            and self.stages.review is None
            and self.stages.fix is None
        ):
            return self.model_copy(update={"stages": None})
        return self


def _validate_stage_provider(stage_key: str, provider: str) -> None:
    if stage_key in _LLM_STAGE_KEYS:
        allowed = {
            "gemini",
            "groq",
            "nvidia",
            "openai",
            "openrouter",
            "openai_compat",
            "cursor",
        }
        if provider not in allowed:
            raise ValueError(
                f"Invalid LLM provider '{provider}' for stages.{stage_key}; "
                f"allowed: {sorted(allowed)}"
            )
    if stage_key in _CODER_STAGE_KEYS:
        allowed = {"cursor", "gemini_cli"}
        if provider not in allowed:
            raise ValueError(
                f"Invalid coder provider '{provider}' for stages.{stage_key}; "
                f"allowed: {sorted(allowed)}"
            )


def _validate_stages_config(stages: StagesConfig) -> None:
    for key in ("plan", "code", "review", "fix"):
        route = getattr(stages, key, None)
        if route is None:
            continue
        _validate_stage_provider(key, route.provider)
        for fb in route.fallback:
            _validate_stage_provider(key, fb.provider)


def resolve_llm_stage(
    config: FactoryConfig,
    stage: Literal["plan", "review"],
) -> list[ResolvedStageRoute]:
    """Return expanded LLM stage routes, or an empty list when ``stages`` is unset."""
    if config.stages is None:
        return []
    stage_route = config.stages.plan if stage == "plan" else config.stages.review
    if stage_route is None:
        return []
    from factory_engine.stage_routing import expand_llm_stage_chain

    profile_label = "planner" if stage == "plan" else "reviewer"
    return expand_llm_stage_chain(stage_route, profile_label=profile_label)


def resolve_coder_stage(
    config: FactoryConfig,
    stage: Literal["code", "fix"],
) -> list[tuple[str, str | None]]:
    """Resolve coder provider chain; ``fix`` inherits ``code`` when omitted."""
    from factory_engine.coders.router import DEFAULT_ORDER

    if config.stages is None:
        return [(name, None) for name in DEFAULT_ORDER]

    stage_route: StageRouteConfig | None
    if stage == "fix":
        stage_route = config.stages.fix or config.stages.code
    else:
        stage_route = config.stages.code

    if stage_route is None:
        return [(name, None) for name in DEFAULT_ORDER]

    chain: list[tuple[str, str | None]] = [(stage_route.provider, stage_route.model)]
    for fb in stage_route.fallback:
        chain.append((fb.provider, fb.model))
    return chain


def load_config(target_dir: Path | str) -> FactoryConfig:
    """Load `.agent-factory.yml` from `target_dir`, returning defaults if missing or empty."""
    config_path = Path(target_dir) / CONFIG_FILENAME
    if not config_path.is_file():
        return FactoryConfig()

    raw_text = config_path.read_text(encoding="utf-8")
    if not raw_text.strip():
        return FactoryConfig()

    data = yaml.safe_load(raw_text)
    if data is None:
        return FactoryConfig()
    if not isinstance(data, dict):
        raise ValueError(f"Expected YAML mapping in {config_path}, got {type(data).__name__}")

    cfg = FactoryConfig.model_validate(data)
    if cfg.stages is not None:
        _validate_stages_config(cfg.stages)
    return cfg