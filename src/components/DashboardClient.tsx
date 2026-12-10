"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";
import {
  ExternalLink,
  Metric,
  PageHeading,
  RunProgress,
  statusTone,
} from "./console/presentation";
import { EmptyProjectsOnboarding } from "./EmptyProjectsOnboarding";
import { NewRequirementModal, type ProjectOption } from "./NewRequirementModal";
import { RequirementsTable, type RequirementListItem } from "./RequirementsTable";

interface DashboardClientProps {
  initialProjects: ProjectOption[];
  initialRequirements: RequirementListItem[];
  openComposer?: boolean;
}

export function DashboardClient({
  initialProjects,
  initialRequirements,
  openComposer = false,
}: DashboardClientProps) {
  const router = useRouter();
  const [projects] = useState<ProjectOption[]>(initialProjects);
  const [requirements, setRequirements] =
    useState<RequirementListItem[]>(initialRequirements);
  const [selectedProjectId, setSelectedProjectId] = useState<string>("all");
  const [modalOpen, setModalOpen] = useState(openComposer && initialProjects.length > 0);
  const [refreshing, setRefreshing] = useState(false);
  const [syncingId, setSyncingId] = useState<string | null>(null);
  const [retryingId, setRetryingId] = useState<string | null>(null);
  const [bannerError, setBannerError] = useState<string | null>(null);

  const fetchRequirements = useCallback(async (projectFilter: string) => {
    setRefreshing(true);
    setBannerError(null);
    try {
      const qs =
        projectFilter !== "all" ? `?projectId=${encodeURIComponent(projectFilter)}` : "";
      const res = await fetch(`/api/requirements${qs}`, { cache: "no-store" });
      if (res.status === 401) {
        router.push("/login");
        return;
      }
      if (!res.ok) {
        throw new Error(`Failed to fetch requirements (${res.status})`);
      }
      const data = (await res.json()) as { requirements: RequirementListItem[] };
      setRequirements(data.requirements);
    } catch (err: unknown) {
      setBannerError(err instanceof Error ? err.message : "Failed to refresh requirements");
    } finally {
      setRefreshing(false);
    }
  }, [router]);

  const handleProjectChange = (value: string) => {
    setSelectedProjectId(value);
    void fetchRequirements(value);
  };

  const handleRetry = async (id: string) => {
    setRetryingId(id);
    setBannerError(null);
    try {
      const res = await fetch(`/api/requirements/${id}/retry`, { method: "POST" });
      if (res.status === 401) {
        router.push("/login");
        return;
      }
      const body = (await res.json().catch(() => ({}))) as { error?: string };
      if (!res.ok) {
        throw new Error(body.error || `Retry failed (${res.status})`);
      }
      setRequirements((prev) =>
        prev.map((r) =>
          r.id === id ? { ...r, status: "PLANNING", failureReason: null } : r,
        ),
      );
      await fetchRequirements(selectedProjectId);
    } finally {
      setRetryingId(null);
    }
  };

  const handleSync = async (id: string) => {
    setSyncingId(id);
    setBannerError(null);
    try {
      const res = await fetch(`/api/requirements/${id}/sync`, { method: "POST" });
      if (res.status === 401) {
        router.push("/login");
        return;
      }
      if (!res.ok) {
        const errBody = (await res.json().catch(() => ({}))) as { error?: string };
        throw new Error(errBody.error || `Sync failed (${res.status})`);
      }
      await fetchRequirements(selectedProjectId);
    } catch (err: unknown) {
      setBannerError(err instanceof Error ? err.message : "Sync failed");
    } finally {
      setSyncingId(null);
    }
  };

  useEffect(() => {
    if (!openComposer) {
      return;
    }
    const params = new URLSearchParams(window.location.search);
    if (params.get("compose") !== "1") {
      return;
    }
    params.delete("compose");
    const next = params.toString();
    const path = window.location.pathname;
    window.history.replaceState(null, "", next ? `${path}?${next}` : path);
  }, [openComposer]);

  useEffect(() => {
    const openComposer = () => {
      if (projects.length > 0) {
        setModalOpen(true);
      }
    };
    window.addEventListener("af:new-requirement", openComposer);
    return () => window.removeEventListener("af:new-requirement", openComposer);
  }, [projects.length]);

  const kpis = useMemo(() => {
    const total = requirements.length;
    const awaitingPlan = requirements.filter(
      (r) => r.status === "AWAITING_PLAN_APPROVAL",
    ).length;
    const deployed = requirements.filter(
      (r) => r.status === "DEPLOYED" || r.status === "READY_FOR_LOCAL",
    ).length;
    const failed = requirements.filter((r) => r.status === "FAILED").length;
    const inProgress = requirements.filter(
      (r) =>
        r.status !== "DEPLOYED" &&
        r.status !== "READY_FOR_LOCAL" &&
        r.status !== "FAILED" &&
        r.status !== "AWAITING_PLAN_APPROVAL",
    ).length;
    return { total, inProgress, awaitingPlan, deployed, failed };
  }, [requirements]);

  const defaultProjectId =
    selectedProjectId !== "all"
      ? Number(selectedProjectId)
      : (projects[0]?.id ?? null);

  const hasProjects = projects.length > 0;

  const needsAction = requirements.filter((item) =>
    ["AWAITING_PLAN_APPROVAL", "IN_REVIEW", "FAILED"].includes(item.status),
  );
  const activeRuns = requirements.filter((item) =>
    ["RECEIVED", "PLANNING", "PLAN_APPROVED", "CODING", "DEPLOYING"].includes(item.status),
  );
  const recentDeploys = requirements.filter((item) => item.latestDeployment);
  const activeRunsPreview = activeRuns.slice(0, 5);
  const recentDeploysPreview = recentDeploys.slice(0, 5);

  return (
    <div className="space-y-6">
      <PageHeading
        eyebrow="Control plane"
        title="Mission Control"
        description="Active runs, approvals, and deployments from the current project filter."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <select
              value={selectedProjectId}
              onChange={(e) => handleProjectChange(e.target.value)}
              aria-label="Filter by project"
              className="h-8 rounded-lg border border-border bg-card px-2 text-sm"
            >
              <option value="all">All Projects</option>
              {projects.map((p) => (
                <option key={p.id} value={String(p.id)}>
                  {p.repoOwner}/{p.repoName}
                </option>
              ))}
            </select>
            {selectedProjectId !== "all" && (
              <Link href={`/projects/${selectedProjectId}`} className="text-sm text-primary">
                Project settings
              </Link>
            )}
            <button
              type="button"
              disabled={refreshing}
              onClick={() => fetchRequirements(selectedProjectId)}
              className="h-8 rounded-lg border border-border bg-card px-3 text-sm disabled:opacity-50"
            >
              {refreshing ? "Refreshing..." : "Refresh"}
            </button>
            <button
              type="button"
              disabled={!hasProjects}
              onClick={() => setModalOpen(true)}
              className="h-8 rounded-lg bg-primary px-3 text-sm font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-50"
            >
              + New Requirement
            </button>
          </div>
        }
      />

      {bannerError && (
        <div role="alert" className="af-security-banner">
          {bannerError}
        </div>
      )}

      {!hasProjects && <EmptyProjectsOnboarding />}

      <section>
        <div className="af-eyebrow">Needs your action</div>
        {needsAction.length === 0 ? (
          <p className="text-sm text-muted-foreground">Nothing is waiting on you.</p>
        ) : (
          <div className="af-action-grid">
            {needsAction.map((item) => (
              <Link
                key={item.id}
                href={`/requirements/${item.id}`}
                className="af-action-card flex flex-col gap-2"
              >
                <span className="af-status" data-tone={statusTone(item.status)}>
                  {item.status.replaceAll("_", " ")}
                </span>
                <strong>{item.title}</strong>
                <span>
                  {item.project ? `${item.project.repoOwner}/${item.project.repoName}` : "No project"}
                  {item.failureReason ? ` · ${item.failureReason}` : ""}
                </span>
              </Link>
            ))}
          </div>
        )}
      </section>

      <section className="af-metrics analytics-metrics">
        <Metric label="Total" value={kpis.total} />
        <Metric label="In progress" value={kpis.inProgress} />
        <Metric label="Awaiting plan" value={kpis.awaitingPlan} />
        <Metric label="Deployed" value={kpis.deployed} />
        <Metric label="Failed" value={kpis.failed} />
      </section>

      <section className="rounded-xl border border-border bg-card p-4">
        <h2 className="mb-3 flex flex-wrap items-center gap-2 text-sm font-medium">
          Active autonomous runs
          {activeRuns.length > 0 && (
            <span className="af-status" data-tone="neutral">
              {activeRuns.length}
            </span>
          )}
        </h2>
        {activeRuns.length === 0 ? (
          <p className="text-sm text-muted-foreground">No runs are currently in flight.</p>
        ) : (
          <div className="af-run-list">
            {activeRunsPreview.map((item) => (
              <div
                key={item.id}
                className="af-run-row flex flex-wrap items-center justify-between gap-4"
              >
                <div className="min-w-0">
                  <Link href={`/requirements/${item.id}`} className="font-medium text-foreground">
                    {item.title}
                  </Link>
                  <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                    <span className="af-status" data-tone={statusTone(item.status)}>
                      {item.status.replaceAll("_", " ")}
                    </span>
                    <span>{item.slug}</span>
                  </div>
                  <div className="mt-2">
                    <RunProgress status={item.status} />
                  </div>
                </div>
                {item.planTrackingUrl ? (
                  <ExternalLink href={item.planTrackingUrl}>Track Plan Agent ↗</ExternalLink>
                ) : (
                  <span className="text-xs text-muted-foreground">No plan tracking URL</span>
                )}
              </div>
            ))}
          </div>
        )}
      </section>

      <section className="rounded-xl border border-border bg-card p-4">
        <h2 className="mb-3 flex flex-wrap items-center gap-2 text-sm font-medium">
          Recent deployments
          {recentDeploys.length > 0 && (
            <span className="af-status" data-tone="neutral">
              {recentDeploys.length}
            </span>
          )}
        </h2>
        {recentDeploys.length === 0 ? (
          <p className="text-sm text-muted-foreground">No deployment records in this view.</p>
        ) : (
          <div className="af-deploy-list">
            {recentDeploysPreview.map((item) => (
              <div key={item.id} className="flex flex-wrap items-center justify-between gap-2 text-sm">
                <span className="min-w-0 truncate">{item.title}</span>
                <span className="font-mono text-xs text-muted-foreground">
                  {item.latestDeployment?.deployStatus ?? "unknown"} ·{" "}
                  {item.latestDeployment?.smokeTestStatus ?? "PENDING"}
                </span>
                <ExternalLink href={item.latestDeployment?.stagingUrl}>Staging</ExternalLink>
              </div>
            ))}
          </div>
        )}
      </section>

      <section className="rounded-xl border border-border bg-card p-4">
        <h2 className="mb-3 text-sm font-medium">Pipeline table</h2>
        <RequirementsTable
          requirements={requirements}
          syncingId={syncingId}
          retryingId={retryingId}
          onSync={handleSync}
          onRetry={handleRetry}
        />
      </section>

      <NewRequirementModal
        isOpen={modalOpen}
        projects={projects}
        defaultProjectId={defaultProjectId}
        onClose={() => setModalOpen(false)}
        onCreated={() => void fetchRequirements(selectedProjectId)}
      />
    </div>
  );
}
