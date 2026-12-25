"""Orchestrator callback client for `/api/callbacks/workflow`."""

from __future__ import annotations

import logging
import os
from typing import Any, Literal

import httpx
from pydantic import BaseModel

logger = logging.getLogger(__name__)

_LOG_URL_UNSET = (
    "workflow callback skipped: FACTORY_CALLBACK_URL and ORCHESTRATOR_URL are unset"
)
_LOG_SECRET_UNSET = "workflow callback skipped: ORCHESTRATOR_CALLBACK_SECRET is unset"

StageName = Literal["plan", "coding", "review", "deploy"]


class CallbackPayload(BaseModel):
    """Payload accepted by Agent Factory's `/api/callbacks/workflow` endpoint."""

    repoOwner: str
    repoName: str
    slug: str
    stage: StageName
    status: str
    requirementId: str | None = None
    ghRunId: str | None = None
    ghRunUrl: str | None = None
    planPath: str | None = None
    branchName: str | None = None
    prNumber: int | None = None
    prUrl: str | None = None
    mergeCommitSha: str | None = None
    openQuestionsCount: int | None = None
    modelUsed: str | None = None
    cursorAgentId: str | None = None
    cursorRunId: str | None = None
    cursorTrackingUrl: str | None = None
    testStatus: Literal["PENDING", "PASSED", "FAILED"] | None = None
    verdict: Literal["PENDING", "APPROVED", "CHANGES_REQUESTED"] | None = None
    p0Count: int | None = None
    p1Count: int | None = None
    commentUrl: str | None = None
    releaseTag: str | None = None
    releaseUrl: str | None = None
    commitSha: str | None = None
    smokeTestStatus: Literal["PENDING", "PASSED", "FAILED", "SKIPPED"] | None = None
    failureReason: str | None = None


def _resolve_callback_url(callback_url: str | None) -> str:
    url = (callback_url or os.environ.get("FACTORY_CALLBACK_URL", "")).strip()
    if url:
        return url
    orchestrator_url = os.environ.get("ORCHESTRATOR_URL", "").strip().rstrip("/")
    if not orchestrator_url:
        return ""
    if orchestrator_url.endswith("/api/callbacks/workflow"):
        return orchestrator_url
    return f"{orchestrator_url}/api/callbacks/workflow"


def _send_callback_request(
    client: httpx.Client,
    url: str,
    body: dict[str, Any],
    headers: dict[str, str],
    timeout_sec: float,
) -> dict[str, Any] | None:
    resp = client.post(url, json=body, headers=headers, timeout=httpx.Timeout(timeout_sec))
    if resp.status_code == 404:
        content_type = resp.headers.get("content-type", "").lower()
        if "application/json" in content_type:
            logger.info(
                "workflow callback skipped: orchestrator returned 404 (unregistered requirement)"
            )
        else:
            logger.warning(
                "workflow callback skipped: orchestrator returned non-JSON 404 "
                "(possible misconfigured callback URL)"
            )
        return None
    resp.raise_for_status()
    return resp.json()


def _resolve_qa_complete_url(callback_url: str | None) -> str:
    url = (callback_url or os.environ.get("FACTORY_QA_CALLBACK_URL", "")).strip()
    if url:
        return url
    orchestrator_url = os.environ.get("ORCHESTRATOR_URL", "").strip().rstrip("/")
    if not orchestrator_url:
        return ""
    if orchestrator_url.endswith("/api/webhooks/qa-complete"):
        return orchestrator_url
    return f"{orchestrator_url}/api/webhooks/qa-complete"


def post_qa_complete(
    payload: dict[str, Any],
    callback_url: str | None = None,
    secret: str | None = None,
    timeout_sec: float = 15.0,
    http_client: httpx.Client | None = None,
) -> dict[str, Any] | None:
    """
    POST QA results to ``/api/webhooks/qa-complete``.

    Skips when URL or secret is unset. Treats JSON 404 as a skip (Tier 1).
    """
    url = _resolve_qa_complete_url(callback_url)
    token = (secret or os.environ.get("ORCHESTRATOR_CALLBACK_SECRET", "")).strip()
    if not url:
        logger.info("qa-complete callback skipped: ORCHESTRATOR_URL is unset")
        return None
    if not token:
        logger.info("qa-complete callback skipped: ORCHESTRATOR_CALLBACK_SECRET is unset")
        return None

    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {token}",
    }
    if http_client is not None:
        return _send_callback_request(http_client, url, payload, headers, timeout_sec)

    with httpx.Client(timeout=httpx.Timeout(timeout_sec)) as client:
        return _send_callback_request(client, url, payload, headers, timeout_sec)


def post_workflow_callback(
    payload: CallbackPayload,
    callback_url: str | None = None,
    secret: str | None = None,
    timeout_sec: float = 15.0,
    http_client: httpx.Client | None = None,
) -> dict[str, Any] | None:
    """
    Post stage progress to the Agent Factory orchestrator callback endpoint.

    Returns the parsed JSON response, or `None` if `callback_url` or `secret` is
    not configured (allowing standalone repo runs without an orchestrator) or if
    the orchestrator returns 404 for an unregistered requirement.
    """
    url = _resolve_callback_url(callback_url)
    token = (secret or os.environ.get("ORCHESTRATOR_CALLBACK_SECRET", "")).strip()
    if not url:
        logger.info("%s", _LOG_URL_UNSET)
        return None
    if not token:
        logger.info("%s", _LOG_SECRET_UNSET)
        return None

    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {token}",
    }
    body = payload.model_dump(exclude_none=True)

    if http_client is not None:
        return _send_callback_request(http_client, url, body, headers, timeout_sec)

    with httpx.Client(timeout=httpx.Timeout(timeout_sec)) as client:
        return _send_callback_request(client, url, body, headers, timeout_sec)
