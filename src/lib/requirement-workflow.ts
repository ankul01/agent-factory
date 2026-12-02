import type { CodingTaskRow, PlanRunRow, RequirementRow } from "@/db/schema";

export function resolveWorkflowRunIdForDiagnostics(
  requirement: RequirementRow,
  latestPlan: PlanRunRow | null | undefined,
  primaryTask: CodingTaskRow | null | undefined,
): string | null {
  if (requirement.status !== "FAILED") {
    return null;
  }

  if (latestPlan?.status === "FAILED" && latestPlan.ghRunId) {
    return latestPlan.ghRunId;
  }
  if (primaryTask?.status === "FAILED" && primaryTask.ghRunId) {
    return primaryTask.ghRunId;
  }
  if (latestPlan?.ghRunId) {
    return latestPlan.ghRunId;
  }
  if (primaryTask?.ghRunId) {
    return primaryTask.ghRunId;
  }
  return null;
}

export function isActiveRequirementStatus(status: string): boolean {
  return ["PLANNING", "CODING", "DEPLOYING", "IN_REVIEW"].includes(status);
}

export function mapDispatchError(
  status: number,
  bodyText: string,
): { status: number; error: string } {
  if (status === 401) {
    return { status: 401, error: "GitHub rejected the dispatch token (401)." };
  }
  if (status === 403) {
    return { status: 403, error: "GitHub denied workflow dispatch permission (403)." };
  }
  if (status === 404) {
    return {
      status: 404,
      error: "Planner workflow was not found in the target repository (404).",
    };
  }
  if (status === 422) {
    return { status: 422, error: "GitHub rejected workflow_dispatch inputs (422)." };
  }
  return {
    status: 502,
    error: `GitHub dispatch failed (${status}): ${bodyText.slice(0, 300)}`,
  };
}

export function buildDispatchInputs(
  promptText: string,
  slug: string,
  model?: string | null,
): Record<string, string> {
  return {
    requirement: promptText,
    slug,
    ...(model && model.trim() !== "" ? { model: model.trim() } : {}),
  };
}