import assert from "node:assert/strict";
import test from "node:test";

function mapDispatchError(status: number, bodyText: string): { status: number; error: string } {
  if (status === 401) {
    return { status: 401, error: "GitHub rejected the dispatch token (401)." };
  }
  if (status === 403) {
    return { status: 403, error: "GitHub denied workflow dispatch permission (403)." };
  }
  if (status === 404) {
    return { status: 404, error: "Planner workflow was not found in the target repository (404)." };
  }
  if (status === 422) {
    return { status: 422, error: "GitHub rejected workflow_dispatch inputs (422)." };
  }
  return {
    status: 502,
    error: `GitHub dispatch failed (${status}): ${bodyText.slice(0, 300)}`,
  };
}

function buildDispatchInputs(promptText: string, slug: string, model?: string | null) {
  return {
    requirement: promptText,
    slug,
    ...(model && model.trim() !== "" ? { model: model.trim() } : {}),
  };
}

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