import { and, desc, eq } from "drizzle-orm";
import { NextResponse } from "next/server";
import { z } from "zod";
import { getDb } from "@/db";
import { codingTasks, planRuns, projects, requirements } from "@/db/schema";
import { requireAdminSession } from "@/lib/auth";
import { githubHttpRequest } from "@/lib/bootstrap-github";
import { dispatchPlannerWorkflow } from "@/lib/github";
import { isActiveRequirementStatus } from "@/lib/requirement-workflow";

const uuidSchema = z.string().uuid();

function mapDispatchError(status: number, bodyText: string): { status: number; error: string } {
  if (status === 401) {
    return { status: 401, error: "GitHub rejected the dispatch token (401)." };
  }
  if (status === 403) {
    return { status: 403, error: "GitHub denied workflow dispatch permission (403)." };
  }
  if (status === 404) {
    return { status: 404, error: "Planner workflow was not found in the target repository (404)." };
  }
  if (status === 422) {
    return { status: 422, error: "GitHub rejected workflow_dispatch inputs (422)." };
  }
  return {
    status: 502,
    error: `GitHub dispatch failed (${status}): ${bodyText.slice(0, 300)}`,
  };
}

export async function POST(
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
    if (isActiveRequirementStatus(req.status)) {
      return NextResponse.json(
        { error: "Requirement is actively running; retry is not allowed" },
        { status: 409 },
      );
    }
    return NextResponse.json(
      { error: "Only failed requirements can be retried" },
      { status: 409 },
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

  const [latestPlan] = await db
    .select()
    .from(planRuns)
    .where(eq(planRuns.requirementId, id))
    .orderBy(desc(planRuns.version))
    .limit(1);

  const model = latestPlan?.modelUsed ?? undefined;

  const inputs: Record<string, string> = {
    requirement: req.promptText,
    slug: req.slug,
    ...(model && model.trim() !== "" ? { model: model.trim() } : {}),
  };

  const dispatchPath = `/repos/${encodeURIComponent(project.repoOwner)}/${encodeURIComponent(project.repoName)}/actions/workflows/${encodeURIComponent(project.plannerWorkflow)}/dispatches`;

  let dispatchResult: { ghRunId: string | null; ghRunUrl: string | null };
  try {
    const preflight = await githubHttpRequest(
      dispatchPath,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          ref: project.defaultBranch,
          inputs,
          return_run_details: true,
        }),
      },
      12_000,
    );

    if (preflight.status < 200 || preflight.status >= 300) {
      const mapped = mapDispatchError(preflight.status, preflight.bodyText);
      let details: unknown = null;
      if (preflight.json) {
        details = preflight.json;
      } else if (preflight.bodyText.trim()) {
        details = preflight.bodyText.slice(0, 400);
      }
      return NextResponse.json(
        { error: mapped.error, details },
        { status: mapped.status },
      );
    }

    if (preflight.status === 204) {
      dispatchResult = { ghRunId: null, ghRunUrl: null };
    } else {
      const data = preflight.json as
        | { workflow_run_id?: number | string; html_url?: string; run_url?: string }
        | null;
      const ghRunId =
        data?.workflow_run_id !== undefined && data?.workflow_run_id !== null
          ? String(data.workflow_run_id)
          : null;
      const ghRunUrl =
        data?.html_url ??
        (ghRunId
          ? `https://github.com/${project.repoOwner}/${project.repoName}/actions/runs/${ghRunId}`
          : null);
      dispatchResult = { ghRunId, ghRunUrl };
    }
  } catch {
    try {
      dispatchResult = await dispatchPlannerWorkflow({
        owner: project.repoOwner,
        repo: project.repoName,
        workflowFile: project.plannerWorkflow,
        ref: project.defaultBranch,
        requirement: req.promptText,
        slug: req.slug,
        model,
      });
    } catch (err: unknown) {
      const message = err instanceof Error ? err.message : "Failed to dispatch planner workflow";
      const statusMatch = /failed \((\d{3})/.exec(message);
      const status = statusMatch ? Number.parseInt(statusMatch[1], 10) : 502;
      const mapped = mapDispatchError(status, message);
      return NextResponse.json({ error: mapped.error, details: message.slice(0, 400) }, { status: mapped.status });
    }
  }

  const [updatedReq] = await db
    .update(requirements)
    .set({
      status: "PLANNING",
      failureReason: null,
      updatedAt: new Date(),
    })
    .where(and(eq(requirements.id, id), eq(requirements.status, "FAILED")))
    .returning();

  if (!updatedReq) {
    return NextResponse.json(
      { error: "Requirement status changed before retry could be applied" },
      { status: 409 },
    );
  }

  if (latestPlan) {
    await db
      .update(planRuns)
      .set({
        status: "RUNNING",
        failureReason: null,
        ghRunId: dispatchResult.ghRunId,
        ghRunUrl: dispatchResult.ghRunUrl,
        updatedAt: new Date(),
      })
      .where(eq(planRuns.id, latestPlan.id));
  } else {
    await db.insert(planRuns).values({
      requirementId: id,
      version: 1,
      status: "RUNNING",
      modelUsed: model ?? null,
      ghRunId: dispatchResult.ghRunId,
      ghRunUrl: dispatchResult.ghRunUrl,
    });
  }

  await db
    .update(codingTasks)
    .set({
      status: "QUEUED",
      failureReason: null,
      updatedAt: new Date(),
    })
    .where(and(eq(codingTasks.requirementId, id), eq(codingTasks.status, "FAILED")));

  return NextResponse.json(
    {
      status: "ok",
      requirementId: id,
      dispatched: true,
    },
    { status: 200 },
  );
}