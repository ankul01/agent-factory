"use client";

import dynamic from "next/dynamic";
import { useCallback, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import type { ProjectOption } from "./NewRequirementModal";
import type { AnalyticsSummary } from "@/lib/analytics";
import { Metric, PageHeading } from "./console/presentation";

interface AnalyticsClientProps {
  initialProjects: ProjectOption[];
  initialSummary: AnalyticsSummary;
  initialTruncated: boolean;
}

type AnalyticsResponse = AnalyticsSummary & { truncated: boolean };
type SortKey = "model" | "stage" | "count";

const ChartPanel = dynamic(
  () => import("./console/analytics-charts").then((mod) => mod.ChartPanel),
  { ssr: false },
);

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
  const [sortKey, setSortKey] = useState<SortKey>("count");
  const [sortAsc, setSortAsc] = useState(false);

  const fetchAnalytics = useCallback(
    async (projectFilter: string) => {
      setRefreshing(true);
      setBannerError(null);
      try {
        const qs =
          projectFilter !== "all" ? `?projectId=${encodeURIComponent(projectFilter)}` : "";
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

  const rows = useMemo(() => {
    const codingRows =
      summary.models.coding.total === 0
        ? []
        : [
            { model: "cursor", count: summary.models.coding.cursor, stage: "coding" as const },
            { model: "fallback", count: summary.models.coding.fallback, stage: "coding" as const },
          ].filter((row) => row.count > 0);
    const combined = [
      ...summary.models.plan.map((row) => ({ ...row, stage: "plan" as const })),
      ...summary.models.review.map((row) => ({ ...row, stage: "review" as const })),
      ...codingRows,
    ];
    return combined.sort((a, b) => {
      const left = a[sortKey];
      const right = b[sortKey];
      const order = left < right ? -1 : left > right ? 1 : 0;
      return sortAsc ? order : -order;
    });
  }, [summary, sortKey, sortAsc]);

  const requirementChart = [
    { name: "Active", count: summary.requirements.active },
    { name: "Backlog", count: summary.requirements.backlog },
    { name: "Deployed", count: summary.requirements.deployed },
    { name: "Failed", count: summary.requirements.failed },
    { name: "Other", count: summary.requirements.other },
  ];
  const reviewChart = [
    { name: "Approved", count: summary.reviews.approved },
    { name: "Changes", count: summary.reviews.changesRequested },
    { name: "Failed", count: summary.reviews.failed },
    { name: "Pending", count: summary.reviews.pending },
  ];

  const sortBy = (key: SortKey) => {
    if (sortKey === key) {
      setSortAsc((value) => !value);
      return;
    }
    setSortKey(key);
    setSortAsc(key === "model");
  };

  return (
    <div className="space-y-6">
      <PageHeading
        eyebrow="Attribution"
        title="Agent Analytics"
        description="Pipeline health, model usage, and deployment outcomes."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <select
              value={selectedProjectId}
              onChange={(event) => {
                setSelectedProjectId(event.target.value);
                void fetchAnalytics(event.target.value);
              }}
              aria-label="Filter by project"
              className="h-8 rounded-lg border border-border bg-card px-2 text-sm"
            >
              <option value="all">All Projects</option>
              {projects.map((project) => (
                <option key={project.id} value={String(project.id)}>
                  {project.repoOwner}/{project.repoName}
                </option>
              ))}
            </select>
            <button
              type="button"
              disabled={refreshing}
              onClick={() => void fetchAnalytics(selectedProjectId)}
              className="h-8 rounded-lg border border-border bg-card px-3 text-sm disabled:opacity-50"
            >
              {refreshing ? "Refreshing..." : "Refresh"}
            </button>
          </div>
        }
      />

      {bannerError && (
        <div role="alert" className="af-security-banner">
          {bannerError}
        </div>
      )}
      {truncated && (
        <p className="text-sm text-muted-foreground">
          Showing the 2000 most recently updated requirements.
        </p>
      )}

      <section className="af-metrics analytics-metrics">
        <Metric label="Active" value={summary.requirements.active} />
        <Metric label="Deployed" value={summary.requirements.deployed} />
        <Metric label="Failed" value={summary.requirements.failed} />
        <Metric label="Backlog" value={summary.requirements.backlog} />
        <Metric
          label="Completion"
          value={`${(summary.requirements.completionRate * 100).toFixed(1)}%`}
          detail={`${summary.requirements.deployed}/${summary.requirements.pipelineTotal}`}
        />
      </section>

      <div className="af-chart-grid">
        <ChartPanel title="Requirements" data={requirementChart} color="var(--chart-1)" />
        <ChartPanel title="Review verdicts" data={reviewChart} color="var(--chart-2)" />
        <ChartPanel
          title="Plan models"
          data={summary.models.plan.map((row) => ({ name: row.model, count: row.count }))}
          color="var(--chart-3)"
        />
        <ChartPanel
          title="Coding lane"
          data={
            summary.models.coding.total === 0
              ? []
              : [
                  { name: "Cursor", count: summary.models.coding.cursor },
                  { name: "Fallback", count: summary.models.coding.fallback },
                ].filter((row) => row.count > 0)
          }
          color="var(--chart-4)"
        />
      </div>

      <section className="rounded-xl border border-border bg-card p-4">
        <h2 className="text-sm font-medium">Model attribution</h2>
        <p className="mt-1 text-xs text-muted-foreground">
          Coding fallback rate {(summary.models.coding.fallbackRate * 100).toFixed(1)}%. Average
          findings P0 {summary.reviews.avgP0.toFixed(2)} · P1 {summary.reviews.avgP1.toFixed(2)}.
        </p>
        <div className="mt-3 overflow-x-auto">
          <table className="af-table">
            <thead>
              <tr>
                {(["model", "stage", "count"] as const).map((key) => (
                  <th key={key}>
                    <button type="button" onClick={() => sortBy(key)}>
                      {key}
                      {sortKey === key ? (sortAsc ? " ↑" : " ↓") : ""}
                    </button>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.length === 0 ? (
                <tr>
                  <td colSpan={3}>No model counts recorded.</td>
                </tr>
              ) : (
                rows.map((row) => (
                  <tr key={`${row.stage}-${row.model}`}>
                    <td className="font-mono">{row.model}</td>
                    <td>{row.stage}</td>
                    <td>{row.count}</td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </section>

      <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
        <Metric label="Live deploys" value={summary.deployments.live} />
        <Metric label="Deploying" value={summary.deployments.deploying} />
        <Metric label="Deploy failed" value={summary.deployments.failed} />
        <Metric label="Deploy pending" value={summary.deployments.unknown} />
        <Metric
          label="Smoke passed"
          value={summary.deployments.smokePassed}
          detail={`${summary.deployments.smokeFailed} failed · ${summary.deployments.smokePending} pending`}
        />
      </section>

      <div className="grid gap-4 lg:grid-cols-3">
        {(
          [
            ["Requirement", summary.recentFailures.requirement],
            ["Plan", summary.recentFailures.plan],
            ["Coding", summary.recentFailures.coding],
          ] as const
        ).map(([title, failures]) => (
          <section key={title} className="rounded-xl border border-border bg-card p-4">
            <h2 className="text-sm font-medium">{title} failures</h2>
            {failures.length === 0 ? (
              <p className="mt-2 text-sm text-muted-foreground">No failure reasons recorded.</p>
            ) : (
              <ul className="mt-2 space-y-2 text-sm">
                {failures.map((failure) => (
                  <li key={`${failure.updatedAt}-${failure.reason}`}>
                    <span className="font-mono text-xs">{failure.reason}</span>
                    <time
                      className="mt-1 block text-[10px] text-muted-foreground"
                      dateTime={failure.updatedAt}
                      suppressHydrationWarning
                    >
                      {new Date(failure.updatedAt).toLocaleString()}
                    </time>
                  </li>
                ))}
              </ul>
            )}
          </section>
        ))}
      </div>
    </div>
  );
}

