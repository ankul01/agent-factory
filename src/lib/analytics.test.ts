import assert from "node:assert/strict";
import test from "node:test";
import {
  classifyCodingProvider,
  parseAnalyticsProjectId,
  summarizeAnalytics,
  type AnalyticsInput,
} from "./analytics";

const d = (iso: string) => new Date(iso);

test("summarizeAnalytics empty input returns zeros", () => {
  const s = summarizeAnalytics({
    requirements: [],
    planRuns: [],
    codingTasks: [],
    reviewRuns: [],
    deployments: [],
  });
  assert.equal(s.requirements.total, 0);
  assert.equal(s.requirements.pipelineTotal, 0);
  assert.equal(s.requirements.completionRate, 0);
  assert.equal(s.models.coding.fallbackRate, 0);
  assert.equal(s.reviews.avgP0, 0);
  assert.equal(s.reviews.avgP1, 0);
  assert.deepEqual(s.models.plan, []);
  assert.deepEqual(s.recentFailures.requirement, []);
});

test("mixed requirement statuses and completionRate", () => {
  const statuses = [
    "BACKLOG",
    "RECEIVED",
    "PLANNING",
    "AWAITING_PLAN_APPROVAL",
    "PLAN_APPROVED",
    "CODING",
    "IN_REVIEW",
    "DEPLOYING",
    "DEPLOYED",
    "READY_FOR_LOCAL",
    "FAILED",
    "ARCHIVED",
  ];
  const input: AnalyticsInput = {
    requirements: statuses.map((status, i) => ({
      status,
      failureReason: null,
      updatedAt: d(`2026-01-${String(i + 1).padStart(2, "0")}T00:00:00Z`),
    })),
    planRuns: [],
    codingTasks: [],
    reviewRuns: [],
    deployments: [],
  };
  const s = summarizeAnalytics(input);
  assert.equal(s.requirements.backlog, 1);
  assert.equal(s.requirements.active, 7);
  assert.equal(s.requirements.deployed, 2);
  assert.equal(s.requirements.failed, 1);
  assert.equal(s.requirements.other, 1);
  assert.equal(s.requirements.total, 12);
  assert.equal(s.requirements.pipelineTotal, 11);
  assert.equal(s.requirements.completionRate, 0.1818);
});

test("all-backlog yields pipelineTotal 0 and completionRate 0", () => {
  const s = summarizeAnalytics({
    requirements: [
      { status: "BACKLOG", failureReason: null, updatedAt: d("2026-01-01T00:00:00Z") },
      { status: "BACKLOG", failureReason: null, updatedAt: d("2026-01-02T00:00:00Z") },
    ],
    planRuns: [],
    codingTasks: [],
    reviewRuns: [],
    deployments: [],
  });
  assert.equal(s.requirements.pipelineTotal, 0);
  assert.equal(s.requirements.completionRate, 0);
});

test("plan and review model grouping trims and unknown", () => {
  const s = summarizeAnalytics({
    requirements: [],
    planRuns: [
      { modelUsed: "claude-opus-5-5", status: "DONE", failureReason: null, updatedAt: d("2026-01-01T00:00:00Z") },
      { modelUsed: "  claude-opus-5-5 ", status: "DONE", failureReason: null, updatedAt: d("2026-01-02T00:00:00Z") },
      { modelUsed: null, status: "DONE", failureReason: null, updatedAt: d("2026-01-03T00:00:00Z") },
      { modelUsed: "", status: "DONE", failureReason: null, updatedAt: d("2026-01-04T00:00:00Z") },
    ],
    codingTasks: [],
    reviewRuns: [
      { verdict: "APPROVED", testStatus: "PASSED", p0Count: 0, p1Count: 0, modelUsed: "claude-opus-5-5" },
      { verdict: "APPROVED", testStatus: "PASSED", p0Count: 0, p1Count: 0, modelUsed: "  claude-opus-5-5 " },
      { verdict: "APPROVED", testStatus: "PASSED", p0Count: 0, p1Count: 0, modelUsed: null },
      { verdict: "APPROVED", testStatus: "PASSED", p0Count: 0, p1Count: 0, modelUsed: "" },
    ],
    deployments: [],
  });
  assert.deepEqual(s.models.plan, [
    { model: "claude-opus-5-5", count: 2 },
    { model: "unknown", count: 2 },
  ]);
  assert.deepEqual(s.models.review, [
    { model: "claude-opus-5-5", count: 2 },
    { model: "unknown", count: 2 },
  ]);
});

