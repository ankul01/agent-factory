"use client";

import { useEffect, useRef, useState } from "react";

type DiagnosticState =
  | { fetched: false }
  | {
      fetched: true;
      failedJob: string | null;
      failedStep: string | null;
      hint: string | null;
      htmlUrl: string | null;
      annotationSnippet: string | null;
      error: string | null;
      loading: boolean;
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
  const [diagnostic, setDiagnostic] = useState<DiagnosticState>({ fetched: false });
  const fetchStarted = useRef(false);

  useEffect(() => {
    if (!expanded) {
      return;
    }
    if (fetchStarted.current) {
      return;
    }
    fetchStarted.current = true;

    let cancelled = false;
    setDiagnostic({
      fetched: true,
      failedJob: null,
      failedStep: null,
      hint: null,
      htmlUrl: fallbackRunUrl,
      annotationSnippet: null,
      error: null,
      loading: true,
    });

    const load = async () => {
      try {
        const res = await fetch(`/api/requirements/${requirementId}/diagnostics`, {
          cache: "no-store",
        });
        if (!res.ok) {
          const body = (await res.json().catch(() => ({}))) as { error?: string };
          if (!cancelled) {
            setDiagnostic({
              fetched: true,
              failedJob: null,
              failedStep: null,
              hint: null,
              htmlUrl: fallbackRunUrl,
              annotationSnippet: null,
              error: body.error ?? `Unable to fetch details (${res.status})`,
              loading: false,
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
            fetched: true,
            failedJob: data.failedJob,
            failedStep: data.failedStep,
            hint: data.hint,
            htmlUrl: data.htmlUrl ?? fallbackRunUrl,
            annotationSnippet: data.annotationSnippet,
            error: null,
            loading: false,
          });
        }
      } catch {
        if (!cancelled) {
          setDiagnostic({
            fetched: true,
            failedJob: null,
            failedStep: null,
            hint: null,
            htmlUrl: fallbackRunUrl,
            annotationSnippet: null,
            error: "Unable to fetch details – try again later.",
            loading: false,
          });
        }
      }
    };
    void load();
    return () => {
      cancelled = true;
    };
  }, [expanded, requirementId, fallbackRunUrl]);

  const label =
    diagnostic.fetched && !diagnostic.loading && diagnostic.failedJob !== null
      ? `Failed: ${diagnostic.failedJob}/${diagnostic.failedStep ?? "unknown"}`
      : failureReason
        ? `Failed: ${failureReason}`
        : "Failed";

  const runUrl =
    diagnostic.fetched && !diagnostic.loading
      ? diagnostic.htmlUrl
      : fallbackRunUrl;

  return (
    <div className="mt-1 space-y-1">
      <p className="inline-flex max-w-[220px] items-center rounded bg-rose-100 px-1.5 py-0.5 text-xs font-medium text-rose-900">
        {label}
      </p>
      {runUrl && (
        <a
          href={runUrl}
          target="_blank"
          rel="noopener noreferrer"
          className="block text-xs font-medium text-sky-700 hover:underline"
        >
          View Run Logs ↗
        </a>
      )}
      {diagnostic.fetched && !diagnostic.loading && diagnostic.error && (
        <p className="text-xs text-rose-600">{diagnostic.error}</p>
      )}
      {expanded && diagnostic.fetched && !diagnostic.loading && diagnostic.hint && (
        <p className="text-xs text-amber-800">{diagnostic.hint}</p>
      )}
      {expanded && diagnostic.fetched && !diagnostic.loading && diagnostic.annotationSnippet && (
        <p
          className="max-w-xs truncate font-mono text-[11px] text-muted-foreground"
          title={diagnostic.annotationSnippet}
        >
          {diagnostic.annotationSnippet}
        </p>
      )}
      {expanded && diagnostic.fetched && diagnostic.loading && (
        <p className="text-xs text-rose-700">Loading failure diagnostics…</p>
      )}
    </div>
  );
}