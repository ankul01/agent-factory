import assert from "node:assert/strict";
import test from "node:test";
import { codingTasks, planRuns, projects, requirements } from "@/db/schema";
import { setDeployModeResolverForTests } from "./factory-config";
import {
  handleDeploymentStatusWebhook,
  handlePullRequestWebhook,
  inferDeployProvider,
  isGitCommitSha,
  sanitizeErrorMessage,
} from "./webhook";

const VALID_SHA = "0123456789abcdef0123456789abcdef01234567";

test("isGitCommitSha accepts 40- and 64-hex SHAs only", () => {
  assert.equal(isGitCommitSha(VALID_SHA), true);
  assert.equal(isGitCommitSha("a".repeat(64)), true);
  assert.equal(isGitCommitSha("abc999"), false);
  assert.equal(isGitCommitSha(null), false);
  assert.equal(isGitCommitSha(""), false);
});

test("inferDeployProvider uses strict hostname checks", () => {
  assert.equal(inferDeployProvider(["https://app.vercel.app"]), "vercel");
  assert.equal(inferDeployProvider(["https://api.vercel.com/x"]), "vercel");
  assert.equal(inferDeployProvider(["https://my-app.onrender.com"]), "render");
  assert.equal(inferDeployProvider(["https://dashboard.render.com"]), "render");
  assert.equal(inferDeployProvider(["https://evilvercel.app"]), null);
  assert.equal(inferDeployProvider(["https://vercel.app.attacker.com"]), null);
  assert.equal(inferDeployProvider(["https://notrender.com"]), null);
  assert.equal(inferDeployProvider(["javascript:alert(1)"]), null);
  assert.equal(inferDeployProvider(["not-a-url"]), null);
});

test("sanitizeErrorMessage scrubs credentials before truncation", () => {
  const scrubbed = sanitizeErrorMessage("fetch failed https://user:token@example.com/path");
  assert.equal(scrubbed, "fetch failed https://***@example.com/path");
  assert.ok(sanitizeErrorMessage("x".repeat(400)).length <= 300);
});

