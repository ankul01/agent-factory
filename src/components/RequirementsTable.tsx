"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { getSafeCursorUrl } from "@/lib/cursor";
import { buildLocalTestCommand } from "@/lib/factory-config";
import { CopyLocalTestCommand, DeployModeBadge } from "./CopyLocalTestCommand";
import { FailedRequirementCell } from "./FailedRequirementCell";
import { qaStatusDisplay } from "@/lib/qa-status";
import { safeHttpUrl } from "@/components/console/presentation";
import { StatusBadge } from "./StatusBadge";

export function SyncRequirementButton({ requirementId }: { requirementId: string }) {
  const router = useRouter();
  const [syncing, setSyncing] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSync = async () => {
    setSyncing(true);
    setError(null);
    try {
      const res = await fetch(`/api/requirements/${requirementId}/sync`, {
        method: "POST",
      });
      if (!res.ok) {
        const body = (await res.json().catch(() => ({}))) as { error?: string };
        setError(body.error ?? `Sync failed (${res.status})`);
        return;
      }
      router.refresh();
    } catch {
      setError("Network error");
    } finally {
      setSyncing(false);
    }
  };

  return (
    <div className="inline-flex items-center gap-2">
      {error && <span className="text-xs text-rose-600">{error}</span>}
      <button
        type="button"
        disabled={syncing}
        onClick={handleSync}
        className="rounded-lg border border-border bg-card px-3 py-1.5 text-sm font-medium text-foreground hover:bg-muted disabled:opacity-50"
      >
        {syncing ? "Syncing..." : "Sync Now"}
      </button>
    </div>
  );
}

export interface RequirementListItem {
  id: string;
  projectId: number;
  title: string;
  slug: string;
  status: string;
  failureReason: string | null;
  createdAt: string;
  planTrackingUrl?: string | null;
  project: {
    id: number;
    name: string;
    repoOwner: string;
    repoName: string;
    defaultBranch?: string;
    deployMode?: "cloud" | "local";
  } | null;
  latestPlanRun: {
    id: string;
    status: string;
    prNumber: number | null;
    prUrl: string | null;
    ghRunUrl: string | null;
    openQuestionsCount: number;
    modelUsed: string | null;
  } | null;
  codingTasks: Array<{
    id: string;
    status: string;
    branchName?: string | null;
    cursorAgentId?: string | null;
    cursorTrackingUrl: string | null;
    prNumber: number | null;
    prUrl: string | null;
  }>;
  latestReviewRun: {
    id: string;
    testStatus: string;
    verdict: string;
    p0Count: number;
    p1Count: number;
    commentUrl: string | null;
  } | null;
  latestQaRun?: {
    id: string;
    testStatus: string;
    securityStatus: string;
    verdict: string;
    attempt: number;
    p0Count: number;
    p1Count: number;
    commentUrl: string | null;
    ghRunUrl?: string | null;
  } | null;
  latestDeployment: {
    id: string;
    releaseTag: string | null;
    releaseUrl: string | null;
    commitSha: string | null;
    deployProvider: string | null;
    deployEnvironment: string | null;
    stagingUrl: string | null;
    deployStatus: string | null;
    smokeTestStatus: string;
    smokeTestLatencyMs: number | null;
    deployRunUrl: string | null;
  } | null;
}

interface RequirementsTableProps {
  requirements: RequirementListItem[];
  syncingId: string | null;
  retryingId: string | null;
  onSync: (id: string) => void;
  onRetry: (id: string) => Promise<void>;
}

