import assert from "node:assert/strict";
import test from "node:test";
import {
  codingTasks,
  deployments,
  planRuns,
  projects,
  requirements,
} from "@/db/schema";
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
            return Promise.resolve([{ id: "plan-1", planId: null }]);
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

function makePrFallbackDb(opts: {
  action: string;
  prNumber: number;
  reqs: Array<{ id: string; projectId: number; slug: string; status: string }>;
  fallbackTasks: Array<Record<string, unknown>>;
  merged?: boolean;
  state?: string;
  headRef?: string;
}) {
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
            return Promise.resolve([{ id: "plan-1", planId: null }]);
          }
          return Promise.resolve([]);
        },
        then(resolve: (val: unknown) => void) {
          if (callIdx === 2) {
            resolve(opts.reqs);
            return;
          }
          if (fromTable === codingTasks) {
            fallbackSelect += 1;
            resolve(opts.fallbackTasks);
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

  const payload = {
    action: opts.action,
    repository: { name: "app", owner: { login: "o" } },
    pull_request: {
      number: opts.prNumber,
      html_url: "https://x",
      body: null,
      state: opts.state ?? "open",
      merged: opts.merged ?? false,
      merge_commit_sha: opts.merged ? VALID_SHA : undefined,
      head: { ref: opts.headRef ?? "random/branch", sha: "abc" },
    },
  };

  return { mockDb, payload, getFallbackSelect: () => fallbackSelect, updatedReqSets };
}

test("PR-number fallback on closed merged moves requirement to DEPLOYING", async () => {
  const { mockDb, payload, getFallbackSelect, updatedReqSets } = makePrFallbackDb({
    action: "closed",
    prNumber: 42,
    merged: true,
    state: "closed",
    reqs: [{ id: "req-1", projectId: 1, slug: "slug-a", status: "IN_REVIEW" }],
    fallbackTasks: [
      {
        id: "task-1",
        requirementId: "req-1",
        featureSlug: "slug-a",
        prNumber: 42,
        createdAt: new Date(),
      },
    ],
  });

  const result = await handlePullRequestWebhook(mockDb, payload);
  assert.equal(getFallbackSelect(), 1);
  assert.match(result, /processed coding PR #42/);
  assert.equal(updatedReqSets[0]?.status, "DEPLOYING");
});

test("PR-number fallback on reopened keeps requirement IN_REVIEW", async () => {
  const { mockDb, payload, getFallbackSelect, updatedReqSets } = makePrFallbackDb({
    action: "reopened",
    prNumber: 55,
    reqs: [{ id: "req-1", projectId: 1, slug: "slug-b", status: "CODING" }],
    fallbackTasks: [
      {
        id: "task-1",
        requirementId: "req-1",
        featureSlug: "slug-b",
        prNumber: 55,
        createdAt: new Date(),
      },
    ],
  });

  await handlePullRequestWebhook(mockDb, payload);
  assert.equal(getFallbackSelect(), 1);
  assert.equal(updatedReqSets[0]?.status, "IN_REVIEW");
});

test("PR-number fallback ignores tasks from other projects", async () => {
  const { mockDb, payload, getFallbackSelect } = makePrFallbackDb({
    action: "synchronize",
    prNumber: 77,
    reqs: [{ id: "req-1", projectId: 1, slug: "here", status: "IN_REVIEW" }],
    fallbackTasks: [
      {
        id: "task-foreign",
        requirementId: "req-other-project",
        featureSlug: "other",
        prNumber: 77,
        createdAt: new Date(),
      },
    ],
  });

  const result = await handlePullRequestWebhook(mockDb, payload);
  assert.equal(getFallbackSelect(), 1);
  assert.equal(result, "ignored: no matching requirement for PR #77");
});

test("opened action does not run PR-number fallback query", async () => {
  let fallbackSelect = 0;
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
            resolve([{ id: "req-1", projectId: 1, slug: "x", status: "CODING" }]);
            return;
          }
          if (fromTable === codingTasks) {
            fallbackSelect += 1;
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
      set: () => ({ where: () => Promise.resolve() }),
    }),
  } as unknown as Parameters<typeof handlePullRequestWebhook>[0];

  const result = await handlePullRequestWebhook(mockDb, {
    action: "opened",
    repository: { name: "app", owner: { login: "o" } },
    pull_request: {
      number: 12,
      html_url: "https://x",
      body: null,
      state: "open",
      merged: false,
      head: { ref: "feat/unrelated", sha: "abc" },
    },
  });

  assert.equal(fallbackSelect, 0);
  assert.equal(result, "ignored: no matching requirement for PR #12");
});

