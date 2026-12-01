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