export function RequirementsTable({
  requirements,
  syncingId,
  retryingId,
  onSync,
  onRetry,
}: RequirementsTableProps) {
  const [expandedIds, setExpandedIds] = useState<Set<string>>(new Set());
  const [retryErrors, setRetryErrors] = useState<Record<string, string>>({});

  const toggleExpanded = (id: string) => {
    setExpandedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) {
        next.delete(id);
      } else {
        next.add(id);
      }
      return next;
    });
  };

  const handleRetry = async (id: string) => {
    setRetryErrors((prev) => {
      const next = { ...prev };
      delete next[id];
      return next;
    });
    try {
      await onRetry(id);
    } catch (err: unknown) {
      setRetryErrors((prev) => ({
        ...prev,
        [id]: err instanceof Error ? err.message : "Retry failed",
      }));
    }
  };
  if (requirements.length === 0) {
    return (
      <div className="rounded-xl border border-dashed border-border bg-card p-12 text-center">
        <p className="text-sm font-medium text-foreground">No requirements submitted yet.</p>
        <p className="mt-1 text-xs text-muted-foreground">
          Click &ldquo;+ New Requirement&rdquo; to dispatch a planner workflow.
        </p>
      </div>
    );
  }

  return (
    <div className="overflow-x-auto rounded-xl border border-border bg-card shadow-sm">
      <table className="min-w-full divide-y divide-border text-left text-sm">
        <thead className="bg-muted text-xs font-semibold uppercase tracking-wider text-muted-foreground">
          <tr>
            <th className="px-4 py-3">Requirement</th>
            <th className="px-4 py-3">Status</th>
            <th className="px-4 py-3">Plan</th>
            <th className="px-4 py-3">Coding (Cursor)</th>
            <th className="px-4 py-3">Review</th>
            <th className="px-4 py-3">QA</th>
            <th className="px-4 py-3">Deploy</th>
            <th className="px-4 py-3 text-right">Actions</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-border bg-card">
          {requirements.map((req) => {
            const primaryTask = req.codingTasks[0] ?? null;
            const isSyncing = syncingId === req.id;
            const isRetrying = retryingId === req.id;
            const isExpanded = expandedIds.has(req.id);
            const fallbackRunUrl = req.latestPlanRun?.ghRunUrl ?? null;

            return (
              <tr key={req.id} className="hover:bg-muted/70">
                <td className="px-4 py-3 align-top">
                  <Link
                    href={`/requirements/${req.id}`}
                    className="font-semibold text-foreground hover:text-info hover:underline"
                  >
                    {req.title}
                  </Link>
                  <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                    <span className="rounded bg-muted px-1.5 py-0.5 font-mono text-foreground">
                      {req.slug}
                    </span>
                    {req.project && (
                      <span className="inline-flex items-center gap-1.5">
                        {req.project.repoOwner}/{req.project.repoName}
                        {req.project.deployMode === "local" && (
                          <DeployModeBadge deployMode="local" />
                        )}
                      </span>
                    )}
                    <span>{new Date(req.createdAt).toLocaleString()}</span>
                  </div>
                </td>

                <td className="px-4 py-3 align-top">
                  <StatusBadge status={req.status} />
                  {req.project?.deployMode === "local" &&
                    (req.status === "READY_FOR_LOCAL" ||
                      (req.status === "IN_REVIEW" && Boolean(primaryTask?.branchName))) && (
                      <CopyLocalTestCommand
                        command={buildLocalTestCommand(
                          primaryTask?.branchName ?? null,
                          primaryTask?.status === "MERGED",
                          req.project.defaultBranch ?? "main",
                        )}
                      />
                    )}
                  {req.status === "FAILED" && (
                    <FailedRequirementCell
                      requirementId={req.id}
                      failureReason={req.failureReason}
                      fallbackRunUrl={fallbackRunUrl}
                      expanded={isExpanded}
                    />
                  )}
                </td>

                <td className="px-4 py-3 align-top">
                  {(() => {
                    const planCursorUrl = getSafeCursorUrl(req.planTrackingUrl);
                    if (!req.latestPlanRun && !planCursorUrl) {
                      return <span className="text-xs text-muted-foreground">—</span>;
                    }
                    return (
                      <div className="space-y-1">
                        {req.latestPlanRun && (
                          <StatusBadge status={req.latestPlanRun.status} />
                        )}
                        <div className="flex flex-wrap items-center gap-2 text-xs">
                          {planCursorUrl && (
                            <a
                              href={planCursorUrl}
                              target="_blank"
                              rel="noopener noreferrer"
                              onClick={(e) => e.stopPropagation()}
                              aria-label={`Open Cursor Cloud Agent planning progress for ${req.title}`}
                              className="rounded-sm font-medium text-violet-700 hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-violet-600"
                            >
                              Track Plan Agent ↗
                            </a>
                          )}
                          {req.latestPlanRun?.prUrl && (
                            <a
                              href={req.latestPlanRun.prUrl}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="font-medium text-sky-700 hover:underline"
                            >
                              Plan PR #{req.latestPlanRun.prNumber}
                            </a>
                          )}
                          {req.latestPlanRun?.ghRunUrl && (
                            <a
                              href={req.latestPlanRun.ghRunUrl}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="text-muted-foreground hover:underline"
                            >
                              Run
                            </a>
                          )}
                          {req.latestPlanRun && req.latestPlanRun.openQuestionsCount > 0 && (
                            <span className="rounded bg-amber-50 px-1.5 py-0.5 text-amber-800">
                              {req.latestPlanRun.openQuestionsCount} Qs
                            </span>
                          )}
                          {req.latestPlanRun?.modelUsed && (
                            <span className="font-mono text-muted-foreground">
                              {req.latestPlanRun.modelUsed}
                            </span>
                          )}
                        </div>
                      </div>
                    );
                  })()}
                </td>

                <td className="px-4 py-3 align-top">
                  {primaryTask ? (
                    (() => {
                      const cursorUrl = getSafeCursorUrl(
                        primaryTask.cursorTrackingUrl,
                        primaryTask.cursorAgentId,
                      );
                      return (
                        <div className="space-y-1">
                          <StatusBadge status={primaryTask.status} />
                          <div className="flex flex-wrap items-center gap-2 text-xs">
                            {cursorUrl && (
                              <a
                                href={cursorUrl}
                                target="_blank"
                                rel="noopener noreferrer"
                                onClick={(e) => e.stopPropagation()}
                                aria-label={`Open Cursor Cloud Agent progress for ${req.title}`}
                                className="rounded-sm font-medium text-violet-700 hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-violet-600"
                              >
                                Track Cursor Agent ↗
                              </a>
                            )}
                            {primaryTask.prUrl && (
                              <a
                                href={primaryTask.prUrl}
                                target="_blank"
                                rel="noopener noreferrer"
                                onClick={(e) => e.stopPropagation()}
                                className="font-medium text-sky-700 hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-sky-600 rounded-sm"
                              >
                                Code PR #{primaryTask.prNumber}
                              </a>
                            )}
                          </div>
                        </div>
                      );
                    })()
                  ) : (
                    <span className="text-xs text-muted-foreground">—</span>
                  )}
                </td>

                <td className="px-4 py-3 align-top">
                  {req.latestReviewRun ? (
                    <div className="space-y-1">
                      <div className="flex flex-wrap items-center gap-1">
                        <StatusBadge status={req.latestReviewRun.testStatus} />
                        <StatusBadge status={req.latestReviewRun.verdict} />
                      </div>
                      <div className="flex items-center gap-2 text-xs text-muted-foreground">
                        <span>P0:{req.latestReviewRun.p0Count}</span>
                        <span>P1:{req.latestReviewRun.p1Count}</span>
                        {req.latestReviewRun.commentUrl && (
                          <a
                            href={req.latestReviewRun.commentUrl}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="font-medium text-sky-700 hover:underline"
                          >
                            Comment
                          </a>
                        )}
                      </div>
                    </div>
                  ) : (
                    <span className="text-xs text-muted-foreground">—</span>
                  )}
                </td>

                <td className="px-4 py-3 align-top">
                  {(() => {
                    const qa = qaStatusDisplay(req.latestQaRun);
                    if (qa.verdict === "—") {
                      return <span className="text-xs text-muted-foreground">—</span>;
                    }
                    const qaCommentUrl = safeHttpUrl(req.latestQaRun?.commentUrl);
                    const qaRunUrl = safeHttpUrl(req.latestQaRun?.ghRunUrl);
                    return (
                      <div className="space-y-1">
                        <div className="flex flex-wrap items-center gap-1">
                          <StatusBadge status={qa.verdict} />
                          <StatusBadge status={qa.security} />
                        </div>
                        <div className="flex items-center gap-2 text-xs text-muted-foreground">
                          <span>{qa.attemptLabel}</span>
                          {qa.escalated ? <span>escalated</span> : null}
                          {qaCommentUrl ? (
                            <a
                              href={qaCommentUrl}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="font-medium text-sky-700 hover:underline"
                            >
                              Comment
                            </a>
                          ) : null}
                          {qaRunUrl ? (
                            <a
                              href={qaRunUrl}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="text-muted-foreground hover:underline"
                            >
                              Run
                            </a>
                          ) : null}
                        </div>
                      </div>
                    );
                  })()}
                </td>

                <td className="px-4 py-3 align-top">
                  {req.latestDeployment ? (
                    <div className="space-y-1.5">
                      <div className="flex flex-wrap items-center gap-1.5">
                        {req.latestDeployment.deployStatus ? (
                          <span
                            className={`inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset ${
                              req.latestDeployment.deployStatus === "live"
                                ? "bg-emerald-100 text-emerald-800 ring-emerald-300"
                                : req.latestDeployment.deployStatus === "deploying"
                                  ? "animate-pulse bg-amber-100 text-amber-800 ring-amber-300"
                                  : "bg-rose-100 text-rose-800 ring-rose-300"
                            }`}
                          >
                            {req.latestDeployment.deployStatus}
                          </span>
                        ) : (
                          <StatusBadge status={req.latestDeployment.smokeTestStatus} />
                        )}

                        {req.latestDeployment.deployProvider && (
                          <span className="rounded bg-muted px-1.5 py-0.5 text-[11px] font-medium text-foreground">
                            {req.latestDeployment.deployProvider === "render"
                              ? "Render Free · GHCR"
                              : req.latestDeployment.deployProvider}
                          </span>
                        )}
                      </div>

                      {req.latestDeployment.stagingUrl && (
                        <div>
                          <a
                            href={req.latestDeployment.stagingUrl}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="inline-flex items-center gap-1 text-xs font-medium text-emerald-700 hover:underline"
                          >
                            <span>Live Staging</span>
                            <svg
                              className="h-3 w-3"
                              fill="none"
                              viewBox="0 0 24 24"
                              stroke="currentColor"
                              strokeWidth={2}
                            >
                              <path
                                strokeLinecap="round"
                                strokeLinejoin="round"
                                d="M13.5 6H5.25A2.25 2.25 0 003 8.25v10.5A2.25 2.25 0 005.25 21h10.5A2.25 2.25 0 0018 18.75V10.5m-10.5 6L21 3m0 0h-5.25M21 3v5.25"
                              />
                            </svg>
                          </a>
                        </div>
                      )}

                      <div className="flex flex-wrap items-center gap-2 text-xs">
                        {req.latestDeployment.smokeTestStatus === "PASSED" && (
                          <span className="rounded bg-emerald-50 px-1.5 py-0.5 font-mono text-[11px] text-emerald-800">
                            {req.latestDeployment.smokeTestLatencyMs !== null
                              ? `200 OK · ${req.latestDeployment.smokeTestLatencyMs}ms`
                              : "200 OK"}
                          </span>
                        )}
                        {req.latestDeployment.smokeTestStatus === "FAILED" && (
                          <span className="rounded bg-rose-50 px-1.5 py-0.5 text-[11px] font-medium text-rose-800">
                            Smoke Failed
                          </span>
                        )}
                        {req.latestDeployment.commitSha && (
                          <span className="font-mono text-[11px] text-muted-foreground">
                            {req.latestDeployment.commitSha.slice(0, 7)}
                          </span>
                        )}
                        {req.latestDeployment.deployRunUrl && (
                          <a
                            href={req.latestDeployment.deployRunUrl}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="text-muted-foreground hover:underline"
                          >
                            Run
                          </a>
                        )}
                        {req.latestDeployment.releaseTag && req.latestDeployment.releaseUrl && (
                          <a
                            href={req.latestDeployment.releaseUrl}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="font-mono font-medium text-emerald-700 hover:underline"
                          >
                            {req.latestDeployment.releaseTag}
                          </a>
                        )}
                      </div>
                    </div>
                  ) : (
                    <span className="text-xs text-muted-foreground">—</span>
                  )}
                </td>

                <td className="px-4 py-3 text-right align-top">
                  <div className="inline-flex flex-col items-end gap-1">
                    <div className="inline-flex items-center gap-2">
                      {req.status === "FAILED" && (
                        <button
                          type="button"
                          disabled={isRetrying || isSyncing}
                          onClick={() => void handleRetry(req.id)}
                          className="rounded-md border border-rose-300 bg-rose-50 px-2.5 py-1 text-xs font-medium text-rose-800 hover:bg-rose-100 disabled:opacity-50"
                        >
                          {isRetrying ? "Retrying…" : "Retry"}
                        </button>
                      )}
                      <button
                        type="button"
                        disabled={isSyncing || isRetrying}
                        onClick={() => onSync(req.id)}
                        className="rounded-md border border-border bg-card px-2.5 py-1 text-xs font-medium text-foreground hover:bg-muted disabled:opacity-50"
                      >
                        {isSyncing ? "Syncing..." : "Sync"}
                      </button>
                      {req.status === "FAILED" && (
                        <button
                          type="button"
                          onClick={() => toggleExpanded(req.id)}
                          className="rounded-md border border-border bg-card px-2.5 py-1 text-xs font-medium text-foreground hover:bg-muted"
                        >
                          {isExpanded ? "Hide" : "More"}
                        </button>
                      )}
                      <Link
                        href={`/requirements/${req.id}`}
                        className="rounded-md bg-primary px-2.5 py-1 text-xs font-medium text-primary-foreground hover:bg-primary/90"
                      >
                        Details
                      </Link>
                    </div>
                    {retryErrors[req.id] && (
                      <span className="max-w-[180px] text-right text-xs text-rose-600">
                        {retryErrors[req.id]}
                      </span>
                    )}
                  </div>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
