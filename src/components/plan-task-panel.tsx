"use client";

import { useCallback, useEffect, useId, useState } from "react";

export type PlanTaskType = "ui" | "api" | "db" | "engine" | "infra" | "general";

export interface PlanTask {
  id: string;
  title: string;
  type: PlanTaskType;
  description: string;
  depends_on: string[];
  owned_paths: string[];
  skills: string[];
  acceptance_criteria: string[];
}

export interface PlanManifest {
  plan_id: string;
  slug: string;
  requirement: string;
  tasks: PlanTask[];
}

export type PlanActionType = "revise" | "fix" | "approve-merge";

export type PlanPrState = "draft" | "open" | "closed" | "merged";
export type CodePrState = "open" | "closed" | "merged";

export interface PlanTaskPanelProps {
  owner: string;
  repo: string;
  planPath?: string;
  refName?: string;
  planPrNumber?: number;
  planPrState?: PlanPrState;
  codePrNumber?: number;
  codePrState?: CodePrState;
  onActionComplete?: (action: PlanActionType) => void;
}

type LoadState = "idle" | "loading" | "loaded" | "empty" | "error";

const TYPE_BADGE_STYLES: Record<PlanTaskType, string> = {
  ui: "bg-violet-100 text-violet-800 ring-violet-300",
  api: "bg-sky-100 text-sky-800 ring-sky-300",
  db: "bg-amber-100 text-amber-800 ring-amber-300",
  engine: "bg-emerald-100 text-emerald-800 ring-emerald-300",
  infra: "bg-rose-100 text-rose-800 ring-rose-300",
  general: "bg-muted text-foreground ring-border",
};

function isPlanPrActive(state: PlanPrState | undefined): boolean {
  return state === "draft" || state === "open";
}

function isCodePrOpen(state: CodePrState | undefined): boolean {
  return state === "open";
}

interface ManifestResponse {
  manifest: PlanManifest | null;
  available: boolean;
  error?: string;
}

interface ActionResponse {
  ok?: boolean;
  error?: string;
}

