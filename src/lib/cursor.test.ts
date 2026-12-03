import assert from "node:assert/strict";
import test from "node:test";
import {
  getSafeCursorUrl,
  getSafePlanTrackingUrl,
  resolveCallbackCursorFields,
} from "./cursor";

test("getSafeCursorUrl validates https URLs and falls back to cursorAgentId", () => {
  assert.equal(
    getSafeCursorUrl("https://cursor.com/agents/bc_12345", "bc_12345"),
    "https://cursor.com/agents/bc_12345",
  );
  assert.equal(
    getSafeCursorUrl(null, "bc-9ef72336-df1f-4d4c-b899-13c50387cd9f"),
    "https://cursor.com/agents/bc-9ef72336-df1f-4d4c-b899-13c50387cd9f",
  );
  assert.equal(getSafeCursorUrl("javascript:alert(1)", null), null);
  assert.equal(
    getSafeCursorUrl("http://cursor.com/agents/bc_1", "bc_1"),
    "https://cursor.com/agents/bc_1",
  );
  assert.equal(getSafeCursorUrl("", ""), null);
  assert.equal(getSafeCursorUrl(null, "../bad/id"), null);
});

test("resolveCallbackCursorFields preserves existing values and derives tracking URL", () => {
  assert.deepEqual(
    resolveCallbackCursorFields({
      cursorAgentId: "bc_abc",
      cursorRunId: "run_123",
    }),
    {
      cursorAgentId: "bc_abc",
      cursorRunId: "run_123",
      cursorTrackingUrl: "https://cursor.com/agents/bc_abc",
    },
  );

  // Subsequent callback omitting cursor fields must not emit null/empty overrides
  assert.deepEqual(
    resolveCallbackCursorFields({
      cursorTrackingUrl: "",
      cursorAgentId: undefined,
      cursorRunId: null,
    }),
    {},
  );
});

test("getSafePlanTrackingUrl extracts https tracking URLs and ignores git commit SHAs", () => {
  assert.equal(getSafePlanTrackingUrl(null), null);
  assert.equal(
    getSafePlanTrackingUrl({ mergeCommitSha: "a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4e5f6a1b2" }),
    null,
  );
  assert.equal(
    getSafePlanTrackingUrl({ mergeCommitSha: "https://cursor.com/agents/bc-plan-1" }),
    "https://cursor.com/agents/bc-plan-1",
  );
  assert.equal(
    getSafePlanTrackingUrl({
      cursorTrackingUrl: "https://cursor.com/agents/bc-explicit",
      mergeCommitSha: "a1b2c3d4",
    }),
    "https://cursor.com/agents/bc-explicit",
  );
});
