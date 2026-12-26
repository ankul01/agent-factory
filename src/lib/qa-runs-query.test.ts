import assert from "node:assert/strict";
import test from "node:test";
import { getRequirementDetail, setRequirementDetailGetDbForTests } from "@/db";
import {
  codingTasks,
  deployments,
  planRuns,
  projects,
  qaRuns,
  requirements,
  reviewRuns,
} from "@/db/schema";
import {
  isUndefinedTableError,
  loadQaRunsForCodingTaskIds,
  resetQaRunsTableMissingWarningForTests,
} from "./qa-runs-query";

const TASK_ID = "22222222-2222-4222-8222-222222222222";
const REQ_ID = "11111111-1111-4111-8111-111111111111";

function missingTableError(nested = false): unknown {
  if (nested) {
    return { cause: { code: "42P01" } };
  }
  return { code: "42P01" };
}

function qaSelectDb(orderByImpl: () => Promise<unknown>) {
  return {
    select: () => ({
      from: () => ({
        where: () => ({
          orderBy: orderByImpl,
        }),
      }),
    }),
  };
}

test("isUndefinedTableError is true only for SQLSTATE 42P01 on error or cause", () => {
  assert.equal(isUndefinedTableError({ code: "42P01" }), true);
  assert.equal(isUndefinedTableError({ cause: { code: "42P01" } }), true);
  assert.equal(isUndefinedTableError({ cause: { cause: { code: "42P01" } } }), true);
  assert.equal(isUndefinedTableError({ code: "23505" }), false);
  assert.equal(isUndefinedTableError(new Error("connection refused")), false);
  assert.equal(isUndefinedTableError(null), false);
});

test("loadQaRunsForCodingTaskIds returns [] and warns once on 42P01", async () => {
  resetQaRunsTableMissingWarningForTests();
  const warnings: unknown[] = [];
  const originalWarn = console.warn;
  console.warn = (...args: unknown[]) => {
    warnings.push(args.join(" "));
  };
  const db = qaSelectDb(async () => {
    throw missingTableError();
  });
  try {
    const first = await loadQaRunsForCodingTaskIds([TASK_ID], db as never);
    const second = await loadQaRunsForCodingTaskIds([TASK_ID], db as never);
    assert.deepEqual(first, []);
    assert.deepEqual(second, []);
    assert.equal(warnings.length, 1);
    assert.match(String(warnings[0]), /qa_runs/);
    assert.match(String(warnings[0]), /npm run db:push/);
  } finally {
    console.warn = originalWarn;
    resetQaRunsTableMissingWarningForTests();
  }
});

test("loadQaRunsForCodingTaskIds returns [] for empty task ids without querying", async () => {
  const db = {
    select: () => {
      throw new Error("must not query when taskIds is empty");
    },
  };
  const rows = await loadQaRunsForCodingTaskIds([], db as never);
  assert.deepEqual(rows, []);
});

test("loadQaRunsForCodingTaskIds rethrows non-42P01 errors", async () => {
  const db = qaSelectDb(async () => {
    throw { code: "57014", message: "timeout" };
  });
  await assert.rejects(
    () => loadQaRunsForCodingTaskIds([TASK_ID], db as never),
    (err: unknown) => {
      assert.equal((err as { code?: string }).code, "57014");
      return true;
    },
  );
});

test("loadQaRunsForCodingTaskIds treats nested cause 42P01 as missing table", async () => {
  resetQaRunsTableMissingWarningForTests();
  const db = qaSelectDb(async () => {
    throw missingTableError(true);
  });
  try {
    const rows = await loadQaRunsForCodingTaskIds([TASK_ID], db as never);
    assert.deepEqual(rows, []);
  } finally {
    resetQaRunsTableMissingWarningForTests();
  }
});

function detailDb(qaError: unknown) {
  const req = {
    id: REQ_ID,
    projectId: 1,
    title: "Add QA",
    slug: "add-qa",
    promptText: "add qa",
    status: "IN_REVIEW",
    failureReason: null,
    createdAt: new Date("2026-01-01T00:00:00Z"),
    updatedAt: new Date("2026-01-01T00:00:00Z"),
  };
  const project = { id: 1, name: "demo", repoOwner: "acme", repoName: "demo", defaultBranch: "main" };
  const plan = { id: "plan-1", requirementId: REQ_ID, version: 1, status: "APPROVED" };
  const task = { id: TASK_ID, requirementId: REQ_ID, featureSlug: "add-qa", status: "OPEN" };
  const review = { id: "review-1", codingTaskId: TASK_ID, verdict: "APPROVED" };
  const deploy = { id: "deploy-1", requirementId: REQ_ID, ghRunId: "9", deployStatus: "live" };

  return {
    select: () => ({
      from: (table: unknown) => {
        const rowsFor = (): unknown[] => {
          if (table === requirements) return [req];
          if (table === projects) return [project];
          if (table === planRuns) return [plan];
          if (table === codingTasks) return [task];
          if (table === reviewRuns) return [review];
          if (table === deployments) return [deploy];
          if (table === qaRuns) {
            throw qaError;
          }
          return [];
        };
        const finish = async () => rowsFor();
        const afterWhere = {
          limit: finish,
          orderBy: finish,
          then: (resolve: (value: unknown) => void, reject: (reason: unknown) => void) =>
            finish().then(resolve, reject),
        };
        return {
          where: () => afterWhere,
          orderBy: () => ({ limit: finish }),
          limit: finish,
        };
      },
    }),
  };
}

test("getRequirementDetail returns empty qaRuns on 42P01 and keeps sibling rows", async () => {
  resetQaRunsTableMissingWarningForTests();
  setRequirementDetailGetDbForTests(() => detailDb({ code: "42P01" }) as never);
  try {
    const detail = await getRequirementDetail(REQ_ID);
    assert.ok(detail);
    assert.equal(detail.id, REQ_ID);
    assert.equal(detail.qaRuns.length, 0);
    assert.equal(detail.planRuns.length, 1);
    assert.equal(detail.codingTasks.length, 1);
    assert.equal(detail.reviewRuns.length, 1);
    assert.equal(detail.deployments.length, 1);
  } finally {
    setRequirementDetailGetDbForTests(null);
    resetQaRunsTableMissingWarningForTests();
  }
});
