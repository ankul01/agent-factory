"""Unified multi-provider LLM client with waterfall failover and JSON helpers."""

from __future__ import annotations

import abc
import json
import os
import random
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from factory_engine.llm.models import (
    DEFAULT_PROFILES_CONFIG,
    AdapterName,
    LLMProfilesConfig,
    LLMResponse,
    RouteConfig,
)
from factory_engine.llm.telemetry import (
    AttemptTrace,
    StageStatus,
    StageTelemetry,
    build_stage_telemetry,
    sanitize_error_type,
)

_TRANSIENT_CODES = {429, 500, 502, 503, 504}
_FATAL_CODES = {400, 401, 403, 404, 410}

_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL)
_FENCE_RE = re.compile(
    r"^\s*```(?:[a-zA-Z0-9_-]+)?\s*\n?(.*?)\n?\s*```\s*$",
    re.DOTALL,
)


class LLMError(RuntimeError):
    """Raised when an LLM invocation fails across all configured routes."""


def strip_code_fences(text: str) -> str:
    """Strip `<think>...</think>` blocks and enclosing markdown code fences if present."""
    stripped = _THINK_RE.sub("", text).strip()
    match = _FENCE_RE.match(stripped)
    if match:
        return match.group(1).strip()
    return stripped


def parse_json_response(text: str) -> Any:
    """Strip markdown code fences from an LLM response and parse it as JSON."""
    cleaned = strip_code_fences(text)
    return json.loads(cleaned)


def _is_transient(status_code: int) -> bool:
    return status_code in _TRANSIENT_CODES or 500 <= status_code < 600


@dataclass(frozen=True)
class _AdapterResult:
    text: str
    tokens_in: int | None = None
    tokens_out: int | None = None


class ProviderAdapter(abc.ABC):
    """Abstract base; each concrete class handles one provider API shape."""

    @abc.abstractmethod
    def invoke(
        self,
        client: httpx.Client,
        route: RouteConfig,
        api_key: str,
        system_prompt: str,
        user_prompt: str,
        timeout_sec: float,
    ) -> _AdapterResult:
        """Call the provider and return generated text plus optional usage, or raise."""


class GeminiAdapter(ProviderAdapter):
    """Calls `{base_url}/models/{model}:generateContent`."""

    def invoke(
        self,
        client: httpx.Client,
        route: RouteConfig,
        api_key: str,
        system_prompt: str,
        user_prompt: str,
        timeout_sec: float,
    ) -> _AdapterResult:
        url = f"{route.base_url.rstrip('/')}/models/{route.model}:generateContent"
        payload: dict[str, Any] = {
            "contents": [{"parts": [{"text": user_prompt}]}],
        }
        if system_prompt:
            payload["systemInstruction"] = {"parts": [{"text": system_prompt}]}
        if route.max_tokens is not None:
            payload["generationConfig"] = {"maxOutputTokens": route.max_tokens}

        headers = {
            "Content-Type": "application/json",
            "x-goog-api-key": api_key,
        }
        resp = client.post(url, json=payload, headers=headers, timeout=httpx.Timeout(timeout_sec))
        resp.raise_for_status()
        result = resp.json()
        meta = result.get("usageMetadata") or {}
        tokens_in = meta.get("promptTokenCount")
        tokens_out = meta.get("candidatesTokenCount")

        candidates = result.get("candidates", [])
        if not candidates:
            raise ValueError("Gemini returned no candidates")
        if candidates[0].get("finishReason") == "MAX_TOKENS":
            raise ValueError("Gemini response truncated (finishReason=MAX_TOKENS)")
        parts = (candidates[0].get("content") or {}).get("parts") or []
        text = "\n".join(p.get("text", "") for p in parts if not p.get("thought")).strip()
        if not text:
            raise ValueError("Gemini returned empty text")
        return _AdapterResult(text=text, tokens_in=tokens_in, tokens_out=tokens_out)


