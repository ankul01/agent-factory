import { and, desc, eq } from "drizzle-orm";
import { NextResponse } from "next/server";
import { z } from "zod";
import { getDb } from "@/db";
import { codingTasks, projects, qaRuns, requirements } from "@/db/schema";
import { safeEqual } from "@/lib/crypto";
import {
  isUndefinedTableError,
  QA_RUNS_TABLE_MISSING_MESSAGE,
} from "@/lib/qa-runs-query";
import { isRequirementStatus, nextRequirementStatus, type RequirementStatus } from "@/lib/status";

const qaCompleteSchema = z.object({
  repoOwner: z.string().min(1),
  repoName: z.string().min(1),
  slug: z.string().min(1),
  requirementId: z.string().uuid().optional(),
  prNumber: z.number().int().optional(),
  ghRunId: z.string().min(1),
  ghRunUrl: z.string().optional(),
  attempt: z.number().int().min(1).optional(),
  testStatus: z.enum(["PENDING", "PASSED", "FAILED"]).optional(),
  securityStatus: z.enum(["PENDING", "PASS", "FLAGGED"]).optional(),
  verdict: z.enum(["PENDING", "PASSED", "FAILED", "ESCALATED"]).optional(),
  p0Count: z.number().int().min(0).optional(),
  p1Count: z.number().int().min(0).optional(),
  commentUrl: z.string().optional(),
  modelUsed: z.string().optional(),
});

type GetDbFn = typeof getDb;

let getDbForTests: GetDbFn | null = null;

export function setQaCompleteGetDbForTests(fn: GetDbFn | null): void {
  getDbForTests = fn;
}

function resolveGetDb(): GetDbFn {
  return getDbForTests ?? getDb;
}

export async function handleQaCompletePost(request: Request): Promise<NextResponse> {
  const expectedSecret = process.env.ORCHESTRATOR_CALLBACK_SECRET;
  if (!expectedSecret || expectedSecret.trim() === "") {
    return NextResponse.json(
      { error: "ORCHESTRATOR_CALLBACK_SECRET is not configured" },
      { status: 500 },
    );
  }

  const authHeader = request.headers.get("authorization") ?? "";
  const token = authHeader.startsWith("Bearer ")
    ? authHeader.slice("Bearer ".length).trim()
    : "";

  if (!safeEqual(token, expectedSecret)) {
    return NextResponse.json({ error: "Unauthorized" }, { status: 401 });
  }

  let rawBody: unknown;
  try {
    rawBody = await request.json();
  } catch {
    return NextResponse.json({ error: "Invalid JSON payload" }, { status: 400 });
  }

  const parsed = qaCompleteSchema.safeParse(rawBody);
  if (!parsed.success) {
    return NextResponse.json({ error: "Validation failed" }, { status: 400 });
  }

  const data = parsed.data;
  const db = resolveGetDb()();

  let req: typeof requirements.$inferSelect | null = null;
  if (data.requirementId) {
    const [byId] = await db
      .select()
      .from(requirements)
      .where(eq(requirements.id, data.requirementId))
      .limit(1);
    req = byId ?? null;
  } else {
    const [project] = await db
      .select()
      .from(projects)
      .where(and(eq(projects.repoOwner, data.repoOwner), eq(projects.repoName, data.repoName)))
      .limit(1);
    if (project) {
      const [bySlug] = await db
        .select()
        .from(requirements)
        .where(and(eq(requirements.projectId, project.id), eq(requirements.slug, data.slug)))
        .orderBy(desc(requirements.createdAt))
        .limit(1);
      req = bySlug ?? null;
    }
  }

  let task: typeof codingTasks.$inferSelect | null = null;
  if (req) {
    const [bySlug] = await db
      .select()
      .from(codingTasks)
      .where(
        and(eq(codingTasks.requirementId, req.id), eq(codingTasks.featureSlug, data.slug)),
      )
      .limit(1);
    task = bySlug ?? null;
    if (!task && data.prNumber != null) {
      const byPr = await db
        .select()
        .from(codingTasks)
        .where(
          and(eq(codingTasks.requirementId, req.id), eq(codingTasks.prNumber, data.prNumber)),
        );
      if (byPr.length > 1) {
        return NextResponse.json({ error: "Requirement not found" }, { status: 404 });
      }
      task = byPr[0] ?? null;
    }
  }

  if (!req || !task) {
    if (data.prNumber == null) {
      return NextResponse.json({ error: "Requirement not found" }, { status: 404 });
    }
    const filters = [
      eq(codingTasks.prNumber, data.prNumber),
      eq(projects.repoOwner, data.repoOwner),
      eq(projects.repoName, data.repoName),
    ];
    const scopedRequirementId = data.requirementId ?? req?.id;
    if (scopedRequirementId) {
      filters.push(eq(requirements.id, scopedRequirementId));
    }
    const matches = await db
      .select({
        task: codingTasks,
        requirement: requirements,
      })
      .from(codingTasks)
      .innerJoin(requirements, eq(codingTasks.requirementId, requirements.id))
      .innerJoin(projects, eq(requirements.projectId, projects.id))
      .where(and(...filters));
    if (matches.length !== 1) {
      return NextResponse.json({ error: "Requirement not found" }, { status: 404 });
    }
    req = matches[0].requirement;
    task = matches[0].task;
  }

  const now = new Date();
  try {
    await db
      .insert(qaRuns)
      .values({
        codingTaskId: task.id,
        ghRunId: data.ghRunId,
        ghRunUrl: data.ghRunUrl ?? null,
        attempt: data.attempt ?? 1,
        testStatus: data.testStatus ?? "PENDING",
        securityStatus: data.securityStatus ?? "PENDING",
        verdict: data.verdict ?? "PENDING",
        p0Count: data.p0Count ?? 0,
        p1Count: data.p1Count ?? 0,
        commentUrl: data.commentUrl ?? null,
        modelUsed: data.modelUsed ?? null,
        updatedAt: now,
      })
      .onConflictDoUpdate({
        target: [qaRuns.codingTaskId, qaRuns.ghRunId],
        set: {
          ghRunUrl: data.ghRunUrl ?? null,
          attempt: data.attempt ?? 1,
          testStatus: data.testStatus ?? "PENDING",
          securityStatus: data.securityStatus ?? "PENDING",
          verdict: data.verdict ?? "PENDING",
          p0Count: data.p0Count ?? 0,
          p1Count: data.p1Count ?? 0,
          commentUrl: data.commentUrl ?? null,
          modelUsed: data.modelUsed ?? null,
          updatedAt: now,
        },
      });
  } catch (err: unknown) {
    if (isUndefinedTableError(err)) {
      return NextResponse.json({ error: QA_RUNS_TABLE_MISSING_MESSAGE }, { status: 500 });
    }
    throw err;
  }

  const current: RequirementStatus = isRequirementStatus(req.status) ? req.status : "RECEIVED";
  const next = nextRequirementStatus(current, "IN_REVIEW");
  if (next !== current) {
    await db
      .update(requirements)
      .set({ status: next, updatedAt: now })
      .where(eq(requirements.id, req.id));
  }

  return NextResponse.json({ ok: true });
}
