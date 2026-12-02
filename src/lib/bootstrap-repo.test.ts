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

const HEAD_SHA = "head-commit-sha";
const BASE_TREE_SHA = "base-tree-sha";
const NEW_TREE_SHA = "new-tree-sha";
const NEW_COMMIT_SHA = "new-commit-sha";
const SEED_COMMIT_SHA = "seed-commit-sha";
const CHILD_COMMIT_SHA = "child-commit-sha";

function mockClient(handlers: Partial<{
  getRepository: () => GitHubHttpResponse;
  getRef: () => GitHubHttpResponse;
  getCommit: (sha: string) => GitHubHttpResponse;
  getTree: (treeSha: string) => GitHubHttpResponse;
  createTree: (body: Record<string, unknown>) => GitHubHttpResponse;
  createCommit: (body: Record<string, unknown>) => GitHubHttpResponse;
  updateRef: (body: Record<string, unknown>) => GitHubHttpResponse;
  putContent: (path: string, body: Record<string, unknown>) => GitHubHttpResponse;
  getContent: (path: string) => GitHubHttpResponse;
  setWorkflowPermissions: (body: {
    default_workflow_permissions: "write" | "read";
    can_approve_pull_request_reviews: boolean;
  }) => GitHubHttpResponse;
}>): GitHubClient & {
  calls: {
    getRef: number;
    createTree: number;
    createCommit: number;
    updateRef: number;
    putContent: number;
    setWorkflowPermissions: number;
  };
} {
  const calls = {
    getRef: 0,
    createTree: 0,
    createCommit: 0,
    updateRef: 0,
    putContent: 0,
    setWorkflowPermissions: 0,
  };

  return {
    calls,
    getRepository: async () =>
      handlers.getRepository?.() ?? res(200, { full_name: "owner/repo" }),
    getRef: async () => {
      calls.getRef += 1;
      return (
        handlers.getRef?.() ??
        res(200, { object: { sha: HEAD_SHA, type: "commit" } })
      );
    },
    getCommit: async (_o, _r, sha) =>
      handlers.getCommit?.(sha) ??
      res(200, { sha, tree: { sha: BASE_TREE_SHA } }),
    getTree: async (_o, _r, treeSha) =>
      handlers.getTree?.(treeSha) ?? res(200, { sha: treeSha, tree: [] }),
    createTree: async (_o, _r, body) => {
      calls.createTree += 1;
      return handlers.createTree?.(body) ?? res(201, { sha: NEW_TREE_SHA });
    },
    createCommit: async (_o, _r, body) => {
      calls.createCommit += 1;
      return (
        handlers.createCommit?.(body) ?? res(201, { sha: NEW_COMMIT_SHA })
      );
    },
    updateRef: async (_o, _r, _ref, body) => {
      calls.updateRef += 1;
      return handlers.updateRef?.(body) ?? res(200, { object: { sha: NEW_COMMIT_SHA } });
    },
    putContent: async (_o, _r, path, body) => {
      calls.putContent += 1;
      return (
        handlers.putContent?.(path, body) ??
        res(201, { commit: { sha: SEED_COMMIT_SHA } })
      );
    },
    getContent: async (_o, _r, path) =>
      handlers.getContent?.(path) ?? res(404, { message: "Not Found" }),
    setWorkflowPermissions: async (_o, _r, body) => {
      calls.setWorkflowPermissions += 1;
      return handlers.setWorkflowPermissions?.(body) ?? res(204);
    },
  };
}

test("non-empty repo: single createTree, createCommit, updateRef when files missing", async () => {
  const templates = getBootstrapTemplates("generic-local");
  const paths = Object.keys(templates);

  const client = mockClient({
    getTree: () =>
      res(200, {
        sha: BASE_TREE_SHA,
        tree: [{ path: ".gitkeep", type: "blob", sha: "x" }],
      }),
  });

  const outcome = await bootstrapRepositoryFiles({
    owner: "owner",
    repo: "repo",
    preset: "generic-local",
    overwrite: false,
    client,
  });

  assert.equal(outcome.status, "ok");
  if (outcome.status !== "ok") return;
  assert.equal(client.calls.createTree, 1);
  assert.equal(client.calls.createCommit, 1);
  assert.equal(client.calls.updateRef, 1);
  assert.equal(client.calls.putContent, 0);
  assert.equal(outcome.commitSha, NEW_COMMIT_SHA);
  assert.equal(outcome.created.length, paths.length);
});

