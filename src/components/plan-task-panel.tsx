"use client";

import {
  useEffect,
  useId,
  useState,
  type HTMLAttributes,
  type ReactNode,
} from "react";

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

export interface PlanTaskPanelProps {
  owner: string;
  repo: string;
  planPath?: string;
  refName?: string;
  planPrNumber?: number;
  planPrState?: string;
  codePrNumber?: number;
  codePrState?: string;
  onActionComplete?: (action: PlanActionType) => void;
}

type ManifestResponse =
  | { manifest: PlanManifest; available: true }
  | { manifest: null; available: false };

type ActionSuccessResponse = {
  ok: true;
  action: PlanActionType;
  prNumber: number;
  commentUrl?: string;
  merged?: boolean;
};

type ActionErrorResponse = { error?: string };

type ManifestLoadState = "loading" | "empty" | "error" | "loaded";

const MANIFEST_FETCH_TIMEOUT_MS = 10_000;
const ACTION_TIMEOUT_MS = 10_000;

const TASK_TYPE_STYLES: Record<PlanTaskType, string> = {
  ui: "bg-violet-100 text-violet-800 ring-violet-300",
  api: "bg-sky-100 text-sky-800 ring-sky-300",
  db: "bg-emerald-100 text-emerald-800 ring-emerald-300",
  engine: "bg-amber-100 text-amber-800 ring-amber-300",
  infra: "bg-indigo-100 text-indigo-800 ring-indigo-300",
  general: "bg-slate-100 text-slate-700 ring-slate-300",
};

function hasControlCharacters(value: string): boolean {
  for (let i = 0; i < value.length; i += 1) {
    const code = value.charCodeAt(i);
    if (code < 32 || code === 127) {
      return true;
    }
  }
  return false;
}

function isValidPlanPath(planPath: string): boolean {
  if (planPath.startsWith("/") || planPath.startsWith("\\")) {
    return false;
  }
  const segments = planPath.split(/[/\\]/);
  return !segments.some((segment) => segment === "..");
}

function isValidRefName(refName: string): boolean {
  if (refName.includes("..") || refName.includes("?") || refName.includes("#")) {
    return false;
  }
  return !hasControlCharacters(refName);
}

function isPlanTaskType(value: string): value is PlanTaskType {
  return (
    value === "ui" ||
    value === "api" ||
    value === "db" ||
    value === "engine" ||
    value === "infra" ||
    value === "general"
  );
}

function parseManifest(manifest: unknown): PlanManifest | null {
  if (!manifest || typeof manifest !== "object") {
    return null;
  }
  const record = manifest as Record<string, unknown>;
  if (
    typeof record.plan_id !== "string" ||
    typeof record.slug !== "string" ||
    typeof record.requirement !== "string" ||
    !Array.isArray(record.tasks)
  ) {
    return null;
  }

  const tasks: PlanTask[] = [];
  for (const item of record.tasks) {
    if (!item || typeof item !== "object") {
      return null;
    }
    const task = item as Record<string, unknown>;
    if (
      typeof task.id !== "string" ||
      typeof task.title !== "string" ||
      typeof task.type !== "string" ||
      !isPlanTaskType(task.type) ||
      typeof task.description !== "string" ||
      !Array.isArray(task.depends_on) ||
      !Array.isArray(task.owned_paths) ||
      !Array.isArray(task.skills) ||
      !Array.isArray(task.acceptance_criteria)
    ) {
      return null;
    }
    if (
      !task.depends_on.every((d) => typeof d === "string") ||
      !task.owned_paths.every((p) => typeof p === "string") ||
      !task.skills.every((s) => typeof s === "string") ||
      !task.acceptance_criteria.every((c) => typeof c === "string")
    ) {
      return null;
    }
    tasks.push({
      id: task.id,
      title: task.title,
      type: task.type,
      description: task.description,
      depends_on: task.depends_on,
      owned_paths: task.owned_paths,
      skills: task.skills,
      acceptance_criteria: task.acceptance_criteria,
    });
  }

  return {
    plan_id: record.plan_id,
    slug: record.slug,
    requirement: record.requirement,
    tasks,
  };
}

function isPlanPrActive(state: string | undefined): boolean {
  if (!state) {
    return false;
  }
  const normalized = state.toLowerCase();
  return normalized === "open" || normalized === "draft";
}

