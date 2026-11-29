import assert from "node:assert/strict";
import test from "node:test";
import { getSafeCursorUrl, resolveCallbackCursorFields } from "./cursor";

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
