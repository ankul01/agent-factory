"""Cursor Cloud Agent coder provider."""

from __future__ import annotations

from typing import Any

from factory_engine.coders.base import CoderResult
from factory_engine.cursor.client import CURSOR_AGENTS_URL, CursorClient


class CursorCloudCoder:
    """Dispatch feature work via the Cursor Cloud Agents API."""

    name = "cursor"

    def dispatch(self, task_context: dict[str, Any]) -> CoderResult:
        api_key = str(task_context.get("cursor_api_key") or "")
        timeout_sec = float(task_context.get("timeout_sec") or 60.0)
        client = CursorClient(
            api_key=api_key,
            timeout_sec=timeout_sec,
            http_client=task_context.get("http_client"),
            base_url=str(task_context.get("cursor_base_url") or CURSOR_AGENTS_URL),
        )
        mode = str(task_context.get("mode") or "feature")
        if mode == "fix":
            launch = client.launch_pr_fix_agent(
                name=str(task_context["name"]),
                repo_url=str(task_context["repo_url"]),
                pr_url=str(task_context["pr_url"]),
                prompt=str(task_context["prompt"]),
                model=task_context.get("model") or None,
            )
        else:
            launch = client.launch_feature_agent(
                name=str(task_context["name"]),
                prompt=str(task_context["prompt"]),
                repo_url=str(task_context["repo_url"]),
                starting_ref=str(task_context["starting_ref"]),
                model=task_context.get("model") or None,
                auto_create_pr=bool(task_context.get("auto_create_pr", True)),
            )
        return CoderResult(
            provider=self.name,
            agent_id=launch.agent_id,
            run_id=launch.run_id,
            tracking_url=launch.tracking_url,
            branch_name=launch.branch_name,
        )