function isCodePrOpen(state: string | undefined): boolean {
  return state?.toLowerCase() === "open";
}

function PanelShell({
  children,
  ...rest
}: { children: ReactNode } & HTMLAttributes<HTMLElement>) {
  return (
    <section
      className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm sm:p-6"
      {...rest}
    >
      {children}
    </section>
  );
}

function TaskTypeBadge({ type }: { type: PlanTaskType }) {
  return (
    <span
      className={`inline-flex shrink-0 items-center rounded-full px-2 py-0.5 text-xs font-medium uppercase tracking-wide ring-1 ring-inset ${TASK_TYPE_STYLES[type]}`}
    >
      {type}
    </span>
  );
}

function Chip({ children, className = "" }: { children: string; className?: string }) {
  return (
    <span
      className={`inline-flex max-w-full items-center rounded-md bg-slate-100 px-2 py-0.5 text-xs font-medium text-slate-700 ring-1 ring-inset ring-slate-200 ${className}`}
    >
      <span className="truncate">{children}</span>
    </span>
  );
}

function PathChip({ path }: { path: string }) {
  return (
    <code className="inline-block max-w-full break-all rounded-md bg-slate-50 px-2 py-0.5 font-mono text-xs text-slate-800 ring-1 ring-inset ring-slate-200">
      {path}
    </code>
  );
}

function TaskDetailSection({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="mt-3">
      <p className="mb-1.5 text-xs font-medium uppercase tracking-wider text-slate-500">
        {title}
      </p>
      {children}
    </div>
  );
}

