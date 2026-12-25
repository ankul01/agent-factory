"use client";

import { useMemo, useState, type ReactNode } from "react";
import { PlanTaskPanel, type CodePrState, type PlanPrState } from "@/components/plan-task-panel";
import { CopyLocalTestCommand } from "@/components/CopyLocalTestCommand";
import { SyncRequirementButton } from "@/components/RequirementsTable";
import { StatusBadge } from "@/components/StatusBadge";
import { qaStatusDisplay } from "@/lib/qa-status";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import {
  ExternalLink,
  PIPELINE_STAGES,
  PageHeading,
  pipelineIndex,
  statusTone,
} from "./presentation";

export interface RequirementWorkspaceProps {
  id: string;
  title: string;
  slug: string;
  status: string;
  promptText: string;
  failureReason: string | null;
  createdAt: string;
  repoLabel: string | null;
  branchName: string | null;
  pullRequestUrl: string | null;
  pullRequestNumber: number | null;
  commitSha: string | null;
  localCommand: string | null;
  p0Count: number;
  protectedPathHit: boolean;
  plan: {
    owner: string;
    repo: string;
    planPath?: string;
    refName?: string;
    planPrNumber?: number;
    planPrState?: PlanPrState;
    codePrNumber?: number;
    codePrState?: CodePrState;
  } | null;
  planRuns: Array<{
    id: string;
    version: number;
    status: string;
    branchName: string | null;
    planPath: string | null;
    prNumber: number | null;
    prUrl: string | null;
    ghRunUrl: string | null;
    trackingUrl: string | null;
    modelUsed: string | null;
    openQuestionsCount: number;
    updatedAt: string;
  }>;
  codingTasks: Array<{
    id: string;
    featureSlug: string;
    status: string;
    branchName: string | null;
    prNumber: number | null;
    prUrl: string | null;
    ghRunUrl: string | null;
    trackingUrl: string | null;
    provider: string;
    updatedAt: string;
  }>;
  reviewRuns: Array<{
    id: string;
    testStatus: string;
    verdict: string;
    p0Count: number;
    p1Count: number;
    commentUrl: string | null;
    ghRunUrl: string | null;
    modelUsed: string | null;
    updatedAt: string;
  }>;
  qaRuns?: Array<{
    id: string;
    testStatus: string;
    securityStatus: string;
    verdict: string;
    attempt: number;
    p0Count: number;
    p1Count: number;
    commentUrl: string | null;
    ghRunUrl: string | null;
    modelUsed: string | null;
    updatedAt: string;
  }>;
  deployments: Array<{
    id: string;
    deployStatus: string | null;
    deployProvider: string | null;
    stagingUrl: string | null;
    smokeTestStatus: string;
    smokeTestLatencyMs: number | null;
    commitSha: string | null;
    releaseTag: string | null;
    releaseUrl: string | null;
    runUrl: string | null;
    deployedAt: string | null;
  }>;
}

function CopyChip({
  label,
  value,
  display,
}: {
  label: string;
  value: string;
  display?: string;
}) {
  const [copied, setCopied] = useState(false);
  return (
    <button
      type="button"
      className="max-w-full truncate rounded-md border border-border bg-card px-2 py-1 font-mono text-xs"
      onClick={() => {
        if (!navigator.clipboard?.writeText) {
          return;
        }
        void navigator.clipboard
          .writeText(value)
          .then(() => {
            setCopied(true);
            window.setTimeout(() => setCopied(false), 1500);
          })
          .catch(() => undefined);
      }}
    >
      {label}: {copied ? "Copied" : (display ?? value)}
    </button>
  );
}

function FormatWhen({ value }: { value: string | null }) {
  if (!value) {
    return <>—</>;
  }
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return <>{value}</>;
  }
  return (
    <time dateTime={date.toISOString()} suppressHydrationWarning>
      {date.toLocaleString()}
    </time>
  );
}

const EMPTY_QA_RUNS: NonNullable<RequirementWorkspaceProps["qaRuns"]> = [];

