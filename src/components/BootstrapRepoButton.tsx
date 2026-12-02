"use client";

import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import type { BootstrapPreset } from "@/lib/bootstrap-templates";

type UiState = "idle" | "submitting" | "success" | "error";

interface BootstrapRepoButtonProps {
  projectId: number;
  isBootstrapped?: boolean;
}

interface BootstrapSuccess {
  status: "ok";
  created: string[];
  skipped: string[];
  failed: Array<{ path: string; error: string }>;
  branch: string;
  commitSha?: string;
  workflowPermissions?: {
    status: "enabled" | "failed";
    warning?: string;
  };
}

interface BootstrapErrorBody {
  status?: string;
  message?: string;
  details?: unknown;
  error?: string;
}

export function BootstrapRepoButton({
  projectId,
  isBootstrapped = false,
}: BootstrapRepoButtonProps) {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [preset, setPreset] = useState<BootstrapPreset>("python-local");
  const [overwrite, setOverwrite] = useState(false);
  const [uiState, setUiState] = useState<UiState>("idle");
  const [result, setResult] = useState<BootstrapSuccess | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [errorDetails, setErrorDetails] = useState<string | null>(null);

  const resetToIdle = () => {
    setUiState("idle");
    setResult(null);
    setError(null);
    setErrorDetails(null);
  };

  const handleOpen = () => {
    resetToIdle();
    setOpen(true);
  };

  const handleClose = () => {
    if (uiState !== "submitting") {
      setOpen(false);
    }
  };

  const handleDone = () => {
    setOpen(false);
    resetToIdle();
  };

  const handleRunAgain = () => {
    resetToIdle();
  };

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setUiState("submitting");
    setError(null);
    setErrorDetails(null);
    setResult(null);

    try {
      const response = await fetch(`/api/projects/${projectId}/bootstrap`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ preset, overwrite }),
      });

      const data = (await response.json().catch(() => ({}))) as Record<
        string,
        unknown
      >;

      if (!response.ok) {
        const err = data as BootstrapErrorBody;
        const message =
          err.message ||
          err.error ||
          `Bootstrap failed with status ${response.status}`;
        setError(message);
        if (err.details !== undefined && err.details !== null) {
          setErrorDetails(
            typeof err.details === "string"
              ? err.details
              : JSON.stringify(err.details),
          );
        }
        setUiState("error");
        return;
      }

      if (data.status === "error") {
        const err = data as BootstrapErrorBody;
        setError(err.message || "Bootstrap failed unexpectedly.");
        if (err.details !== undefined && err.details !== null) {
          setErrorDetails(
            typeof err.details === "string"
              ? err.details
              : JSON.stringify(err.details),
          );
        }
        setUiState("error");
        return;
      }

      const success = data as unknown as BootstrapSuccess;
      const failedCount = Array.isArray(success.failed)
        ? success.failed.length
        : 0;
      setResult(success);
      if (success.status === "ok" && failedCount === 0) {
        setUiState("success");
        router.refresh();
      } else {
        setUiState("error");
      }
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Network error during bootstrap");
      setUiState("error");
    }
  };

  const showForm = uiState === "idle" || uiState === "submitting" || uiState === "error";
  const isPartialFailure =
    result != null &&
    Array.isArray(result.failed) &&
    result.failed.length > 0;
  const showSuccessSummary =
    uiState === "success" || (uiState === "error" && isPartialFailure);

  return (
    <>
      <button
        type="button"
        onClick={handleOpen}
        className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-800 shadow-sm hover:bg-slate-50"
      >
        {isBootstrapped ? "Re-sync templates" : "Bootstrap Repo"}
      </button>

      {open && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 p-4">
          <div className="w-full max-w-lg rounded-xl border border-slate-200 bg-white shadow-2xl">
            <div className="flex items-center justify-between border-b border-slate-200 px-6 py-4">
              <h2 className="text-lg font-semibold text-slate-900">Bootstrap Repository</h2>
              <button
                type="button"
                disabled={uiState === "submitting"}
                onClick={handleClose}
                className="rounded-md px-2 py-1 text-sm text-slate-500 hover:bg-slate-100 hover:text-slate-700 disabled:opacity-50"
              >
                Close
              </button>
            </div>

            <form onSubmit={handleSubmit} className="space-y-4 px-6 py-5">
              {uiState === "error" && (error || errorDetails) && (
                <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-900">
                  {error && <p className="font-medium">{error}</p>}
                  {errorDetails && (
                    <p className="mt-1 font-mono text-xs text-rose-800">{errorDetails}</p>
                  )}
                </div>
              )}

              {showSuccessSummary && result && (
                <div
                  className={
                    isPartialFailure
                      ? "space-y-3 rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-950"
                      : "space-y-3 rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-950"
                  }
                >
                  <p className="font-semibold">
                    {isPartialFailure
                      ? "Bootstrap completed with failures"
                      : `Bootstrap complete (branch: ${result.branch})`}
                  </p>
                  {result.commitSha && !isPartialFailure && (
                    <p className="font-mono text-xs text-emerald-900">
                      Commit {result.commitSha.slice(0, 12)}…
                    </p>
                  )}
                  {result.workflowPermissions?.status === "enabled" && (
                    <p className="text-xs text-emerald-900">
                      Actions PR permissions: enabled
                    </p>
                  )}
                  {result.workflowPermissions?.status === "failed" && (
                    <div className="rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-900">
                      {result.workflowPermissions.warning ??
                        "Could not enable Actions PR permissions automatically."}
                    </div>
                  )}
                  {result.created.length > 0 && (
                    <div>
                      <p className="font-medium">Created</p>
                      <ul className="mt-1 list-inside list-disc font-mono text-xs">
                        {result.created.map((path) => (
                          <li key={path}>{path}</li>
                        ))}
                      </ul>
                    </div>
                  )}
                  {result.skipped.length > 0 && (
                    <div>
                      <p className="font-medium">Skipped</p>
                      <ul className="mt-1 list-inside list-disc font-mono text-xs">
                        {result.skipped.map((path) => (
                          <li key={path}>{path}</li>
                        ))}
                      </ul>
                    </div>
                  )}
                  {Array.isArray(result.failed) && result.failed.length > 0 && (
                    <div>
                      <p className="font-medium text-amber-900">Failed</p>
                      <ul className="mt-1 list-inside list-disc font-mono text-xs">
                        {result.failed.map((item) => (
                          <li key={item.path}>
                            {item.path}: {item.error}
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                </div>
              )}

              {showForm && (
                <>
                  <div>
                    <label className="block text-sm font-medium text-slate-700">
                      Stack preset
                    </label>
                    <select
                      value={preset}
                      disabled={uiState === "submitting"}
                      onChange={(e) => setPreset(e.target.value as BootstrapPreset)}
                      className="mt-1 block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-slate-900 focus:outline-none disabled:opacity-50"
                    >
                      <option value="python-local">python-local (uv, ruff, pytest)</option>
                      <option value="generic-local">generic-local (minimal)</option>
                    </select>
                  </div>

                  <label className="flex items-center gap-2 text-sm text-slate-700">
                    <input
                      type="checkbox"
                      checked={overwrite}
                      disabled={uiState === "submitting"}
                      onChange={(e) => setOverwrite(e.target.checked)}
                      className="h-4 w-4 rounded border-slate-300"
                    />
                    Overwrite existing files
                  </label>
                </>
              )}

              {uiState === "submitting" && (
                <div className="flex items-center gap-2 text-sm text-slate-600">
                  <span
                    className="inline-block h-4 w-4 animate-spin rounded-full border-2 border-slate-300 border-t-slate-800"
                    aria-hidden
                  />
                  Bootstrapping…
                </div>
              )}

              <div className="flex items-center justify-end gap-3 border-t border-slate-200 pt-4">
                {uiState === "success" ? (
                  <>
                    <button
                      type="button"
                      onClick={handleRunAgain}
                      className="rounded-lg border border-slate-300 px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
                    >
                      Run again
                    </button>
                    <button
                      type="button"
                      onClick={handleDone}
                      className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800"
                    >
                      Done
                    </button>
                  </>
                ) : (
                  <>
                    <button
                      type="button"
                      disabled={uiState === "submitting"}
                      onClick={handleClose}
                      className="rounded-lg border border-slate-300 px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                    >
                      Cancel
                    </button>
                    {showForm && (
                      <button
                        type="submit"
                        disabled={uiState === "submitting"}
                        className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-50"
                      >
                        {uiState === "submitting"
                          ? "Bootstrapping…"
                          : uiState === "error"
                            ? "Retry"
                            : "Bootstrap"}
                      </button>
                    )}
                  </>
                )}
              </div>
            </form>
          </div>
        </div>
      )}
    </>
  );
}