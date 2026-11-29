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