export function PlanTaskPanel({
  owner,
  repo,
  planPath,
  refName,
  planPrNumber,
  planPrState,
  codePrNumber,
  codePrState,
  onActionComplete,
}: PlanTaskPanelProps) {
  const panelId = useId();
  const [loadState, setLoadState] = useState<LoadState>("idle");
  const [manifest, setManifest] = useState<PlanManifest | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [expandedTasks, setExpandedTasks] = useState<Record<string, boolean>>({});

  const [reviseFeedback, setReviseFeedback] = useState("");
  const [fixFeedback, setFixFeedback] = useState("");
  const [submittingAction, setSubmittingAction] = useState<PlanActionType | null>(null);
  const [actionStatus, setActionStatus] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const canFetchManifest =
    owner.trim() !== "" &&
    repo.trim() !== "" &&
    (planPath?.trim() ?? "") !== "" &&
    (refName?.trim() ?? "") !== "";

  const loadManifest = useCallback(
    async (signal: AbortSignal) => {
      if (!planPath || !refName) {
        return;
      }

      setLoadState("loading");
      setErrorMessage(null);

      const params = new URLSearchParams({
        owner,
        repo,
        planPath,
        ref: refName,
      });

      try {
        const res = await fetch(`/api/plans/manifest?${params.toString()}`, {
          cache: "no-store",
          signal,
        });

        if (res.status === 401) {
          setLoadState("error");
          setErrorMessage("You are not signed in. Please log in and try again.");
          return;
        }

        const data = (await res.json()) as ManifestResponse;

        if (!res.ok) {
          setLoadState("error");
          setErrorMessage(data.error ?? "Failed to load plan manifest");
          return;
        }

        if (!data.available || !data.manifest) {
          setManifest(null);
          setLoadState("empty");
          return;
        }

        setManifest(data.manifest);
        setLoadState("loaded");
      } catch (err: unknown) {
        if (err instanceof Error && err.name === "AbortError") {
          return;
        }
        setLoadState("error");
        setErrorMessage("Failed to load plan manifest");
      }
    },
    [owner, repo, planPath, refName],
  );

  useEffect(() => {
    if (!canFetchManifest) {
      return;
    }

    const controller = new AbortController();
    // eslint-disable-next-line react-hooks/set-state-in-effect -- manifest fetch on prop change
    void loadManifest(controller.signal);
    return () => controller.abort();
  }, [canFetchManifest, loadManifest]);

  const effectiveLoadState: LoadState = canFetchManifest ? loadState : "empty";
  const effectiveManifest =
    effectiveLoadState === "loaded" ? manifest : null;

  const handleRetry = () => {
    if (!canFetchManifest) {
      return;
    }
    const controller = new AbortController();
    void loadManifest(controller.signal);
  };

  const postAction = async (action: PlanActionType, feedback?: string) => {
    const prNumber =
      action === "fix" ? codePrNumber : planPrNumber;

    if (prNumber === undefined) {
      setActionError("No pull request is available for this action.");
      return;
    }

    setSubmittingAction(action);
    setActionStatus(null);
    setActionError(null);

    try {
      const res = await fetch("/api/plans/actions", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          owner,
          repo,
          prNumber,
          action,
          ...(feedback !== undefined ? { feedback } : {}),
        }),
      });

      const data = (await res.json().catch(() => ({}))) as ActionResponse;

      if (!res.ok) {
        setActionError(data.error ?? `Action failed (${res.status})`);
        return;
      }

      if (action === "revise") {
        setReviseFeedback("");
        setActionStatus("Revise feedback posted successfully.");
      } else if (action === "fix") {
        setFixFeedback("");
        setActionStatus("Fix feedback posted successfully.");
      } else {
        setActionStatus("Plan pull request merged successfully.");
      }

      onActionComplete?.(action);
    } catch {
      setActionError("Failed to submit action. Please try again.");
    } finally {
      setSubmittingAction(null);
    }
  };

  const toggleCriteria = (taskId: string) => {
    setExpandedTasks((prev) => ({
      ...prev,
      [taskId]: !prev[taskId],
    }));
  };

  const showPlanActions =
    planPrNumber !== undefined && isPlanPrActive(planPrState);
  const showCodeActions =
    codePrNumber !== undefined && isCodePrOpen(codePrState);

  return (
    <section
      className="rounded-xl border border-border bg-card shadow-sm"
      aria-labelledby={`${panelId}-heading`}
    >
      <header className="border-b border-border px-4 py-3 sm:px-5">
        <h2
          id={`${panelId}-heading`}
          className="text-base font-semibold text-foreground"
        >
          Plan tasks & actions
        </h2>
        <p className="mt-1 text-sm text-muted-foreground">
          Inspect atomic tasks from the plan manifest and trigger plan workflow actions.
        </p>
      </header>

      <div className="space-y-4 px-4 py-4 sm:px-5">
        {effectiveLoadState === "loading" && (
          <div
            role="status"
            aria-busy="true"
            className="animate-pulse space-y-3 rounded-lg border border-border bg-card p-4"
          >
            <div className="h-4 w-1/3 rounded bg-border" />
            <div className="h-3 w-full rounded bg-border" />
            <div className="h-3 w-5/6 rounded bg-border" />
            <span className="sr-only">Loading plan manifest…</span>
          </div>
        )}

        {effectiveLoadState === "empty" && (
          <p className="rounded-lg border border-dashed border-border bg-muted px-4 py-6 text-sm text-muted-foreground">
            No <code className="text-xs">.plan.json</code> task manifest is available for this
            plan yet. Provide <span className="font-medium">planPath</span> and{" "}
            <span className="font-medium">refName</span> when the companion manifest exists on the
            branch.
          </p>
        )}

        {effectiveLoadState === "error" && (
          <div role="alert" className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3">
            <p className="text-sm font-medium text-rose-800">
              {errorMessage ?? "Could not load plan manifest"}
            </p>
            <button
              type="button"
              onClick={handleRetry}
              className="mt-3 rounded-md bg-rose-800 px-3 py-1.5 text-sm font-medium text-white hover:bg-rose-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-500 focus-visible:ring-offset-2"
            >
              Retry
            </button>
          </div>
        )}

        {effectiveLoadState === "loaded" && effectiveManifest && (
          <div className="space-y-4">
            <div className="rounded-lg border border-border bg-muted px-4 py-3">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-sm font-semibold text-foreground">{effectiveManifest.slug}</span>
                <span className="inline-flex items-center rounded-full bg-indigo-100 px-2 py-0.5 text-xs font-medium text-indigo-800 ring-1 ring-inset ring-indigo-300">
                  {effectiveManifest.tasks.length} task{effectiveManifest.tasks.length === 1 ? "" : "s"}
                </span>
              </div>
              <p className="mt-1 font-mono text-xs text-muted-foreground">{effectiveManifest.plan_id}</p>
              <p className="mt-2 text-sm text-foreground">{effectiveManifest.requirement}</p>
            </div>

            <ul className="space-y-3" role="list">
              {effectiveManifest.tasks.map((task) => {
                const criteriaId = `${panelId}-criteria-${task.id}`;
                const expanded = expandedTasks[task.id] ?? false;
                return (
                  <li
                    key={task.id}
                    className="rounded-lg border border-border p-4"
                  >
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div>
                        <p className="font-mono text-xs text-muted-foreground">{task.id}</p>
                        <h3 className="text-sm font-semibold text-foreground">{task.title}</h3>
                      </div>
                      <span
                        className={`inline-flex shrink-0 items-center rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset ${TYPE_BADGE_STYLES[task.type]}`}
                      >
                        {task.type}
                      </span>
                    </div>

                    {task.description.trim() !== "" && (
                      <p className="mt-2 text-sm text-muted-foreground">{task.description}</p>
                    )}

                    <div className="mt-3 flex flex-wrap gap-1.5">
                      {task.depends_on.length === 0 ? (
                        <span className="text-xs text-muted-foreground">No dependencies</span>
                      ) : (
                        task.depends_on.map((dep) => (
                          <span
                            key={dep}
                            className="rounded-md bg-muted px-2 py-0.5 font-mono text-xs text-foreground"
                          >
                            {dep}
                          </span>
                        ))
                      )}
                    </div>

                    {task.skills.length > 0 && (
                      <div className="mt-2 flex flex-wrap gap-1.5">
                        {task.skills.map((skill) => (
                          <span
                            key={skill}
                            className="rounded-full bg-cyan-50 px-2 py-0.5 text-xs text-cyan-800 ring-1 ring-inset ring-cyan-200"
                          >
                            {skill}
                          </span>
                        ))}
                      </div>
                    )}

                    {task.owned_paths.length > 0 && (
                      <ul className="mt-3 flex flex-wrap gap-1.5" role="list">
                        {task.owned_paths.map((path) => (
                          <li
                            key={path}
                            className="max-w-full break-all rounded border border-border bg-card px-2 py-0.5 font-mono text-xs text-foreground"
                          >
                            {path}
                          </li>
                        ))}
                      </ul>
                    )}

                    {task.acceptance_criteria.length > 0 && (
                      <div className="mt-3 border-t border-border pt-3">
                        <button
                          type="button"
                          id={`${panelId}-toggle-${task.id}`}
                          aria-expanded={expanded}
                          aria-controls={criteriaId}
                          onClick={() => toggleCriteria(task.id)}
                          className="text-sm font-medium text-indigo-700 hover:text-indigo-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500 focus-visible:ring-offset-2"
                        >
                          {expanded ? "Hide" : "Show"} acceptance criteria (
                          {task.acceptance_criteria.length})
                        </button>
                        {expanded && (
                          <ul
                            id={criteriaId}
                            className="mt-2 list-disc space-y-1 pl-5 text-sm text-foreground"
                          >
                            {task.acceptance_criteria.map((item, index) => (
                              <li key={`${task.id}-ac-${index}`}>{item}</li>
                            ))}
                          </ul>
                        )}
                      </div>
                    )}
                  </li>
                );
              })}
            </ul>
          </div>
        )}

        {(showPlanActions || showCodeActions) && (
          <PlanActionBar
            actionStatus={actionStatus}
            actionError={actionError}
            showPlanActions={showPlanActions}
            showCodeActions={showCodeActions}
            planPrNumber={planPrNumber}
            codePrNumber={codePrNumber}
            reviseFeedback={reviseFeedback}
            fixFeedback={fixFeedback}
            submittingAction={submittingAction}
            onReviseFeedbackChange={setReviseFeedback}
            onFixFeedbackChange={setFixFeedback}
            onRevise={() => void postAction("revise", reviseFeedback)}
            onApproveMerge={() => void postAction("approve-merge")}
            onFix={() => void postAction("fix", fixFeedback)}
          />
        )}
      </div>
    </section>
  );
}