function TaskCard({ task }: { task: PlanTask }) {
  const criteriaId = useId();
  const [criteriaOpen, setCriteriaOpen] = useState(false);

  return (
    <article className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
      <div className="flex flex-col gap-2 sm:flex-row sm:items-start sm:justify-between">
        <div className="min-w-0 flex-1 space-y-1">
          <p className="font-mono text-xs text-slate-500">{task.id}</p>
          <h3 className="text-sm font-semibold text-slate-900">{task.title}</h3>
        </div>
        <TaskTypeBadge type={task.type} />
      </div>

      <p className="mt-3 text-sm leading-relaxed text-slate-600">{task.description}</p>

      <TaskDetailSection title="Depends on">
        {task.depends_on.length > 0 ? (
          <ul className="flex flex-wrap gap-1.5" aria-label="Task dependencies">
            {task.depends_on.map((dep) => (
              <li key={dep}>
                <Chip>{dep}</Chip>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-xs text-slate-500">No dependencies</p>
        )}
      </TaskDetailSection>

      {task.skills.length > 0 && (
        <TaskDetailSection title="Skills">
          <ul className="flex flex-wrap gap-1.5" aria-label="Required skills">
            {task.skills.map((skill) => (
              <li key={skill}>
                <Chip className="bg-sky-50 text-sky-800 ring-sky-200">{skill}</Chip>
              </li>
            ))}
          </ul>
        </TaskDetailSection>
      )}

      {task.owned_paths.length > 0 && (
        <TaskDetailSection title="Owned paths">
          <ul className="flex flex-col gap-1.5" aria-label="Owned paths">
            {task.owned_paths.map((path) => (
              <li key={path}>
                <PathChip path={path} />
              </li>
            ))}
          </ul>
        </TaskDetailSection>
      )}

      <div className="mt-4 border-t border-slate-100 pt-3">
        <button
          type="button"
          aria-expanded={criteriaOpen}
          aria-controls={criteriaId}
          onClick={() => setCriteriaOpen((open) => !open)}
          className="flex w-full items-center justify-between gap-2 rounded-lg px-1 py-1 text-left text-sm font-medium text-slate-800 hover:bg-slate-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500 focus-visible:ring-offset-2"
        >
          <span>Acceptance criteria ({task.acceptance_criteria.length})</span>
          <span className="text-slate-400" aria-hidden="true">
            {criteriaOpen ? "−" : "+"}
          </span>
        </button>
        {criteriaOpen && (
          <ul
            id={criteriaId}
            className="mt-2 list-disc space-y-1.5 pl-5 text-sm text-slate-600"
          >
            {task.acceptance_criteria.map((criterion, index) => (
              <li key={`${task.id}-ac-${index}`}>{criterion}</li>
            ))}
          </ul>
        )}
      </div>
    </article>
  );
}

function LoadingSkeleton() {
  return (
    <PanelShell aria-busy="true">
      <p className="text-sm text-slate-600" role="status">
        Loading plan task manifest…
      </p>
      <div className="mt-4 space-y-3" aria-hidden="true">
        <div className="h-24 animate-pulse rounded-xl bg-slate-100" />
        <div className="h-24 animate-pulse rounded-xl bg-slate-100" />
        <div className="h-24 animate-pulse rounded-xl bg-slate-100" />
      </div>
    </PanelShell>
  );
}

function EmptyState() {
  return (
    <PanelShell>
      <p className="text-sm text-slate-600">
        No <code className="rounded bg-slate-100 px-1 py-0.5 font-mono text-xs">.plan.json</code>{" "}
        task manifest is available for this plan yet.
      </p>
    </PanelShell>
  );
}

function ErrorState({
  message,
  onRetry,
}: {
  message: string;
  onRetry: () => void;
}) {
  return (
    <PanelShell>
      <div
        role="alert"
        className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800"
      >
        {message}
      </div>
      <button
        type="button"
        onClick={onRetry}
        className="mt-4 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm font-medium text-slate-800 hover:bg-slate-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500 focus-visible:ring-offset-2"
      >
        Retry
      </button>
    </PanelShell>
  );
}

function LabeledField({
  id,
  label,
  hint,
  children,
}: {
  id: string;
  label: string;
  hint?: string;
  children: ReactNode;
}) {
  return (
    <div>
      <label htmlFor={id} className="block text-sm font-medium text-slate-800">
        {label}
      </label>
      {hint ? <p className="mt-0.5 text-xs text-slate-500">{hint}</p> : null}
      <div className="mt-1.5">{children}</div>
    </div>
  );
}

function ActionBlock({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div>
      <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-500">{title}</h3>
      <div className="mt-3">{children}</div>
    </div>
  );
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
  const reviseFieldId = useId();
  const fixFieldId = useId();

  const [manifest, setManifest] = useState<PlanManifest | null>(null);
  const [manifestLoadState, setManifestLoadState] = useState<ManifestLoadState>("loading");
  const [fetchError, setFetchError] = useState<string | null>(null);
  const [fetchGeneration, setFetchGeneration] = useState(0);

  const [reviseFeedback, setReviseFeedback] = useState("");
  const [fixFeedback, setFixFeedback] = useState("");
  const [submittingAction, setSubmittingAction] = useState<PlanActionType | null>(null);
  const [actionStatus, setActionStatus] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const canFetch =
    Boolean(owner && repo && planPath && planPath.length > 0 && refName && refName.length > 0);

  const pathRefValid =
    canFetch &&
    planPath !== undefined &&
    refName !== undefined &&
    isValidPlanPath(planPath) &&
    isValidRefName(refName);

  const invalidPathOrRefMessage =
    "The plan path or branch name is invalid. Remove path traversal, leading slashes, or unsupported characters.";

  useEffect(() => {
    if (!pathRefValid || !planPath || !refName) {
      return;
    }

    const abortController = new AbortController();
    const timeoutId = setTimeout(() => {
      abortController.abort();
    }, MANIFEST_FETCH_TIMEOUT_MS);

    const params = new URLSearchParams({
      owner,
      repo,
      planPath,
      ref: refName,
    });

    let active = true;

    void (async () => {
      await Promise.resolve();
      if (!active) {
        return;
      }

      setManifestLoadState("loading");
      setFetchError(null);
      setManifest(null);

      try {
        const res = await fetch(`/api/plans/manifest?${params.toString()}`, {
          cache: "no-store",
          signal: abortController.signal,
        });

        if (!active) {
          return;
        }

        if (res.status === 401) {
          throw new Error("You must be signed in to load the plan manifest.");
        }

        if (!res.ok) {
          const body = (await res.json().catch(() => ({}))) as { error?: string };
          throw new Error(body.error ?? `Failed to load manifest (${res.status})`);
        }

        const data = (await res.json()) as ManifestResponse;

        if (!data.available || data.manifest === null) {
          setManifest(null);
          setManifestLoadState("empty");
          return;
        }

        const parsed = parseManifest(data.manifest);
        if (!parsed) {
          throw new Error("The plan manifest format is invalid.");
        }

        setManifest(parsed);
        setManifestLoadState("loaded");
      } catch (err: unknown) {
        if (!active) {
          return;
        }
        if (abortController.signal.aborted) {
          setFetchError("Loading the plan manifest timed out. Please try again.");
        } else {
          setFetchError(
            err instanceof Error ? err.message : "Failed to load the plan manifest.",
          );
        }
        setManifestLoadState("error");
      } finally {
        clearTimeout(timeoutId);
      }
    })();

    return () => {
      active = false;
      clearTimeout(timeoutId);
      abortController.abort();
    };
  }, [pathRefValid, owner, repo, planPath, refName, fetchGeneration]);

  const handleRetry = () => {
    setFetchGeneration((g) => g + 1);
  };

  const submitAction = async (action: PlanActionType, feedback?: string) => {
    const prNumber = action === "fix" ? codePrNumber : planPrNumber;

    if (prNumber === undefined || prNumber <= 0) {
      setActionError("No pull request is available for this action.");
      return;
    }

    if ((action === "revise" || action === "fix") && (!feedback || feedback.trim().length === 0)) {
      setActionError("Feedback is required for this action.");
      return;
    }

    setSubmittingAction(action);
    setActionError(null);
    setActionStatus(null);

    const abortController = new AbortController();
    const timeoutId = setTimeout(() => {
      abortController.abort();
    }, ACTION_TIMEOUT_MS);

    try {
      const body: {
        owner: string;
        repo: string;
        prNumber: number;
        action: PlanActionType;
        feedback?: string;
      } = {
        owner,
        repo,
        prNumber,
        action,
      };

      if (feedback !== undefined) {
        body.feedback = feedback.trim();
      }

      const res = await fetch("/api/plans/actions", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        cache: "no-store",
        signal: abortController.signal,
        body: JSON.stringify(body),
      });

      if (res.status === 401) {
        throw new Error("You must be signed in to perform this action.");
      }

      if (!res.ok) {
        const errBody = (await res.json().catch(() => ({}))) as ActionErrorResponse;
        throw new Error(errBody.error ?? `Action failed (${res.status})`);
      }

      const data = (await res.json()) as ActionSuccessResponse;

      if (action === "revise") {
        setReviseFeedback("");
        setActionStatus("Revision feedback was submitted on the Plan PR.");
      } else if (action === "fix") {
        setFixFeedback("");
        setActionStatus("Fix feedback was submitted on the Code PR.");
      } else {
        setActionStatus("Plan PR was approved and merged.");
      }

      onActionComplete?.(data.action);
    } catch (err: unknown) {
      if (abortController.signal.aborted) {
        setActionError("The action timed out. Please try again.");
      } else {
        setActionError(err instanceof Error ? err.message : "Action failed.");
      }
    } finally {
      clearTimeout(timeoutId);
      setSubmittingAction(null);
    }
  };

  const showPlanActions =
    planPrNumber !== undefined && planPrNumber > 0 && isPlanPrActive(planPrState);
  const showCodeActions =
    codePrNumber !== undefined && codePrNumber > 0 && isCodePrOpen(codePrState);
  const actionsBusy = submittingAction !== null;

  function renderManifestPanel() {
    if (!canFetch) {
      return <EmptyState />;
    }
    if (!pathRefValid) {
      return <ErrorState message={invalidPathOrRefMessage} onRetry={handleRetry} />;
    }
    if (manifestLoadState === "loading") {
      return <LoadingSkeleton />;
    }
    if (manifestLoadState === "error" && fetchError) {
      return <ErrorState message={fetchError} onRetry={handleRetry} />;
    }
    if (manifestLoadState === "empty") {
      return <EmptyState />;
    }
    if (manifestLoadState === "loaded" && manifest) {
      return (
        <PanelShell aria-busy="false">
          <header className="border-b border-slate-100 pb-4">
            <div className="flex flex-col gap-2 sm:flex-row sm:items-start sm:justify-between">
              <div className="min-w-0">
                <p className="font-mono text-xs text-slate-500">{manifest.plan_id}</p>
                <h2 className="mt-1 text-lg font-semibold text-slate-900">{manifest.slug}</h2>
              </div>
              <span className="inline-flex shrink-0 items-center rounded-full bg-sky-100 px-2.5 py-1 text-xs font-semibold text-sky-800 ring-1 ring-inset ring-sky-200">
                {manifest.tasks.length} task{manifest.tasks.length === 1 ? "" : "s"}
              </span>
            </div>
            <p className="mt-3 whitespace-pre-wrap text-sm leading-relaxed text-slate-600">
              {manifest.requirement}
            </p>
          </header>

          <ul className="mt-4 flex flex-col gap-4" aria-label="Plan tasks">
            {manifest.tasks.map((task) => (
              <li key={task.id}>
                <TaskCard task={task} />
              </li>
            ))}
          </ul>
        </PanelShell>
      );
    }
    return null;
  }

  return (
    <div className="flex w-full max-w-full flex-col gap-4">
      {(showPlanActions || showCodeActions) && (
        <section
          aria-label="Plan and code actions"
          className="rounded-xl border border-slate-200 bg-slate-50 p-4 sm:p-5"
        >
          <h2 className="text-sm font-semibold text-slate-900">Actions</h2>

          {actionStatus && (
            <p className="mt-2 text-sm text-emerald-800" role="status">
              {actionStatus}
            </p>
          )}
          {actionError && (
            <p
              className="mt-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-800"
              role="alert"
            >
              {actionError}
            </p>
          )}

          <div className="mt-4 flex flex-col gap-6">
            {showPlanActions && (
              <ActionBlock title={`Plan PR #${planPrNumber}`}>
                <div className="space-y-3">
                  <LabeledField
                    id={reviseFieldId}
                    label="Revise feedback"
                    hint="Posts /revise on the Plan PR"
                  >
                    <textarea
                      id={reviseFieldId}
                      rows={3}
                      value={reviseFeedback}
                      disabled={actionsBusy}
                      onChange={(e) => setReviseFeedback(e.target.value)}
                      className="w-full resize-y rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-sky-400 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-500 disabled:opacity-50"
                      placeholder="Describe what to change in the plan…"
                    />
                  </LabeledField>
                  <div className="flex flex-col gap-2 sm:flex-row sm:flex-wrap">
                    <button
                      type="button"
                      disabled={actionsBusy || reviseFeedback.trim().length === 0}
                      onClick={() => void submitAction("revise", reviseFeedback)}
                      className="rounded-lg bg-sky-500 px-3.5 py-2 text-sm font-semibold text-slate-950 hover:bg-sky-400 disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500 focus-visible:ring-offset-2"
                    >
                      {submittingAction === "revise" ? "Submitting…" : "Submit /revise"}
                    </button>
                    <button
                      type="button"
                      disabled={actionsBusy}
                      onClick={() => void submitAction("approve-merge")}
                      className="rounded-lg border border-emerald-600 bg-emerald-50 px-3.5 py-2 text-sm font-semibold text-emerald-900 hover:bg-emerald-100 disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-500 focus-visible:ring-offset-2"
                    >
                      {submittingAction === "approve-merge"
                        ? "Merging…"
                        : "Approve & merge plan"}
                    </button>
                  </div>
                </div>
              </ActionBlock>
            )}

            {showCodeActions && (
              <ActionBlock title={`Code PR #${codePrNumber}`}>
                <LabeledField
                  id={fixFieldId}
                  label="Fix feedback"
                  hint="Posts /fix on the Code PR"
                >
                  <textarea
                    id={fixFieldId}
                    rows={3}
                    value={fixFeedback}
                    disabled={actionsBusy}
                    onChange={(e) => setFixFeedback(e.target.value)}
                    className="w-full resize-y rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-sky-400 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-500 disabled:opacity-50"
                    placeholder="Describe what to fix in the code…"
                  />
                </LabeledField>
                <button
                  type="button"
                  disabled={actionsBusy || fixFeedback.trim().length === 0}
                  onClick={() => void submitAction("fix", fixFeedback)}
                  className="mt-3 rounded-lg bg-violet-600 px-3.5 py-2 text-sm font-semibold text-white hover:bg-violet-500 disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-violet-500 focus-visible:ring-offset-2"
                >
                  {submittingAction === "fix" ? "Submitting…" : "Submit /fix"}
                </button>
              </ActionBlock>
            )}
          </div>
        </section>
      )}

      {renderManifestPanel()}
    </div>
  );
}