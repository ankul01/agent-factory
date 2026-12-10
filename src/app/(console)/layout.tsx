import { asc, count, desc, eq, inArray } from "drizzle-orm";
import { redirect } from "next/navigation";
import { cookies } from "next/headers";
import { AppShell } from "@/components/layout/app-shell";
import {
  BACKLOG_COUNT_STATUS,
  MISSION_ACTION_STATUSES,
  type ShellData,
} from "@/components/layout/types";
import { getDb } from "@/db";
import { projects, requirements } from "@/db/schema";
import { requireAdminSession } from "@/lib/auth";

export const dynamic = "force-dynamic";

export default async function ConsoleLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  const session = await requireAdminSession();
  if (!session) {
    redirect("/login");
  }

  const db = getDb();
  const cookieStore = await cookies();
  const [projectRows, requirementRows, backlogCountRows, missionCountRows] = await Promise.all([
    db
      .select({
        id: projects.id,
        name: projects.name,
        repoOwner: projects.repoOwner,
        repoName: projects.repoName,
      })
      .from(projects)
      .orderBy(asc(projects.id))
      .limit(100),
    db
      .select({
        id: requirements.id,
        title: requirements.title,
        slug: requirements.slug,
        status: requirements.status,
        projectId: requirements.projectId,
      })
      .from(requirements)
      .orderBy(desc(requirements.createdAt))
      .limit(100),
    db
      .select({ value: count() })
      .from(requirements)
      .where(eq(requirements.status, BACKLOG_COUNT_STATUS)),
    db
      .select({ value: count() })
      .from(requirements)
      .where(inArray(requirements.status, [...MISSION_ACTION_STATUSES])),
  ]);

  const projectLabels = new Map(
    projectRows.map((project) => [
      project.id,
      `${project.repoOwner}/${project.repoName}`,
    ]),
  );

  const shell: ShellData = {
    username: session.sub,
    projects: projectRows,
    requirements: requirementRows.map((requirement) => ({
      id: requirement.id,
      title: requirement.title,
      slug: requirement.slug,
      status: requirement.status,
      projectLabel: projectLabels.get(requirement.projectId) ?? "Unknown project",
    })),
    counts: {
      mission: missionCountRows[0]?.value ?? 0,
      backlog: backlogCountRows[0]?.value ?? 0,
    },
    initialCollapsed: cookieStore.get("af-sidebar")?.value === "1",
  };

  return <AppShell {...shell}>{children}</AppShell>;
}
