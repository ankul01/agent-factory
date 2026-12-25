export const QA_VERDICTS = ["PENDING", "PASSED", "FAILED", "ESCALATED"] as const;
export type QaVerdict = (typeof QA_VERDICTS)[number];

export const QA_SECURITY_STATUSES = ["PENDING", "PASS", "FLAGGED"] as const;
export type QaSecurityStatus = (typeof QA_SECURITY_STATUSES)[number];

export const DEFAULT_QA_MAX_FIX_ATTEMPTS = 2;

export interface QaRunLike {
  verdict?: string | null;
  attempt?: number | null;
  securityStatus?: string | null;
  testStatus?: string | null;
  commentUrl?: string | null;
  ghRunUrl?: string | null;
  p0Count?: number | null;
  p1Count?: number | null;
}

export function formatQaAttempt(
  attempt: number | null | undefined,
  maxFixAttempts: number | null | undefined = DEFAULT_QA_MAX_FIX_ATTEMPTS,
): string {
  if (attempt == null || Number.isNaN(attempt)) {
    return "—";
  }
  const max =
    maxFixAttempts == null || Number.isNaN(maxFixAttempts) || maxFixAttempts <= 0
      ? DEFAULT_QA_MAX_FIX_ATTEMPTS
      : maxFixAttempts;
  return `${attempt}/${max}`;
}

export function qaStatusDisplay(run: QaRunLike | null | undefined): {
  verdict: string;
  attemptLabel: string;
  security: string;
  escalated: boolean;
} {
  if (!run) {
    return {
      verdict: "—",
      attemptLabel: "—",
      security: "—",
      escalated: false,
    };
  }
  const verdict = (run.verdict ?? "").trim() || "—";
  return {
    verdict,
    attemptLabel: formatQaAttempt(run.attempt),
    security: (run.securityStatus ?? "").trim() || "—",
    escalated: verdict === "ESCALATED",
  };
}
