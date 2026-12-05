"""Cursor Cloud Agent coder provider."""

from __future__ import annotations

import os
from typing import Any

from factory_engine.coders.base import CoderResult
from factory_engine.cursor.client import CURSOR_AGENTS_URL, CursorClient


class CursorCloudCoder:
    """Dispatch feature work via the Cursor Cloud Agents API."""

    name = "cursor"
    prompt_style = "cloud_agent"
    accepts_default_model = True

    def __init__(self, model: str | None = None, timeout_sec: int | None = None) -> None:
        self.model = model
        self.route_timeout_sec = timeout_sec

    def skip_reason(self, task_context: dict[str, Any]) -> str | None:
        cursor_key = (
            str(task_context.get("cursor_api_key") or os.getenv("CURSOR_API_KEY") or "")
        ).strip()
        if not cursor_key:
            return "no API key"
        return None

    def skip_log_message(self, reason: str) -> str:
        if reason == "no API key":
            return "Cursor skipped – no API key"
        return f"cursor skipped – {reason}"

    def dispatch(self, task_context: dict[str, Any]) -> CoderResult:
        api_key = str(task_context.get("cursor_api_key") or "")
        route_raw = task_context.get("route_timeout_sec")
        if route_raw is not None and str(route_raw).strip():
            try:
                timeout_sec = float(int(route_raw))
            except (TypeError, ValueError):
                timeout_sec = float(task_context.get("timeout_sec") or 60.0)
        else:
            timeout_sec = float(task_context.get("timeout_sec") or 60.0)
        client = CursorClient(
            api_key=api_key,
            timeout_sec=timeout_sec,
            http_client=task_context.get("http_client"),
            base_url=str(task_context.get("cursor_base_url") or CURSOR_AGENTS_URL),
        )
        raw_model = task_context.get("model") or self.model or os.getenv("CURSOR_MODEL")
        model = raw_model.strip() if isinstance(raw_model, str) and raw_model.strip() else None
        mode = str(task_context.get("mode") or "feature")
        if mode == "fix":
            launch = client.launch_pr_fix_agent(
                name=str(task_context["name"]),
                repo_url=str(task_context["repo_url"]),
                pr_url=str(task_context["pr_url"]),
                prompt=str(task_context["prompt"]),
                model=model,
            )
        else:
            launch = client.launch_feature_agent(
                name=str(task_context["name"]),
                prompt=str(task_context["prompt"]),
                repo_url=str(task_context["repo_url"]),
                starting_ref=str(task_context["starting_ref"]),
                model=model,
                auto_create_pr=bool(task_context.get("auto_create_pr", True)),
            )
        return CoderResult(
            provider=self.name,
            agent_id=launch.agent_id,
            run_id=launch.run_id,
            tracking_url=launch.tracking_url,
            branch_name=launch.branch_name,
        )