export function RequirementWorkspace(props: RequirementWorkspaceProps) {
  const qaRuns = props.qaRuns ?? EMPTY_QA_RUNS;
  const index = pipelineIndex(props.status);
  const terminal = props.status === "DEPLOYED" || props.status === "READY_FOR_LOCAL";
  const p0Reviews = props.reviewRuns.filter((run) => run.p0Count > 0);
  const p1Reviews = props.reviewRuns.filter((run) => run.p1Count > 0);
  const timeline = useMemo(() => {
    return [
      ...props.planRuns.map((plan) => ({
        id: plan.id,
        stage: "Plan",
        status: plan.status,
        at: plan.updatedAt,
        detail: `v${plan.version}${plan.openQuestionsCount > 0 ? ` · ${plan.openQuestionsCount} Qs` : ""}`,
      })),
      ...props.codingTasks.map((task) => ({
        id: task.id,
        stage: "Coding",
        status: task.status,
        at: task.updatedAt,
        detail: task.branchName ?? task.featureSlug,
      })),
      ...props.reviewRuns.map((run) => ({
        id: run.id,
        stage: "Review",
        status: run.verdict,
        at: run.updatedAt,
        detail: `P0 ${run.p0Count} · P1 ${run.p1Count}`,
      })),
      ...qaRuns.map((run) => {
        const qa = qaStatusDisplay(run);
        return {
          id: run.id,
          stage: "QA",
          status: qa.verdict,
          at: run.updatedAt,
          detail: `${qa.attemptLabel} · ${qa.security}${qa.escalated ? " · escalated" : ""}`,
        };
      }),
    ].sort((a, b) => new Date(b.at).getTime() - new Date(a.at).getTime());
  }, [props.planRuns, props.codingTasks, props.reviewRuns, qaRuns]);

  return (
    <div className="space-y-4">
      <PageHeading
        eyebrow="Requirement"
        title={props.title}
        description={props.slug}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <span className="af-status" data-tone={statusTone(props.status)}>
              {props.status.replaceAll("_", " ")}
            </span>
            <SyncRequirementButton requirementId={props.id} />
          </div>
        }
      />

      <div className="flex flex-wrap items-center gap-2">
        {props.repoLabel && (
          <span className="font-mono text-xs text-muted-foreground">{props.repoLabel}</span>
        )}
        {props.branchName && <CopyChip label="Branch" value={props.branchName} />}
        {props.commitSha && (
          <CopyChip label="SHA" value={props.commitSha} display={props.commitSha.slice(0, 7)} />
        )}
        {props.pullRequestUrl && (
          <ExternalLink href={props.pullRequestUrl}>
            PR #{props.pullRequestNumber ?? ""}
          </ExternalLink>
        )}
        <span className="text-xs text-muted-foreground">
          Created <FormatWhen value={props.createdAt} />
        </span>
      </div>

      <div className="af-stepper" aria-label="Requirement progress">
        {PIPELINE_STAGES.map((stage, stageIndex) => {
          const state =
            index < 0
              ? undefined
              : terminal || stageIndex < index
                ? "complete"
                : stageIndex === index
                  ? "current"
                  : undefined;
          return (
            <div key={stage} className="af-step" data-state={state}>
              <span className="af-step-bar" />
              <span>{stage.replaceAll("_", " ")}</span>
            </div>
          );
        })}
      </div>

      {props.failureReason && (
        <div role="alert" className="af-security-banner">
          <strong>Failure</strong>
          <p className="font-mono text-xs">{props.failureReason}</p>
        </div>
      )}
      {props.p0Count > 0 && (
        <div role="alert" className="af-security-banner">
          P0 findings recorded ({props.p0Count}). Secret values are not displayed.
        </div>
      )}
      {props.protectedPathHit && (
        <div className="af-warning-banner">
          A failure mentions a protected path. Workflow and factory config files stay read-only.
        </div>
      )}

      <Tabs defaultValue="plan">
        <TabsList className="af-workspace-tabs">
          <TabsTrigger value="plan">Plan & Review</TabsTrigger>
          <TabsTrigger value="security">PR Review & Security</TabsTrigger>
          <TabsTrigger value="telemetry">Execution Telemetry</TabsTrigger>
          <TabsTrigger value="deploy">Deployment</TabsTrigger>
        </TabsList>

        <TabsContent value="plan" className="space-y-4">
          <pre className="whitespace-pre-wrap rounded-lg border border-border bg-card p-4 text-sm">
            {props.promptText}
          </pre>
          {props.plan ? (
            <PlanTaskPanel
              owner={props.plan.owner}
              repo={props.plan.repo}
              planPath={props.plan.planPath}
              refName={props.plan.refName}
              planPrNumber={props.plan.planPrNumber}
              planPrState={props.plan.planPrState}
              codePrNumber={props.plan.codePrNumber}
              codePrState={props.plan.codePrState}
            />
          ) : (
            <p className="text-sm text-muted-foreground">No repository is attached to this requirement.</p>
          )}
          <RunTable
            empty="No plan runs recorded."
            headers={["Ver", "Status", "Branch", "Links", "Model", "Qs", "Updated"]}
            rows={props.planRuns.map((plan) => [
              `v${plan.version}`,
              <StatusBadge key="s" status={plan.status} />,
              plan.branchName ?? plan.planPath ?? "—",
              <span key="l" className="space-x-2">
                <ExternalLink href={plan.trackingUrl}>Track Plan Agent ↗</ExternalLink>
                <ExternalLink href={plan.prUrl}>PR #{plan.prNumber}</ExternalLink>
                <ExternalLink href={plan.ghRunUrl}>Actions</ExternalLink>
              </span>,
              plan.modelUsed?.trim() || "waterfall",
              plan.openQuestionsCount,
              <FormatWhen key="u" value={plan.updatedAt} />,
            ])}
          />
        </TabsContent>

        <TabsContent value="security" className="space-y-4">
          <div className="grid gap-3 sm:grid-cols-2">
            <div className="rounded-lg border border-border bg-card p-4">
              <div className="af-eyebrow">P0</div>
              {p0Reviews.length === 0 ? (
                <p className="text-sm text-muted-foreground">No P0 counts recorded.</p>
              ) : (
                p0Reviews.map((run) => (
                  <p key={run.id} className="text-sm">
                    {run.p0Count} findings · {run.verdict}
                  </p>
                ))
              )}
            </div>
            <div className="rounded-lg border border-border bg-card p-4">
              <div className="af-eyebrow">P1</div>
              {p1Reviews.length === 0 ? (
                <p className="text-sm text-muted-foreground">No P1 counts recorded.</p>
              ) : (
                p1Reviews.map((run) => (
                  <p key={run.id} className="text-sm">
                    {run.p1Count} findings · {run.verdict}
                  </p>
                ))
              )}
            </div>
          </div>
          <p className="text-sm text-muted-foreground">
            Finding text is not stored. Counts come from review runs. Use the fix action on an open code pull request.
          </p>
          <RunTable
            empty="No review runs recorded."
            headers={["Tests", "Verdict", "Findings", "Links", "Updated"]}
            rows={props.reviewRuns.map((run) => [
              <StatusBadge key="t" status={run.testStatus} />,
              <StatusBadge key="v" status={run.verdict} />,
              `P0 ${run.p0Count} · P1 ${run.p1Count}${run.modelUsed ? ` · ${run.modelUsed}` : ""}`,
              <span key="l" className="space-x-2">
                <ExternalLink href={run.commentUrl}>Comment</ExternalLink>
                <ExternalLink href={run.ghRunUrl}>Actions</ExternalLink>
              </span>,
              <FormatWhen key="u" value={run.updatedAt} />,
            ])}
          />
          <RunTable
            empty="No QA runs recorded."
            headers={["Tests", "Verdict", "Attempt", "Security", "Links", "Updated"]}
            rows={qaRuns.map((run) => {
              const qa = qaStatusDisplay(run);
              return [
                <StatusBadge key="t" status={run.testStatus} />,
                <StatusBadge key="v" status={qa.verdict} />,
                qa.attemptLabel,
                <StatusBadge key="s" status={qa.security} />,
                <span key="l" className="space-x-2">
                  <ExternalLink href={run.commentUrl}>Comment</ExternalLink>
                  <ExternalLink href={run.ghRunUrl}>Actions</ExternalLink>
                </span>,
                <FormatWhen key="u" value={run.updatedAt} />,
              ];
            })}
          />
        </TabsContent>

        <TabsContent value="telemetry" className="space-y-4">
          <p className="text-sm text-muted-foreground">
            Chronological timeline across plan, coding, and review records. Per-event latency is
            not recorded.
          </p>
          {timeline.length === 0 ? (
            <p className="text-sm text-muted-foreground">No execution records yet.</p>
          ) : (
            <div className="af-timeline">
              {timeline.map((entry) => (
                <div key={`${entry.stage}-${entry.id}`} className="af-timeline-node">
                  <div className="af-timeline-icon" aria-hidden />
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2 text-sm">
                      <span className="font-medium">{entry.stage}</span>
                      <StatusBadge status={entry.status} />
                      <span className="text-muted-foreground">
                        <FormatWhen value={entry.at} />
                      </span>
                    </div>
                    <p className="mt-1 font-mono text-xs text-muted-foreground">{entry.detail}</p>
                  </div>
                </div>
              ))}
            </div>
          )}
          <RunTable
            empty="No coding tasks started yet."
            headers={["Feature", "Status", "Branch", "Provider", "Links", "Updated"]}
            rows={props.codingTasks.map((task) => [
              task.featureSlug,
              <StatusBadge key="s" status={task.status} />,
              task.branchName ?? "—",
              task.provider,
              <span key="l" className="space-x-2">
                <ExternalLink href={task.trackingUrl}>Track agent</ExternalLink>
                <ExternalLink href={task.prUrl}>PR #{task.prNumber}</ExternalLink>
                <ExternalLink href={task.ghRunUrl}>Actions</ExternalLink>
              </span>,
              <FormatWhen key="u" value={task.updatedAt} />,
            ])}
          />
        </TabsContent>

        <TabsContent value="deploy" className="space-y-4">
          {props.localCommand ? <CopyLocalTestCommand command={props.localCommand} /> : null}
          <RunTable
            empty="No deployments recorded."
            headers={["Status", "URL", "Smoke", "SHA", "Release", "Run", "Deployed"]}
            rows={props.deployments.map((dep) => [
              `${dep.deployStatus ?? dep.smokeTestStatus}${dep.deployProvider ? ` · ${dep.deployProvider}` : ""}`,
              <ExternalLink key="u" href={dep.stagingUrl}>
                Open staging
              </ExternalLink>,
              dep.smokeTestLatencyMs != null
                ? `${dep.smokeTestStatus} · ${dep.smokeTestLatencyMs}ms`
                : dep.smokeTestStatus,
              dep.commitSha ? dep.commitSha.slice(0, 7) : "—",
              dep.releaseTag ? (
                dep.releaseUrl ? (
                  <ExternalLink key="rel" href={dep.releaseUrl}>
                    {dep.releaseTag}
                  </ExternalLink>
                ) : (
                  dep.releaseTag
                )
              ) : (
                "—"
              ),
              <ExternalLink key="r" href={dep.runUrl}>
                Actions
              </ExternalLink>,
              <FormatWhen key="d" value={dep.deployedAt} />,
            ])}
          />
        </TabsContent>
      </Tabs>
    </div>
  );
}

function RunTable({
  headers,
  rows,
  empty,
}: {
  headers: string[];
  rows: Array<Array<ReactNode>>;
  empty: string;
}) {
  return (
    <div className="overflow-x-auto rounded-lg border border-border">
      <table className="af-table">
        <thead>
          <tr>
            {headers.map((header) => (
              <th key={header}>{header}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.length === 0 ? (
            <tr>
              <td colSpan={headers.length}>{empty}</td>
            </tr>
          ) : (
            rows.map((row, index) => (
              <tr key={index}>
                {row.map((cell, cellIndex) => (
                  <td key={cellIndex}>{cell}</td>
                ))}
              </tr>
            ))
          )}
        </tbody>
      </table>
    </div>
  );
}
