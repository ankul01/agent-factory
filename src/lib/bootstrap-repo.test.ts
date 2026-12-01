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
  putContent?: (
    path: string,
    body: Record<string, unknown>,
  ) => GitHubHttpResponse;
}): GitHubClient {
  return {
    getRepository: async () =>
      handlers.getRepository?.() ?? res(200, { full_name: "owner/repo" }),
    getContent: async (_o, _r, path) =>
      handlers.getContent?.(path) ?? res(404, { message: "Not Found" }),
    putContent: async (_o, _r, path, body) =>
      handlers.putContent?.(path, body) ?? res(201, { content: { path } }),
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

test("bootstrapRepositoryFiles passes sha on PUT when overwrite is true", async () => {
  const templates = getBootstrapTemplates("generic-local");
  const paths = Object.keys(templates).sort();
  const targetPath = paths[0];
  const existingSha = "abc123sha";

  const putBodies: Array<{ path: string; body: Record<string, unknown> }> = [];
  const client = mockClient({
    getContent: (path) =>
      res(200, { sha: path === targetPath ? existingSha : `sha-${path}` }),
    putContent: (path, body) => {
      putBodies.push({ path, body });
      return res(200, { content: { path } });
    },
  });

  const outcome = await bootstrapRepositoryFiles({
    owner: "owner",
    repo: "overwrite",
    preset: "generic-local",
    overwrite: true,
    client,
  });

  assert.equal(outcome.status, "ok");
  const targetPut = putBodies.find((c) => c.path === targetPath);
  assert.ok(targetPut);
  assert.equal(targetPut.body.sha, existingSha);
});

test("bootstrapRepositoryFiles treats empty-repo 409 on GET as missing content", async () => {
  const templates = getBootstrapTemplates("generic-local");
  const paths = Object.keys(templates).sort();

  const putCalls: string[] = [];
  const client = mockClient({
    getContent: () =>
      res(409, { message: "This repository is empty." }, "This repository is empty."),
    putContent: (path) => {
      putCalls.push(path);
      return res(201, { content: { path } });
    },
  });

  const outcome = await bootstrapRepositoryFiles({
    owner: "owner",
    repo: "empty",
    preset: "generic-local",
    overwrite: false,
    client,
  });

  assert.equal(outcome.status, "ok");
  assert.deepEqual([...outcome.created].sort(), paths);
  assert.equal(outcome.skipped.length, 0);
  assert.deepEqual(putCalls.sort(), paths);
});

test("bootstrapRepositoryFiles returns workflows hint for Fine-Grained PAT 403 on workflow PUT", async () => {
  const templates = getBootstrapTemplates("python-local");
  const workflowPath = Object.keys(templates).find((p) =>
    p.startsWith(".github/workflows/"),
  );
  assert.ok(workflowPath, "expected a workflow template path");

  const client = mockClient({
    getContent: (path) =>
      path === workflowPath
        ? res(404, { message: "Not Found" })
        : res(404, { message: "Not Found" }),
    putContent: (path) =>
      path === workflowPath
        ? res(
            403,
            { message: "Resource not accessible by personal access token" },
          )
        : res(201, { content: { path } }),
  });

  const outcome = await bootstrapRepositoryFiles({
    owner: "owner",
    repo: "fg-pat",
    preset: "python-local",
    overwrite: false,
    client,
  });

  if (outcome.status !== "error") {
    assert.fail("expected abort on workflow PUT 403");
  }
  assert.equal(outcome.httpStatus, 403);
  assert.match(outcome.message, /workflows: write/);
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