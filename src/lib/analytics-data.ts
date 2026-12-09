import { desc, eq, inArray } from "drizzle-orm";
import { getDb } from "@/db";
import {
  codingTasks,
  deployments,
  planRuns,
  requirements,
  reviewRuns,
} from "@/db/schema";
import {
  emptyAnalyticsSummary,
  summarizeAnalytics,
  type AnalyticsSummary,
} from "@/lib/analytics";

const REQUIREMENT_CAP = 2000;

export async function loadAnalyticsDataset(
  projectId: number | null,
): Promise<{ summary: AnalyticsSummary; truncated: boolean }> {
  const db = getDb();

  const reqSelect = {
    status: requirements.status,
    failureReason: requirements.failureReason,
    updatedAt: requirements.updatedAt,
    id: requirements.id,
  };

  const reqRows =
    projectId !== null
      ? await db
          .select(reqSelect)
          .from(requirements)
          .where(eq(requirements.projectId, projectId))
          .orderBy(desc(requirements.updatedAt))
          .limit(2001)
      : await db
          .select(reqSelect)
          .from(requirements)
          .orderBy(desc(requirements.updatedAt))
          .limit(2001);
  let truncated = false;
  let capped = reqRows;
  if (reqRows.length > REQUIREMENT_CAP) {
    truncated = true;
    capped = reqRows.slice(0, REQUIREMENT_CAP);
  }

  if (capped.length === 0) {
    return { summary: emptyAnalyticsSummary(), truncated: false };
  }

  const requirementIds = capped.map((r) => r.id);

  const [planRows, taskRows, depRows] = await Promise.all([
    db
      .select({
        modelUsed: planRuns.modelUsed,
        status: planRuns.status,
        failureReason: planRuns.failureReason,
        updatedAt: planRuns.updatedAt,
      })
      .from(planRuns)
      .where(inArray(planRuns.requirementId, requirementIds)),
    db
      .select({
        status: codingTasks.status,
        failureReason: codingTasks.failureReason,
        cursorAgentId: codingTasks.cursorAgentId,
        cursorTrackingUrl: codingTasks.cursorTrackingUrl,
        updatedAt: codingTasks.updatedAt,
        id: codingTasks.id,
      })
      .from(codingTasks)
      .where(inArray(codingTasks.requirementId, requirementIds)),
    db
      .select({
        deployStatus: deployments.deployStatus,
        smokeTestStatus: deployments.smokeTestStatus,
      })
      .from(deployments)
      .where(inArray(deployments.requirementId, requirementIds)),
  ]);

  const taskIds = taskRows.map((t) => t.id);
  const reviewRows =
    taskIds.length > 0
      ? await db
          .select({
            verdict: reviewRuns.verdict,
            testStatus: reviewRuns.testStatus,
            p0Count: reviewRuns.p0Count,
            p1Count: reviewRuns.p1Count,
            modelUsed: reviewRuns.modelUsed,
          })
          .from(reviewRuns)
          .where(inArray(reviewRuns.codingTaskId, taskIds))
      : [];

  const summary = summarizeAnalytics({
    requirements: capped.map((r) => ({
      status: r.status,
      failureReason: r.failureReason,
      updatedAt: r.updatedAt,
    })),
    planRuns: planRows,
    codingTasks: taskRows,
    reviewRuns: reviewRows,
    deployments: depRows,
  });

  return { summary, truncated };
}