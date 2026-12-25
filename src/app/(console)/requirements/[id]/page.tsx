import { notFound, redirect } from "next/navigation";
import { z } from "zod";
import {
  RequirementWorkspace,
  type RequirementWorkspaceProps,
} from "@/components/console/requirement-workspace";
import type { CodePrState, PlanPrState } from "@/components/plan-task-panel";
import { getRequirementDetail } from "@/db";
import type { CodingTaskRow, DeploymentRow, PlanRunRow } from "@/db/schema";
import { classifyCodingProvider } from "@/lib/analytics";
import { requireAdminSession } from "@/lib/auth";
import { getSafeCursorUrl, getSafePlanTrackingUrl } from "@/lib/cursor";
import { buildLocalTestCommand } from "@/lib/factory-config";

export const dynamic = "force-dynamic";

const uuidSchema = z.string().uuid();

function iso(value: Date | null | undefined): string | null {
  return value ? value.toISOString() : null;
}

function pickLatestPlan(plans: PlanRunRow[]): PlanRunRow | null {
  if (plans.length === 0) {
    return null;
  }
  return plans.reduce((best, row) => (row.version >= best.version ? row : best));
}

function pickLatestCodingTask(tasks: CodingTaskRow[]): CodingTaskRow | null {
  if (tasks.length === 0) {
    return null;
  }
  return tasks.reduce((best, row) => (row.updatedAt >= best.updatedAt ? row : best));
}

function pickLatestDeployment(deployments: DeploymentRow[]): DeploymentRow | null {
  if (deployments.length === 0) {
    return null;
  }
  return deployments.reduce((best, row) => {
    const at = row.deployedAt ?? row.createdAt;
    const bestAt = best.deployedAt ?? best.createdAt;
    return at >= bestAt ? row : best;
  });
}

function planPrState(status: string): PlanPrState | undefined {
  if (status === "PR_OPEN") return "open";
  if (status === "MERGED" || status === "APPROVED") return "merged";
  if (status === "FAILED") return "closed";
  return undefined;
}

function codePrState(status: string): CodePrState | undefined {
  if (status === "PR_OPEN") return "open";
  if (status === "MERGED") return "merged";
  if (status === "FAILED") return "closed";
  return undefined;
}

export default async function RequirementDetailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const session = await requireAdminSession();
  if (!session) {
    redirect("/login");
  }

  const { id } = await params;
  if (!uuidSchema.safeParse(id).success) {
    notFound();
  }

  const detail = await getRequirementDetail(id);
  if (!detail) {
    notFound();
  }

  const latestPlan = pickLatestPlan(detail.planRuns);
  const latestTask = pickLatestCodingTask(detail.codingTasks);
  const latestDeploy = pickLatestDeployment(detail.deployments);
  const branchName = latestTask?.branchName ?? latestPlan?.branchName ?? null;
  const pullRequestUrl = latestTask?.prUrl ?? latestPlan?.prUrl ?? null;
  const pullRequestNumber = latestTask?.prNumber ?? latestPlan?.prNumber ?? null;
  const commitSha =
    latestDeploy?.commitSha ?? latestTask?.mergeCommitSha ?? latestPlan?.mergeCommitSha ?? null;
  const p0Count = detail.reviewRuns.reduce((sum, run) => sum + run.p0Count, 0);
  const protectedPathHit = /protected path|\.github\/workflows|\.agent-factory\.yml/i.test(
    detail.failureReason ?? "",
  );
  const localCommand =
    detail.status === "READY_FOR_LOCAL"
      ? buildLocalTestCommand(branchName, false, detail.project?.defaultBranch ?? "main")
      : null;
  const repoLabel = detail.project
    ? `${detail.project.repoOwner}/${detail.project.repoName}`
    : null;

  const view: RequirementWorkspaceProps = {
    id: detail.id,
    title: detail.title,
    slug: detail.slug,
    status: detail.status,
    promptText: detail.promptText,
    failureReason: detail.failureReason,
    createdAt: detail.createdAt.toISOString(),
    repoLabel,
    branchName,
    pullRequestUrl,
    pullRequestNumber,
    commitSha,
    localCommand:
      localCommand && !localCommand.includes("<branch>") ? localCommand : null,
    p0Count,
    protectedPathHit,
    plan: detail.project
      ? {
          owner: detail.project.repoOwner,
          repo: detail.project.repoName,
          planPath: latestPlan?.planPath ?? undefined,
          refName: latestPlan?.branchName ?? undefined,
          planPrNumber: latestPlan?.prNumber ?? undefined,
          planPrState: latestPlan ? planPrState(latestPlan.status) : undefined,
          codePrNumber: latestTask?.prNumber ?? undefined,
          codePrState: latestTask ? codePrState(latestTask.status) : undefined,
        }
      : null,
    planRuns: detail.planRuns.map((plan) => ({
      id: plan.id,
      version: plan.version,
      status: plan.status,
      branchName: plan.branchName,
      planPath: plan.planPath,
      prNumber: plan.prNumber,
      prUrl: plan.prUrl,
      ghRunUrl: plan.ghRunUrl,
      trackingUrl: getSafePlanTrackingUrl(plan),
      modelUsed: plan.modelUsed,
      openQuestionsCount: plan.openQuestionsCount,
      updatedAt: plan.updatedAt.toISOString(),
    })),
    codingTasks: detail.codingTasks.map((task) => ({
      id: task.id,
      featureSlug: task.featureSlug,
      status: task.status,
      branchName: task.branchName,
      prNumber: task.prNumber,
      prUrl: task.prUrl,
      ghRunUrl: task.ghRunUrl,
      trackingUrl: getSafeCursorUrl(task.cursorTrackingUrl, task.cursorAgentId),
      provider: classifyCodingProvider(task),
      updatedAt: task.updatedAt.toISOString(),
    })),
    reviewRuns: detail.reviewRuns.map((run) => ({
      id: run.id,
      testStatus: run.testStatus,
      verdict: run.verdict,
      p0Count: run.p0Count,
      p1Count: run.p1Count,
      commentUrl: run.commentUrl,
      ghRunUrl: run.ghRunUrl,
      modelUsed: run.modelUsed,
      updatedAt: run.updatedAt.toISOString(),
    })),
    qaRuns: (detail.qaRuns ?? []).map((run) => ({
      id: run.id,
      testStatus: run.testStatus,
      securityStatus: run.securityStatus,
      verdict: run.verdict,
      attempt: run.attempt,
      p0Count: run.p0Count,
      p1Count: run.p1Count,
      commentUrl: run.commentUrl,
      ghRunUrl: run.ghRunUrl,
      modelUsed: run.modelUsed,
      updatedAt: run.updatedAt.toISOString(),
    })),
    deployments: detail.deployments.map((dep) => ({
      id: dep.id,
      deployStatus: dep.deployStatus,
      deployProvider: dep.deployProvider,
      stagingUrl: dep.stagingUrl,
      smokeTestStatus: dep.smokeTestStatus,
      smokeTestLatencyMs: dep.smokeTestLatencyMs,
      commitSha: dep.commitSha,
      releaseTag: dep.releaseTag,
      releaseUrl: dep.releaseUrl,
      runUrl: dep.deployRunUrl ?? dep.ghRunUrl,
      deployedAt: iso(dep.deployedAt),
    })),
  };

  return <RequirementWorkspace {...view} />;
}