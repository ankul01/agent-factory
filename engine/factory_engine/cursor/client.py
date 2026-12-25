"""Reusable Cursor Cloud Agent API client with secret scrubbing and timeouts."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx

from factory_engine.cursor.model_spec import CursorModelSpec, parse_cursor_model

CURSOR_AGENTS_URL = "https://api.cursor.com/v1/agents"


class CursorClientError(RuntimeError):
    """Raised when a Cursor Cloud Agent API request fails or is misconfigured."""


@dataclass(frozen=True)
class CursorLaunchResult:
    """Parsed response metadata from launching a Cursor Cloud Agent."""

    agent_id: str | None
    run_id: str | None
    tracking_url: str | None
    branch_name: str | None


def _model_payload(model: str | CursorModelSpec | None) -> dict[str, Any] | None:
    if model is None:
        return None
    if isinstance(model, CursorModelSpec):
        return model.to_api_payload()
    if isinstance(model, str) and model.strip():
        spec = parse_cursor_model(model.strip())
        return spec.to_api_payload() if spec else None
    return None


class CursorClient:
    """Thin, timeout-bounded client for Cursor Cloud Agents."""

    def __init__(
        self,
        api_key: str,
        timeout_sec: float = 60.0,
        http_client: httpx.Client | None = None,
        base_url: str = CURSOR_AGENTS_URL,
    ) -> None:
        self.api_key = api_key.strip()
        self.timeout_sec = timeout_sec
        self.http_client = http_client
        self.base_url = base_url

    def launch_feature_agent(
        self,
        name: str,
        prompt: str,
        repo_url: str,
        starting_ref: str,
        model: str | CursorModelSpec | None = None,
        auto_create_pr: bool = True,
    ) -> CursorLaunchResult:
        """Launch a Cursor Cloud Agent to implement a feature from `starting_ref`."""
        payload: dict[str, Any] = {
            "name": name[:100],
            "prompt": {"text": prompt},
            "env": {"type": "cloud"},
            "repos": [{"url": repo_url, "startingRef": starting_ref}],
            "autoCreatePR": auto_create_pr,
        }
        model_obj = _model_payload(model)
        if model_obj is not None:
            payload["model"] = model_obj
        return self._post_agent(payload)

    def launch_pr_fix_agent(
        self,
        name: str,
        repo_url: str,
        pr_url: str,
        prompt: str,
        model: str | CursorModelSpec | None = None,
    ) -> CursorLaunchResult:
        """Launch a Cursor Cloud Agent targeting an existing PR branch."""
        payload: dict[str, Any] = {
            "name": name[:100],
            "prompt": {"text": prompt},
            "env": {"type": "cloud"},
            "repos": [{"url": repo_url, "prUrl": pr_url}],
            "workOnCurrentBranch": True,
            "autoCreatePR": False,
        }
        model_obj = _model_payload(model)
        if model_obj is not None:
            payload["model"] = model_obj
        return self._post_agent(payload)

    def _post_agent(self, payload: dict[str, Any]) -> CursorLaunchResult:
        if not self.api_key:
            raise CursorClientError("CURSOR_API_KEY is not configured.")

        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
        }

        try:
            if self.http_client is not None:
                resp = self.http_client.post(
                    self.base_url,
                    json=payload,
                    headers=headers,
                    timeout=httpx.Timeout(self.timeout_sec),
                )
                resp.raise_for_status()
                result = resp.json()
            else:
                with httpx.Client(timeout=httpx.Timeout(self.timeout_sec)) as client:
                    resp = client.post(self.base_url, json=payload, headers=headers)
                    resp.raise_for_status()
                    result = resp.json()
        except httpx.HTTPStatusError as exc:
            body_snippet = (exc.response.text or "")[:300].replace(self.api_key, "[REDACTED]")
            raise CursorClientError(
                f"Cursor API error HTTP {exc.response.status_code}: {body_snippet}"
            ) from exc
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            raise CursorClientError(
                f"Cursor API transport error ({type(exc).__name__})"
            ) from exc

        agent_obj = result.get("agent") if isinstance(result.get("agent"), dict) else {}
        run_obj = result.get("run") if isinstance(result.get("run"), dict) else {}
        target_obj = agent_obj.get("target") if isinstance(agent_obj.get("target"), dict) else {}

        agent_id = agent_obj.get("id") or result.get("id")
        run_id = run_obj.get("id") or result.get("runId")
        tracking_url = (
            agent_obj.get("url")
            or run_obj.get("url")
            or result.get("url")
            or result.get("trackingUrl")
            or (f"https://cursor.com/agents/{agent_id}" if agent_id else None)
        )
        branch_name = (
            target_obj.get("branchName")
            or agent_obj.get("branchName")
            or result.get("branchName")
            or None
        )
        return CursorLaunchResult(
            agent_id=agent_id,
            run_id=run_id,
            tracking_url=tracking_url,
            branch_name=branch_name,
        )
