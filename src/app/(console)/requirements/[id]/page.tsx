import Link from "next/link";
import { notFound, redirect } from "next/navigation";
import { z } from "zod";
import { SyncRequirementButton } from "@/components/RequirementsTable";
import { StatusBadge } from "@/components/StatusBadge";
import { getRequirementDetail } from "@/db";
import { classifyCodingProvider } from "@/lib/analytics";
import { requireAdminSession } from "@/lib/auth";
import { getSafeCursorUrl, getSafePlanTrackingUrl } from "@/lib/cursor";

export const dynamic = "force-dynamic";

const uuidSchema = z.string().uuid();

export default async function RequirementDetailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const session = await requireAdminSession();
  if (!session) {
    redirect("/login");
  }

  const { id } = await params;
  if (!uuidSchema.safeParse(id).success) {
    notFound();
  }

  const detail = await getRequirementDetail(id);
  if (!detail) {
    notFound();
  }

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
            <h1 className="text-base font-semibold">{detail.title}</h1>
          </div>
          <div className="flex items-center gap-3">
            <StatusBadge status={detail.status} size="md" />
            <SyncRequirementButton requirementId={detail.id} />
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-6xl space-y-6 px-4 py-6 sm:px-6">
        {detail.failureReason && (
          <div className="rounded-xl border border-rose-200 bg-rose-50 px-5 py-4 text-sm text-rose-900">
            <p className="font-semibold">Failure Reason</p>
            <p className="mt-1 font-mono text-xs">{detail.failureReason}</p>
          </div>
        )}

        <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <div className="flex flex-wrap items-center gap-3 text-xs text-slate-500">
            <span className="rounded bg-slate-100 px-2 py-0.5 font-mono text-slate-800">
              {detail.slug}
            </span>
            {detail.project && (
              <span>
                {detail.project.repoOwner}/{detail.project.repoName}
              </span>
            )}
            <span>Created {detail.createdAt.toLocaleString()}</span>
          </div>
          <h2 className="mt-4 text-sm font-semibold text-slate-900">Requirement Prompt</h2>
          <pre className="mt-2 whitespace-pre-wrap rounded-lg bg-slate-50 p-4 text-sm text-slate-800">
            {detail.promptText}
          </pre>
        </section>

        {/* Plan Runs */}
        <section className="rounded-xl border border-slate-200 bg-white shadow-sm">
          <div className="border-b border-slate-200 px-5 py-3">
            <h2 className="text-sm font-semibold text-slate-900">Plan Runs</h2>
          </div>
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
              <thead className="bg-slate-50 font-semibold uppercase text-slate-600">
                <tr>
                  <th className="px-4 py-2.5">Ver</th>
                  <th className="px-4 py-2.5">Status</th>
                  <th className="px-4 py-2.5">Branch / Plan Path</th>
                  <th className="px-4 py-2.5">PR / Run</th>
                  <th className="px-4 py-2.5">Model / Qs</th>
                  <th className="px-4 py-2.5">Updated</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-200">
                {detail.planRuns.length === 0 ? (
                  <tr>
                    <td colSpan={6} className="px-4 py-4 text-center text-slate-400">
                      No plan runs recorded.
                    </td>
                  </tr>
                ) : (
                  detail.planRuns.map((plan) => {
                    const planCursorUrl = getSafePlanTrackingUrl(plan);
                    return (
                    <tr key={plan.id}>
                      <td className="px-4 py-3 font-mono">v{plan.version}</td>
                      <td className="px-4 py-3">
                        <StatusBadge status={plan.status} />
                      </td>
                      <td className="px-4 py-3 font-mono text-slate-700">
                        <div>{plan.branchName ?? "—"}</div>
                        {plan.planPath && (
                          <div className="text-slate-500">{plan.planPath}</div>
                        )}
                      </td>
                      <td className="px-4 py-3 space-x-2">
                        {planCursorUrl && (
                          <a
                            href={planCursorUrl}
                            target="_blank"
                            rel="noopener noreferrer"
                            aria-label={`Open Cursor Cloud Agent planning progress for v${plan.version}`}
                            className="rounded-sm font-medium text-violet-700 hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-violet-600"
                          >
                            Track Plan Agent ↗
                          </a>
                        )}
                        {plan.prUrl && (
                          <a
                            href={plan.prUrl}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="font-medium text-sky-700 hover:underline"
                          >
                            PR #{plan.prNumber}
                          </a>
                        )}
                        {plan.ghRunUrl && (
                          <a
                            href={plan.ghRunUrl}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="text-slate-600 hover:underline"
                          >
                            Actions Run
                          </a>
                        )}
                      </td>
                      <td className="px-4 py-3">
                        {plan.modelUsed?.trim() ? (
                          <span className="rounded bg-sky-100 px-1.5 py-0.5 font-mono text-[11px] text-sky-900">
                            {plan.modelUsed.trim()}
                          </span>
                        ) : (
                          <span>waterfall</span>
                        )}
                        {plan.openQuestionsCount > 0 && (
                          <span className="ml-2 text-amber-700">
                            {plan.openQuestionsCount} Qs
                          </span>
                        )}
                      </td>
                      <td className="px-4 py-3 text-slate-500">
                        {plan.updatedAt.toLocaleString()}
                      </td>
                    </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>
        </section>

        {/* Coding Tasks */}
        <section className="rounded-xl border border-slate-200 bg-white shadow-sm">
          <div className="border-b border-slate-200 px-5 py-3">
            <h2 className="text-sm font-semibold text-slate-900">Coding Tasks</h2>
          </div>
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
              <thead className="bg-slate-50 font-semibold uppercase text-slate-600">
                <tr>
                  <th className="px-4 py-2.5">Feature Slug</th>
                  <th className="px-4 py-2.5">Status</th>
                  <th className="px-4 py-2.5">Branch</th>
                  <th className="px-4 py-2.5">Cursor / PR / Run</th>
                  <th className="px-4 py-2.5">Model</th>
                  <th className="px-4 py-2.5">Updated</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-200">
                {detail.codingTasks.length === 0 ? (
                  <tr>
                    <td colSpan={6} className="px-4 py-4 text-center text-slate-400">
                      No coding tasks started yet.
                    </td>
                  </tr>
                ) : (
                  detail.codingTasks.map((task) => {
                    const cursorUrl = getSafeCursorUrl(task.cursorTrackingUrl, task.cursorAgentId);
                    const codingProvider = classifyCodingProvider(task);
                    return (
                    <tr key={task.id}>
                      <td className="px-4 py-3 font-mono text-slate-800">
                        {task.featureSlug}
                      </td>
                      <td className="px-4 py-3">
                        <StatusBadge status={task.status} />
                      </td>
                      <td className="px-4 py-3 font-mono text-slate-600">
                        {task.branchName ?? "—"}
                      </td>
                      <td className="px-4 py-3 space-x-3">
                        {cursorUrl && (
                          <a
                            href={cursorUrl}
                            target="_blank"
                            rel="noopener noreferrer"
                            aria-label={`Open Cursor Cloud Agent progress for ${task.featureSlug}`}
                            className="rounded-sm font-medium text-violet-700 hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-violet-600"
                          >
                            Track Cursor Agent ↗
                          </a>
                        )}
                        {task.prUrl && (
                          <a
                            href={task.prUrl}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="font-medium text-sky-700 hover:underline"
                          >
                            PR #{task.prNumber}
                          </a>
                        )}
                        {task.ghRunUrl && (
                          <a
                            href={task.ghRunUrl}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="text-slate-600 hover:underline"
                          >
                            Actions Run
                          </a>
                        )}
                      </td>
                      <td className="px-4 py-3">
                        <span
                          className={
                            codingProvider === "cursor"
                              ? "rounded bg-sky-100 px-1.5 py-0.5 font-mono text-[11px] text-sky-900"
                              : "rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[11px] text-slate-700"
                          }
                        >
                          {codingProvider}
                        </span>
                      </td>
                      <td className="px-4 py-3 text-slate-500">
                        {task.updatedAt.toLocaleString()}
                      </td>
                    </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>
        </section>

        {/* Review Runs */}
        <section className="rounded-xl border border-slate-200 bg-white shadow-sm">
          <div className="border-b border-slate-200 px-5 py-3">
            <h2 className="text-sm font-semibold text-slate-900">Review Runs</h2>
          </div>
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
              <thead className="bg-slate-50 font-semibold uppercase text-slate-600">
                <tr>
                  <th className="px-4 py-2.5">Tests</th>
                  <th className="px-4 py-2.5">Verdict</th>
                  <th className="px-4 py-2.5">Findings</th>
                  <th className="px-4 py-2.5">Links</th>
                  <th className="px-4 py-2.5">Updated</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-200">
                {detail.reviewRuns.length === 0 ? (
                  <tr>
                    <td colSpan={5} className="px-4 py-4 text-center text-slate-400">
                      No review runs recorded.
                    </td>
                  </tr>
                ) : (
                  detail.reviewRuns.map((rev) => (
                    <tr key={rev.id}>
                      <td className="px-4 py-3">
                        <StatusBadge status={rev.testStatus} />
                      </td>
                      <td className="px-4 py-3">
                        <StatusBadge status={rev.verdict} />
                      </td>
                      <td className="px-4 py-3">
                        P0: {rev.p0Count} · P1: {rev.p1Count}
                        {rev.modelUsed?.trim() ? (
                          <span className="ml-2 rounded bg-sky-100 px-1.5 py-0.5 font-mono text-[11px] text-sky-900">
                            {rev.modelUsed.trim()}
                          </span>
                        ) : null}
                      </td>
                      <td className="px-4 py-3 space-x-3">
                        {rev.commentUrl && (
                          <a
                            href={rev.commentUrl}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="font-medium text-sky-700 hover:underline"
                          >
                            Review Comment
                          </a>
                        )}
                        {rev.ghRunUrl && (
                          <a
                            href={rev.ghRunUrl}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="text-slate-600 hover:underline"
                          >
                            Actions Run
                          </a>
                        )}
                      </td>
                      <td className="px-4 py-3 text-slate-500">
                        {rev.updatedAt.toLocaleString()}
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </section>

        {/* Deployments */}
        <section className="rounded-xl border border-slate-200 bg-white shadow-sm">
          <div className="border-b border-slate-200 px-5 py-3">
            <h2 className="text-sm font-semibold text-slate-900">Deployments</h2>
          </div>
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
              <thead className="bg-slate-50 font-semibold uppercase text-slate-600">
                <tr>
                  <th className="px-4 py-2.5">Status &amp; Provider</th>
                  <th className="px-4 py-2.5">Staging URL</th>
                  <th className="px-4 py-2.5">Smoke Test</th>
                  <th className="px-4 py-2.5">Commit / Release</th>
                  <th className="px-4 py-2.5">Actions Run</th>
                  <th className="px-4 py-2.5">Deployed At</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-200">
                {detail.deployments.length === 0 ? (
                  <tr>
                    <td colSpan={6} className="px-4 py-4 text-center text-slate-400">
                      No deployments recorded.
                    </td>
                  </tr>
                ) : (
                  detail.deployments.map((dep) => {
                    const runUrl = dep.deployRunUrl ?? dep.ghRunUrl;
                    return (
                      <tr key={dep.id}>
                        <td className="px-4 py-3">
                          <div className="flex flex-wrap items-center gap-1.5">
                            {dep.deployStatus ? (
                              <span
                                className={`inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset ${
                                  dep.deployStatus === "live"
                                    ? "bg-emerald-100 text-emerald-800 ring-emerald-300"
                                    : dep.deployStatus === "deploying"
                                      ? "animate-pulse bg-amber-100 text-amber-800 ring-amber-300"
                                      : "bg-rose-100 text-rose-800 ring-rose-300"
                                }`}
                              >
                                {dep.deployStatus}
                              </span>
                            ) : (
                              <StatusBadge status={dep.smokeTestStatus} />
                            )}
                            {dep.deployProvider && (
                              <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[11px] font-medium text-slate-700">
                                {dep.deployProvider === "render"
                                  ? "Render Free · GHCR"
                                  : dep.deployProvider}
                              </span>
                            )}
                          </div>
                        </td>
                        <td className="px-4 py-3">
                          {dep.stagingUrl ? (
                            <a
                              href={dep.stagingUrl}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="inline-flex items-center gap-1 font-medium text-emerald-700 hover:underline"
                            >
                              <span>{dep.stagingUrl}</span>
                            </a>
                          ) : (
                            "—"
                          )}
                        </td>
                        <td className="px-4 py-3">
                          {dep.smokeTestStatus === "PASSED" ? (
                            <span className="rounded bg-emerald-50 px-1.5 py-0.5 font-mono text-[11px] text-emerald-800">
                              {dep.smokeTestLatencyMs !== null
                                ? `200 OK · ${dep.smokeTestLatencyMs}ms`
                                : "200 OK"}
                            </span>
                          ) : dep.smokeTestStatus === "FAILED" ? (
                            <span className="rounded bg-rose-50 px-1.5 py-0.5 text-[11px] font-medium text-rose-800">
                              Smoke Failed
                            </span>
                          ) : (
                            <StatusBadge status={dep.smokeTestStatus} />
                          )}
                        </td>
                        <td className="px-4 py-3 space-x-2">
                          <span className="font-mono text-slate-600">
                            {dep.commitSha ? dep.commitSha.slice(0, 7) : "—"}
                          </span>
                          {dep.releaseTag && dep.releaseUrl && (
                            <a
                              href={dep.releaseUrl}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="font-mono font-medium text-emerald-700 hover:underline"
                            >
                              {dep.releaseTag}
                            </a>
                          )}
                        </td>
                        <td className="px-4 py-3">
                          {runUrl ? (
                            <a
                              href={runUrl}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="text-slate-600 hover:underline"
                            >
                              Actions Run
                            </a>
                          ) : (
                            "—"
                          )}
                        </td>
                        <td className="px-4 py-3 text-slate-500">
                          {dep.deployedAt ? dep.deployedAt.toLocaleString() : "—"}
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>
        </section>
      </main>
    </div>
  );
}