class OpenAICompatAdapter(ProviderAdapter):
    """Calls `{base_url}/chat/completions` (NVIDIA NIM, Groq, OpenAI-compatible)."""

    def invoke(
        self,
        client: httpx.Client,
        route: RouteConfig,
        api_key: str,
        system_prompt: str,
        user_prompt: str,
        timeout_sec: float,
    ) -> _AdapterResult:
        url = f"{route.base_url.rstrip('/')}/chat/completions"
        messages: list[dict[str, str]] = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": user_prompt})

        payload: dict[str, Any] = {"model": route.model, "messages": messages}
        if route.max_tokens is not None:
            payload["max_tokens"] = route.max_tokens

        headers: dict[str, str] = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        resp = client.post(url, json=payload, headers=headers, timeout=httpx.Timeout(timeout_sec))
        resp.raise_for_status()
        result = resp.json()
        usage = result.get("usage") or {}
        tokens_in = usage.get("prompt_tokens")
        tokens_out = usage.get("completion_tokens")

        choices = result.get("choices", [])
        if not choices:
            raise ValueError("OpenAI-compat returned no choices")
        text = ((choices[0].get("message") or {}).get("content") or "").strip()
        if not text:
            raise ValueError("OpenAI-compat returned empty content")
        return _AdapterResult(text=text, tokens_in=tokens_in, tokens_out=tokens_out)


class OpenAIResponsesAdapter(ProviderAdapter):
    """Calls `{base_url}/responses` and extracts `output_text` chunks."""

    def invoke(
        self,
        client: httpx.Client,
        route: RouteConfig,
        api_key: str,
        system_prompt: str,
        user_prompt: str,
        timeout_sec: float,
    ) -> _AdapterResult:
        url = f"{route.base_url.rstrip('/')}/responses"
        payload: dict[str, Any] = {
            "model": route.model,
            "input": user_prompt,
        }
        if system_prompt:
            payload["instructions"] = system_prompt
        if route.max_tokens is not None:
            payload["max_output_tokens"] = route.max_tokens

        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        }
        resp = client.post(url, json=payload, headers=headers, timeout=httpx.Timeout(timeout_sec))
        resp.raise_for_status()
        result = resp.json()

        chunks: list[str] = []
        for item in result.get("output", []):
            if isinstance(item, dict):
                for block in item.get("content") or []:
                    if isinstance(block, dict) and block.get("type") == "output_text":
                        chunks.append(block.get("text", ""))
        text = "".join(chunks).strip()
        if not text:
            text = str(result.get("output_text", "")).strip()
        if not text:
            raise ValueError("OpenAI Responses API returned empty output_text")
        usage = result.get("usage") or {}
        tokens_in = usage.get("input_tokens") or usage.get("prompt_tokens")
        tokens_out = usage.get("output_tokens") or usage.get("completion_tokens")
        return _AdapterResult(text=text, tokens_in=tokens_in, tokens_out=tokens_out)


ADAPTERS: dict[AdapterName, type[ProviderAdapter]] = {
    "gemini": GeminiAdapter,
    "openai_compat": OpenAICompatAdapter,
    "openai_responses": OpenAIResponsesAdapter,
}


