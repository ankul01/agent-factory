import type { ReactNode } from "react";

export const PIPELINE_STAGES = [
  "BACKLOG",
  "PLANNING",
  "PLAN_REVIEW",
  "CODING",
  "PR_REVIEW",
  "DEPLOYING",
  "DEPLOYED",
] as const;

const STATUS_STAGE: Record<string, number> = {
  BACKLOG: 0,
  RECEIVED: 1,
  PLANNING: 1,
  AWAITING_PLAN_APPROVAL: 2,
  PLAN_APPROVED: 3,
  CODING: 3,
  IN_REVIEW: 4,
  DEPLOYING: 5,
  DEPLOYED: 6,
  READY_FOR_LOCAL: 6,
};

export function pipelineIndex(status: string): number {
  return STATUS_STAGE[status] ?? -1;
}

export function statusTone(status: string): "neutral" | "info" | "success" | "warning" | "danger" {
  if (["DEPLOYED", "READY_FOR_LOCAL", "PASSED", "APPROVED", "MERGED"].includes(status)) {
    return "success";
  }
  if (status === "FAILED" || status === "CHANGES_REQUESTED") {
    return "danger";
  }
  if (["AWAITING_PLAN_APPROVAL", "PR_OPEN", "DEPLOYING", "PENDING"].includes(status)) {
    return "warning";
  }
  if (
    ["PLANNING", "CODING", "IN_REVIEW", "RUNNING", "RECEIVED", "PLAN_APPROVED"].includes(status)
  ) {
    return "info";
  }
  return "neutral";
}

export function safeHttpUrl(value: string | null | undefined): string | null {
  if (!value) {
    return null;
  }
  try {
    const url = new URL(value);
    return url.protocol === "http:" || url.protocol === "https:" ? url.toString() : null;
  } catch {
    return null;
  }
}

export function ExternalLink({
  href,
  children,
  className,
}: {
  href: string | null | undefined;
  children: ReactNode;
  className?: string;
}) {
  const safe = safeHttpUrl(href);
  if (!href) {
    return null;
  }
  if (!safe) {
    return <span className="text-muted-foreground">Unavailable</span>;
  }
  return (
    <a href={safe} target="_blank" rel="noopener noreferrer" className={className ?? "af-external"}>
      {children}
    </a>
  );
}

export function PageHeading({
  eyebrow,
  title,
  description,
  actions,
}: {
  eyebrow: string;
  title: string;
  description: string;
  actions?: ReactNode;
}) {
  return (
    <div className="af-page-intro">
      <div>
        <div className="af-eyebrow">{eyebrow}</div>
        <h1 className="af-page-heading">{title}</h1>
        <p>{description}</p>
      </div>
      {actions}
    </div>
  );
}

export function RunProgress({ status }: { status: string }) {
  const index = pipelineIndex(status);
  const terminal = status === "DEPLOYED" || status === "READY_FOR_LOCAL";
  return (
    <div className="af-run-progress" aria-label={`Progress ${status}`}>
      {PIPELINE_STAGES.map((stage, stageIndex) => {
        const state =
          index < 0
            ? undefined
            : terminal || stageIndex < index
              ? "complete"
              : stageIndex === index
                ? "current"
                : undefined;
        return <div key={stage} data-state={state} title={stage.replaceAll("_", " ")} />;
      })}
    </div>
  );
}

export function Metric({
  label,
  value,
  detail,
}: {
  label: string;
  value: string | number;
  detail?: string;
}) {
  return (
    <div className="af-metric flex flex-col">
      <span className="text-muted-foreground">{label}</span>
      <div className="af-metric-value">{value}</div>
      {detail ? <small className="text-muted-foreground">{detail}</small> : null}
    </div>
  );
}
