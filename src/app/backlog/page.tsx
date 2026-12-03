import { asc, eq, inArray } from "drizzle-orm";
import { redirect } from "next/navigation";
import { BacklogClient, type BacklogListItem } from "@/components/BacklogClient";
import type { ProjectOption } from "@/components/NewRequirementModal";
import { getDb } from "@/db";
import { projects, requirements } from "@/db/schema";
import { requireAdminSession } from "@/lib/auth";
import { compareBacklogRows, parseBacklogPriority } from "@/lib/backlog-priority";

export const dynamic = "force-dynamic";

export default async function BacklogPage() {
  const session = await requireAdminSession();
  if (!session) {
    redirect("/login");
  }

  const db = getDb();
  let projectRows = await db.select().from(projects).orderBy(asc(projects.id));
  if (projectRows.length === 0) {
    await db
      .insert(projects)
      .values({
        name: "Task Manager",
        repoOwner: "ankul01",
        repoName: "task-manager",
        defaultBranch: "main",
        plannerWorkflow: "planner.yml",
      })
      .onConflictDoNothing({
        target: [projects.repoOwner, projects.repoName],
      });
    projectRows = await db.select().from(projects).orderBy(asc(projects.id));
  }

  const initialProjects: ProjectOption[] = projectRows.map((p) => ({
    id: p.id,
    name: p.name,
    repoOwner: p.repoOwner,
    repoName: p.repoName,
    defaultBranch: p.defaultBranch,
    plannerWorkflow: p.plannerWorkflow,
  }));

  const reqRows = await db
    .select()
    .from(requirements)
    .where(eq(requirements.status, "BACKLOG"))
    .limit(200);
  const sorted = [...reqRows].sort(compareBacklogRows);
  const projectIds = Array.from(new Set(sorted.map((r) => r.projectId)));
  const projectMap = new Map(
    (
      projectIds.length > 0
        ? await db.select().from(projects).where(inArray(projects.id, projectIds))
        : []
    ).map((p) => [p.id, p]),
  );

  const initialItems: BacklogListItem[] = sorted.map((req) => {
    const { priority, description } = parseBacklogPriority(req.promptText);
    const project = projectMap.get(req.projectId);
    return {
      ...req,
      createdAt: req.createdAt.toISOString(),
      updatedAt: req.updatedAt.toISOString(),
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

  return <BacklogClient initialProjects={initialProjects} initialItems={initialItems} />;
}