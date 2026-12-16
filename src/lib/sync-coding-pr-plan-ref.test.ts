import assert from "node:assert/strict";
import test from "node:test";
import { POST } from "@/app/api/requirements/[id]/sync/route";
import { codingTasks, projects, requirements } from "@/db/schema";
import {
  setSyncGetDbForTests,
  setSyncGetRequirementDetailForTests,
  setSyncListRecentPullRequestsForTests,
  setSyncListReleasesForTests,
  setSyncListWorkflowRunsForTests,
  setSyncRequireAdminSessionForTests,
  setSyncSearchPullRequestsBySlugForTests,
} from "./sync-route-deps";

const REQ_ID = "550e8400-e29b-41d4-a716-446655440000";
const PLAN_ID = "20261216-045512-fixed-plan-contract-for-insta-automation";
const PLAN_SLUG = "fixed-plan-contract-for-insta-automation";

test("sync route marks coding task FAILED when PR lacks plan id reference", async () => {
  const insertRows: Array<Record<string, unknown>> = [];
  let requirementStatusWrite: string | undefined;

  const mockDb = {
    select() {
      let fromTable: unknown;
      const chain = {
        from(table: unknown) {
          fromTable = table;
          return chain;
        },
        where: () => chain,
        limit() {
          if (fromTable === requirements) {
            return Promise.resolve([
              {
                id: REQ_ID,
                projectId: 1,
                slug: PLAN_SLUG,
                status: "CODING",
                failureReason: null,
              },
            ]);
          }
          if (fromTable === projects) {
            return Promise.resolve([
              {
                id: 1,
                repoOwner: "o",
                repoName: "app",
                defaultBranch: "main",
              },
            ]);
          }
          if (fromTable === codingTasks) {
            return Promise.resolve([]);
          }
          return Promise.resolve([]);
        },
        then(resolve: (val: unknown) => void) {
          resolve([]);
        },
      };
      return chain;
    },
    insert() {
      return {
        values(row: Record<string, unknown>) {
          insertRows.push(row);
          return {
            onConflictDoUpdate: () => ({
              returning: () =>
                Promise.resolve([{ ...row, id: "task-1", updatedAt: new Date() }]),
            }),
            returning: () => Promise.resolve([{ ...row, id: "task-1" }]),
          };
        },
      };
    },
    update() {
      return {
        set(vals: Record<string, unknown>) {
          if (vals.status) {
            requirementStatusWrite = String(vals.status);
          }
          return { where: () => Promise.resolve() };
        },
      };
    },
  };

  setSyncRequireAdminSessionForTests(async () => ({
    sub: "admin",
    exp: Date.now() + 60_000,
  }));
  setSyncGetDbForTests(() => mockDb as never);
  setSyncGetRequirementDetailForTests((async () => ({
    id: REQ_ID,
    slug: PLAN_SLUG,
    status: "CODING",
    planRuns: [
      {
        id: "plan-1",
        planId: PLAN_ID,
        version: 1,
        planPath: `docs/plans/${PLAN_ID}.md`,
      },
    ],
    codingTasks: [],
    deployments: [],
    reviewRuns: [],
  })) as never);
  const badPr = {
    number: 12,
    html_url: "https://github.com/o/app/pull/12",
    body: `Plan: ${PLAN_ID}`,
    state: "open" as const,
    merged_at: null as string | null,
    merge_commit_sha: null as string | null,
    head: { ref: `feature/${PLAN_SLUG}` },
  };
  setSyncSearchPullRequestsBySlugForTests(async () => [badPr as never]);
  setSyncListRecentPullRequestsForTests(async () => []);
  setSyncListWorkflowRunsForTests(async () => []);
  setSyncListReleasesForTests(async () => []);

  try {
    const res = await POST(new Request("http://localhost"), {
      params: Promise.resolve({ id: REQ_ID }),
    });
    assert.equal(res.status, 200);
    const failedRow = insertRows.find((r) => r.status === "FAILED");
    assert.ok(failedRow);
    assert.match(String(failedRow!.failureReason), /does not contain plan id/);
    assert.notEqual(requirementStatusWrite, "IN_REVIEW");
  } finally {
    setSyncRequireAdminSessionForTests(null);
    setSyncGetDbForTests(null);
    setSyncGetRequirementDetailForTests(null);
    setSyncSearchPullRequestsBySlugForTests(null);
    setSyncListRecentPullRequestsForTests(null);
    setSyncListWorkflowRunsForTests(null);
    setSyncListReleasesForTests(null);
  }
});