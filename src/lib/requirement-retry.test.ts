import assert from "node:assert/strict";
import test from "node:test";
import { buildDispatchInputs, mapDispatchError } from "./requirement-workflow";

test("mapDispatchError maps GitHub status codes", () => {
  assert.equal(mapDispatchError(403, "").status, 403);
  assert.equal(mapDispatchError(422, "").status, 422);
  assert.equal(mapDispatchError(503, "busy").status, 502);
});

test("buildDispatchInputs omits empty model", () => {
  assert.deepEqual(buildDispatchInputs("req", "slug", ""), {
    requirement: "req",
    slug: "slug",
  });
  assert.deepEqual(buildDispatchInputs("req", "slug", "gpt"), {
    requirement: "req",
    slug: "slug",
    model: "gpt",
  });
});