import assert from "node:assert/strict";
import test from "node:test";
import { formatQaAttempt, qaStatusDisplay } from "./qa-status";

test("formatQaAttempt uses default max 2 and em-dash for missing rows", () => {
  assert.equal(formatQaAttempt(1), "1/2");
  assert.equal(formatQaAttempt(1, 2), "1/2");
  assert.equal(formatQaAttempt(3, 2), "3/2");
  assert.equal(formatQaAttempt(null), "—");
  assert.equal(formatQaAttempt(undefined), "—");
  assert.equal(formatQaAttempt(1, null), "1/2");
});

test("qaStatusDisplay surfaces verdict, attempt, FLAGGED, ESCALATED, and missing —", () => {
  assert.deepEqual(qaStatusDisplay(null), {
    verdict: "—",
    attemptLabel: "—",
    security: "—",
    escalated: false,
  });
  const flagged = qaStatusDisplay({
    verdict: "FAILED",
    attempt: 1,
    securityStatus: "FLAGGED",
  });
  assert.equal(flagged.verdict, "FAILED");
  assert.equal(flagged.attemptLabel, "1/2");
  assert.equal(flagged.security, "FLAGGED");
  assert.equal(flagged.escalated, false);
  const escalated = qaStatusDisplay({
    verdict: "ESCALATED",
    attempt: 3,
    securityStatus: "PASS",
  });
  assert.equal(escalated.verdict, "ESCALATED");
  assert.equal(escalated.escalated, true);
  assert.equal(escalated.attemptLabel, "3/2");
});
