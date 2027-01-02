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


@dataclass(frozen=True)
class RoutePreflightLine:
    """Per-route preflight status for observability."""

    label: str
    status: Literal["READY", "SKIP"]
    reason: str = ""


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


def coder_secret_env_for_provider(
    provider: str,
    *,
    llm_provider: str | None = None,
) -> str | None:
    if provider == "api_cli":
        if llm_provider:
            return llm_secret_env_for_provider(llm_provider)
        return None
    if provider == "custom_cli":
        return None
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
        names: list[str] = []
        for route in routes:
            if route.provider == "custom_cli":
                continue
            env_name = coder_secret_env_for_provider(
                route.provider, llm_provider=route.api_llm_provider
            )
            if env_name:
                names.append(env_name)
        if routes and routes[0].provider == "custom_cli":
            names.append("CUSTOM_CODER_CMD")
        return _unique_api_key_envs(names)

    raise ValueError(f"Unsupported preflight stage '{stage}'")


def _evaluate_llm_stage_preflight(
    config: FactoryConfig,
    stage: str,
    environ: Mapping[str, str],
) -> tuple[PreflightDecision, list[RoutePreflightLine]]:
    secret_names = required_secret_names(config, stage)
    lines: list[RoutePreflightLine] = []
    llm_stage: Literal["plan", "review", "qa"]
    if stage == "plan":
        llm_stage = "plan"
    elif stage == "qa":
        llm_stage = "qa"
    else:
        llm_stage = "review"
    routes = resolve_llm_stage(config, llm_stage)
    ready = 0
    for route in routes:
        mapped = llm_provider_to_route(route.provider, None)
        if route.provider == "ollama" or (mapped is not None and mapped.api_key_optional):
            lines.append(RoutePreflightLine(route.provider, "READY", "no API key required"))
            ready += 1
            continue
        env_name = llm_secret_env_for_provider(route.provider)
        if env_name and is_valid_api_key(environ.get(env_name)):
            lines.append(RoutePreflightLine(route.provider, "READY"))
            ready += 1
        else:
            reason = f"missing or placeholder {env_name or 'key'}"
            lines.append(RoutePreflightLine(route.provider, "SKIP", reason))

    if not routes:
        if any(is_valid_api_key(environ.get(name)) for name in secret_names):
            return (
                PreflightDecision(ok=True, stage=stage, secret_names=secret_names, message="ok"),
                lines,
            )
    elif ready > 0:
        return (
            PreflightDecision(ok=True, stage=stage, secret_names=secret_names, message="ok"),
            lines,
        )

    joined = " or ".join(secret_names) if secret_names else "configured route secrets"
    message = f"No executable LLM routes for stages.{stage} ({joined})"
    return (
        PreflightDecision(ok=False, stage=stage, secret_names=secret_names, message=message),
        lines,
    )


def _evaluate_coder_stage_preflight(
    config: FactoryConfig,
    stage: str,
    environ: Mapping[str, str],
) -> tuple[PreflightDecision, list[RoutePreflightLine]]:
    coder_stage: Literal["code", "fix"] = "code" if stage == "code" else "fix"
    routes = resolve_coder_routes(config, coder_stage)
    lines: list[RoutePreflightLine] = []
    ready = 0
    secret_names_list: list[str] = []

    for route in routes:
        label = route.provider
        if route.api_llm_provider:
            label = f"{route.provider}/{route.api_llm_provider}"
        if route.provider == "custom_cli":
            cmd = (environ.get("CUSTOM_CODER_CMD") or "").strip()
            if cmd and "{prompt_file}" in cmd:
                lines.append(RoutePreflightLine(label, "READY"))
                ready += 1
            else:
                lines.append(
                    RoutePreflightLine(label, "SKIP", "CUSTOM_CODER_CMD missing {prompt_file}")
                )
            secret_names_list.append("CUSTOM_CODER_CMD")
            continue
        env_name = coder_secret_env_for_provider(
            route.provider, llm_provider=route.api_llm_provider
        )
        if env_name:
            secret_names_list.append(env_name)
        if env_name is None or is_valid_api_key(environ.get(env_name)):
            lines.append(RoutePreflightLine(label, "READY"))
            ready += 1
        else:
            lines.append(
                RoutePreflightLine(label, "SKIP", f"missing or placeholder {env_name}")
            )

    secret_names = _unique_api_key_envs(secret_names_list)
    if ready == 0:
        return (
            PreflightDecision(
                ok=False,
                stage=stage,
                secret_names=secret_names,
                message=f"No executable coder routes for stages.{stage}",
            ),
            lines,
        )
    return (
        PreflightDecision(ok=True, stage=stage, secret_names=secret_names, message="ok"),
        lines,
    )


def evaluate_preflight(
    config: FactoryConfig,
    stage: str,
    environ: Mapping[str, str],
    *,
    repository: str = "",
) -> PreflightDecision:
    """Return pass/fail for the configured stage without logging secret values."""
    if stage in ("code", "fix"):
        decision, _lines = _evaluate_coder_stage_preflight(config, stage, environ)
        if not decision.ok:
            suffix = (
                f" — https://github.com/{repository}/settings/secrets/actions"
                if repository
                else ""
            )
            return PreflightDecision(
                ok=False,
                stage=stage,
                secret_names=decision.secret_names,
                message=f"{decision.message}. Set a real key under Repo Settings → Secrets{suffix}",
            )
        return decision

    decision, _lines = _evaluate_llm_stage_preflight(config, stage, environ)
    if decision.ok:
        return decision
    secret_names = decision.secret_names
    joined = " or ".join(secret_names) if secret_names else "configured route secrets"
    suffix = (
        f" — https://github.com/{repository}/settings/secrets/actions" if repository else ""
    )
    message = (
        f"No valid {joined} configured for stages.{stage}. "
        "Set a real key (not REPLACE_ME_*) under "
        f"Repo Settings → Secrets and variables → Actions{suffix}"
    )
    return PreflightDecision(ok=False, stage=stage, secret_names=secret_names, message=message)


def evaluate_preflight_routes(
    config: FactoryConfig,
    stage: str,
    environ: Mapping[str, str],
) -> list[RoutePreflightLine]:
    """Per-route READY/SKIP lines for GitHub Actions logging."""
    if stage in ("code", "fix"):
        _, lines = _evaluate_coder_stage_preflight(config, stage, environ)
        return lines
    _, lines = _evaluate_llm_stage_preflight(config, stage, environ)
    return lines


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
    route_lines = evaluate_preflight_routes(config, stage, env)
    ready_count = sum(1 for line in route_lines if line.status == "READY")
    for line in route_lines:
        if line.status == "READY":
            print(f"::notice::Preflight stages.{stage} route {line.label}: READY")
        else:
            detail = f" ({line.reason})" if line.reason else ""
            print(f"::warning::Preflight stages.{stage} route {line.label}: SKIP{detail}")
    if ready_count == 1:
        print(
            f"::warning::Preflight stages.{stage} has only one executable route; "
            "add fallbacks for resilience.",
            file=sys.stderr,
        )

    decision = evaluate_preflight(config, stage, env, repository=repository)
    if decision.ok:
        return 0
    print(f"::error::{decision.message}", file=sys.stderr)
    return 1