test("partially bootstrapped repo skips existing paths in one commit", async () => {
  const templates = getBootstrapTemplates("generic-local");
  const paths = Object.keys(templates).sort();
  const existingPath = paths[0];
  assert.ok(existingPath);

  const client = mockClient({
    getTree: () =>
      res(200, {
        sha: BASE_TREE_SHA,
        tree: [{ path: existingPath, type: "blob", sha: "abc" }],
      }),
  });

  const outcome = await bootstrapRepositoryFiles({
    owner: "owner",
    repo: "partial",
    preset: "generic-local",
    overwrite: false,
    client,
  });

  assert.equal(outcome.status, "ok");
  if (outcome.status !== "ok") return;
  assert.deepEqual(outcome.skipped, [existingPath]);
  assert.equal(outcome.created.length, paths.length - 1);
  assert.equal(client.calls.createTree, 1);
  assert.equal(client.calls.createCommit, 1);
  assert.equal(client.calls.updateRef, 1);
});

test("all files exist without overwrite: zero git write calls", async () => {
  const templates = getBootstrapTemplates("generic-local");
  const paths = Object.keys(templates);

  const client = mockClient({
    getTree: () =>
      res(200, {
        sha: BASE_TREE_SHA,
        tree: paths.map((path) => ({ path, type: "blob", sha: path })),
      }),
  });

  const outcome = await bootstrapRepositoryFiles({
    owner: "owner",
    repo: "complete",
    preset: "generic-local",
    overwrite: false,
    client,
  });

  assert.equal(outcome.status, "ok");
  if (outcome.status !== "ok") return;
  assert.equal(outcome.created.length, 0);
  assert.equal(outcome.skipped.length, paths.length);
  assert.equal(client.calls.createTree, 0);
  assert.equal(client.calls.createCommit, 0);
  assert.equal(client.calls.updateRef, 0);
  assert.equal(outcome.commitSha, undefined);
});

test("overwrite true commits all template files in one commit", async () => {
  const templates = getBootstrapTemplates("generic-local");
  const paths = Object.keys(templates);

  const client = mockClient({
    getTree: () =>
      res(200, {
        sha: BASE_TREE_SHA,
        tree: paths.map((path) => ({ path, type: "blob", sha: path })),
      }),
  });

  const outcome = await bootstrapRepositoryFiles({
    owner: "owner",
    repo: "overwrite",
    preset: "generic-local",
    overwrite: true,
    client,
  });

  assert.equal(outcome.status, "ok");
  if (outcome.status !== "ok") return;
  assert.equal(outcome.created.length, paths.length);
  assert.equal(outcome.skipped.length, 0);
  assert.equal(client.calls.createTree, 1);
  assert.equal(client.calls.createCommit, 1);
  assert.equal(client.calls.updateRef, 1);
});

