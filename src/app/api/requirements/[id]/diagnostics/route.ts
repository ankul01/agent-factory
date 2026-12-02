import { desc, eq } from "drizzle-orm";
import { NextResponse } from "next/server";
import { z } from "zod";
import { getDb } from "@/db";
import { codingTasks, planRuns, projects, requirements } from "@/db/schema";
import { requireAdminSession } from "@/lib/auth";
import {
  EMPTY_WORKFLOW_DIAGNOSTIC,
  getWorkflowDiagnostics,
  type WorkflowDiagnostic,
} from "@/lib/workflow-diagnostics";
import { resolveWorkflowRunIdForDiagnostics } from "@/lib/requirement-workflow";

const uuidSchema = z.string().uuid();

const diagnosticResponseSchema = z.object({
  failedJob: z.string().nullable(),
  failedStep: z.string().nullable(),
  hint: z.string().nullable(),
  htmlUrl: z.string().nullable(),
  annotationSnippet: z.string().nullable(),
});

function toDiagnosticBody(diagnostic: WorkflowDiagnostic): z.infer<typeof diagnosticResponseSchema> {
  return diagnosticResponseSchema.parse(diagnostic);
}

export async function GET(
  _request: Request,
  context: { params: Promise<{ id: string }> },
) {
  const session = await requireAdminSession();
  if (!session) {
    return NextResponse.json({ error: "Unauthorized" }, { status: 401 });
  }

  const { id } = await context.params;
  if (!uuidSchema.safeParse(id).success) {
    return NextResponse.json({ error: "Invalid requirement ID" }, { status: 400 });
  }

  const db = getDb();
  const [req] = await db
    .select()
    .from(requirements)
    .where(eq(requirements.id, id))
    .limit(1);

  if (!req) {
    return NextResponse.json({ error: "Requirement not found" }, { status: 404 });
  }

  if (req.status !== "FAILED") {
    return NextResponse.json(
      { error: "Diagnostics are only available for failed requirements" },
      { status: 400 },
    );
  }

  const [latestPlan] = await db
    .select()
    .from(planRuns)
    .where(eq(planRuns.requirementId, id))
    .orderBy(desc(planRuns.version))
    .limit(1);

  const [primaryTask] = await db
    .select()
    .from(codingTasks)
    .where(eq(codingTasks.requirementId, id))
    .orderBy(desc(codingTasks.createdAt))
    .limit(1);

  const runIdText = resolveWorkflowRunIdForDiagnostics(req, latestPlan, primaryTask);
  if (!runIdText) {
    return NextResponse.json(
      { error: "No GitHub Actions run is linked to this failed requirement" },
      { status: 400 },
    );
  }

  const runId = Number.parseInt(runIdText, 10);
  if (!Number.isFinite(runId) || runId <= 0) {
    return NextResponse.json(
      { error: "Linked workflow run ID is invalid" },
      { status: 400 },
    );
  }

  const [project] = await db
    .select()
    .from(projects)
    .where(eq(projects.id, req.projectId))
    .limit(1);

  if (!project) {
    return NextResponse.json({ error: "Project not found" }, { status: 404 });
  }

  const diagnostic = await getWorkflowDiagnostics({
    owner: project.repoOwner,
    repo: project.repoName,
    runId,
  });

  const body = toDiagnosticBody(
    diagnostic.failedJob === null &&
    diagnostic.failedStep === null &&
    diagnostic.hint === null &&
    diagnostic.htmlUrl === null
      ? EMPTY_WORKFLOW_DIAGNOSTIC
      : diagnostic,
  );

  return NextResponse.json(body, { status: 200 });
}