"""Configuration loader for target repositories (.agent-factory.yml)."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Literal, get_args

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from factory_engine.llm.models import RouteConfig

logger = logging.getLogger(__name__)

CONFIG_FILENAME = ".agent-factory.yml"

StageProviderLLM = Literal[
    "gemini",
    "groq",
    "nvidia",
    "openai",
    "openrouter",
    "openai_compat",
    "xai",
    "cursor",
    "ollama",
]
StageProviderCoder = Literal["cursor", "gemini_cli", "custom_cli", "api_cli"]

_LLM_STAGE_KEYS = frozenset({"plan", "review", "qa"})
_CODER_STAGE_KEYS = frozenset({"code", "fix"})


def _coerce_optional_timeout(value: object) -> int | None:
    """Treat invalid optional timeout_sec values as unset (log WARNING, do not reject config)."""
    if value is None:
        return None
    if isinstance(value, bool):
        logger.warning("Invalid timeout_sec value coerced to None")
        return None
    if isinstance(value, float):
        logger.warning("Invalid timeout_sec value coerced to None")
        return None
    try:
        parsed = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        logger.warning("Invalid timeout_sec value coerced to None")
        return None
    if parsed <= 0:
        logger.warning("Invalid timeout_sec value coerced to None")
        return None
    return parsed


class CursorModelParamEntry(BaseModel):
    """One Cursor Cloud Agents model param (``stages.*.model_params``)."""

    id: str
    value: str


class StageFallbackEntry(BaseModel):
    """One fallback provider entry in a stage route chain."""

    provider: str
    model: str | None = None
    model_params: list[CursorModelParamEntry] | None = None
    timeout_sec: int | None = None

    @field_validator("timeout_sec", mode="before")
    @classmethod
    def _validate_timeout_sec(cls, value: object) -> int | None:
        return _coerce_optional_timeout(value)


class StageRouteConfig(BaseModel):
    """Primary provider/model plus ordered fallback chain for one SDLC stage."""

    provider: str
    model: str | None = None
    model_params: list[CursorModelParamEntry] | None = None
    timeout_sec: int | None = None
    fallback: list[StageFallbackEntry] = Field(default_factory=list)

    @field_validator("timeout_sec", mode="before")
    @classmethod
    def _validate_timeout_sec(cls, value: object) -> int | None:
        return _coerce_optional_timeout(value)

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
    qa: StageRouteConfig | None = None

    @model_validator(mode="before")
    @classmethod
    def _reject_non_mapping(cls, value: object) -> object:
        if value is None:
            return {}
        return value

    @model_validator(mode="after")
    def _validate_providers(self) -> StagesConfig:
        for key in ("plan", "code", "review", "fix", "qa"):
            route = getattr(self, key, None)
            if route is None:
                continue
            _validate_stage_provider(key, route.provider)
            for fb in route.fallback:
                _validate_stage_provider(key, fb.provider)
        return self


class ResolvedStageRoute(BaseModel):
    """One expanded stage route (HTTP and/or Cursor CLI)."""

    provider: str
    model: str | None = None
    model_params: list[CursorModelParamEntry] | None = None
    http_route: RouteConfig | None = None


class QaConfig(BaseModel):
    """Optional QA stage knobs (``qa.*`` in ``.agent-factory.yml``)."""

    enabled: bool = True
    max_fix_attempts: int = 2
    command: str | None = None

    @field_validator("max_fix_attempts", mode="before")
    @classmethod
    def _coerce_max_fix_attempts(cls, value: object) -> object:
        if isinstance(value, bool):
            return 2
        if isinstance(value, int):
            return value if value >= 0 else 2
        try:
            parsed = int(value)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return 2
        return parsed if parsed >= 0 else 2


class FactoryConfig(BaseModel):
    """Schema for `.agent-factory.yml` with safe defaults."""

    model_config = ConfigDict(extra="ignore")

    archetype: str = "general"
    deploy_mode: Literal["cloud", "local"] = "cloud"
    deploy_lane: str | None = None
    health_path: str | None = None
    setup_command: str | None = None
    test_command: str | None = None
    protected_paths: list[str] = Field(default_factory=lambda: [".github/workflows/**"])
    plan_dir: str = "docs/plans"
    stages: StagesConfig | None = None
    qa: QaConfig = Field(default_factory=QaConfig)

    @model_validator(mode="after")
    def _normalize_empty_stages(self) -> FactoryConfig:
        if self.stages is None:
            return self
        if (
            self.stages.plan is None
            and self.stages.code is None
            and self.stages.review is None
            and self.stages.fix is None
            and self.stages.qa is None
        ):
            return self.model_copy(update={"stages": None})
        return self


def _validate_stage_provider(stage_key: str, provider: str) -> None:
    if stage_key in _LLM_STAGE_KEYS:
        allowed = set(get_args(StageProviderLLM))
        if provider not in allowed:
            raise ValueError(
                f"Invalid LLM provider '{provider}' for stages.{stage_key}; "
                f"allowed: {sorted(allowed)}"
            )
    if stage_key in _CODER_STAGE_KEYS:
        from factory_engine.stage_routing import (
            CODER_API_LLM_PROVIDERS,
            normalize_coder_route_provider,
        )

        allowed = set(get_args(StageProviderCoder)) | set(CODER_API_LLM_PROVIDERS)
        if provider not in allowed:
            raise ValueError(
                f"Invalid coder provider '{provider}' for stages.{stage_key}; "
                f"allowed: {sorted(allowed)}"
            )
        impl, _ = normalize_coder_route_provider(provider)
        if impl not in set(get_args(StageProviderCoder)):
            raise ValueError(f"Unknown coder implementation for provider '{provider}'")


def resolve_llm_stage(
    config: FactoryConfig,
    stage: Literal["plan", "review", "qa"],
) -> list[ResolvedStageRoute]:
    """Return expanded LLM stage routes, or an empty list when ``stages`` is unset."""
    if config.stages is None:
        return []
    if stage == "plan":
        stage_route = config.stages.plan
        profile_label: Literal["planner", "reviewer", "qa"] = "planner"
    elif stage == "qa":
        stage_route = config.stages.qa or config.stages.review
        profile_label = "qa"
    else:
        stage_route = config.stages.review
        profile_label = "reviewer"
    if stage_route is None:
        return []
    from factory_engine.stage_routing import expand_llm_stage_chain

    return expand_llm_stage_chain(stage_route, profile_label=profile_label)


class ResolvedCoderRoute(BaseModel):
    """One resolved coder route entry (provider, model, optional per-route timeout)."""

    provider: str
    model: str | None = None
    model_params: list[CursorModelParamEntry] | None = None
    timeout_sec: int | None = None
    api_llm_provider: str | None = None


def _expand_coder_route_entries(
    stage_route: StageRouteConfig,
) -> list[ResolvedCoderRoute]:
    from factory_engine.stage_routing import normalize_coder_route_provider

    entries: list[tuple[str, str | None, list | None, int | None]] = [
        (
            stage_route.provider,
            stage_route.model,
            stage_route.model_params,
            stage_route.timeout_sec,
        )
    ]
    for fb in stage_route.fallback:
        entries.append((fb.provider, fb.model, fb.model_params, fb.timeout_sec))

    chain: list[ResolvedCoderRoute] = []
    for provider, model, model_params, timeout_sec in entries:
        impl, api_llm = normalize_coder_route_provider(provider)
        chain.append(
            ResolvedCoderRoute(
                provider=impl,
                model=model,
                model_params=model_params,
                timeout_sec=timeout_sec,
                api_llm_provider=api_llm,
            )
        )
    return chain


def resolve_coder_routes(
    config: FactoryConfig,
    stage: Literal["code", "fix"],
) -> list[ResolvedCoderRoute]:
    """Resolve coder provider chain with timeouts; ``fix`` inherits ``code`` when omitted."""
    from factory_engine.coders.router import DEFAULT_ORDER

    if config.stages is None:
        return [
            ResolvedCoderRoute(provider=name, model=None, timeout_sec=None)
            for name in DEFAULT_ORDER
        ]

    stage_route: StageRouteConfig | None
    if stage == "fix":
        stage_route = config.stages.fix or config.stages.code
    else:
        stage_route = config.stages.code

    if stage_route is None:
        return [
            ResolvedCoderRoute(provider=name, model=None, timeout_sec=None)
            for name in DEFAULT_ORDER
        ]

    return _expand_coder_route_entries(stage_route)


def resolve_coder_stage(
    config: FactoryConfig,
    stage: Literal["code", "fix"],
) -> list[tuple[str, str | None]]:
    """Resolve coder provider chain; ``fix`` inherits ``code`` when omitted."""
    return [(r.provider, r.model) for r in resolve_coder_routes(config, stage)]


def model_params_as_dicts(
    model_params: list[CursorModelParamEntry] | None,
) -> list[dict[str, str]] | None:
    """Serialize ``model_params`` for coder task context and Cursor API resolution."""
    if not model_params:
        return None
    return [{"id": p.id, "value": p.value} for p in model_params]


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

    return FactoryConfig.model_validate(data)