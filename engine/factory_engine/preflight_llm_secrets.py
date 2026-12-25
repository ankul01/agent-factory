"""Fail-closed LLM/coder API-key preflight for reusable GitHub Actions workflows."""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from factory_engine.config import (
    FactoryConfig,
    load_config,
    resolve_coder_routes,
    resolve_llm_stage,
)
from factory_engine.llm.models import DEFAULT_PROFILES_CONFIG
from factory_engine.stage_routing import llm_provider_to_route

_CODER_SECRET_ENV: dict[str, str] = {
    "cursor": "CURSOR_API_KEY",
    "gemini_cli": "GEMINI_API_KEY",
}


@dataclass(frozen=True)
class PreflightDecision:
    """Result of checking configured stage secrets (never includes secret values)."""

    ok: bool
    stage: str
    secret_names: tuple[str, ...]
    message: str


def is_valid_api_key(value: str | None) -> bool:
    """True when a secret is non-empty and not an ADR-0004 REPLACE_ME_ placeholder."""
    if value is None:
        return False
    stripped = value.strip()
    if not stripped:
        return False
    return not stripped.startswith("REPLACE_ME_")


def llm_secret_env_for_provider(provider: str) -> str | None:
    """Return the env var name for an LLM stage provider, or None when no key is required."""
    if provider == "cursor":
        return "CURSOR_API_KEY"
    route = llm_provider_to_route(provider, None)
    if route is None:
        return None
    env_name = (route.api_key_env or "").strip()
    return env_name or None


def coder_secret_env_for_provider(provider: str) -> str | None:
    return _CODER_SECRET_ENV.get(provider)


def _unique_api_key_envs(env_names: list[str]) -> tuple[str, ...]:
    names: list[str] = []
    seen: set[str] = set()
    for env_name in env_names:
        stripped = env_name.strip()
        if stripped and stripped not in seen:
            seen.add(stripped)
            names.append(stripped)
    return tuple(names)


def required_secret_names(config: FactoryConfig, stage: str) -> tuple[str, ...]:
    """Secret env names for the configured primary+fallback chain of ``stage`` only."""
    if stage in ("plan", "review", "qa"):
        llm_stage: Literal["plan", "review", "qa"]
        if stage == "plan":
            llm_stage = "plan"
        elif stage == "qa":
            llm_stage = "qa"
        else:
            llm_stage = "review"
        routes = resolve_llm_stage(config, llm_stage)
        if not routes:
            if stage == "plan":
                profile_label = "planner"
            elif stage == "qa" and "qa" in DEFAULT_PROFILES_CONFIG.profiles:
                profile_label = "qa"
            else:
                profile_label = "reviewer"
            names = [
                route.api_key_env
                for route in DEFAULT_PROFILES_CONFIG.profiles[profile_label].routes
                if route.api_key_env
            ]
            if stage == "plan":
                names.append("CURSOR_API_KEY")
            return _unique_api_key_envs(names)
        primary = routes[0]
        mapped_primary = llm_provider_to_route(primary.provider, None)
        if primary.provider == "ollama" or (
            mapped_primary is not None and mapped_primary.api_key_optional
        ):
            return ()
        names: list[str] = []
        for route in routes:
            mapped = llm_provider_to_route(route.provider, None)
            if route.provider == "ollama" or (
                mapped is not None and mapped.api_key_optional
            ):
                continue
            env_name = llm_secret_env_for_provider(route.provider)
            if env_name:
                names.append(env_name)
        return _unique_api_key_envs(names)

    if stage in ("code", "fix"):
        coder_stage: Literal["code", "fix"] = "code" if stage == "code" else "fix"
        routes = resolve_coder_routes(config, coder_stage)
        if routes and routes[0].provider == "custom_cli":
            return ()
        names = []
        for route in routes:
            if route.provider == "custom_cli":
                continue
            env_name = coder_secret_env_for_provider(route.provider)
            if env_name:
                names.append(env_name)
        return _unique_api_key_envs(names)

    raise ValueError(f"Unsupported preflight stage '{stage}'")


def evaluate_preflight(
    config: FactoryConfig,
    stage: str,
    environ: Mapping[str, str],
    *,
    repository: str = "",
) -> PreflightDecision:
    """Return pass/fail for the configured stage without logging secret values."""
    secret_names = required_secret_names(config, stage)
    if not secret_names:
        return PreflightDecision(
            ok=True,
            stage=stage,
            secret_names=(),
            message=f"No API key required for stages.{stage}",
        )

    if any(is_valid_api_key(environ.get(name)) for name in secret_names):
        return PreflightDecision(
            ok=True,
            stage=stage,
            secret_names=secret_names,
            message="ok",
        )

    joined = " or ".join(secret_names)
    suffix = (
        f" — https://github.com/{repository}/settings/secrets/actions" if repository else ""
    )
    message = (
        f"No valid {joined} configured for stages.{stage}. "
        "Set a real key (not REPLACE_ME_*) under "
        f"Repo Settings → Secrets and variables → Actions{suffix}"
    )
    return PreflightDecision(ok=False, stage=stage, secret_names=secret_names, message=message)


def run_preflight(
    *,
    stage: str,
    target_dir: Path,
    factory_dir: Path,
    environ: Mapping[str, str] | None = None,
) -> int:
    """Load target config and exit 0/1. ``factory_dir`` must be the read-only factory checkout."""
    if not factory_dir.is_dir():
        print(f"::error::factory-dir is not a directory: {factory_dir}", file=sys.stderr)
        return 1
    env = environ if environ is not None else os.environ
    try:
        config = load_config(target_dir)
    except (OSError, ValueError) as exc:
        print(f"::error::Failed to load .agent-factory.yml: {exc}", file=sys.stderr)
        return 1

    repository = (env.get("GITHUB_REPOSITORY") or "").strip()
    decision = evaluate_preflight(config, stage, env, repository=repository)
    if decision.ok:
        return 0
    print(f"::error::{decision.message}", file=sys.stderr)
    return 1
