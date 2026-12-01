"use client";

import { useEffect, useState } from "react";

type DiagnosticState =
  | { loading: true }
  | {
      loading: false;
      failedJob: string | null;
      failedStep: string | null;
      hint: string | null;
      htmlUrl: string | null;
      annotationSnippet: string | null;
      error: string | null;
    };

interface FailedRequirementCellProps {
  requirementId: string;
  failureReason: string | null;
  fallbackRunUrl: string | null;
  expanded: boolean;
}

export function FailedRequirementCell({
  requirementId,
  failureReason,
  fallbackRunUrl,
  expanded,
}: FailedRequirementCellProps) {
  const [diagnostic, setDiagnostic] = useState<DiagnosticState>({ loading: true });

  useEffect(() => {
    let cancelled = false;
    const load = async () => {
      setDiagnostic({ loading: true });
      try {
        const res = await fetch(`/api/requirements/${requirementId}/diagnostics`, {
          cache: "no-store",
        });
        if (!res.ok) {
          const body = (await res.json().catch(() => ({}))) as { error?: string };
          if (!cancelled) {
            setDiagnostic({
              loading: false,
              failedJob: null,
              failedStep: null,
              hint: null,
              htmlUrl: fallbackRunUrl,
              annotationSnippet: null,
              error: body.error ?? `Unable to fetch details (${res.status})`,
            });
          }
          return;
        }
        const data = (await res.json()) as {
          failedJob: string | null;
          failedStep: string | null;
          hint: string | null;
          htmlUrl: string | null;
          annotationSnippet: string | null;
        };
        if (!cancelled) {
          setDiagnostic({
            loading: false,
            failedJob: data.failedJob,
            failedStep: data.failedStep,
            hint: data.hint,
            htmlUrl: data.htmlUrl ?? fallbackRunUrl,
            annotationSnippet: data.annotationSnippet,
            error: null,
          });
        }
      } catch {
        if (!cancelled) {
          setDiagnostic({
            loading: false,
            failedJob: null,
            failedStep: null,
            hint: null,
            htmlUrl: fallbackRunUrl,
            annotationSnippet: null,
            error: "Unable to fetch details – try again later.",
          });
        }
      }
    };
    void load();
    return () => {
      cancelled = true;
    };
  }, [requirementId, fallbackRunUrl]);

  if (diagnostic.loading) {
    return (
      <p className="mt-1 text-xs text-rose-700">Loading failure diagnostics…</p>
    );
  }

  const label =
    diagnostic.failedJob !== null
      ? `Failed: ${diagnostic.failedJob}/${diagnostic.failedStep ?? "unknown"}`
      : failureReason
        ? `Failed: ${failureReason}`
        : "Failed";

  return (
    <div className="mt-1 space-y-1">
      <p className="inline-flex max-w-[220px] items-center rounded bg-rose-100 px-1.5 py-0.5 text-xs font-medium text-rose-900">
        {label}
      </p>
      {diagnostic.htmlUrl && (
        <a
          href={diagnostic.htmlUrl}
          target="_blank"
          rel="noopener noreferrer"
          className="block text-xs font-medium text-sky-700 hover:underline"
        >
          View Run Logs ↗
        </a>
      )}
      {diagnostic.error && (
        <p className="text-xs text-rose-600">{diagnostic.error}</p>
      )}
      {expanded && diagnostic.hint && (
        <p className="text-xs text-amber-800">{diagnostic.hint}</p>
      )}
      {expanded && diagnostic.annotationSnippet && (
        <p className="max-w-xs truncate font-mono text-[11px] text-slate-600" title={diagnostic.annotationSnippet}>
          {diagnostic.annotationSnippet}
        </p>
      )}
    </div>
  );
}