test("merged coding PR (cloud) sets DEPLOYING with validated merge SHA", async () => {
  const upsertSets: Array<Record<string, unknown>> = [];
  const insertValues: Array<Record<string, unknown>> = [];
  let selectCall = 0;
  const updatedReqSets: Array<Record<string, unknown>> = [];

  const mockDb = {
    select() {
      selectCall += 1;
      const callIdx = selectCall;
      const chain = {
        from() {
          return chain;
        },
        where() {
          return chain;
        },
        orderBy() {
          return chain;
        },
        limit() {
          if (callIdx === 1) {
            return Promise.resolve([{ id: 1, repoOwner: "o", repoName: "app", defaultBranch: "main" }]);
          }
          if (callIdx === 3) {
            return Promise.resolve([{ id: "plan-1", version: 1, planId: "2026-x" }]);
          }
          return Promise.resolve([]);
        },
        then(resolve: (val: unknown) => void) {
          if (callIdx === 2) {
            resolve([{ id: "req-1", projectId: 1, slug: "feat-x", status: "IN_REVIEW" }]);
            return;
          }
          resolve([]);
        },
      };
      return chain;
    },
    insert() {
      return {
        values(row: Record<string, unknown>) {
          insertValues.push(row);
          return {
            onConflictDoUpdate(opts: { set: Record<string, unknown> }) {
              upsertSets.push(opts.set);
              return Promise.resolve([]);
            },
          };
        },
      };
    },
    update() {
      return {
        set(vals: Record<string, unknown>) {
          updatedReqSets.push(vals);
          return { where: () => Promise.resolve() };
        },
      };
    },
  } as unknown as Parameters<typeof handlePullRequestWebhook>[0];

  const result = await handlePullRequestWebhook(mockDb, {
    action: "closed",
    repository: { name: "app", owner: { login: "o" } },
    pull_request: {
      number: 7,
      html_url: "https://github.com/o/app/pull/7",
      body: null,
      state: "closed",
      merged: true,
      merge_commit_sha: VALID_SHA,
      head: { ref: "feat/2026-x", sha: VALID_SHA },
    },
  });

  assert.match(result, /processed coding PR #7/);
  assert.equal(updatedReqSets[0]?.status, "DEPLOYING");
  assert.equal(insertValues[0]?.mergeCommitSha, VALID_SHA);
  assert.equal(upsertSets[0]?.mergeCommitSha, VALID_SHA);
});

test("merged coding PR (local) sets READY_FOR_LOCAL", async () => {
  setDeployModeResolverForTests(async () => "local");
  try {
    let selectCall = 0;
    const updatedReqSets: Array<Record<string, unknown>> = [];
    const mockDb = {
      select() {
        selectCall += 1;
        const callIdx = selectCall;
        const chain = {
          from: () => chain,
          where: () => chain,
          orderBy: () => chain,
          limit() {
            if (callIdx === 1) {
              return Promise.resolve([
                { id: 1, repoOwner: "o", repoName: "app", defaultBranch: "main" },
              ]);
            }
            if (callIdx === 3) {
              return Promise.resolve([{ id: "plan-1", planId: "2026-local" }]);
            }
            return Promise.resolve([]);
          },
          then(resolve: (val: unknown) => void) {
            if (callIdx === 2) {
              resolve([{ id: "req-1", projectId: 1, slug: "local", status: "CODING" }]);
              return;
            }
            resolve([]);
          },
        };
        return chain;
      },
      insert: () => ({
        values: () => ({
          onConflictDoUpdate: () => Promise.resolve([]),
        }),
      }),
      update: () => ({
        set: (vals: Record<string, unknown>) => {
          updatedReqSets.push(vals);
          return { where: () => Promise.resolve() };
        },
      }),
    } as unknown as Parameters<typeof handlePullRequestWebhook>[0];

    await handlePullRequestWebhook(mockDb, {
      action: "closed",
      repository: { name: "app", owner: { login: "o" } },
      pull_request: {
        number: 2,
        html_url: "https://x",
        body: null,
        state: "closed",
        merged: true,
        merge_commit_sha: VALID_SHA,
        head: { ref: "feat/2026-local", sha: VALID_SHA },
      },
    });
    assert.equal(updatedReqSets[0]?.status, "READY_FOR_LOCAL");
  } finally {
    setDeployModeResolverForTests(null);
  }
});

test("PR-number fallback matches project-scoped coding task", async () => {
  let fallbackSelect = 0;
  const updatedReqSets: Array<Record<string, unknown>> = [];
  let selectCall = 0;

  const mockDb = {
    select() {
      selectCall += 1;
      const callIdx = selectCall;
      let fromTable: unknown;
      const chain = {
        from(table: unknown) {
          fromTable = table;
          return chain;
        },
        where: () => chain,
        orderBy: () => chain,
        limit() {
          if (callIdx === 1) {
            return Promise.resolve([{ id: 1, repoOwner: "o", repoName: "app", defaultBranch: "main" }]);
          }
          if (fromTable === planRuns) {
            return Promise.resolve([{ id: "plan-1", planId: "p1" }]);
          }
          return Promise.resolve([]);
        },
        then(resolve: (val: unknown) => void) {
          if (callIdx === 2) {
            resolve([{ id: "req-1", projectId: 1, slug: "slug-a", status: "IN_REVIEW" }]);
            return;
          }
          if (fromTable === codingTasks) {
            fallbackSelect += 1;
            resolve([
              {
                id: "task-1",
                requirementId: "req-1",
                featureSlug: "slug-a",
                prNumber: 99,
                createdAt: new Date(),
              },
            ]);
            return;
          }
          resolve([]);
        },
      };
      return chain;
    },
    insert: () => ({
      values: () => ({
        onConflictDoUpdate: () => Promise.resolve([]),
      }),
    }),
    update: () => ({
      set: (vals: Record<string, unknown>) => {
        updatedReqSets.push(vals);
        return { where: () => Promise.resolve() };
      },
    }),
  } as unknown as Parameters<typeof handlePullRequestWebhook>[0];

  const result = await handlePullRequestWebhook(mockDb, {
    action: "synchronize",
    repository: { name: "app", owner: { login: "o" } },
    pull_request: {
      number: 99,
      html_url: "https://x",
      body: null,
      state: "open",
      merged: false,
      head: { ref: "random/branch", sha: "abc" },
    },
  });

  assert.equal(fallbackSelect, 1);
  assert.match(result, /processed coding PR #99/);
  assert.equal(updatedReqSets[0]?.status, "IN_REVIEW");
});

test("closed without merged flag fails coding PR and writes no SHA", async () => {
  const upsertSets: Array<Record<string, unknown>> = [];
  let selectCall = 0;
  const mockDb = {
    select() {
      selectCall += 1;
      const callIdx = selectCall;
      const chain = {
        from: () => chain,
        where: () => chain,
        orderBy: () => chain,
        limit() {
          if (callIdx === 3) {
            return Promise.resolve([{ id: "plan-1", planId: "20261129-offline-cli" }]);
          }
          return Promise.resolve(callIdx === 1 ? [{ id: 1, defaultBranch: "main" }] : []);
        },
        then(resolve: (val: unknown) => void) {
          if (callIdx === 2) {
            resolve([{ id: "req-1", projectId: 1, slug: "offline-cli", status: "IN_REVIEW" }]);
            return;
          }
          resolve([]);
        },
      };
      return chain;
    },
    insert: () => ({
      values: () => ({
        onConflictDoUpdate: (opts: { set: Record<string, unknown> }) => {
          upsertSets.push(opts.set);
          return Promise.resolve([]);
        },
      }),
    }),
    update: () => ({
      set: () => ({ where: () => Promise.resolve() }),
    }),
  } as unknown as Parameters<typeof handlePullRequestWebhook>[0];

  await handlePullRequestWebhook(mockDb, {
    action: "closed",
    repository: { name: "app", owner: { login: "o" } },
    pull_request: {
      number: 3,
      html_url: "https://x",
      body: "Implements docs/plans/20261129-offline-cli.md",
      state: "closed",
      merged: false,
      merged_at: "2026-01-01T00:00:00Z",
      merge_commit_sha: VALID_SHA,
      head: { ref: "feat/unrelated-branch", sha: VALID_SHA },
    },
  });

  assert.equal(upsertSets[0]?.mergeCommitSha, undefined);
  assert.equal(upsertSets[0]?.status, "FAILED");
});

test("plan synchronize preserves mergeCommitSha in upsert set", async () => {
  const upsertSets: Array<Record<string, unknown>> = [];
  let selectCall = 0;

  const mockDb = {
    select() {
      selectCall += 1;
      const callIdx = selectCall;
      const chain = {
        from: () => chain,
        where: () => chain,
        orderBy: () => chain,
        limit() {
          if (callIdx === 3) {
            return Promise.resolve([
              {
                id: "plan-1",
                version: 1,
                mergeCommitSha: "https://cursor.com/agents/abc",
              },
            ]);
          }
          return Promise.resolve(callIdx === 1 ? [{ id: 1, defaultBranch: "main" }] : []);
        },
        then(resolve: (val: unknown) => void) {
          if (callIdx === 2) {
            resolve([{ id: "req-1", projectId: 1, slug: "plan-slug", status: "AWAITING_PLAN_APPROVAL" }]);
            return;
          }
          resolve([]);
        },
      };
      return chain;
    },
    insert: () => ({
      values: () => ({
        onConflictDoUpdate: (opts: { set: Record<string, unknown> }) => {
          upsertSets.push(opts.set);
          return {
            returning: () => Promise.resolve([{ id: "plan-1" }]),
          };
        },
      }),
    }),
    update: () => ({
      set: () => ({ where: () => Promise.resolve() }),
    }),
  } as unknown as Parameters<typeof handlePullRequestWebhook>[0];

  await handlePullRequestWebhook(mockDb, {
    action: "synchronize",
    repository: { name: "app", owner: { login: "o" } },
    pull_request: {
      number: 1,
      html_url: "https://x",
      body: null,
      state: "open",
      merged: true,
      merge_commit_sha: VALID_SHA,
      head: { ref: "plan/plan-slug", sha: "abc" },
    },
  });

  assert.equal(upsertSets[0]?.mergeCommitSha, undefined);
});

test("plan merge seeds coding_tasks with null cursorTrackingUrl", async () => {
  const taskInserts: Array<Record<string, unknown>> = [];
  let selectCall = 0;

  const mockDb = {
    select() {
      selectCall += 1;
      const callIdx = selectCall;
      const chain = {
        from: () => chain,
        where: () => chain,
        orderBy: () => chain,
        limit() {
          if (callIdx === 3) {
            return Promise.resolve([
              {
                id: "plan-1",
                version: 1,
                mergeCommitSha: "https://cursor.com/agents/planner",
              },
            ]);
          }
          return Promise.resolve(callIdx === 1 ? [{ id: 1, defaultBranch: "main" }] : []);
        },
        then(resolve: (val: unknown) => void) {
          if (callIdx === 2) {
            resolve([{ id: "req-1", projectId: 1, slug: "plan-slug", status: "AWAITING_PLAN_APPROVAL" }]);
            return;
          }
          resolve([]);
        },
      };
      return chain;
    },
    insert: () => ({
      values: (row: Record<string, unknown>) => ({
        onConflictDoUpdate: () => ({
          returning: () => Promise.resolve([{ id: "plan-1" }]),
        }),
        onConflictDoNothing: () => {
          if ("featureSlug" in row) {
            taskInserts.push(row);
          }
          return Promise.resolve();
        },
      }),
    }),
    update: () => ({
      set: () => ({ where: () => Promise.resolve() }),
    }),
  } as unknown as Parameters<typeof handlePullRequestWebhook>[0];

  await handlePullRequestWebhook(mockDb, {
    action: "closed",
    repository: { name: "app", owner: { login: "o" } },
    pull_request: {
      number: 1,
      html_url: "https://x",
      body: null,
      state: "closed",
      merged: true,
      merge_commit_sha: VALID_SHA,
      head: { ref: "plan/plan-slug", sha: VALID_SHA },
    },
  });

  assert.equal(taskInserts[0]?.cursorTrackingUrl, null);
});

test("deployment_status tier-2 matches non-primary task by merge SHA", async () => {
  const inserted: Array<Record<string, unknown>> = [];
  let selectCall = 0;

  const mockDb = {
    select() {
      selectCall += 1;
      const callIdx = selectCall;
      let fromTable: unknown;
      const chain = {
        from(table: unknown) {
          fromTable = table;
          return chain;
        },
        where: () => chain,
        orderBy: () => chain,
        limit() {
          if (callIdx === 1) {
            return Promise.resolve([{ id: 1, repoOwner: "o", repoName: "app", defaultBranch: "main" }]);
          }
          if (callIdx === 3) {
            return Promise.resolve([{ id: "task-new", mergeCommitSha: "other" }]);
          }
          return Promise.resolve([]);
        },
        then(resolve: (val: unknown) => void) {
          if (callIdx === 2) {
            resolve([{ id: "req-1", projectId: 1, slug: "secondary", status: "DEPLOYING" }]);
            return;
          }
          if (fromTable === codingTasks && callIdx === 4) {
            resolve([
              {
                id: "task-old",
                requirementId: "req-1",
                mergeCommitSha: VALID_SHA,
                createdAt: new Date("2026-01-01"),
              },
            ]);
            return;
          }
          resolve([]);
        },
      };
      return chain;
    },
    insert: () => ({
      values: (row: Record<string, unknown>) => {
        inserted.push(row);
        return { onConflictDoUpdate: () => Promise.resolve() };
      },
    }),
    update: () => ({
      set: () => ({ where: () => Promise.resolve() }),
    }),
  } as unknown as Parameters<typeof handleDeploymentStatusWebhook>[0];

  const res = await handleDeploymentStatusWebhook(mockDb, {
    repository: { name: "app", owner: { login: "o" } },
    deployment: {
      id: 42,
      sha: VALID_SHA,
      environment: "Production",
      production_environment: true,
    },
    deployment_status: {
      state: "success",
      environment_url: "https://app.vercel.app",
    },
  });

  assert.match(res, /recorded production deployment 42 \(live\)/);
  assert.equal(inserted[0]?.codingTaskId, "task-old");
  assert.equal(inserted[0]?.commitSha, VALID_SHA);
});

test("deployment failure sets FAILED with bounded failure reason", async () => {
  const updated: Array<Record<string, unknown>> = [];
  let selectCall = 0;

  const mockDb = {
    select() {
      selectCall += 1;
      const callIdx = selectCall;
      const chain = {
        from: () => chain,
        where: () => chain,
        orderBy: () => chain,
        limit() {
          if (callIdx === 1) {
            return Promise.resolve([{ id: 1, defaultBranch: "main" }]);
          }
          if (callIdx === 3) {
            return Promise.resolve([{ id: "t1", mergeCommitSha: VALID_SHA }]);
          }
          return Promise.resolve([]);
        },
        then(resolve: (val: unknown) => void) {
          if (callIdx === 2) {
            resolve([{ id: "req-1", projectId: 1, slug: "x", status: "DEPLOYING" }]);
            return;
          }
          resolve([]);
        },
      };
      return chain;
    },
    insert: () => ({
      values: () => ({ onConflictDoUpdate: () => Promise.resolve() }),
    }),
    update: () => ({
      set: (vals: Record<string, unknown>) => {
        updated.push(vals);
        return { where: () => Promise.resolve() };
      },
    }),
  } as unknown as Parameters<typeof handleDeploymentStatusWebhook>[0];

  const longReason = "x".repeat(400);
  await handleDeploymentStatusWebhook(mockDb, {
    repository: { name: "app", owner: { login: "o" } },
    deployment: {
      id: 5,
      sha: VALID_SHA,
      environment: "production",
      production_environment: true,
    },
    deployment_status: { state: "failure", description: longReason },
  });

  assert.equal(updated[0]?.status, "FAILED");
  assert.ok(String(updated[0]?.failureReason).length <= 300);
});