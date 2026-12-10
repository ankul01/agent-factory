import { eq } from "drizzle-orm";
import { notFound, redirect } from "next/navigation";
import { z } from "zod";
import { BootstrapRepoButton } from "@/components/BootstrapRepoButton";
import { PageHeading } from "@/components/console/presentation";
import { getDb } from "@/db";
import { projects } from "@/db/schema";
import { requireAdminSession } from "@/lib/auth";
import { isProjectBootstrapped } from "@/lib/bootstrap-repo";
import { resolveDeployMode } from "@/lib/factory-config";

export const dynamic = "force-dynamic";

const projectIdSchema = z.coerce.number().int().positive();

export default async function ProjectDetailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const session = await requireAdminSession();
  if (!session) {
    redirect("/login");
  }

  const { id } = await params;
  if (!projectIdSchema.safeParse(id).success) {
    notFound();
  }

  const db = getDb();
  const [project] = await db
    .select()
    .from(projects)
    .where(eq(projects.id, Number(id)))
    .limit(1);

  if (!project) {
    notFound();
  }

  const [deployMode, isBootstrapped] = await Promise.all([
    resolveDeployMode(project.repoOwner, project.repoName, project.defaultBranch),
    isProjectBootstrapped(
      project.repoOwner,
      project.repoName,
      project.defaultBranch,
    ),
  ]);

  const guardrailWidth = isBootstrapped ? "100%" : "0%";

  return (
    <div className="space-y-6">
      <PageHeading
        eyebrow="Repository"
        title={project.name}
        description={`${project.repoOwner}/${project.repoName}`}
        actions={
          <span className="af-status" data-tone={isBootstrapped ? "success" : "neutral"}>
            {isBootstrapped ? "Bootstrapped" : "Not bootstrapped"}
          </span>
        }
      />

      <section className="rounded-xl border border-border bg-card p-5">
        <h2 className="text-sm font-medium">Project</h2>
        <dl className="mt-3 grid gap-3 text-sm sm:grid-cols-2">
          <div>
            <dt className="text-muted-foreground">Repository</dt>
            <dd className="font-mono">
              {project.repoOwner}/{project.repoName}
            </dd>
          </div>
          <div>
            <dt className="text-muted-foreground">Default branch</dt>
            <dd className="font-mono">{project.defaultBranch}</dd>
          </div>
          <div>
            <dt className="text-muted-foreground">Planner workflow</dt>
            <dd className="font-mono">{project.plannerWorkflow}</dd>
          </div>
          <div>
            <dt className="text-muted-foreground">Deploy mode</dt>
            <dd className="capitalize">{deployMode}</dd>
          </div>
        </dl>
      </section>

      <section className="rounded-xl border border-border bg-card p-5">
        <h2 className="text-sm font-medium">One-click bootstrap</h2>
        <p className="mt-2 text-sm text-muted-foreground">
          Initialize this repository with Agent Factory workflow callers committed to{" "}
          <code className="font-mono text-xs">{project.defaultBranch}</code>.
        </p>
        <div className="mt-4">
          <BootstrapRepoButton projectId={project.id} isBootstrapped={isBootstrapped} />
        </div>
      </section>

      <section className="rounded-xl border border-border bg-card p-5">
        <div className="flex items-center justify-between gap-3">
          <h2 className="text-sm font-medium">Stage routing</h2>
          <span className="af-status" data-tone="neutral">
            Read-only
          </span>
        </div>
        <div className="af-route-chain mt-4">
          <div className="af-routing-node">Plan · {project.plannerWorkflow}</div>
          <div className="af-routing-node">Code · coding workflow</div>
          <div className="af-routing-node">Review · review workflow</div>
          <div className="af-routing-node">Deploy · {deployMode}</div>
        </div>
      </section>

      <section className="rounded-xl border border-border bg-card p-5">
        <h2 className="text-sm font-medium">Guardrails</h2>
        <p className="mt-2 text-sm text-muted-foreground">
          Bootstrap coverage is {isBootstrapped ? "complete" : "not started"} for this repository.
        </p>
        <div className="af-budget mt-3" aria-label="Bootstrap coverage">
          <div style={{ width: guardrailWidth }} />
        </div>
        <ul className="mt-4 space-y-2 text-sm">
          <li>.github/workflows/** protected</li>
          <li>.agent-factory.yml protected</li>
        </ul>
      </section>
    </div>
  );
}