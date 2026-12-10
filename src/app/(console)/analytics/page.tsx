import { asc } from "drizzle-orm";
import { redirect } from "next/navigation";
import { AnalyticsClient } from "@/components/AnalyticsClient";
import type { ProjectOption } from "@/components/NewRequirementModal";
import { getDb } from "@/db";
import { projects } from "@/db/schema";
import { requireAdminSession } from "@/lib/auth";
import { loadAnalyticsDataset } from "@/lib/analytics-data";

export const dynamic = "force-dynamic";

export default async function AnalyticsPage() {
  const session = await requireAdminSession();
  if (!session) {
    redirect("/login");
  }

  const db = getDb();
  const projectRows = await db.select().from(projects).orderBy(asc(projects.id));

  const initialProjects: ProjectOption[] = projectRows.map((p) => ({
    id: p.id,
    name: p.name,
    repoOwner: p.repoOwner,
    repoName: p.repoName,
  }));

  const { summary: initialSummary, truncated: initialTruncated } =
    await loadAnalyticsDataset(null);

  return (
    <AnalyticsClient
      initialProjects={initialProjects}
      initialSummary={initialSummary}
      initialTruncated={initialTruncated}
    />
  );
}