test("coding cursor vs fallback and fallbackRate 0.25", () => {
  const s = summarizeAnalytics({
    requirements: [],
    planRuns: [],
    codingTasks: [
      { status: "RUNNING", failureReason: null, cursorAgentId: "bc_1", cursorTrackingUrl: "https://github.com/x/pull/1", updatedAt: d("2026-01-01T00:00:00Z") },
      { status: "RUNNING", failureReason: null, cursorAgentId: "bc_2", cursorTrackingUrl: null, updatedAt: d("2026-01-02T00:00:00Z") },
      { status: "RUNNING", failureReason: null, cursorAgentId: null, cursorTrackingUrl: "https://cursor.com/agents/bc_3", updatedAt: d("2026-01-03T00:00:00Z") },
      { status: "RUNNING", failureReason: null, cursorAgentId: null, cursorTrackingUrl: "https://github.com/octo/example/pull/8", updatedAt: d("2026-01-04T00:00:00Z") },
    ],
    reviewRuns: [],
    deployments: [],
  });
  assert.equal(s.models.coding.cursor, 3);
  assert.equal(s.models.coding.fallback, 1);
  assert.equal(s.models.coding.fallbackRate, 0.25);
});

test("classifyCodingProvider URL and agent id rules", () => {
  assert.equal(
    classifyCodingProvider({ cursorAgentId: null, cursorTrackingUrl: "https://github.com/octo/example/pull/8" }),
    "fallback",
  );
  assert.equal(
    classifyCodingProvider({ cursorAgentId: null, cursorTrackingUrl: "https://cursor.com/agents/bc_1" }),
    "cursor",
  );
  assert.equal(
    classifyCodingProvider({ cursorAgentId: null, cursorTrackingUrl: "https://api.cursor.sh/x" }),
    "cursor",
  );
  assert.equal(
    classifyCodingProvider({ cursorAgentId: null, cursorTrackingUrl: "http://cursor.com/agents/bc_1" }),
    "fallback",
  );
  assert.equal(
    classifyCodingProvider({ cursorAgentId: null, cursorTrackingUrl: "not a url" }),
    "fallback",
  );
  assert.equal(
    classifyCodingProvider({ cursorAgentId: "   ", cursorTrackingUrl: null }),
    "fallback",
  );
  assert.equal(
    classifyCodingProvider({ cursorAgentId: "   ", cursorTrackingUrl: "https://cursor.com/x" }),
    "cursor",
  );
  assert.equal(
    classifyCodingProvider({ cursorAgentId: "bc_x", cursorTrackingUrl: "https://github.com/pull/1" }),
    "cursor",
  );
});

test("review distribution and averages from acceptance fixture", () => {
  const s = summarizeAnalytics({
    requirements: [],
    planRuns: [],
    codingTasks: [],
    reviewRuns: [
      { verdict: "APPROVED", testStatus: "FAILED", p0Count: 2, p1Count: 4, modelUsed: "m1" },
      { verdict: "CHANGES_REQUESTED", testStatus: "PASSED", p0Count: 0, p1Count: 2, modelUsed: null },
      { verdict: "PENDING", testStatus: "FAILED", p0Count: 1, p1Count: 1, modelUsed: null },
      { verdict: "PENDING", testStatus: "PASSED", p0Count: 3, p1Count: 0, modelUsed: null },
      { verdict: "REJECTED", testStatus: "PENDING", p0Count: 2, p1Count: 2, modelUsed: null },
    ],
    deployments: [],
  });
  assert.equal(s.reviews.approved, 1);
  assert.equal(s.reviews.changesRequested, 1);
  assert.equal(s.reviews.failed, 1);
  assert.equal(s.reviews.pending, 1);
  assert.equal(s.reviews.other, 1);
  assert.equal(s.reviews.avgP0, 1.6);
  assert.equal(s.reviews.avgP1, 1.8);
});

