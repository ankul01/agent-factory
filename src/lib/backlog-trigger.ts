import { and, eq } from "drizzle-orm";
import type { getDb } from "@/db";
import { planRuns, projects, requirements } from "@/db/schema";
import { dispatchPlannerWorkflow } from "@/lib/github";
import { stripBacklogPriorityPrefix } from "@/lib/backlog-priority";
import { mapDispatchError } from "@/lib/requirement-workflow";

export type BacklogTriggerError =
  | { kind: "not_found" }
  | { kind: "project_not_found" }
  | { kind: "conflict" }
  | { kind: "dispatch"; status: number; error: string; failureReason: string };

export type BacklogTriggerSuccess = {
  kind: "success";
  requirement: typeof requirements.$inferSelect;
  planRun: typeof planRuns.$inferSelect;
  project: typeof projects.$inferSelect;
};

type Db = ReturnType<typeof getDb>;

export async function triggerBacklogRequirement(
  db: Db,
  requirementId: string,
  model?: string | null,
): Promise<BacklogTriggerSuccess | BacklogTriggerError> {
  const [req] = await db
    .select()
    .from(requirements)
    .where(eq(requirements.id, requirementId))
    .limit(1);

  if (!req) {
    return { kind: "not_found" };
  }

  if (req.status !== "BACKLOG") {
    return { kind: "conflict" };
  }

  const [project] = await db
    .select()
    .from(projects)
    .where(eq(projects.id, req.projectId))
    .limit(1);

  if (!project) {
    return { kind: "project_not_found" };
  }

  const [updatedReq] = await db
    .update(requirements)
    .set({
      status: "PLANNING",
      failureReason: null,
      updatedAt: new Date(),
    })
    .where(and(eq(requirements.id, requirementId), eq(requirements.status, "BACKLOG")))
    .returning();

  if (!updatedReq) {
    return { kind: "conflict" };
  }

  const [createdPlan] = await db
    .insert(planRuns)
    .values({
      requirementId: updatedReq.id,
      version: 1,
      status: "QUEUED",
      modelUsed: model && model.trim() !== "" ? model.trim() : null,
    })
    .returning();

  const dispatchPrompt = stripBacklogPriorityPrefix(req.promptText);

  try {
    const dispatchResult = await dispatchPlannerWorkflow({
      owner: project.repoOwner,
      repo: project.repoName,
      workflowFile: project.plannerWorkflow,
      ref: project.defaultBranch,
      requirement: dispatchPrompt,
      slug: req.slug,
      model: model ?? undefined,
    });

    const [updatedPlan] = await db
      .update(planRuns)
      .set({
        ghRunId: dispatchResult.ghRunId,
        ghRunUrl: dispatchResult.ghRunUrl,
        status: "RUNNING",
        updatedAt: new Date(),
      })
      .where(eq(planRuns.id, createdPlan.id))
      .returning();

    return {
      kind: "success",
      requirement: updatedReq,
      planRun: updatedPlan ?? createdPlan,
      project,
    };
  } catch (err: unknown) {
    const failureReason =
      err instanceof Error ? err.message : "Failed to dispatch planner workflow";

    await db
      .update(planRuns)
      .set({
        status: "FAILED",
        failureReason,
        updatedAt: new Date(),
      })
      .where(eq(planRuns.id, createdPlan.id));

    await db
      .update(requirements)
      .set({
        status: "BACKLOG",
        failureReason,
        updatedAt: new Date(),
      })
      .where(eq(requirements.id, updatedReq.id));

    const statusMatch = /failed \((\d{3})/.exec(failureReason);
    const httpStatus = statusMatch ? Number.parseInt(statusMatch[1], 10) : 502;
    const mapped = mapDispatchError(httpStatus, failureReason);

    return {
      kind: "dispatch",
      status: mapped.status,
      error: mapped.error,
      failureReason,
    };
  }
}