test("merged coding PR with invalid merge_commit_sha omits SHA from upsert set", async () => {
  const upsertSets: Array<Record<string, unknown>> = [];
  const insertValues: Array<Record<string, unknown>> = [];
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
            return Promise.resolve([{ id: 1, repoOwner: "o", repoName: "app", defaultBranch: "main" }]);
          }
          if (callIdx === 3) {
            return Promise.resolve([{ id: "plan-1", planId: "2026-badsha" }]);
          }
          return Promise.resolve([]);
        },
        then(resolve: (val: unknown) => void) {
          if (callIdx === 2) {
            resolve([{ id: "req-1", projectId: 1, slug: "badsha", status: "IN_REVIEW" }]);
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
    update: () => ({
      set: () => ({ where: () => Promise.resolve() }),
    }),
  } as unknown as Parameters<typeof handlePullRequestWebhook>[0];

  await handlePullRequestWebhook(mockDb, {
    action: "closed",
    repository: { name: "app", owner: { login: "o" } },
    pull_request: {
      number: 8,
      html_url: "https://x",
      body: null,
      state: "closed",
      merged: true,
      merge_commit_sha: null,
      head: { ref: "feat/2026-badsha", sha: "abc" },
    },
  });

  assert.equal(upsertSets[0]?.mergeCommitSha, undefined);
  assert.equal(insertValues[0]?.mergeCommitSha, null);
});

type StatefulReq = { id: string; projectId: number; slug: string; status: string };
type StatefulTask = {
  id: string;
  requirementId: string;
  featureSlug: string;
  mergeCommitSha: string | null;
  createdAt: Date;
};