test("empty repo: seed putContent, child commit on seed, fast-forward updateRef", async () => {
  const templates = getBootstrapTemplates("generic-local");
  const paths = Object.keys(templates);

  let getRefCalls = 0;
  let updateBody: Record<string, unknown> | undefined;
  const client = mockClient({
    getRef: () => {
      getRefCalls += 1;
      if (getRefCalls === 1) {
        return res(409, { message: "Git Repository is empty." }, "Git Repository is empty.");
      }
      return res(200, { object: { sha: SEED_COMMIT_SHA } });
    },
    createCommit: (body) => {
      assert.deepEqual(body.parents, [SEED_COMMIT_SHA]);
      return res(201, { sha: NEW_COMMIT_SHA });
    },
    updateRef: (body) => {
      updateBody = body;
      return res(200, { object: { sha: NEW_COMMIT_SHA } });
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
  if (outcome.status !== "ok") return;
  assert.equal(client.calls.putContent, 1);
  assert.equal(client.calls.createTree, 1);
  assert.equal(client.calls.createCommit, 1);
  assert.equal(client.calls.updateRef, 1);
  assert.equal(updateBody?.force, false);
  assert.equal(outcome.created.length, paths.length);
  assert.equal(outcome.commitSha, NEW_COMMIT_SHA);
});

test("aborts when GitHub returns a truncated recursive tree", async () => {
  const client = mockClient({
    getTree: (treeSha) => res(200, { sha: treeSha, truncated: true, tree: [] }),
  });

  const outcome = await bootstrapRepositoryFiles({
    owner: "owner",
    repo: "large-repo",
    preset: "generic-local",
    overwrite: false,
    client,
  });

  assert.equal(outcome.status, "error");
  if (outcome.status !== "error") return;
  assert.equal(outcome.httpStatus, 502);
  assert.equal(client.calls.createTree, 0);
  assert.equal(client.calls.createCommit, 0);
});

test("403 on workflow commit returns workflows write hint", async () => {
  const templates = getBootstrapTemplates("python-local");
  const hasWorkflow = Object.keys(templates).some((p) =>
    p.startsWith(".github/workflows/"),
  );
  assert.ok(hasWorkflow);

  const client = mockClient({
    createCommit: () =>
      res(
        403,
        { message: "Resource not accessible by personal access token" },
      ),
  });

  const outcome = await bootstrapRepositoryFiles({
    owner: "owner",
    repo: "blocked",
    preset: "python-local",
    overwrite: false,
    client,
  });

  if (outcome.status !== "error") {
    assert.fail("expected abort");
  }
  assert.equal(outcome.httpStatus, 403);
  assert.equal(outcome.message, "Missing permission: workflows: write");
});

test("401 is preserved on git operations", async () => {
  const client = mockClient({
    getRef: () => res(401, { message: "Bad credentials" }),
  });

  const outcome = await bootstrapRepositoryFiles({
    owner: "owner",
    repo: "auth",
    preset: "generic-local",
    overwrite: false,
    client,
  });

  if (outcome.status !== "error") {
    assert.fail("expected abort");
  }
  assert.equal(outcome.httpStatus, 401);
});

test("non-fast-forward updateRef 422 on seeded main returns 502 without force-pushing", async () => {
  const client = mockClient({
    getRef: (/* first 409, second 200 */) => {
      if (client.calls.getRef === 1) {
        return res(409, { message: "Git Repository is empty." });
      }
      return res(200, { object: { sha: SEED_COMMIT_SHA } });
    },
    updateRef: (body) => {
      assert.equal(body.force, false);
      return res(422, { message: "Update is not a fast forward" });
    },
  });

  const outcome = await bootstrapRepositoryFiles({
    owner: "owner",
    repo: "protected-main",
    preset: "generic-local",
    overwrite: false,
    client,
  });

  assert.equal(outcome.status, "error");
  if (outcome.status !== "error") return;
  assert.equal(outcome.httpStatus, 502);
  assert.equal(client.calls.createCommit, 1);
  assert.equal(client.calls.updateRef, 1);
});

test("successful bootstrap enables Actions PR permissions", async () => {
  let permsBody:
    | {
        default_workflow_permissions: "write" | "read";
        can_approve_pull_request_reviews: boolean;
      }
    | undefined;
  const client = mockClient({
    setWorkflowPermissions: (body) => {
      permsBody = body;
      return res(204);
    },
  });

  const outcome = await bootstrapRepositoryFiles({
    owner: "owner",
    repo: "repo",
    preset: "generic-local",
    overwrite: false,
    client,
  });

  assert.equal(outcome.status, "ok");
  if (outcome.status !== "ok") return;
  assert.equal(client.calls.setWorkflowPermissions, 1);
  assert.deepEqual(permsBody, {
    default_workflow_permissions: "write",
    can_approve_pull_request_reviews: true,
  });
  assert.deepEqual(outcome.workflowPermissions, { status: "enabled" });
});

test("403 from setWorkflowPermissions does not abort bootstrap", async () => {
  const client = mockClient({
    setWorkflowPermissions: () =>
      res(403, { message: "Resource not accessible by personal access token" }),
  });

  const outcome = await bootstrapRepositoryFiles({
    owner: "owner",
    repo: "repo",
    preset: "generic-local",
    overwrite: false,
    client,
  });

  assert.equal(outcome.status, "ok");
  if (outcome.status !== "ok") return;
  assert.equal(outcome.workflowPermissions?.status, "failed");
  assert.match(outcome.workflowPermissions?.warning ?? "", /administration: write/);
});

test("zero-write re-sync still calls setWorkflowPermissions", async () => {
  const templates = getBootstrapTemplates("generic-local");
  const allExistingTree = Object.keys(templates).map((path) => ({
    path,
    type: "blob",
    sha: "existing-sha",
  }));

  const client = mockClient({
    getTree: (treeSha) => res(200, { sha: treeSha, tree: allExistingTree }),
  });

  const outcome = await bootstrapRepositoryFiles({
    owner: "owner",
    repo: "repo",
    preset: "generic-local",
    overwrite: false,
    client,
  });

  assert.equal(outcome.status, "ok");
  if (outcome.status !== "ok") return;
  assert.equal(outcome.created.length, 0);
  assert.equal(client.calls.createCommit, 0);
  assert.equal(client.calls.setWorkflowPermissions, 1);
  assert.deepEqual(outcome.workflowPermissions, { status: "enabled" });
});