class LLMClient:
    """Multi-provider LLM client with waterfall failover, retries, and explicit timeouts."""

    def __init__(
        self,
        config: LLMProfilesConfig | None = None,
        config_path: Path | str | None = None,
        http_client: httpx.Client | None = None,
    ) -> None:
        if config is not None:
            self._config = config
        elif config_path is not None:
            raw = json.loads(Path(config_path).read_text(encoding="utf-8"))
            self._config = LLMProfilesConfig.model_validate(raw)
        else:
            self._config = DEFAULT_PROFILES_CONFIG
        self._external_client = http_client
        self._last_attempts: list[AttemptTrace] = []
        self._last_call_started: float | None = None
        self.last_telemetry: StageTelemetry | None = None

    def _get_routes(self, profile: str) -> tuple[list[RouteConfig], float]:
        if profile not in self._config.profiles:
            available = list(self._config.profiles.keys())
            raise LLMError(f"Profile '{profile}' not found. Available: {available}")
        profile_cfg = self._config.profiles[profile]
        routes = list(profile_cfg.routes)
        if not routes:
            raise LLMError(f"Profile '{profile}' has no routes configured.")
        timeout = profile_cfg.global_timeout_sec or self._config.global_timeout_sec
        return routes, timeout

    @staticmethod
    def _build_override_route(
        model: str,
        adapter: AdapterName,
        base_url: str,
        api_key_env: str,
        max_tokens: int | None = None,
    ) -> RouteConfig:
        return RouteConfig(
            name=f"override-{model}",
            adapter=adapter,
            base_url=base_url,
            model=model,
            api_key_env=api_key_env,
            timeout_sec=120.0,
            retries=1,
            backoff_sec=10.0,
            max_tokens=max_tokens,
        )

    def generate(
        self,
        profile: str = "default",
        system_prompt: str = "",
        user_prompt: str = "",
        model_override: str | None = None,
        adapter_override: AdapterName | None = None,
        base_url_override: str | None = None,
        api_key_env_override: str | None = None,
    ) -> LLMResponse:
        """Invoke the LLM waterfall for `profile` and return the first successful response."""
        routes, global_timeout = self._get_routes(profile)

        if model_override:
            matched = next((r for r in routes if r.model == model_override), None)
            override_adapter: AdapterName = adapter_override or (
                matched.adapter if matched else routes[0].adapter
            )
            override_base_url = base_url_override or (
                matched.base_url if matched else routes[0].base_url
            )
            override_key_env = api_key_env_override or (
                matched.api_key_env if matched else routes[0].api_key_env
            )
            override_max_tokens = (
                matched.max_tokens if matched else (4096 if profile == "reviewer" else 8192)
            )
            routes = [
                self._build_override_route(
                    model=model_override,
                    adapter=override_adapter,
                    base_url=override_base_url,
                    api_key_env=override_key_env,
                    max_tokens=override_max_tokens,
                )
            ]

        global_deadline = time.monotonic() + global_timeout
        attempt_log: list[str] = []
        self._last_attempts = []
        self._last_call_started = time.monotonic()
        self.last_telemetry = None

        if self._external_client is not None:
            return self._run_waterfall(
                self._external_client,
                profile,
                routes,
                system_prompt,
                user_prompt,
                global_deadline,
                attempt_log,
            )

        with httpx.Client() as client:
            return self._run_waterfall(
                client,
                profile,
                routes,
                system_prompt,
                user_prompt,
                global_deadline,
                attempt_log,
            )

    def build_stage_telemetry(
        self,
        stage: str,
        *,
        schema_valid: bool | None = None,
        status_override: StageStatus | None = None,
    ) -> StageTelemetry:
        """Build ``StageTelemetry`` from the most recent ``generate`` invocation."""
        wall_ms: int | None = None
        if self._last_call_started is not None:
            wall_ms = max(0, int((time.monotonic() - self._last_call_started) * 1000))
        return build_stage_telemetry(
            stage,
            self._last_attempts,
            schema_valid=schema_valid,
            status_override=status_override,
            wall_clock_ms=wall_ms,
        )

    def _record_attempt(
        self,
        route: RouteConfig,
        started: float,
        *,
        status: str,
        error_type: str | None = None,
        tokens_in: int | None = None,
        tokens_out: int | None = None,
        provider: str | None = None,
        fallback_from: str | None = None,
    ) -> None:
        latency_ms = max(0, int((time.monotonic() - started) * 1000))
        self._last_attempts.append(
            AttemptTrace(
                route=route.name,
                model=route.model,
                latency_ms=latency_ms,
                status=status,  # type: ignore[arg-type]
                error_type=error_type,
                tokens_in=tokens_in,
                tokens_out=tokens_out,
                provider=provider,
                fallback_from=fallback_from,
            )
        )

    def generate_from_routes(
        self,
        routes: list[RouteConfig],
        *,
        profile_label: str,
        system_prompt: str,
        user_prompt: str,
        global_timeout_sec: float | None = None,
        provider_label: str | None = None,
        fallback_from: str | None = None,
    ) -> LLMResponse:
        """Run a single-route or short list waterfall without mutating default profiles."""
        if not routes:
            raise LLMError("generate_from_routes called with empty routes")
        timeout = global_timeout_sec or self._config.global_timeout_sec
        global_deadline = time.monotonic() + timeout
        attempt_log: list[str] = []
        self._last_attempts = []
        self._last_call_started = time.monotonic()
        self.last_telemetry = None

        if self._external_client is not None:
            return self._run_waterfall(
                self._external_client,
                profile_label,
                routes,
                system_prompt,
                user_prompt,
                global_deadline,
                attempt_log,
                provider_label=provider_label,
                fallback_from=fallback_from,
            )

        with httpx.Client() as client:
            return self._run_waterfall(
                client,
                profile_label,
                routes,
                system_prompt,
                user_prompt,
                global_deadline,
                attempt_log,
                provider_label=provider_label,
                fallback_from=fallback_from,
            )

    def _run_waterfall(
        self,
        client: httpx.Client,
        profile: str,
        routes: list[RouteConfig],
        system_prompt: str,
        user_prompt: str,
        global_deadline: float,
        attempt_log: list[str],
        *,
        provider_label: str | None = None,
        fallback_from: str | None = None,
    ) -> LLMResponse:
        for tier_index, route in enumerate(routes):
            api_key = ""
            if route.api_key_env:
                api_key = os.environ.get(route.api_key_env, "").strip()
            if route.api_key_env and api_key.startswith("REPLACE_ME_"):
                attempt_log.append(
                    f"[SKIP] {route.name}: {route.api_key_env} is a placeholder"
                )
                continue
            if not api_key and not route.api_key_optional:
                attempt_log.append(
                    f"[SKIP] {route.name}: {route.api_key_env} not configured"
                )
                continue

            total_chars = len(system_prompt) + len(user_prompt)
            if route.max_input_chars is not None and total_chars > route.max_input_chars:
                attempt_log.append(
                    f"[SKIP] {route.name}: prompt length {total_chars} "
                    f"exceeds max_input_chars {route.max_input_chars}"
                )
                continue

            if time.monotonic() >= global_deadline:
                attempt_log.append(f"[SKIP] {route.name}: global_timeout_sec exhausted")
                break

            adapter_cls = ADAPTERS.get(route.adapter)
            if adapter_cls is None:
                attempt_log.append(f"[SKIP] {route.name}: unknown adapter '{route.adapter}'")
                continue

            adapter = adapter_cls()
            route_start = time.monotonic()
            last_error = ""

            for attempt in range(route.retries + 1):
                attempts = attempt + 1
                remaining = global_deadline - time.monotonic()
                if remaining <= 0:
                    last_error = "global timeout expired"
                    break

                effective_timeout = min(route.timeout_sec, remaining)
                print(
                    f"[llm] profile={profile} trying route={route.name} "
                    f"model={route.model} attempt={attempts}/{route.retries + 1}",
                    flush=True,
                )
                attempt_started = time.monotonic()
                try:
                    adapter_result = adapter.invoke(
                        client=client,
                        route=route,
                        api_key=api_key,
                        system_prompt=system_prompt,
                        user_prompt=user_prompt,
                        timeout_sec=effective_timeout,
                    )
                    self._record_attempt(
                        route,
                        attempt_started,
                        status="success",
                        tokens_in=adapter_result.tokens_in,
                        tokens_out=adapter_result.tokens_out,
                        provider=provider_label,
                        fallback_from=fallback_from,
                    )
                    elapsed = time.monotonic() - route_start
                    return LLMResponse(
                        text=adapter_result.text,
                        route_name=route.name,
                        adapter=route.adapter,
                        model=route.model,
                        tier_index=tier_index,
                        elapsed_sec=elapsed,
                        attempts=attempts,
                    )
                except httpx.HTTPStatusError as exc:
                    code = exc.response.status_code
                    snippet = (exc.response.text or "")[:300]
                    last_error = f"HTTP {code}: {snippet}"
                    attempt_status, err_type = sanitize_error_type(exc, http_status=code)
                    self._record_attempt(
                        route,
                        attempt_started,
                        status=attempt_status,
                        error_type=err_type,
                        provider=provider_label,
                        fallback_from=fallback_from,
                    )
                    if code in _FATAL_CODES:
                        break
                    if _is_transient(code) and attempt < route.retries:
                        self._sleep_backoff(route.backoff_sec, attempt, global_deadline)
                    else:
                        break
                except (httpx.TimeoutException, httpx.TransportError) as exc:
                    last_error = f"{type(exc).__name__}: {exc}"
                    attempt_status, err_type = sanitize_error_type(exc)
                    self._record_attempt(
                        route,
                        attempt_started,
                        status=attempt_status,
                        error_type=err_type,
                        provider=provider_label,
                        fallback_from=fallback_from,
                    )
                    if attempt < route.retries:
                        self._sleep_backoff(route.backoff_sec, attempt, global_deadline)
                    else:
                        break
                except Exception as exc:  # noqa: BLE001
                    last_error = f"{type(exc).__name__}: {exc}"
                    attempt_status, err_type = sanitize_error_type(exc)
                    self._record_attempt(
                        route,
                        attempt_started,
                        status=attempt_status,
                        error_type=err_type,
                        provider=provider_label,
                        fallback_from=fallback_from,
                    )
                    break

            attempt_log.append(
                f"[TRIED] {route.name} ({route.adapter}/{route.model}): {last_error}"
            )

        summary = "\n  ".join(attempt_log)
        self.last_telemetry = self.build_stage_telemetry(profile, status_override="failed")
        raise LLMError(f"All LLM routes failed for profile '{profile}'.\n  {summary}")

    @staticmethod
    def _sleep_backoff(backoff_sec: float, attempt: int, global_deadline: float) -> None:
        if backoff_sec <= 0:
            return
        delay = backoff_sec * (2**attempt) + random.uniform(0, 2)
        delay = min(delay, global_deadline - time.monotonic())
        if delay > 0:
            time.sleep(delay)


LLMRouter = LLMClient
