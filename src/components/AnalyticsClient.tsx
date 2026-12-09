"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useState } from "react";
import type { ProjectOption } from "./NewRequirementModal";
import type { AnalyticsSummary } from "@/lib/analytics";

interface AnalyticsClientProps {
  initialProjects: ProjectOption[];
  initialSummary: AnalyticsSummary;
  initialTruncated: boolean;
}

type AnalyticsResponse = AnalyticsSummary & { truncated: boolean };

export function AnalyticsClient({
  initialProjects,
  initialSummary,
  initialTruncated,
}: AnalyticsClientProps) {
  const router = useRouter();
  const [projects] = useState<ProjectOption[]>(initialProjects);
  const [summary, setSummary] = useState<AnalyticsSummary>(initialSummary);
  const [truncated, setTruncated] = useState(initialTruncated);
  const [selectedProjectId, setSelectedProjectId] = useState<string>("all");
  const [refreshing, setRefreshing] = useState(false);
  const [bannerError, setBannerError] = useState<string | null>(null);

  const fetchAnalytics = useCallback(
    async (projectFilter: string) => {
      setRefreshing(true);
      setBannerError(null);
      try {
        const qs =
          projectFilter !== "all"
            ? `?projectId=${encodeURIComponent(projectFilter)}`
            : "";
        const res = await fetch(`/api/analytics${qs}`, { cache: "no-store" });
        if (res.status === 401) {
          router.push("/login");
          return;
        }
        if (!res.ok) {
          setBannerError(`Failed to load analytics (${res.status})`);
          return;
        }
        const data = (await res.json()) as AnalyticsResponse;
        const { truncated: isTruncated, ...summaryBody } = data;
        setSummary(summaryBody);
        setTruncated(isTruncated);
      } catch {
        setBannerError("Failed to load analytics");
      } finally {
        setRefreshing(false);
      }
    },
    [router],
  );

  const handleProjectChange = (value: string) => {
    setSelectedProjectId(value);
    void fetchAnalytics(value);
  };

  const { reviews } = summary;
  const reviewTotal = reviews.total;

  const reviewSegments = [
    { key: "approved", label: "Approved", count: reviews.approved, color: "bg-emerald-500" },
    {
      key: "changesRequested",
      label: "Changes requested",
      count: reviews.changesRequested,
      color: "bg-amber-500",
    },
    { key: "failed", label: "Failed", count: reviews.failed, color: "bg-rose-500" },
    { key: "pending", label: "Pending", count: reviews.pending, color: "bg-sky-500" },
  ] as const;

  return (
    <div className="min-h-screen bg-slate-50">
      <header className="border-b border-slate-800 bg-slate-950 text-white">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-4 px-4 py-4 sm:px-6">
          <div className="flex items-center gap-3">
            <Link
              href="/"
              className="inline-flex h-8 w-8 items-center justify-center rounded-lg bg-sky-500 font-mono text-sm font-bold text-slate-950"
            >
              AF
            </Link>
            <div>
              <h1 className="text-base font-semibold tracking-tight">Analytics</h1>
              <p className="text-xs text-slate-400">Pipeline health and model attribution</p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-3">
            <Link
              href="/"
              className="rounded-lg border border-slate-700 px-3 py-1.5 text-sm text-slate-200 hover:bg-slate-800"
            >
              Dashboard
            </Link>
            <Link
              href="/backlog"
              className="rounded-lg border border-violet-500/50 bg-violet-500/10 px-3 py-1.5 text-sm font-medium text-violet-200 hover:bg-violet-500/20"
            >
              Backlog
            </Link>

            <select
              value={selectedProjectId}
              onChange={(e) => handleProjectChange(e.target.value)}
              aria-label="Filter by project"
              className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-sm text-slate-100 focus:border-sky-400 focus:outline-none"
            >
              <option value="all">All Projects</option>
              {projects.map((p) => (
                <option key={p.id} value={String(p.id)}>
                  {p.repoOwner}/{p.repoName}
                </option>
              ))}
            </select>

            <button
              type="button"
              disabled={refreshing}
              onClick={() => void fetchAnalytics(selectedProjectId)}
              className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-sm font-medium text-slate-200 hover:bg-slate-800 disabled:opacity-50"
            >
              {refreshing ? "Refreshing..." : "Refresh"}
            </button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-7xl space-y-6 px-4 py-6 sm:px-6">
        {bannerError && (
          <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">
            {bannerError}
          </div>
        )}

        <section className="grid grid-cols-2 gap-4 sm:grid-cols-5">
          <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
            <p className="text-xs font-medium uppercase tracking-wider text-slate-500">Active</p>
            <p className="mt-1 text-2xl font-bold text-sky-700">{summary.requirements.active}</p>
          </div>
          <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
            <p className="text-xs font-medium uppercase tracking-wider text-slate-500">
              Deployed
            </p>
            <p className="mt-1 text-2xl font-bold text-emerald-700">
              {summary.requirements.deployed}
            </p>
          </div>
          <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
            <p className="text-xs font-medium uppercase tracking-wider text-slate-500">Failed</p>
            <p className="mt-1 text-2xl font-bold text-rose-700">{summary.requirements.failed}</p>
          </div>
          <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
            <p className="text-xs font-medium uppercase tracking-wider text-slate-500">Backlog</p>
            <p className="mt-1 text-2xl font-bold text-violet-700">
              {summary.requirements.backlog}
            </p>
          </div>
          <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
            <p className="text-xs font-medium uppercase tracking-wider text-slate-500">
              Completion
            </p>
            <p className="mt-1 text-2xl font-bold text-slate-900">
              {(summary.requirements.completionRate * 100).toFixed(1)}%
            </p>
            <p className="mt-0.5 text-xs text-slate-500">
              {summary.requirements.deployed}/{summary.requirements.pipelineTotal}
            </p>
          </div>
        </section>

        {truncated && (
          <p className="text-sm text-slate-600">
            Showing the 2000 most recently updated requirements.
          </p>
        )}

        <div className="grid gap-6 lg:grid-cols-2">
          <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
            <h2 className="text-sm font-semibold text-slate-900">Plan models</h2>
            {summary.models.plan.length === 0 ? (
              <p className="mt-3 text-sm text-slate-500">No plan models recorded.</p>
            ) : (
              <table className="mt-3 min-w-full text-left text-sm">
                <thead className="text-xs font-semibold uppercase text-slate-500">
                  <tr>
                    <th className="pb-2 pr-4">Model</th>
                    <th className="pb-2">Count</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {summary.models.plan.map((row) => (
                    <tr key={row.model}>
                      <td className="py-2 pr-4 font-mono text-xs text-slate-800">{row.model}</td>
                      <td className="py-2 text-slate-700">{row.count}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </section>

          <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
            <h2 className="text-sm font-semibold text-slate-900">Review models</h2>
            {summary.models.review.length === 0 ? (
              <p className="mt-3 text-sm text-slate-500">No review models recorded.</p>
            ) : (
              <table className="mt-3 min-w-full text-left text-sm">
                <thead className="text-xs font-semibold uppercase text-slate-500">
                  <tr>
                    <th className="pb-2 pr-4">Model</th>
                    <th className="pb-2">Count</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {summary.models.review.map((row) => (
                    <tr key={row.model}>
                      <td className="py-2 pr-4 font-mono text-xs text-slate-800">{row.model}</td>
                      <td className="py-2 text-slate-700">{row.count}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </section>
        </div>

        <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <h2 className="text-sm font-semibold text-slate-900">Coding attribution</h2>
          <div className="mt-3 grid grid-cols-2 gap-4 text-sm sm:grid-cols-4">
            <div>
              <p className="text-xs text-slate-500">Cursor</p>
              <p className="text-xl font-bold text-sky-700">{summary.models.coding.cursor}</p>
            </div>
            <div>
              <p className="text-xs text-slate-500">Fallback</p>
              <p className="text-xl font-bold text-slate-700">{summary.models.coding.fallback}</p>
            </div>
            <div>
              <p className="text-xs text-slate-500">Total</p>
              <p className="text-xl font-bold text-slate-900">{summary.models.coding.total}</p>
            </div>
            <div>
              <p className="text-xs text-slate-500">Fallback rate</p>
              <p className="text-xl font-bold text-amber-700">
                {(summary.models.coding.fallbackRate * 100).toFixed(1)}%
              </p>
            </div>
          </div>
        </section>

        <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <div className="flex flex-wrap items-end justify-between gap-3">
            <h2 className="text-sm font-semibold text-slate-900">Review verdicts</h2>
            <p className="text-xs text-slate-500">
              avg P0: {reviews.avgP0} · avg P1: {reviews.avgP1}
            </p>
          </div>
          {reviewTotal === 0 ? (
            <p className="mt-4 text-sm text-slate-500">No review runs recorded.</p>
          ) : (
            <div className="mt-4 space-y-2">
              <div className="flex h-3 w-full overflow-hidden rounded-full bg-slate-200">
                {reviewSegments.map((seg) =>
                  seg.count > 0 ? (
                    <div
                      key={seg.key}
                      className={`${seg.color} h-full`}
                      style={{ width: `${(seg.count / reviewTotal) * 100}%` }}
                      aria-hidden
                    />
                  ) : null,
                )}
              </div>
              <div className="flex flex-wrap gap-4 text-xs text-slate-600">
                {reviewSegments.map((seg) => (
                  <span key={seg.key}>
                    {seg.label}: {seg.count}
                  </span>
                ))}
                <span>Other: {reviews.other}</span>
              </div>
            </div>
          )}
        </section>

        <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <h2 className="text-sm font-semibold text-slate-900">Deployments &amp; smoke tests</h2>
          <div className="mt-3 grid grid-cols-2 gap-3 text-sm sm:grid-cols-5">
            <p>
              <span className="text-slate-500">Total: </span>
              {summary.deployments.total}
            </p>
            <p>
              <span className="text-slate-500">live: </span>
              {summary.deployments.live}
            </p>
            <p>
              <span className="text-slate-500">deploying: </span>
              {summary.deployments.deploying}
            </p>
            <p>
              <span className="text-slate-500">failed: </span>
              {summary.deployments.failed}
            </p>
            <p>
              <span className="text-slate-500">unknown: </span>
              {summary.deployments.unknown}
            </p>
            <p>
              <span className="text-slate-500">PASSED: </span>
              {summary.deployments.smokePassed}
            </p>
            <p>
              <span className="text-slate-500">FAILED: </span>
              {summary.deployments.smokeFailed}
            </p>
            <p>
              <span className="text-slate-500">PENDING: </span>
              {summary.deployments.smokePending}
            </p>
            <p>
              <span className="text-slate-500">SKIPPED: </span>
              {summary.deployments.smokeSkipped}
            </p>
            <p>
              <span className="text-slate-500">smokeOther: </span>
              {summary.deployments.smokeOther}
            </p>
          </div>
        </section>

        <div className="grid gap-6 lg:grid-cols-3">
          {(
            [
              ["Requirement", summary.recentFailures.requirement],
              ["Plan", summary.recentFailures.plan],
              ["Coding", summary.recentFailures.coding],
            ] as const
          ).map(([title, failures]) => (
            <section
              key={title}
              className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm"
            >
              <h2 className="text-sm font-semibold text-slate-900">{title} failures</h2>
              {failures.length === 0 ? (
                <p className="mt-3 text-sm text-slate-500">No failure reasons recorded.</p>
              ) : (
                <ul className="mt-3 space-y-2 text-sm text-slate-800">
                  {failures.map((f) => (
                    <li key={`${f.updatedAt}-${f.reason.slice(0, 32)}`} className="border-b border-slate-100 pb-2">
                      <p>{f.reason}</p>
                      <p className="mt-0.5 text-xs text-slate-500">{f.updatedAt}</p>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          ))}
        </div>
      </main>
    </div>
  );
}