function createStatefulDeploymentDb(state: {
  req: StatefulReq;
  task: StatefulTask;
  plan?: { id: string; planId: string; version?: number };
}) {
  const deploymentStore: Array<Record<string, unknown>> = [];

  const db = {
    select() {
      let fromTable: unknown;
      const chain = {
        from(table: unknown) {
          fromTable = table;
          return chain;
        },
        where: () => chain,
        orderBy: () => chain,
        limit() {
          if (fromTable === projects) {
            return Promise.resolve([{ id: 1, repoOwner: "o", repoName: "app", defaultBranch: "main" }]);
          }
          if (fromTable === planRuns) {
            return Promise.resolve(state.plan ? [state.plan] : []);
          }
          if (fromTable === deployments) {
            const row = deploymentStore.find(
              (d) => d.requirementId === state.req.id && d.ghRunId === "gh-deploy-100",
            );
            return Promise.resolve(row ? [row] : []);
          }
          if (fromTable === codingTasks) {
            return Promise.resolve([{ ...state.task }]);
          }
          return Promise.resolve([]);
        },
        then(resolve: (val: unknown) => void) {
          if (fromTable === requirements) {
            resolve([{ ...state.req }]);
            return;
          }
          if (fromTable === codingTasks) {
            resolve([{ ...state.task }]);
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
          if (typeof row.ghRunId === "string") {
            const existingIdx = deploymentStore.findIndex(
              (d) => d.requirementId === row.requirementId && d.ghRunId === row.ghRunId,
            );
            if (existingIdx >= 0) {
              deploymentStore[existingIdx] = { ...deploymentStore[existingIdx], ...row };
            } else {
              deploymentStore.push({ ...row });
            }
            return {
              onConflictDoUpdate: ({ set }: { set: Record<string, unknown> }) => {
                const idx = deploymentStore.findIndex(
                  (d) => d.requirementId === row.requirementId && d.ghRunId === row.ghRunId,
                );
                if (idx >= 0) {
                  deploymentStore[idx] = { ...deploymentStore[idx], ...set };
                }
                return Promise.resolve();
              },
            };
          }
          return {
            onConflictDoUpdate: ({ set }: { set: Record<string, unknown> }) => {
              if (typeof set.mergeCommitSha === "string") {
                state.task.mergeCommitSha = set.mergeCommitSha;
              }
              return Promise.resolve([]);
            },
            onConflictDoNothing: () => Promise.resolve(),
          };
        },
      };
    },
    update() {
      return {
        set(vals: Record<string, unknown>) {
          return {
            where() {
              if (typeof vals.status === "string") {
                state.req.status = vals.status;
              }
              return Promise.resolve();
            },
          };
        },
      };
    },
  } as unknown as Parameters<typeof handlePullRequestWebhook>[0];

  return { db, deploymentStore, req: state.req, task: state.task };
}

test("merge then deployment in_progress then success reaches DEPLOYED", async () => {
  const req: StatefulReq = { id: "req-1", projectId: 1, slug: "seq", status: "IN_REVIEW" };
  const task: StatefulTask = {
    id: "task-1",
    requirementId: "req-1",
    featureSlug: "seq",
    mergeCommitSha: null,
    createdAt: new Date(),
  };
  const { db, req: liveReq } = createStatefulDeploymentDb({
    req,
    task,
    plan: { id: "plan-1", planId: "2026-seq", version: 1 },
  });

  await handlePullRequestWebhook(db, {
    action: "closed",
    repository: { name: "app", owner: { login: "o" } },
    pull_request: {
      number: 10,
      html_url: "https://x",
      body: null,
      state: "closed",
      merged: true,
      merge_commit_sha: VALID_SHA,
      head: { ref: "feat/2026-seq", sha: VALID_SHA },
    },
  });
  assert.equal(liveReq.status, "DEPLOYING");
  assert.equal(task.mergeCommitSha, VALID_SHA);

  const inProgressRes = await handleDeploymentStatusWebhook(db, {
    repository: { name: "app", owner: { login: "o" } },
    deployment: {
      id: 100,
      sha: VALID_SHA,
      environment: "Production",
      production_environment: true,
    },
    deployment_status: { state: "in_progress" },
  });
  assert.match(inProgressRes, /recorded production deployment 100 \(deploying\)/);
  assert.equal(liveReq.status, "DEPLOYING");

  const successRes = await handleDeploymentStatusWebhook(db, {
    repository: { name: "app", owner: { login: "o" } },
    deployment: {
      id: 100,
      sha: VALID_SHA,
      environment: "Production",
      production_environment: true,
    },
    deployment_status: {
      state: "success",
      environment_url: "https://app.vercel.app",
    },
  });
  assert.match(successRes, /recorded production deployment 100 \(live\)/);
  assert.equal(liveReq.status, "DEPLOYED");
});

test("stale in_progress after live deployment is ignored", async () => {
  const req: StatefulReq = { id: "req-1", projectId: 1, slug: "one", status: "DEPLOYED" };
  const task: StatefulTask = {
    id: "task-1",
    requirementId: "req-1",
    featureSlug: "one",
    mergeCommitSha: VALID_SHA,
    createdAt: new Date(),
  };
  const { db, deploymentStore } = createStatefulDeploymentDb({ req, task });
  deploymentStore.push({
    requirementId: "req-1",
    ghRunId: "gh-deploy-100",
    deployStatus: "live",
  });

  const storeSizeBefore = deploymentStore.length;

  const res = await handleDeploymentStatusWebhook(db, {
    repository: { name: "app", owner: { login: "o" } },
    deployment: {
      id: 100,
      sha: VALID_SHA,
      environment: "Production",
      production_environment: true,
    },
    deployment_status: { state: "in_progress" },
  });
  assert.equal(res, "ignored: stale deployment_status in_progress for deployment 100");
  assert.equal(deploymentStore.length, storeSizeBefore);
});

test("deployment success before merged PR leaves requirement DEPLOYED after merge", async () => {
  const req: StatefulReq = { id: "req-1", projectId: 1, slug: "early", status: "IN_REVIEW" };
  const task: StatefulTask = {
    id: "task-1",
    requirementId: "req-1",
    featureSlug: "early",
    mergeCommitSha: null,
    createdAt: new Date(),
  };
  const { db, req: liveReq } = createStatefulDeploymentDb({
    req,
    task,
    plan: { id: "plan-1", planId: "2026-early", version: 1 },
  });

  const deployFirst = await handleDeploymentStatusWebhook(db, {
    repository: { name: "app", owner: { login: "o" } },
    deployment: {
      id: 200,
      sha: VALID_SHA,
      environment: "production",
      production_environment: true,
    },
    deployment_status: {
      state: "success",
      environment_url: "https://app.vercel.app",
    },
  });
  assert.match(deployFirst, /recorded production deployment 200 \(live\)/);
  assert.equal(liveReq.status, "DEPLOYED");

  await handlePullRequestWebhook(db, {
    action: "closed",
    repository: { name: "app", owner: { login: "o" } },
    pull_request: {
      number: 5,
      html_url: "https://x",
      body: null,
      state: "closed",
      merged: true,
      merge_commit_sha: VALID_SHA,
      head: { ref: "feat/2026-early", sha: VALID_SHA },
    },
  });
  assert.equal(liveReq.status, "DEPLOYED");
});

test("older deployment failure after DEPLOYED does not regress requirement", async () => {
  const req: StatefulReq = { id: "req-1", projectId: 1, slug: "done", status: "DEPLOYED" };
  const task: StatefulTask = {
    id: "task-1",
    requirementId: "req-1",
    featureSlug: "done",
    mergeCommitSha: VALID_SHA,
    createdAt: new Date(),
  };
  const { db, req: liveReq } = createStatefulDeploymentDb({ req, task });

  await handleDeploymentStatusWebhook(db, {
    repository: { name: "app", owner: { login: "o" } },
    deployment: {
      id: 301,
      sha: VALID_SHA,
      environment: "Production",
      production_environment: true,
    },
    deployment_status: { state: "failure", description: "Older deploy failed" },
  });
  assert.equal(liveReq.status, "DEPLOYED");
});

const PLAN_CONTRACT_ID =
  "20261216-045512-fixed-plan-contract-for-insta-automation";
const PLAN_CONTRACT_SLUG = "fixed-plan-contract-for-insta-automation";

function makeCodingPlanRefDb(opts: {
  existingStatus?: string;
  headRef?: string;
  prBody?: string | null;
}) {
  const insertValues: Array<Record<string, unknown>> = [];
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
            return Promise.resolve([
              { id: 1, repoOwner: "o", repoName: "app", defaultBranch: "main" },
            ]);
          }
          if (fromTable === planRuns) {
            return Promise.resolve([
              { id: "plan-1", version: 1, planId: PLAN_CONTRACT_ID },
            ]);
          }
          if (fromTable === codingTasks && opts.existingStatus) {
            return Promise.resolve([
              {
                id: "task-1",
                requirementId: "req-1",
                featureSlug: PLAN_CONTRACT_SLUG,
                status: opts.existingStatus,
                failureReason: "prior",
              },
            ]);
          }
          if (fromTable === codingTasks) {
            return Promise.resolve([]);
          }
          return Promise.resolve([]);
        },
        then(resolve: (val: unknown) => void) {
          if (callIdx === 2) {
            resolve([
              {
                id: "req-1",
                projectId: 1,
                slug: PLAN_CONTRACT_SLUG,
                status: "CODING",
              },
            ]);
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
            onConflictDoUpdate: () => Promise.resolve([]),
            onConflictDoNothing: () => Promise.resolve([]),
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

  const payload = {
    action: "opened" as const,
    repository: { name: "app", owner: { login: "o" } },
    pull_request: {
      number: 88,
      html_url: "https://github.com/o/app/pull/88",
      body: opts.prBody ?? null,
      state: "open",
      merged: false,
      head: {
        ref: opts.headRef ?? `feature/${PLAN_CONTRACT_SLUG}`,
        sha: VALID_SHA,
      },
    },
  };

  return { mockDb, payload, insertValues, updatedReqSets };
}

test("coding PR without plan id reference marks task FAILED and skips IN_REVIEW", async () => {
  const { mockDb, payload, insertValues, updatedReqSets } = makeCodingPlanRefDb({
    prBody: `Plan: ${PLAN_CONTRACT_ID}`,
  });

  const result = await handlePullRequestWebhook(mockDb, payload);
  assert.match(result, /missing plan id reference/);
  assert.equal(insertValues[0]?.status, "FAILED");
  assert.match(String(insertValues[0]?.failureReason), /does not contain plan id/);
  assert.equal(updatedReqSets.length, 0);
});

test("coding PR plan id failure does not overwrite MERGED task", async () => {
  const { mockDb, payload, insertValues } = makeCodingPlanRefDb({
    existingStatus: "MERGED",
    prBody: null,
  });

  await handlePullRequestWebhook(mockDb, payload);
  assert.equal(insertValues.length, 0);
});

test("coding PR plan id failure does not overwrite COMPLETED task", async () => {
  const { mockDb, payload, insertValues } = makeCodingPlanRefDb({
    existingStatus: "COMPLETED",
    prBody: null,
  });

  await handlePullRequestWebhook(mockDb, payload);
  assert.equal(insertValues.length, 0);
});