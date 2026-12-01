import assert from "node:assert/strict";
import test from "node:test";
import { bootstrapRepositoryFiles, type GitHubClient } from "./bootstrap-repo";
import type { GitHubHttpResponse } from "./bootstrap-github";
import { getBootstrapTemplates } from "./bootstrap-templates";

function res(status: number, json: unknown = {}, bodyText = ""): GitHubHttpResponse {
  return {
    status,
    json,
    bodyText: bodyText || (typeof json === "object" ? JSON.stringify(json) : ""),
  };
}

function mockClient(handlers: {
  getRepository?: () => GitHubHttpResponse;
  getContent?: (path: string) => GitHubHttpResponse;
  putContent?: (path: string) => GitHubHttpResponse;
}): GitHubClient {
  return {
    getRepository: async () =>
      handlers.getRepository?.() ?? res(200, { full_name: "owner/repo" }),
    getContent: async (_o, _r, path) =>
      handlers.getContent?.(path) ?? res(404, { message: "Not Found" }),
    putContent: async (_o, _r, path) =>
      handlers.putContent?.(path) ?? res(201, { content: { path } }),
  };
}

test("bootstrapRepositoryFiles creates all files on empty repository", async () => {
  const templates = getBootstrapTemplates("python-local");
  const paths = Object.keys(templates).sort();

  const putCalls: string[] = [];
  const client = mockClient({
    getContent: () => res(404, { message: "Not Found" }),
    putContent: (path) => {
      putCalls.push(path);
      return res(201, { content: { path } });
    },
  });

  const outcome = await bootstrapRepositoryFiles({
    owner: "owner",
    repo: "greenfield",
    preset: "python-local",
    overwrite: false,
    client,
  });

  assert.ok(outcome.status === "ok");
  assert.deepEqual([...outcome.created].sort(), paths);
  assert.equal(outcome.skipped.length, 0);
  assert.equal(outcome.failed.length, 0);
  assert.deepEqual(putCalls.sort(), paths);
});

test("bootstrapRepositoryFiles skips existing files without overwrite", async () => {
  const templates = getBootstrapTemplates("generic-local");
  const paths = Object.keys(templates).sort();
  const existing = new Set([paths[0], paths[1]]);

  const client = mockClient({
    getContent: (path) =>
      existing.has(path)
        ? res(200, { sha: `sha-${path}` })
        : res(404, { message: "Not Found" }),
    putContent: (path) => res(201, { content: { path } }),
  });

  const outcome = await bootstrapRepositoryFiles({
    owner: "owner",
    repo: "partial",
    preset: "generic-local",
    overwrite: false,
    client,
  });

  assert.equal(outcome.status, "ok");
  assert.deepEqual([...outcome.skipped].sort(), [...existing].sort());
  assert.equal(outcome.created.length, paths.length - existing.size);
});

test("bootstrapRepositoryFiles returns 403 hint for workflows permission errors", async () => {
  const client = mockClient({
    getContent: () => res(403, { message: "Workflows write permission required" }),
  });

  const outcome = await bootstrapRepositoryFiles({
    owner: "owner",
    repo: "blocked",
    preset: "generic-local",
    overwrite: false,
    client,
  });

  if (outcome.status !== "error") {
    assert.fail("expected abort");
  }
  assert.equal(outcome.httpStatus, 403);
  assert.match(outcome.message, /workflows: write/);
  assert.ok(outcome.details);
});

test("bootstrapRepositoryFiles continues after per-file 422 and records failed", async () => {
  const templates = getBootstrapTemplates("generic-local");
  const paths = Object.keys(templates).sort();
  const failingPath = paths[0];

  const client = mockClient({
    getContent: () => res(404, { message: "Not Found" }),
    putContent: (path) =>
      path === failingPath
        ? res(422, { message: "Invalid request" })
        : res(201, { content: { path } }),
  });

  const outcome = await bootstrapRepositoryFiles({
    owner: "owner",
    repo: "mixed",
    preset: "generic-local",
    overwrite: false,
    client,
  });

  assert.equal(outcome.status, "ok");
  assert.equal(outcome.failed.length, 1);
  assert.equal(outcome.failed[0]?.path, failingPath);
  assert.equal(outcome.created.length, paths.length - 1);
});