test("deployment and smoke counters", () => {
  const s = summarizeAnalytics({
    requirements: [],
    planRuns: [],
    codingTasks: [],
    reviewRuns: [],
    deployments: [
      { deployStatus: "live", smokeTestStatus: "PASSED" },
      { deployStatus: "deploying", smokeTestStatus: "FAILED" },
      { deployStatus: "failed", smokeTestStatus: "PENDING" },
      { deployStatus: null, smokeTestStatus: "SKIPPED" },
      { deployStatus: "cancelled", smokeTestStatus: "WEIRD" },
    ],
  });
  assert.equal(s.deployments.live, 1);
  assert.equal(s.deployments.deploying, 1);
  assert.equal(s.deployments.failed, 1);
  assert.equal(s.deployments.unknown, 2);
  assert.equal(s.deployments.smokePassed, 1);
  assert.equal(s.deployments.smokeFailed, 1);
  assert.equal(s.deployments.smokePending, 1);
  assert.equal(s.deployments.smokeSkipped, 1);
  assert.equal(s.deployments.smokeOther, 1);
});

test("failure reasons cap slice and ordering", () => {
  const long = "x".repeat(400);
  const rows: AnalyticsInput["requirements"] = Array.from({ length: 10 }, (_, i) => ({
    status: "FAILED",
    failureReason: `reason-${String(i).padStart(2, "0")}`,
    updatedAt: d(`2026-01-${String(i + 1).padStart(2, "0")}T00:00:00Z`),
  }));
  rows.push({
    status: "FAILED",
    failureReason: long,
    updatedAt: d("2026-02-01T00:00:00Z"),
  });
  rows.push({ status: "RUNNING", failureReason: "skip me", updatedAt: d("2026-03-01T00:00:00Z") });
  rows.push({ status: "FAILED", failureReason: "   ", updatedAt: d("2026-04-01T00:00:00Z") });

  const s = summarizeAnalytics({
    requirements: rows,
    planRuns: [],
    codingTasks: [],
    reviewRuns: [],
    deployments: [],
  });
  assert.equal(s.recentFailures.requirement.length, 8);
  assert.equal(s.recentFailures.requirement[0]?.reason, long.slice(0, 300));
  assert.equal(s.recentFailures.requirement[0]?.reason.length, 300);
});

test("parseAnalyticsProjectId validation", () => {
  assert.deepEqual(parseAnalyticsProjectId(null), { ok: true, projectId: null });
  assert.deepEqual(parseAnalyticsProjectId(""), { ok: true, projectId: null });
  assert.deepEqual(parseAnalyticsProjectId("3"), { ok: true, projectId: 3 });
  assert.deepEqual(parseAnalyticsProjectId("2147483647"), { ok: true, projectId: 2147483647 });
  for (const bad of ["0", "-1", "1.5", "abc", "1e2", "2147483648", "99999999999999999999"]) {
    assert.deepEqual(parseAnalyticsProjectId(bad), { ok: false });
  }
});

test("summarizeAnalytics response shape includes pipelineTotal", () => {
  const s = summarizeAnalytics({
    requirements: [],
    planRuns: [],
    codingTasks: [],
    reviewRuns: [],
    deployments: [],
  });
  assert.ok("requirements" in s);
  assert.ok("models" in s);
  assert.ok("reviews" in s);
  assert.ok("deployments" in s);
  assert.ok("recentFailures" in s);
  assert.ok("pipelineTotal" in s.requirements);
});