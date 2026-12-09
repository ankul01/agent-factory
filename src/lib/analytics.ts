export type AnalyticsRequirement = {
  status: string;
  failureReason: string | null;
  updatedAt: Date;
};

export type AnalyticsPlanRun = {
  modelUsed: string | null;
  status: string;
  failureReason: string | null;
  updatedAt: Date;
};

export type AnalyticsCodingTask = {
  status: string;
  failureReason: string | null;
  cursorAgentId: string | null;
  cursorTrackingUrl: string | null;
  updatedAt: Date;
};

export type AnalyticsReviewRun = {
  verdict: string;
  testStatus: string;
  p0Count: number;
  p1Count: number;
  modelUsed: string | null;
};

export type AnalyticsDeployment = {
  deployStatus: string | null;
  smokeTestStatus: string;
};

export type AnalyticsInput = {
  requirements: AnalyticsRequirement[];
  planRuns: AnalyticsPlanRun[];
  codingTasks: AnalyticsCodingTask[];
  reviewRuns: AnalyticsReviewRun[];
  deployments: AnalyticsDeployment[];
};

export type AnalyticsSummary = {
  requirements: {
    total: number;
    active: number;
    backlog: number;
    deployed: number;
    failed: number;
    other: number;
    pipelineTotal: number;
    completionRate: number;
  };
  models: {
    plan: { model: string; count: number }[];
    review: { model: string; count: number }[];
    coding: {
      cursor: number;
      fallback: number;
      total: number;
      fallbackRate: number;
    };
  };
  reviews: {
    total: number;
    approved: number;
    changesRequested: number;
    failed: number;
    pending: number;
    other: number;
    avgP0: number;
    avgP1: number;
  };
  deployments: {
    total: number;
    live: number;
    deploying: number;
    failed: number;
    unknown: number;
    smokePassed: number;
    smokeFailed: number;
    smokePending: number;
    smokeSkipped: number;
    smokeOther: number;
  };
  recentFailures: {
    requirement: { reason: string; updatedAt: string }[];
    plan: { reason: string; updatedAt: string }[];
    coding: { reason: string; updatedAt: string }[];
  };
};

const ACTIVE_STATUSES = new Set([
  "RECEIVED",
  "PLANNING",
  "AWAITING_PLAN_APPROVAL",
  "PLAN_APPROVED",
  "CODING",
  "IN_REVIEW",
  "DEPLOYING",
]);

const DEPLOYED_STATUSES = new Set(["DEPLOYED", "READY_FOR_LOCAL"]);

const INT4_MAX = 2147483647;
const PROJECT_ID_RE = /^[1-9]\d*$/;

function round4(n: number): number {
  return Math.round(n * 10000) / 10000;
}

function round2(n: number): number {
  return Math.round(n * 100) / 100;
}

function modelKey(raw: string | null): string {
  const trimmed = raw?.trim() ?? "";
  return trimmed.length > 0 ? trimmed : "unknown";
}

function groupModels(rows: { modelUsed: string | null }[]): { model: string; count: number }[] {
  const counts = new Map<string, number>();
  for (const row of rows) {
    const key = modelKey(row.modelUsed);
    counts.set(key, (counts.get(key) ?? 0) + 1);
  }
  return [...counts.entries()]
    .map(([model, count]) => ({ model, count }))
    .sort((a, b) => b.count - a.count || a.model.localeCompare(b.model));
}

function isCursorHostname(hostname: string): boolean {
  const host = hostname.toLowerCase();
  if (host === "cursor.com" || host === "cursor.sh") {
    return true;
  }
  return host.endsWith(".cursor.com") || host.endsWith(".cursor.sh");
}

export function classifyCodingProvider(
  task: Pick<AnalyticsCodingTask, "cursorAgentId" | "cursorTrackingUrl">,
): "cursor" | "fallback" {
  const agentId = task.cursorAgentId?.trim() ?? "";
  if (agentId.length > 0) {
    return "cursor";
  }
  const tracking = task.cursorTrackingUrl?.trim() ?? "";
  if (tracking.length === 0) {
    return "fallback";
  }
  try {
    const url = new URL(tracking);
    if (url.protocol !== "https:") {
      return "fallback";
    }
    if (isCursorHostname(url.hostname)) {
      return "cursor";
    }
    return "fallback";
  } catch {
    return "fallback";
  }
}

export function parseAnalyticsProjectId(
  raw: string | null,
): { ok: true; projectId: number | null } | { ok: false } {
  if (raw === null || raw === "") {
    return { ok: true, projectId: null };
  }
  if (!PROJECT_ID_RE.test(raw)) {
    return { ok: false };
  }
  const parsed = Number.parseInt(raw, 10);
  if (
    !Number.isInteger(parsed) ||
    String(parsed) !== raw ||
    parsed < 1 ||
    parsed > INT4_MAX
  ) {
    return { ok: false };
  }
  return { ok: true, projectId: parsed };
}

type FailureCandidate = { reason: string; updatedAt: Date };

