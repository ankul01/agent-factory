import { desc, inArray } from "drizzle-orm";
import type { AppDb } from "@/db";
import { qaRuns, type QaRunRow } from "@/db/schema";

export const QA_RUNS_TABLE_MISSING_MESSAGE =
  "qa_runs table missing; run npm run db:push";

let warnedQaRunsMissing = false;

export function isUndefinedTableError(err: unknown): boolean {
  const seen = new Set<unknown>();
  let current: unknown = err;
  while (current && typeof current === "object" && !seen.has(current)) {
    seen.add(current);
    const rec = current as { code?: unknown; cause?: unknown };
    if (rec.code === "42P01") {
      return true;
    }
    current = rec.cause;
  }
  return false;
}

export function warnQaRunsTableMissingOnce(): void {
  if (warnedQaRunsMissing) {
    return;
  }
  warnedQaRunsMissing = true;
  console.warn(QA_RUNS_TABLE_MISSING_MESSAGE);
}

/** Test-only: restore the one-shot missing-table warning. */
export function resetQaRunsTableMissingWarningForTests(): void {
  warnedQaRunsMissing = false;
}

export async function loadQaRunsForCodingTaskIds(
  taskIds: string[],
  db?: AppDb,
): Promise<QaRunRow[]> {
  if (taskIds.length === 0) {
    return [];
  }

  const resolved = db ?? (await import("@/db")).getDb();
  try {
    return await resolved
      .select()
      .from(qaRuns)
      .where(inArray(qaRuns.codingTaskId, taskIds))
      .orderBy(desc(qaRuns.createdAt));
  } catch (err: unknown) {
    if (isUndefinedTableError(err)) {
      warnQaRunsTableMissingOnce();
      return [];
    }
    throw err;
  }
}
