import { and, eq, inArray } from "drizzle-orm";
import { NextResponse } from "next/server";
import { z } from "zod";
import { getDb } from "@/db";
import { projects, requirements } from "@/db/schema";
import { requireAdminSession } from "@/lib/auth";
import {
  BACKLOG_PRIORITIES,
  compareBacklogRows,
  formatPromptWithPriority,
  parseBacklogPriority,
  type BacklogPriority,
} from "@/lib/backlog-priority";
import { SLUG_REGEX, slugifyTitle } from "@/lib/status";

const createBacklogSchema = z.object({
  projectId: z.number().int().positive(),
  title: z.string().trim().min(1).max(160),
  description: z.string().trim().min(1).max(20000),
  priority: z.enum(BACKLOG_PRIORITIES).optional(),
  slug: z
    .string()
    .trim()
    .toLowerCase()
    .max(40, "Slug must be 40 characters or fewer")
    .regex(SLUG_REGEX, "Slug must be lowercase kebab-case (a-z, 0-9, -)")
    .optional(),
});

export async function GET(request: Request) {
  const session = await requireAdminSession();
  if (!session) {
    return NextResponse.json({ error: "Unauthorized" }, { status: 401 });
  }

  const url = new URL(request.url);
  const projectIdParam = url.searchParams.get("projectId");
  const parsedProjectId = projectIdParam ? Number.parseInt(projectIdParam, 10) : null;

  const db = getDb();

  const reqRows =
    parsedProjectId && Number.isFinite(parsedProjectId)
      ? await db
          .select()
          .from(requirements)
          .where(and(eq(requirements.status, "BACKLOG"), eq(requirements.projectId, parsedProjectId)))
          .limit(200)
      : await db
          .select()
          .from(requirements)
          .where(eq(requirements.status, "BACKLOG"))
          .limit(200);

  const sorted = [...reqRows].sort(compareBacklogRows);

  const projectIds = Array.from(new Set(sorted.map((r) => r.projectId)));
  const projectRows =
    projectIds.length > 0
      ? await db.select().from(projects).where(inArray(projects.id, projectIds))
      : [];
  const projectMap = new Map(projectRows.map((p) => [p.id, p]));

  const items = sorted.map((req) => {
    const { priority, description } = parseBacklogPriority(req.promptText);
    const project = projectMap.get(req.projectId);
    return {
      ...req,
      priority,
      description,
      project: project
        ? {
            id: project.id,
            name: project.name,
            repoOwner: project.repoOwner,
            repoName: project.repoName,
          }
        : null,
    };
  });

  return NextResponse.json({ items, count: items.length });
}

export async function POST(request: Request) {
  const session = await requireAdminSession();
  if (!session) {
    return NextResponse.json({ error: "Unauthorized" }, { status: 401 });
  }

  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ error: "Invalid JSON payload" }, { status: 400 });
  }

  const parsed = createBacklogSchema.safeParse(body);
  if (!parsed.success) {
    return NextResponse.json(
      { error: "Validation failed", details: parsed.error.flatten() },
      { status: 400 },
    );
  }

  const { projectId, title, description, priority, slug: slugInput } = parsed.data;
  const slug = slugInput ?? slugifyTitle(title);
  if (!SLUG_REGEX.test(slug)) {
    return NextResponse.json(
      { error: "Could not derive a valid slug from title; provide slug explicitly." },
      { status: 400 },
    );
  }

  const promptText = formatPromptWithPriority(description, priority as BacklogPriority | undefined);

  const db = getDb();

  const [project] = await db
    .select()
    .from(projects)
    .where(eq(projects.id, projectId))
    .limit(1);

  if (!project) {
    return NextResponse.json({ error: "Project not found" }, { status: 404 });
  }

  const [existing] = await db
    .select({ id: requirements.id })
    .from(requirements)
    .where(and(eq(requirements.projectId, projectId), eq(requirements.slug, slug)))
    .limit(1);

  if (existing) {
    return NextResponse.json(
      { error: `A requirement with slug "${slug}" already exists in this project.` },
      { status: 409 },
    );
  }

  const [created] = await db
    .insert(requirements)
    .values({
      projectId,
      title,
      slug,
      promptText,
      status: "BACKLOG",
    })
    .returning();

  const { priority: storedPriority, description: storedDescription } = parseBacklogPriority(
    created.promptText,
  );

  return NextResponse.json(
    {
      item: {
        ...created,
        priority: storedPriority,
        description: storedDescription,
        project: {
          id: project.id,
          name: project.name,
          repoOwner: project.repoOwner,
          repoName: project.repoName,
        },
      },
    },
    { status: 201 },
  );
}