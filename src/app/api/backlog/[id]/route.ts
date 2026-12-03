import { eq } from "drizzle-orm";
import { NextResponse } from "next/server";
import { z } from "zod";
import { getDb } from "@/db";
import { projects, requirements } from "@/db/schema";
import { requireAdminSession } from "@/lib/auth";
import {
  BACKLOG_PRIORITIES,
  formatPromptWithPriority,
  parseBacklogPriority,
} from "@/lib/backlog-priority";

const uuidSchema = z.string().uuid();

const patchBacklogSchema = z.object({
  title: z.string().trim().min(1).max(160).optional(),
  description: z.string().trim().min(1).max(20000).optional(),
  priority: z.union([z.enum(BACKLOG_PRIORITIES), z.null()]).optional(),
});

export async function PATCH(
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

  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ error: "Invalid JSON payload" }, { status: 400 });
  }

  const parsed = patchBacklogSchema.safeParse(body);
  if (!parsed.success) {
    return NextResponse.json(
      { error: "Validation failed", details: parsed.error.flatten() },
      { status: 400 },
    );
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

  if (req.status !== "BACKLOG") {
    return NextResponse.json(
      { error: "Only backlog items can be updated; item was already triggered." },
      { status: 409 },
    );
  }

  const { title, description, priority } = parsed.data;
  const currentParsed = parseBacklogPriority(req.promptText);
  const nextTitle = title ?? req.title;
  const nextDescription = description ?? currentParsed.description;
  const nextPriority =
    priority !== undefined ? priority : currentParsed.priority;
  const promptText = formatPromptWithPriority(nextDescription, nextPriority);

  const [updated] = await db
    .update(requirements)
    .set({
      title: nextTitle,
      promptText,
      updatedAt: new Date(),
    })
    .where(eq(requirements.id, id))
    .returning();

  const [project] = await db
    .select()
    .from(projects)
    .where(eq(projects.id, updated.projectId))
    .limit(1);

  const parsedText = parseBacklogPriority(updated.promptText);

  return NextResponse.json({
    item: {
      ...updated,
      priority: parsedText.priority,
      description: parsedText.description,
      project: project
        ? {
            id: project.id,
            name: project.name,
            repoOwner: project.repoOwner,
            repoName: project.repoName,
          }
        : null,
    },
  });
}

export async function DELETE(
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

  if (req.status !== "BACKLOG") {
    return NextResponse.json(
      { error: "Only backlog items can be deleted; item was already triggered." },
      { status: 409 },
    );
  }

  await db.delete(requirements).where(eq(requirements.id, id));

  return NextResponse.json({ status: "deleted", id });
}