function collectFailures<T extends { status: string; failureReason: string | null; updatedAt: Date }>(
  rows: T[],
): { reason: string; updatedAt: string }[] {
  const candidates: FailureCandidate[] = [];
  for (const row of rows) {
    if (row.status !== "FAILED") {
      continue;
    }
    const reason = row.failureReason?.trim() ?? "";
    if (reason.length === 0) {
      continue;
    }
    candidates.push({
      reason: reason.slice(0, 300),
      updatedAt: row.updatedAt,
    });
  }
  candidates.sort((a, b) => {
    const byTime = b.updatedAt.getTime() - a.updatedAt.getTime();
    if (byTime !== 0) {
      return byTime;
    }
    return a.reason.localeCompare(b.reason);
  });
  return candidates.slice(0, 8).map((c) => ({
    reason: c.reason,
    updatedAt: c.updatedAt.toISOString(),
  }));
}

function classifyReviewBucket(rev: AnalyticsReviewRun): keyof Pick<
  AnalyticsSummary["reviews"],
  "approved" | "changesRequested" | "failed" | "pending" | "other"
> {
  if (rev.verdict === "APPROVED") {
    return "approved";
  }
  if (rev.verdict === "CHANGES_REQUESTED") {
    return "changesRequested";
  }
  if (rev.testStatus === "FAILED") {
    return "failed";
  }
  const verdict = rev.verdict?.trim() ?? "";
  if (verdict === "PENDING" || verdict === "") {
    return "pending";
  }
  return "other";
}

export function summarizeAnalytics(input: AnalyticsInput): AnalyticsSummary {
  let active = 0;
  let backlog = 0;
  let deployed = 0;
  let failed = 0;
  let other = 0;

  for (const req of input.requirements) {
    const status = req.status;
    if (status === "BACKLOG") {
      backlog += 1;
    } else if (ACTIVE_STATUSES.has(status)) {
      active += 1;
    } else if (DEPLOYED_STATUSES.has(status)) {
      deployed += 1;
    } else if (status === "FAILED") {
      failed += 1;
    } else {
      other += 1;
    }
  }

  const total = input.requirements.length;
  const pipelineTotal = total - backlog;
  const completionRate =
    pipelineTotal > 0 ? round4(deployed / pipelineTotal) : 0;

  let cursorCount = 0;
  let fallbackCount = 0;
  for (const task of input.codingTasks) {
    if (classifyCodingProvider(task) === "cursor") {
      cursorCount += 1;
    } else {
      fallbackCount += 1;
    }
  }
  const codingTotal = input.codingTasks.length;
  const fallbackRate =
    codingTotal > 0 ? round4(fallbackCount / codingTotal) : 0;

  const reviewCounts = {
    approved: 0,
    changesRequested: 0,
    failed: 0,
    pending: 0,
    other: 0,
  };
  let p0Sum = 0;
  let p1Sum = 0;
  for (const rev of input.reviewRuns) {
    const bucket = classifyReviewBucket(rev);
    reviewCounts[bucket] += 1;
    p0Sum += rev.p0Count;
    p1Sum += rev.p1Count;
  }
  const reviewTotal = input.reviewRuns.length;
  const avgP0 = reviewTotal > 0 ? round2(p0Sum / reviewTotal) : 0;
  const avgP1 = reviewTotal > 0 ? round2(p1Sum / reviewTotal) : 0;

  const depCounts = {
    total: input.deployments.length,
    live: 0,
    deploying: 0,
    failed: 0,
    unknown: 0,
    smokePassed: 0,
    smokeFailed: 0,
    smokePending: 0,
    smokeSkipped: 0,
    smokeOther: 0,
  };
  for (const dep of input.deployments) {
    const ds = dep.deployStatus;
    if (ds === "live") {
      depCounts.live += 1;
    } else if (ds === "deploying") {
      depCounts.deploying += 1;
    } else if (ds === "failed") {
      depCounts.failed += 1;
    } else {
      depCounts.unknown += 1;
    }

    const smoke = dep.smokeTestStatus;
    if (smoke === "PASSED") {
      depCounts.smokePassed += 1;
    } else if (smoke === "FAILED") {
      depCounts.smokeFailed += 1;
    } else if (smoke === "PENDING") {
      depCounts.smokePending += 1;
    } else if (smoke === "SKIPPED") {
      depCounts.smokeSkipped += 1;
    } else {
      depCounts.smokeOther += 1;
    }
  }

  return {
    requirements: {
      total,
      active,
      backlog,
      deployed,
      failed,
      other,
      pipelineTotal,
      completionRate,
    },
    models: {
      plan: groupModels(input.planRuns),
      review: groupModels(input.reviewRuns),
      coding: {
        cursor: cursorCount,
        fallback: fallbackCount,
        total: codingTotal,
        fallbackRate,
      },
    },
    reviews: {
      total: reviewTotal,
      ...reviewCounts,
      avgP0,
      avgP1,
    },
    deployments: depCounts,
    recentFailures: {
      requirement: collectFailures(input.requirements),
      plan: collectFailures(input.planRuns),
      coding: collectFailures(input.codingTasks),
    },
  };
}

export function emptyAnalyticsSummary(): AnalyticsSummary {
  return summarizeAnalytics({
    requirements: [],
    planRuns: [],
    codingTasks: [],
    reviewRuns: [],
    deployments: [],
  });
}