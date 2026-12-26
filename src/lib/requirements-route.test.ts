import assert from "node:assert/strict";
import test from "node:test";
import { GET as getRequirement } from "@/app/api/requirements/[id]/route";
import { GET as getRequirements } from "@/app/api/requirements/route";
import { setRequirementDetailGetDbForTests } from "@/db";
import {
  codingTasks,
  deployments,
  planRuns,
  projects,
  qaRuns,
  requirements,
  reviewRuns,
} from "@/db/schema";
import { resetQaRunsTableMissingWarningForTests } from "./qa-runs-query";
import {
  setRequireAdminSessionForTests,
  setRequirementsGetDbForTests,
  setResolveDeployModeForTests,
} from "./requirements-route-deps";

const REQ_ID = "11111111-1111-4111-8111-111111111111";
const TASK_ID = "22222222-2222-4222-8222-222222222222";

function listDb() {
  const req = {
    id: REQ_ID,
    projectId: 1,
    title: "Add QA",
    slug: "add-qa",
    promptText: "add qa",
    status: "IN_REVIEW",
    createdAt: new Date("2026-01-01T00:00:00Z"),
    updatedAt: new Date("2026-01-01T00:00:00Z"),
  };
  const project = {
    id: 1,
    name: "demo",
    repoOwner: "acme",
    repoName: "demo",
    defaultBranch: "main",
  };
  const plan = { id: "plan-1", requirementId: REQ_ID, version: 1, status: "APPROVED" };
  const task = { id: TASK_ID, requirementId: REQ_ID, featureSlug: "add-qa", status: "OPEN" };
  const review = { id: "review-1", codingTaskId: TASK_ID, verdict: "APPROVED" };
  const deploy = { id: "deploy-1", requirementId: REQ_ID, ghRunId: "9" };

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
            throw { code: "42P01" };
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
          orderBy: () => ({ limit: finish, then: afterWhere.then }),
          limit: finish,
        };
      },
    }),
  };
}

function detailDb() {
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
  const deploy = { id: "deploy-1", requirementId: REQ_ID, ghRunId: "9" };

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
            throw { code: "42P01" };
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

test("unauthenticated GET /api/requirements and GET /api/requirements/[id] return 401", async () => {
  setRequireAdminSessionForTests(async () => null);
  try {
    const list = await getRequirements(new Request("http://localhost/api/requirements"));
    assert.equal(list.status, 401);
    const detail = await getRequirement(new Request(`http://localhost/api/requirements/${REQ_ID}`), {
      params: Promise.resolve({ id: REQ_ID }),
    });
    assert.equal(detail.status, 401);
  } finally {
    setRequireAdminSessionForTests(null);
  }
});

test("GET /api/requirements and GET /api/requirements/[id] return empty QA on 42P01", async () => {
  resetQaRunsTableMissingWarningForTests();
  setRequireAdminSessionForTests(async () => ({ sub: "admin", exp: Date.now() + 60_000 }));
  setRequirementsGetDbForTests(() => listDb() as never);
  setResolveDeployModeForTests(async () => "local");
  setRequirementDetailGetDbForTests(() => detailDb() as never);
  try {
    const listRes = await getRequirements(new Request("http://localhost/api/requirements"));
    assert.equal(listRes.status, 200);
    const listBody = (await listRes.json()) as {
      requirements: Array<{ latestQaRun: unknown }>;
    };
    assert.equal(listBody.requirements.length, 1);
    assert.equal(listBody.requirements[0].latestQaRun, null);

    const detailRes = await getRequirement(
      new Request(`http://localhost/api/requirements/${REQ_ID}`),
      { params: Promise.resolve({ id: REQ_ID }) },
    );
    assert.equal(detailRes.status, 200);
    const detailBody = (await detailRes.json()) as { requirement: { qaRuns: unknown[] } };
    assert.deepEqual(detailBody.requirement.qaRuns, []);
  } finally {
    setRequireAdminSessionForTests(null);
    setRequirementsGetDbForTests(null);
    setResolveDeployModeForTests(null);
    setRequirementDetailGetDbForTests(null);
    resetQaRunsTableMissingWarningForTests();
  }
});
