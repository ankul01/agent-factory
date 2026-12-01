import assert from "node:assert/strict";
import test from "node:test";
import type { CodingTaskRow, PlanRunRow, RequirementRow } from "@/db/schema";
import {
  isActiveRequirementStatus,
  resolveWorkflowRunIdForDiagnostics,
} from "./requirement-workflow";

function requirement(overrides: Partial<RequirementRow> = {}): RequirementRow {
  return {
    id: "00000000-0000-4000-8000-000000000001",
    projectId: 1,
    title: "t",
    slug: "slug",
    promptText: "prompt",
    status: "FAILED",
    failureReason: "x",
    createdAt: new Date(),
    updatedAt: new Date(),
    ...overrides,
  };
}

function plan(overrides: Partial<PlanRunRow> = {}): PlanRunRow {
  return {
    id: "00000000-0000-4000-8000-000000000002",
    requirementId: "00000000-0000-4000-8000-000000000001",
    version: 1,
    planId: null,
    planPath: null,
    branchName: null,
    ghRunId: "12345",
    ghRunUrl: null,
    prNumber: null,
    prUrl: null,
    mergeCommitSha: null,
    openQuestionsCount: 0,
    modelUsed: null,
    status: "FAILED",
    failureReason: null,
    createdAt: new Date(),
    updatedAt: new Date(),
    ...overrides,
  };
}

function task(overrides: Partial<CodingTaskRow> = {}): CodingTaskRow {
  return {
    id: "00000000-0000-4000-8000-000000000003",
    requirementId: "00000000-0000-4000-8000-000000000001",
    planRunId: null,
    featureSlug: "slug",
    branchName: null,
    ghRunId: "67890",
    ghRunUrl: null,
    cursorAgentId: null,
    cursorRunId: null,
    cursorTrackingUrl: null,
    prNumber: null,
    prUrl: null,
    mergeCommitSha: null,
    status: "FAILED",
    failureReason: null,
    createdAt: new Date(),
    updatedAt: new Date(),
    ...overrides,
  };
}

test("resolveWorkflowRunId prefers failed plan run", () => {
  const runId = resolveWorkflowRunIdForDiagnostics(
    requirement(),
    plan({ ghRunId: "111" }),
    task({ ghRunId: "222" }),
  );
  assert.equal(runId, "111");
});

test("resolveWorkflowRunId falls back to failed coding task", () => {
  const runId = resolveWorkflowRunIdForDiagnostics(
    requirement(),
    plan({ status: "APPROVED", ghRunId: null }),
    task({ ghRunId: "222" }),
  );
  assert.equal(runId, "222");
});

test("resolveWorkflowRunId returns null when not failed", () => {
  const runId = resolveWorkflowRunIdForDiagnostics(
    requirement({ status: "PLANNING" }),
    plan(),
    task(),
  );
  assert.equal(runId, null);
});

test("isActiveRequirementStatus identifies running states", () => {
  assert.equal(isActiveRequirementStatus("PLANNING"), true);
  assert.equal(isActiveRequirementStatus("DEPLOYED"), false);
});