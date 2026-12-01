import { eq } from "drizzle-orm";
import { NextResponse } from "next/server";
import { z } from "zod";
import { getDb } from "@/db";
import { projects } from "@/db/schema";
import { requireAdminSession } from "@/lib/auth";
import { bootstrapRepositoryFiles } from "@/lib/bootstrap-repo";

const projectIdSchema = z.coerce.number().int().positive();

const bodySchema = z.object({
  preset: z.enum(["python-local", "generic-local"]).default("python-local"),
  overwrite: z.boolean().default(false),
});

export async function POST(
  request: Request,
  context: { params: Promise<{ id: string }> },
) {
  const session = await requireAdminSession();
  if (!session) {
    return NextResponse.json({ error: "Unauthorized" }, { status: 401 });
  }

  const { id: idParam } = await context.params;
  const idParsed = projectIdSchema.safeParse(idParam);
  if (!idParsed.success) {
    return NextResponse.json({ error: "Invalid project ID" }, { status: 400 });
  }

  let body: unknown;
  try {
    body = await request.json();
  } catch {
    body = {};
  }

  const parsed = bodySchema.safeParse(body);
  if (!parsed.success) {
    return NextResponse.json(
      { error: "Invalid bootstrap payload", details: parsed.error.flatten() },
      { status: 400 },
    );
  }

  const db = getDb();
  const [project] = await db
    .select()
    .from(projects)
    .where(eq(projects.id, idParsed.data))
    .limit(1);

  if (!project) {
    return NextResponse.json(
      { status: "error", message: "Project not found" },
      { status: 404 },
    );
  }

  let outcome: Awaited<ReturnType<typeof bootstrapRepositoryFiles>>;
  try {
    outcome = await bootstrapRepositoryFiles({
      owner: project.repoOwner,
      repo: project.repoName,
      preset: parsed.data.preset,
      overwrite: parsed.data.overwrite,
    });
  } catch (err: unknown) {
    const message =
      err instanceof Error ? err.message : "Bootstrap request failed unexpectedly.";
    const isConfig = message.includes("environment variable");
    const isTimeout =
      err instanceof Error &&
      (err.name === "AbortError" || message.toLowerCase().includes("abort"));
    return NextResponse.json(
      {
        status: "error",
        message: isTimeout
          ? "GitHub API request timed out."
          : isConfig
            ? message
            : "Bootstrap request failed unexpectedly.",
      },
      { status: isTimeout ? 502 : 500 },
    );
  }

  if (outcome.status === "error") {
    return NextResponse.json(
      {
        status: outcome.status,
        message: outcome.message,
        ...(outcome.details ? { details: outcome.details } : {}),
      },
      { status: outcome.httpStatus },
    );
  }

  return NextResponse.json(outcome);
}