interface ActionBarProps {
  actionStatus: string | null;
  actionError: string | null;
  showPlanActions: boolean;
  showCodeActions: boolean;
  planPrNumber?: number;
  codePrNumber?: number;
  reviseFeedback: string;
  fixFeedback: string;
  submittingAction: PlanActionType | null;
  onReviseFeedbackChange: (value: string) => void;
  onFixFeedbackChange: (value: string) => void;
  onRevise: () => void;
  onApproveMerge: () => void;
  onFix: () => void;
}

function PlanActionBar({
  actionStatus,
  actionError,
  showPlanActions,
  showCodeActions,
  planPrNumber,
  codePrNumber,
  reviseFeedback,
  fixFeedback,
  submittingAction,
  onReviseFeedbackChange,
  onFixFeedbackChange,
  onRevise,
  onApproveMerge,
  onFix,
}: ActionBarProps) {
  const busy = submittingAction !== null;

  return (
    <div className="space-y-4 border-t border-border pt-4">
      <h3 className="text-sm font-semibold text-foreground">Actions</h3>

      {actionStatus && (
        <p role="status" className="text-sm text-emerald-700">
          {actionStatus}
        </p>
      )}

      {actionError && (
        <p role="alert" className="text-sm text-rose-700">
          {actionError}
        </p>
      )}

      {showPlanActions && planPrNumber !== undefined && (
        <div className="space-y-3 rounded-lg border border-border p-4">
          <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
            Plan PR #{planPrNumber}
          </p>
          <div>
            <label
              htmlFor="plan-revise-feedback"
              className="block text-sm font-medium text-foreground"
            >
              Revise feedback
            </label>
            <textarea
              id="plan-revise-feedback"
              rows={3}
              value={reviseFeedback}
              disabled={busy}
              onChange={(e) => onReviseFeedbackChange(e.target.value)}
              className="mt-1 w-full rounded-md border border-border px-3 py-2 text-sm text-foreground shadow-sm focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500 disabled:bg-muted"
              placeholder="Describe what should change in the plan…"
            />
          </div>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              disabled={busy || reviseFeedback.trim() === ""}
              onClick={onRevise}
              className="rounded-md bg-primary px-3 py-2 text-sm font-medium text-primary-foreground hover:bg-primary/90 disabled:cursor-not-allowed disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2"
            >
              {submittingAction === "revise" ? "Submitting…" : "Submit /revise"}
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={onApproveMerge}
              className="rounded-md bg-emerald-700 px-3 py-2 text-sm font-medium text-white hover:bg-emerald-800 disabled:cursor-not-allowed disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-500 focus-visible:ring-offset-2"
            >
              {submittingAction === "approve-merge" ? "Merging…" : "Approve & merge plan"}
            </button>
          </div>
        </div>
      )}

      {showCodeActions && codePrNumber !== undefined && (
        <div className="space-y-3 rounded-lg border border-border p-4">
          <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
            Code PR #{codePrNumber}
          </p>
          <div>
            <label
              htmlFor="code-fix-feedback"
              className="block text-sm font-medium text-foreground"
            >
              Fix feedback
            </label>
            <textarea
              id="code-fix-feedback"
              rows={3}
              value={fixFeedback}
              disabled={busy}
              onChange={(e) => onFixFeedbackChange(e.target.value)}
              className="mt-1 w-full rounded-md border border-border px-3 py-2 text-sm text-foreground shadow-sm focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500 disabled:bg-muted"
              placeholder="Describe what should be fixed in the implementation…"
            />
          </div>
          <button
            type="button"
            disabled={busy || fixFeedback.trim() === ""}
            onClick={onFix}
            className="rounded-md bg-primary px-3 py-2 text-sm font-medium text-primary-foreground hover:bg-primary/90 disabled:cursor-not-allowed disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2"
          >
            {submittingAction === "fix" ? "Submitting…" : "Submit /fix"}
          </button>
        </div>
      )}
    </div>
  );
}