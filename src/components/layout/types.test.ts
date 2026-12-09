import assert from "node:assert/strict";
import test from "node:test";
import { BACKLOG_COUNT_STATUS, MISSION_ACTION_STATUSES } from "./types";

test("mission badge is the needs-attention set and backlog is counted separately", () => {
  assert.deepEqual(
    [...MISSION_ACTION_STATUSES],
    ["AWAITING_PLAN_APPROVAL", "IN_REVIEW", "FAILED"],
  );
  assert.equal(
    (MISSION_ACTION_STATUSES as readonly string[]).includes(BACKLOG_COUNT_STATUS),
    false,
  );
  assert.equal(BACKLOG_COUNT_STATUS, "BACKLOG");
});
