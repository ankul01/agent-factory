const SAFE_AGENT_ID_RE = /^[A-Za-z0-9._-]+$/;

/**
 * Resolve a safe `https://` Cursor Cloud Agent tracking URL from an explicit
 * tracking URL or a fallback `cursorAgentId`. Rejects non-HTTPS schemes.
 */
export function getSafeCursorUrl(
  trackingUrl?: string | null,
  agentId?: string | null,
): string | null {
  const trimmedUrl = trackingUrl?.trim() ?? "";
  if (trimmedUrl) {
    try {
      const parsed = new URL(trimmedUrl);
      if (parsed.protocol === "https:") {
        return trimmedUrl;
      }
    } catch {
      // Fall through to agentId fallback when trackingUrl is malformed.
    }
  }

  const trimmedId = agentId?.trim() ?? "";
  if (trimmedId && SAFE_AGENT_ID_RE.test(trimmedId)) {
    return `https://cursor.com/agents/${trimmedId}`;
  }

  return null;
}

export interface ResolvedCallbackCursorFields {
  cursorAgentId?: string;
  cursorRunId?: string;
  cursorTrackingUrl?: string;
}

/**
 * Normalize callback Cursor fields so omitted or empty values never overwrite
 * existing DB columns, and derive `cursorTrackingUrl` from `cursorAgentId`
 * when the callback omits the tracking URL.
 */
export function resolveCallbackCursorFields(input: {
  cursorTrackingUrl?: string | null;
  cursorAgentId?: string | null;
  cursorRunId?: string | null;
}): ResolvedCallbackCursorFields {
  const agentId = input.cursorAgentId?.trim() || undefined;
  const runId = input.cursorRunId?.trim() || undefined;
  const trackingUrl = getSafeCursorUrl(input.cursorTrackingUrl, agentId) ?? undefined;

  return {
    ...(agentId !== undefined ? { cursorAgentId: agentId } : {}),
    ...(runId !== undefined ? { cursorRunId: runId } : {}),
    ...(trackingUrl !== undefined ? { cursorTrackingUrl: trackingUrl } : {}),
  };
}

/**
 * Resolve a safe `https://` Cursor tracking URL for a `plan_runs` row without
 * requiring a schema migration: prefers an explicit `cursorTrackingUrl` if
 * present, otherwise checks `mergeCommitSha` (where plan callbacks store the
 * tracking URL while the PR is still open; git SHAs fail URL parsing and
 * return `null`).
 */
export function getSafePlanTrackingUrl(
  plan: { mergeCommitSha?: string | null; cursorTrackingUrl?: string | null } | null | undefined,
): string | null {
  if (!plan) return null;
  return getSafeCursorUrl(plan.cursorTrackingUrl) ?? getSafeCursorUrl(plan.mergeCommitSha);
}
