import { NextResponse } from "next/server";
import { z } from "zod";
import { getDb } from "@/db";
import { requireAdminSession } from "@/lib/auth";
import { triggerBacklogRequirement } from "@/lib/backlog-trigger";
import { parseBacklogPriority } from "@/lib/backlog-priority";

const uuidSchema = z.string().uuid();

export async function POST(
  request: Request,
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

  let model: string | undefined;
  try {
    const text = await request.text();
    if (text.trim()) {
      const body = JSON.parse(text) as { model?: unknown };
      if (typeof body.model === "string" && body.model.trim()) {
        model = body.model.trim();
      }
    }
  } catch {
    return NextResponse.json({ error: "Invalid JSON payload" }, { status: 400 });
  }

  const db = getDb();
  const result = await triggerBacklogRequirement(db, id, model);

  if (result.kind === "not_found") {
    return NextResponse.json({ error: "Requirement not found" }, { status: 404 });
  }
  if (result.kind === "project_not_found") {
    return NextResponse.json({ error: "Project not found" }, { status: 404 });
  }
  if (result.kind === "conflict") {
    return NextResponse.json(
      { error: "Requirement is not in BACKLOG or was already triggered." },
      { status: 409 },
    );
  }
  if (result.kind === "dispatch") {
    return NextResponse.json(
      {
        error: result.error,
        failureReason: result.failureReason,
        requirementId: id,
      },
      { status: result.status },
    );
  }

  if (result.kind !== "success") {
    return NextResponse.json({ error: "Unexpected trigger result" }, { status: 500 });
  }

  const { priority, description } = parseBacklogPriority(result.requirement.promptText);

  return NextResponse.json(
    {
      requirement: {
        ...result.requirement,
        priority,
        description,
        project: {
          id: result.project.id,
          name: result.project.name,
          repoOwner: result.project.repoOwner,
          repoName: result.project.repoName,
        },
        latestPlanRun: result.planRun,
      },
    },
    { status: 200 },
  );
}