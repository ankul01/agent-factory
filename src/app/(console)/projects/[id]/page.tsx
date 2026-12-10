import Link from "next/link";
import { eq } from "drizzle-orm";
import { notFound, redirect } from "next/navigation";
import { z } from "zod";
import { BootstrapRepoButton } from "@/components/BootstrapRepoButton";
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

  return (
    <div className="min-h-screen bg-slate-50">
      <header className="border-b border-slate-800 bg-slate-950 text-white">
        <div className="mx-auto flex max-w-6xl items-center justify-between px-4 py-4 sm:px-6">
          <div className="flex items-center gap-3">
            <Link
              href="/"
              className="rounded-lg border border-slate-700 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-800"
            >
              &larr; Dashboard
            </Link>
            <h1 className="text-base font-semibold">{project.name}</h1>
          </div>
          <span className="rounded bg-slate-800 px-2 py-0.5 font-mono text-xs text-slate-200">
            {project.repoOwner}/{project.repoName}
          </span>
        </div>
      </header>

      <main className="mx-auto max-w-6xl space-y-6 px-4 py-6 sm:px-6">
        <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <h2 className="text-sm font-semibold text-slate-900">Project</h2>
          <dl className="mt-3 grid gap-2 text-sm sm:grid-cols-2">
            <div>
              <dt className="text-slate-500">Repository</dt>
              <dd className="font-mono text-slate-900">
                {project.repoOwner}/{project.repoName}
              </dd>
            </div>
            <div>
              <dt className="text-slate-500">Default branch</dt>
              <dd className="font-mono text-slate-900">{project.defaultBranch}</dd>
            </div>
            <div>
              <dt className="text-slate-500">Planner workflow</dt>
              <dd className="font-mono text-slate-900">{project.plannerWorkflow}</dd>
            </div>
            <div>
              <dt className="text-slate-500">Deploy mode</dt>
              <dd className="capitalize text-slate-900">{deployMode}</dd>
            </div>
          </dl>
        </section>

        <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-sm font-semibold text-slate-900">Actions</h2>
            {isBootstrapped && (
              <span className="rounded bg-emerald-100 px-2 py-0.5 text-xs font-medium text-emerald-800">
                Bootstrapped
              </span>
            )}
          </div>
          <p className="mt-2 text-sm text-slate-600">
            Initialize a greenfield repository with Agent Factory workflow callers and
            configuration committed to <code className="font-mono text-xs">main</code>.
          </p>
          <div className="mt-4">
            <BootstrapRepoButton projectId={project.id} isBootstrapped={isBootstrapped} />
          </div>
        </section>
      </main>
    </div>
  );
}