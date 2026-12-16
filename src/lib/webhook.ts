import { and, desc, eq, inArray } from "drizzle-orm";
import { z } from "zod";
import type { AppDb } from "@/db";
import {
  codingTasks,
  deployments,
  planRuns,
  projects,
  requirements,
  reviewRuns,
  type CodingTaskRow,
  type PlanRunRow,
  type RequirementRow,
} from "@/db/schema";
import { computeHmacSha256Hex, safeEqual } from "./crypto";
import { mergeRequirementStatusForDeployMode, resolveDeployMode } from "./factory-config";
import {
  classifyWorkflowStage,
  extractCursorTrackingUrl,
  isDeployWorkflow,
  isRequirementStatus,
  codingPrCarriesPlanId,
  matchFeatureBranch,
  matchPlanBranch,
  matchPlanReferenceInBody,
  nextRequirementStatus,
  parseReviewComment,
  type RequirementStatus,
  type WorkflowStage,
} from "./status";

/**
 * Verifies GitHub's X-Hub-Signature-256 header in constant time.
 */
export function verifyGitHubWebhookSignature(
  rawBody: string,
  signatureHeader: string | null | undefined,
  secret: string | null | undefined,
): boolean {
  if (!secret || secret.trim() === "" || !signatureHeader) {
    return false;
  }

  if (!signatureHeader.startsWith("sha256=")) {
    return false;
  }

  const providedHex = signatureHeader.slice("sha256=".length).trim().toLowerCase();
  if (!/^[0-9a-f]{64}$/.test(providedHex)) {
    return false;
  }

  const expectedHex = computeHmacSha256Hex(rawBody, secret);
  return safeEqual(providedHex, expectedHex);
}

const repoSchema = z.object({
  name: z.string(),
  owner: z.object({ login: z.string() }),
});

export const pullRequestWebhookSchema = z.object({
  action: z.string(),
  repository: repoSchema,
  pull_request: z.object({
    number: z.number().int(),
    html_url: z.string(),
    body: z.string().nullable().optional(),
    state: z.string(),
    merged: z.boolean().optional(),
    merged_at: z.string().nullable().optional(),
    merge_commit_sha: z.string().nullable().optional(),
    head: z.object({
      ref: z.string(),
      sha: z.string(),
    }),
  }),
});

export const workflowRunWebhookSchema = z.object({
  action: z.string(),
  repository: repoSchema,
  workflow_run: z.object({
    id: z.union([z.number(), z.string()]),
    name: z.string().nullable().optional(),
    path: z.string().optional(),
    status: z.string().nullable().optional(),
    conclusion: z.string().nullable().optional(),
    html_url: z.string(),
    head_branch: z.string().nullable().optional(),
    head_sha: z.string(),
    pull_requests: z.array(z.object({ number: z.number().int() })).optional(),
  }),
});

export const issueCommentWebhookSchema = z.object({
  action: z.string(),
  repository: repoSchema,
  issue: z.object({
    number: z.number().int(),
    pull_request: z.unknown().optional(),
  }),
  comment: z.object({
    id: z.union([z.number(), z.string()]),
    body: z.string(),
    html_url: z.string(),
  }),
});

export const releaseWebhookSchema = z.object({
  action: z.string(),
  repository: repoSchema,
  release: z.object({
    tag_name: z.string(),
    html_url: z.string(),
    target_commitish: z.string(),
    published_at: z.string().nullable().optional(),
  }),
});

export const deploymentStatusWebhookSchema = z.object({
  repository: repoSchema,
  deployment: z.object({
    id: z.union([z.number(), z.string()]),
    sha: z.string().min(1),
    ref: z.string().optional(),
    environment: z.string().optional(),
    production_environment: z.boolean().optional(),
  }),
  deployment_status: z.object({
    state: z.string().min(1),
    environment_url: z.string().nullable().optional(),
    target_url: z.string().nullable().optional(),
    description: z.string().nullable().optional(),
    log_url: z.string().nullable().optional(),
  }),
});

async function findProject(db: AppDb, owner: string, repo: string) {
  const [project] = await db
    .select()
    .from(projects)
    .where(and(eq(projects.repoOwner, owner), eq(projects.repoName, repo)))
    .limit(1);
  return project ?? null;
}

async function getProjectRequirements(db: AppDb, projectId: number): Promise<RequirementRow[]> {
  return db
    .select()
    .from(requirements)
    .where(eq(requirements.projectId, projectId))
    .orderBy(desc(requirements.updatedAt), desc(requirements.createdAt));
}

async function getLatestPlanRun(db: AppDb, requirementId: string): Promise<PlanRunRow | null> {
  const [plan] = await db
    .select()
    .from(planRuns)
    .where(eq(planRuns.requirementId, requirementId))
    .orderBy(desc(planRuns.version))
    .limit(1);
  return plan ?? null;
}

async function getPrimaryCodingTask(
  db: AppDb,
  requirementId: string,
): Promise<CodingTaskRow | null> {
  const [task] = await db
    .select()
    .from(codingTasks)
    .where(eq(codingTasks.requirementId, requirementId))
    .orderBy(desc(codingTasks.createdAt))
    .limit(1);
  return task ?? null;
}

async function updateRequirementStatus(
  db: AppDb,
  req: RequirementRow,
  candidate: RequirementStatus,
  failureReason?: string | null,
  stage?: WorkflowStage,
) {
  const current: RequirementStatus = isRequirementStatus(req.status) ? req.status : "RECEIVED";
  if (current === "BACKLOG") {
    return;
  }
  const nextStatus = nextRequirementStatus(
    current,
    candidate,
    stage ? { stage } : undefined,
  );
  const failureReasonUpdate =
    failureReason === null
      ? { failureReason: null as string | null }
      : failureReason !== undefined && nextStatus === "FAILED"
        ? { failureReason }
        : {};
  await db
    .update(requirements)
    .set({
      status: nextStatus,
      ...failureReasonUpdate,
      updatedAt: new Date(),
    })
    .where(eq(requirements.id, req.id));
}

export async function handlePullRequestWebhook(db: AppDb, payload: unknown): Promise<string> {
  const parsed = pullRequestWebhookSchema.safeParse(payload);
  if (!parsed.success) {
    return "ignored: invalid pull_request payload";
  }

  const { action, repository, pull_request: pr } = parsed.data;
  if (!["opened", "reopened", "synchronize", "closed"].includes(action)) {
    return `ignored: pull_request action ${action}`;
  }

  const project = await findProject(db, repository.owner.login, repository.name);
  if (!project) {
    return "ignored: unknown repository";
  }

  const reqs = await getProjectRequirements(db, project.id);
  const headRef = pr.head.ref;
  const isMerged = action === "closed" && pr.merged === true;
  const mergeSha =
    isMerged && isGitCommitSha(pr.merge_commit_sha) ? pr.merge_commit_sha! : null;
  const reqIdSet = new Set(reqs.map((r) => r.id));

  // 1. Plan PR match
  if (headRef.startsWith("plan/")) {
    for (const req of reqs) {
      const matched = matchPlanBranch(headRef, req.slug);
      if (!matched.matched) continue;

      const latestPlan = await getLatestPlanRun(db, req.id);
      const version = latestPlan?.version ?? 1;
      const planId = matched.planId ?? latestPlan?.planId ?? null;
      const planPath = planId ? `docs/plans/${planId}.md` : latestPlan?.planPath ?? null;

      const [upsertedPlan] = await db
        .insert(planRuns)
        .values({
          requirementId: req.id,
          version,
          planId,
          planPath,
          branchName: headRef,
          prNumber: pr.number,
          prUrl: pr.html_url,
          mergeCommitSha: mergeSha,
          status: isMerged ? "APPROVED" : pr.state === "open" ? "PR_OPEN" : "FAILED",
          failureReason: !isMerged && action === "closed" ? "Plan PR closed without merging" : null,
        })
        .onConflictDoUpdate({
          target: [planRuns.requirementId, planRuns.version],
          set: {
            planId,
            planPath,
            branchName: headRef,
            prNumber: pr.number,
            prUrl: pr.html_url,
            ...(mergeSha ? { mergeCommitSha: mergeSha } : {}),
            status: isMerged ? "APPROVED" : pr.state === "open" ? "PR_OPEN" : "FAILED",
            failureReason:
              !isMerged && action === "closed" ? "Plan PR closed without merging" : null,
            updatedAt: new Date(),
          },
        })
        .returning();

      if (isMerged) {
        await db
          .insert(codingTasks)
          .values({
            requirementId: req.id,
            planRunId: upsertedPlan.id,
            featureSlug: req.slug,
            cursorTrackingUrl: null,
            status: "QUEUED",
          })
          .onConflictDoNothing({
            target: [codingTasks.requirementId, codingTasks.featureSlug],
          });

        await updateRequirementStatus(db, req, "PLAN_APPROVED", null);
      } else if (pr.state === "open") {
        await updateRequirementStatus(db, req, "AWAITING_PLAN_APPROVAL", null);
      } else if (action === "closed") {
        await updateRequirementStatus(db, req, "FAILED", "Plan PR closed without merging");
      }

      return `processed plan PR #${pr.number} for ${req.slug}`;
    }
    return `ignored: no matching requirement for plan PR ${headRef}`;
  }

  const applyCodingPr = async (req: RequirementRow, latestPlan: PlanRunRow | null) => {
    const storedPlanId = latestPlan?.planId;
    if (storedPlanId && storedPlanId.trim() !== "") {
      if (!codingPrCarriesPlanId(headRef, pr.body, req.slug, storedPlanId)) {
        const failureReason = `Coding PR head does not contain plan id '${storedPlanId}' and the body does not reference docs/plans/${storedPlanId}.md`;
        const [existingTask] = await db
          .select()
          .from(codingTasks)
          .where(
            and(
              eq(codingTasks.requirementId, req.id),
              eq(codingTasks.featureSlug, req.slug),
            ),
          )
          .limit(1);

        if (
          existingTask?.status !== "MERGED" &&
          existingTask?.status !== "COMPLETED"
        ) {
          await db
            .insert(codingTasks)
            .values({
              requirementId: req.id,
              planRunId: latestPlan?.id ?? null,
              featureSlug: req.slug,
              branchName: headRef,
              prNumber: pr.number,
              prUrl: pr.html_url,
              status: "FAILED",
              failureReason,
            })
            .onConflictDoUpdate({
              target: [codingTasks.requirementId, codingTasks.featureSlug],
              set: {
                branchName: headRef,
                prNumber: pr.number,
                prUrl: pr.html_url,
                status: "FAILED",
                failureReason,
                updatedAt: new Date(),
              },
            });
        }
        return `failed coding PR #${pr.number} for ${req.slug}: missing plan id reference`;
      }
    }

    await db
      .insert(codingTasks)
      .values({
        requirementId: req.id,
        planRunId: latestPlan?.id ?? null,
        featureSlug: req.slug,
        branchName: headRef,
        prNumber: pr.number,
        prUrl: pr.html_url,
        mergeCommitSha: mergeSha,
        status: isMerged ? "MERGED" : pr.state === "open" ? "PR_OPEN" : "FAILED",
        failureReason: !isMerged && action === "closed" ? "Code PR closed without merging" : null,
      })
      .onConflictDoUpdate({
        target: [codingTasks.requirementId, codingTasks.featureSlug],
        set: {
          branchName: headRef,
          prNumber: pr.number,
          prUrl: pr.html_url,
          ...(mergeSha ? { mergeCommitSha: mergeSha } : {}),
          status: isMerged ? "MERGED" : pr.state === "open" ? "PR_OPEN" : "FAILED",
          failureReason:
            !isMerged && action === "closed" ? "Code PR closed without merging" : null,
          updatedAt: new Date(),
        },
      });

    if (isMerged) {
      const deployMode = await resolveDeployMode(
        repository.owner.login,
        repository.name,
        project.defaultBranch,
      );
      await updateRequirementStatus(
        db,
        req,
        mergeRequirementStatusForDeployMode(deployMode),
        null,
      );
    } else if (pr.state === "open") {
      await updateRequirementStatus(db, req, "IN_REVIEW", null);
    } else if (action === "closed") {
      await updateRequirementStatus(db, req, "FAILED", "Code PR closed without merging");
    }

    return `processed coding PR #${pr.number} for ${req.slug}`;
  };

  // 2. Coding PR match (branch or PR body reference)
  for (const req of reqs) {
    const latestPlan = await getLatestPlanRun(db, req.id);
    const branchMatched = matchFeatureBranch(headRef, req.slug, latestPlan?.planId);
    const bodyMatched = matchPlanReferenceInBody(pr.body, req.slug, latestPlan?.planId);

    if (!branchMatched && !bodyMatched) continue;

    return applyCodingPr(req, latestPlan);
  }

  if (["closed", "synchronize", "reopened"].includes(action)) {
    const prTasks = await db
      .select()
      .from(codingTasks)
      .where(
        reqIdSet.size > 0
          ? and(
              eq(codingTasks.prNumber, pr.number),
              inArray(codingTasks.requirementId, [...reqIdSet]),
            )
          : eq(codingTasks.prNumber, pr.number),
      )
      .orderBy(desc(codingTasks.createdAt));

    const matchedTask = prTasks.find((t) => reqIdSet.has(t.requirementId));
    if (matchedTask) {
      const req = reqs.find((r) => r.id === matchedTask.requirementId);
      if (req) {
        const latestPlan = await getLatestPlanRun(db, req.id);
        return applyCodingPr(req, latestPlan);
      }
    }
  }

  return `ignored: no matching requirement for PR #${pr.number}`;
}

export function isSkippedWorkflowRunPayload(payload: unknown): boolean {
  if (!payload || typeof payload !== "object") {
    return false;
  }
  const run = (payload as { workflow_run?: unknown }).workflow_run;
  if (!run || typeof run !== "object") {
    return false;
  }
  const conclusion = (run as { conclusion?: unknown }).conclusion;
  return conclusion === "skipped" || conclusion === "neutral";
}

export async function handleWorkflowRunWebhook(db: AppDb, payload: unknown): Promise<string> {
  if (isSkippedWorkflowRunPayload(payload)) {
    return "ignored: skipped_workflow_run";
  }

  const parsed = workflowRunWebhookSchema.safeParse(payload);
  if (!parsed.success) {
    return "ignored: invalid workflow_run payload";
  }

  const { action, repository, workflow_run: run } = parsed.data;
  if (!["requested", "in_progress", "completed"].includes(action)) {
    return `ignored: workflow_run action ${action}`;
  }

  const project = await findProject(db, repository.owner.login, repository.name);
  if (!project) {
    return "ignored: unknown repository";
  }

  const ghRunId = String(run.id);
  const conclusion = run.conclusion ?? null;
  const isFailure =
    action === "completed" &&
    conclusion !== null &&
    ["failure", "timed_out", "cancelled", "startup_failure"].includes(conclusion);
  const workflowStage = classifyWorkflowStage(run.path ?? run.name ?? "");
  const failureMsg = isFailure ? `Workflow ${run.name ?? ghRunId} ${conclusion}` : null;

  // Tier 1: Direct ghRunId match across plan_runs
  const [directPlan] = await db
    .select()
    .from(planRuns)
    .where(eq(planRuns.ghRunId, ghRunId))
    .limit(1);

  if (directPlan) {
    const [req] = await db
      .select()
      .from(requirements)
      .where(eq(requirements.id, directPlan.requirementId))
      .limit(1);

    if (isFailure && req) {
      await db
        .update(planRuns)
        .set({ status: "FAILED", failureReason: failureMsg, updatedAt: new Date() })
        .where(eq(planRuns.id, directPlan.id));
      await updateRequirementStatus(db, req, "FAILED", failureMsg, "planner");
      return `marked plan_run ${ghRunId} FAILED`;
    }

    if (action === "in_progress") {
      await db
        .update(planRuns)
        .set({ status: "RUNNING", ghRunUrl: run.html_url, updatedAt: new Date() })
        .where(eq(planRuns.id, directPlan.id));
    }
    return `updated plan_run ${ghRunId}`;
  }

  const reqs = await getProjectRequirements(db, project.id);
  const prNumbers = new Set((run.pull_requests ?? []).map((p) => p.number));
  const isDeploy = isDeployWorkflow(run.path, run.name);

  type ReqContext = {
    req: RequirementRow;
    latestPlan: PlanRunRow | null;
    primaryTask: CodingTaskRow | null;
  };
  const contexts: ReqContext[] = await Promise.all(
    reqs.map(async (req) => ({
      req,
      latestPlan: await getLatestPlanRun(db, req.id),
      primaryTask: await getPrimaryCodingTask(db, req.id),
    })),
  );

  const recordDeployRun = async (ctx: ReqContext) => {
    const isCompleted = action === "completed";
    const smokeTestStatus = isCompleted
      ? conclusion === "success"
        ? "PASSED"
        : "FAILED"
      : "PENDING";

    await db
      .insert(deployments)
      .values({
        requirementId: ctx.req.id,
        codingTaskId: ctx.primaryTask?.id ?? null,
        commitSha: run.head_sha,
        ghRunId,
        ghRunUrl: run.html_url,
        smokeTestStatus,
        deployedAt: isCompleted && conclusion === "success" ? new Date() : null,
      })
      .onConflictDoUpdate({
        target: [deployments.requirementId, deployments.ghRunId],
        set: {
          ghRunUrl: run.html_url,
          smokeTestStatus,
          ...(isCompleted && conclusion === "success" ? { deployedAt: new Date() } : {}),
        },
      });

    if (isCompleted) {
      if (conclusion === "success") {
        await updateRequirementStatus(db, ctx.req, "DEPLOYED", null, "deploy");
      } else {
        await updateRequirementStatus(
          db,
          ctx.req,
          "FAILED",
          failureMsg ?? `Workflow ${run.name ?? ghRunId} ${conclusion ?? "failed"}`,
          "deploy",
        );
      }
    } else {
      await updateRequirementStatus(db, ctx.req, "DEPLOYING", undefined, "deploy");
    }
    return `correlated deploy run ${ghRunId} for ${ctx.req.slug}`;
  };

  // Priority a: Exact mergeCommitSha === run.head_sha
  for (const ctx of contexts) {
    if (ctx.primaryTask?.mergeCommitSha === run.head_sha && isDeploy) {
      return recordDeployRun(ctx);
    }
    if (ctx.latestPlan?.mergeCommitSha === run.head_sha && workflowStage === "coder") {
      await db
        .insert(codingTasks)
        .values({
          requirementId: ctx.req.id,
          planRunId: ctx.latestPlan.id,
          featureSlug: ctx.req.slug,
          ghRunId,
          ghRunUrl: run.html_url,
          status: isFailure ? "FAILED" : "RUNNING",
          failureReason: failureMsg,
        })
        .onConflictDoUpdate({
          target: [codingTasks.requirementId, codingTasks.featureSlug],
          set: {
            ghRunId,
            ghRunUrl: run.html_url,
            status: isFailure ? "FAILED" : "RUNNING",
            failureReason: failureMsg,
            updatedAt: new Date(),
          },
        });

      await updateRequirementStatus(
        db,
        ctx.req,
        isFailure ? "FAILED" : "CODING",
        isFailure ? failureMsg : undefined,
        "coder",
      );
      return `correlated trigger-coder run ${ghRunId} for ${ctx.req.slug}`;
    }
  }

  // Priority b: Exact branchName === run.head_branch
  if (run.head_branch) {
    for (const ctx of contexts) {
      if (ctx.primaryTask?.branchName === run.head_branch) {
        if (isDeploy) {
          return recordDeployRun(ctx);
        }
        if (workflowStage === "review" && ctx.primaryTask) {
          const isReviewCancelled = action === "completed" && conclusion === "cancelled";
          const testStatus =
            action === "completed" ? (conclusion === "success" ? "PASSED" : "FAILED") : "PENDING";
          await db
            .insert(reviewRuns)
            .values({
              codingTaskId: ctx.primaryTask.id,
              ghRunId,
              ghRunUrl: run.html_url,
              testStatus,
            })
            .onConflictDoUpdate({
              target: [reviewRuns.codingTaskId, reviewRuns.ghRunId],
              set: {
                ghRunUrl: run.html_url,
                testStatus,
                updatedAt: new Date(),
              },
            });
          if (!isReviewCancelled) {
            await updateRequirementStatus(db, ctx.req, "IN_REVIEW", undefined, "review");
          }
          return `correlated pr-review run ${ghRunId} for ${ctx.req.slug}`;
        }
      }

      if (ctx.latestPlan?.branchName === run.head_branch && isFailure && workflowStage === "planner") {
        await db
          .update(planRuns)
          .set({
            ghRunId,
            ghRunUrl: run.html_url,
            status: "FAILED",
            failureReason: failureMsg,
            updatedAt: new Date(),
          })
          .where(eq(planRuns.id, ctx.latestPlan.id));
        await updateRequirementStatus(db, ctx.req, "FAILED", failureMsg, "planner");
        return `marked plan_run FAILED via exact branch for ${ctx.req.slug}`;
      }
    }
  }

  // Priority c: Regex match on run.head_branch using matchPlanBranch / matchFeatureBranch
  for (const ctx of contexts) {
    const isPlanBranch = matchPlanBranch(run.head_branch, ctx.req.slug).matched;
    const isPlanPr = ctx.latestPlan?.prNumber ? prNumbers.has(ctx.latestPlan.prNumber) : false;

    if (isPlanBranch || isPlanPr) {
      if (workflowStage !== "planner") {
        continue;
      }
      if (isFailure && ctx.latestPlan) {
        await db
          .update(planRuns)
          .set({
            ghRunId,
            ghRunUrl: run.html_url,
            status: "FAILED",
            failureReason: failureMsg,
            updatedAt: new Date(),
          })
          .where(eq(planRuns.id, ctx.latestPlan.id));
        await updateRequirementStatus(db, ctx.req, "FAILED", failureMsg, "planner");
        return `marked plan_run FAILED via branch/PR for ${ctx.req.slug}`;
      }
      continue;
    }

    const isFeatureBranch = matchFeatureBranch(
      run.head_branch,
      ctx.req.slug,
      ctx.latestPlan?.planId,
    );
    const isCodingPr = ctx.primaryTask?.prNumber
      ? prNumbers.has(ctx.primaryTask.prNumber)
      : false;

    if ((isFeatureBranch || isCodingPr) && ctx.primaryTask) {
      if (isDeploy) {
        return recordDeployRun(ctx);
      }
      if (workflowStage === "review") {
        const isReviewCancelled = action === "completed" && conclusion === "cancelled";
        const testStatus =
          action === "completed" ? (conclusion === "success" ? "PASSED" : "FAILED") : "PENDING";
        await db
          .insert(reviewRuns)
          .values({
            codingTaskId: ctx.primaryTask.id,
            ghRunId,
            ghRunUrl: run.html_url,
            testStatus,
          })
          .onConflictDoUpdate({
            target: [reviewRuns.codingTaskId, reviewRuns.ghRunId],
            set: {
              ghRunUrl: run.html_url,
              testStatus,
              updatedAt: new Date(),
            },
          });

        if (!isReviewCancelled) {
          await updateRequirementStatus(db, ctx.req, "IN_REVIEW", undefined, "review");
        }
        return `correlated pr-review run ${ghRunId} for ${ctx.req.slug}`;
      }
    }
  }

  // Priority d: Deploy workflow fallback by PR number or main-branch DEPLOYING / MERGED requirement
  if (isDeploy) {
    for (const ctx of contexts) {
      if (ctx.primaryTask?.prNumber && prNumbers.has(ctx.primaryTask.prNumber)) {
        return recordDeployRun(ctx);
      }
    }

    if (run.head_branch === "main" || run.head_branch === project.defaultBranch) {
      const deployingCtx = contexts.find((c) => c.req.status === "DEPLOYING");
      if (deployingCtx) {
        return recordDeployRun(deployingCtx);
      }

      for (const ctx of contexts) {
        if (ctx.primaryTask?.status === "MERGED") {
          const [existingDep] = await db
            .select({ id: deployments.id })
            .from(deployments)
            .where(eq(deployments.requirementId, ctx.req.id))
            .limit(1);
          if (!existingDep) {
            return recordDeployRun(ctx);
          }
        }
      }
    }
  }

  return `ignored: uncorrelated workflow_run ${ghRunId}`;
}

export async function handleIssueCommentWebhook(db: AppDb, payload: unknown): Promise<string> {
  const parsed = issueCommentWebhookSchema.safeParse(payload);
  if (!parsed.success) {
    return "ignored: invalid issue_comment payload";
  }

  const { action, repository, issue, comment } = parsed.data;
  if (!issue.pull_request || !["created", "edited"].includes(action)) {
    return "ignored: non-PR or irrelevant comment action";
  }

  const project = await findProject(db, repository.owner.login, repository.name);
  if (!project) {
    return "ignored: unknown repository";
  }

  const prNumber = issue.number;

  // Check if comment is on a coding PR (AI Review comment)
  const [task] = await db
    .select()
    .from(codingTasks)
    .where(eq(codingTasks.prNumber, prNumber))
    .orderBy(desc(codingTasks.createdAt))
    .limit(1);

  if (task) {
    const parsedReview = parseReviewComment(comment.body);
    if (parsedReview.isReviewComment) {
      await db
        .insert(reviewRuns)
        .values({
          codingTaskId: task.id,
          ghRunId: `pr-comment-${comment.id}`,
          verdict: parsedReview.verdict,
          p0Count: parsedReview.p0Count,
          p1Count: parsedReview.p1Count,
          commentUrl: comment.html_url,
          modelUsed: parsedReview.modelUsed,
        })
        .onConflictDoUpdate({
          target: [reviewRuns.codingTaskId, reviewRuns.ghRunId],
          set: {
            verdict: parsedReview.verdict,
            p0Count: parsedReview.p0Count,
            p1Count: parsedReview.p1Count,
            commentUrl: comment.html_url,
            modelUsed: parsedReview.modelUsed,
            updatedAt: new Date(),
          },
        });
      return `recorded AI review comment on PR #${prNumber}`;
    }
  }

  // Check if comment is on a plan PR (Cursor tracking URL)
  const [plan] = await db
    .select()
    .from(planRuns)
    .where(eq(planRuns.prNumber, prNumber))
    .orderBy(desc(planRuns.version))
    .limit(1);

  if (plan) {
    const cursor = extractCursorTrackingUrl(comment.body);
    if (cursor.cursorTrackingUrl) {
      const [req] = await db
        .select()
        .from(requirements)
        .where(eq(requirements.id, plan.requirementId))
        .limit(1);

      if (req) {
        await db
          .insert(codingTasks)
          .values({
            requirementId: req.id,
            planRunId: plan.id,
            featureSlug: req.slug,
            cursorTrackingUrl: cursor.cursorTrackingUrl,
            cursorAgentId: cursor.cursorAgentId,
            status: "RUNNING",
          })
          .onConflictDoUpdate({
            target: [codingTasks.requirementId, codingTasks.featureSlug],
            set: {
              cursorTrackingUrl: cursor.cursorTrackingUrl,
              cursorAgentId: cursor.cursorAgentId,
              status: "RUNNING",
              updatedAt: new Date(),
            },
          });

        await updateRequirementStatus(db, req, "CODING");
        return `recorded Cursor tracking URL on plan PR #${prNumber}`;
      }
    }
  }

  return `ignored: comment on PR #${prNumber} did not match review or cursor markers`;
}

export async function handleReleaseWebhook(db: AppDb, payload: unknown): Promise<string> {
  const parsed = releaseWebhookSchema.safeParse(payload);
  if (!parsed.success) {
    return "ignored: invalid release payload";
  }

  const { action, repository, release } = parsed.data;
  if (!["published", "created", "released"].includes(action)) {
    return `ignored: release action ${action}`;
  }

  const project = await findProject(db, repository.owner.login, repository.name);
  if (!project) {
    return "ignored: unknown repository";
  }

  const reqs = await getProjectRequirements(db, project.id);
  let targetReq: RequirementRow | null = null;
  let targetTask: CodingTaskRow | null = null;

  for (const req of reqs) {
    const task = await getPrimaryCodingTask(db, req.id);
    if (task?.mergeCommitSha && task.mergeCommitSha === release.target_commitish) {
      targetReq = req;
      targetTask = task;
      break;
    }
  }

  if (!targetReq) {
    const candidates = reqs.filter(
      (r) => r.status === "DEPLOYING" || r.status === "DEPLOYED",
    );
    for (const candidate of candidates) {
      const [dep] = await db
        .select()
        .from(deployments)
        .where(eq(deployments.requirementId, candidate.id))
        .orderBy(desc(deployments.createdAt))
        .limit(1);
      if (!dep || !dep.releaseTag) {
        targetReq = candidate;
        targetTask = await getPrimaryCodingTask(db, candidate.id);
        break;
      }
    }
    if (!targetReq && candidates.length > 0) {
      targetReq = candidates[0];
      targetTask = await getPrimaryCodingTask(db, targetReq.id);
    }
  }

  if (!targetReq) {
    return `ignored: no matching requirement for release ${release.tag_name}`;
  }

  const deployedAt = release.published_at ? new Date(release.published_at) : new Date();
  const [existingDep] = await db
    .select()
    .from(deployments)
    .where(eq(deployments.requirementId, targetReq.id))
    .orderBy(desc(deployments.createdAt))
    .limit(1);

  if (existingDep && !existingDep.releaseTag) {
    await db
      .update(deployments)
      .set({
        releaseTag: release.tag_name,
        releaseUrl: release.html_url,
        commitSha: existingDep.commitSha ?? release.target_commitish,
        smokeTestStatus: "PASSED",
        deployedAt: existingDep.deployedAt ?? deployedAt,
      })
      .where(eq(deployments.id, existingDep.id));
  } else {
    await db
      .insert(deployments)
      .values({
        requirementId: targetReq.id,
        codingTaskId: targetTask?.id ?? null,
        releaseTag: release.tag_name,
        releaseUrl: release.html_url,
        commitSha: release.target_commitish,
        ghRunId: `release-${release.tag_name}`,
        smokeTestStatus: "PASSED",
        deployedAt,
      })
      .onConflictDoUpdate({
        target: [deployments.requirementId, deployments.ghRunId],
        set: {
          releaseTag: release.tag_name,
          releaseUrl: release.html_url,
          commitSha: release.target_commitish,
          smokeTestStatus: "PASSED",
          deployedAt,
        },
      });
  }

  await updateRequirementStatus(db, targetReq, "DEPLOYED", null);
  return `recorded release ${release.tag_name} for ${targetReq.slug}`;
}

export interface MappedDeploymentStatus {
  deployStatus: "deploying" | "live" | "failed";
  smokeTestStatus: "PENDING" | "SKIPPED" | "FAILED";
  reqCandidate: RequirementStatus;
}

const GIT_COMMIT_SHA_RE = /^(?:[0-9a-f]{40}|[0-9a-f]{64})$/i;

/** Returns true when value is a 40- or 64-hex git object id. */
export function isGitCommitSha(value: string | null | undefined): boolean {
  if (value == null || value === "") {
    return false;
  }
  return GIT_COMMIT_SHA_RE.test(value);
}

/** Infers Vercel or Render from deployment status URLs using strict hostname checks. */
export function inferDeployProvider(
  urls: Array<string | null | undefined>,
): "vercel" | "render" | null {
  for (const raw of urls) {
    const sanitized = sanitizeHttpUrl(raw);
    if (!sanitized) {
      continue;
    }
    try {
      const { hostname } = new URL(sanitized);
      const host = hostname.toLowerCase();
      if (
        host === "vercel.com" ||
        host.endsWith(".vercel.com") ||
        host.endsWith(".vercel.app")
      ) {
        return "vercel";
      }
      if (
        host === "render.com" ||
        host.endsWith(".render.com") ||
        host.endsWith(".onrender.com")
      ) {
        return "render";
      }
    } catch {
      continue;
    }
  }
  return null;
}

/** Scrubs URL credentials from error messages and truncates to 300 chars. */
export function sanitizeErrorMessage(raw: string): string {
  return raw.replace(/:\/\/[^@\s/]+@/g, "://***@").slice(0, 300);
}

export function sanitizeHttpUrl(raw: string | null | undefined): string | null {
  const trimmed = raw?.trim() ?? "";
  if (!trimmed) {
    return null;
  }
  try {
    const parsed = new URL(trimmed);
    if (parsed.protocol === "http:" || parsed.protocol === "https:") {
      return trimmed;
    }
  } catch {
    return null;
  }
  return null;
}

export function mapDeploymentStatusState(state: string): MappedDeploymentStatus | null {
  const normalized = state.trim().toLowerCase();
  if (normalized === "pending" || normalized === "queued" || normalized === "in_progress") {
    return {
      deployStatus: "deploying",
      smokeTestStatus: "PENDING",
      reqCandidate: "DEPLOYING",
    };
  }
  if (normalized === "success") {
    return {
      deployStatus: "live",
      smokeTestStatus: "SKIPPED",
      reqCandidate: "DEPLOYED",
    };
  }
  if (normalized === "failure" || normalized === "error") {
    return {
      deployStatus: "failed",
      smokeTestStatus: "FAILED",
      reqCandidate: "FAILED",
    };
  }
  return null;
}

export async function handleDeploymentStatusWebhook(
  db: AppDb,
  payload: unknown,
): Promise<string> {
  const parsed = deploymentStatusWebhookSchema.safeParse(payload);
  if (!parsed.success) {
    return "ignored: invalid deployment_status payload";
  }

  const { repository, deployment, deployment_status: depStatus } = parsed.data;
  const isProduction =
    deployment.production_environment === true ||
    (deployment.environment ?? "").trim().toLowerCase() === "production";
  if (!isProduction) {
    return "ignored: non-production deployment";
  }

  const mapped = mapDeploymentStatusState(depStatus.state);
  if (!mapped) {
    return `ignored: deployment_status state ${depStatus.state}`;
  }

  const project = await findProject(db, repository.owner.login, repository.name);
  if (!project) {
    return "ignored: unknown repository";
  }

  const reqs = await getProjectRequirements(db, project.id);
  const reqIdSet = new Set(reqs.map((r) => r.id));
  let targetReq: RequirementRow | null = null;
  let targetTask: CodingTaskRow | null = null;

  for (const req of reqs) {
    const task = await getPrimaryCodingTask(db, req.id);
    if (task?.mergeCommitSha && task.mergeCommitSha === deployment.sha) {
      targetReq = req;
      targetTask = task;
      break;
    }
  }

  if (!targetReq && isGitCommitSha(deployment.sha)) {
    const shaTasks = await db
      .select()
      .from(codingTasks)
      .where(
        reqIdSet.size > 0
          ? and(
              eq(codingTasks.mergeCommitSha, deployment.sha),
              inArray(codingTasks.requirementId, [...reqIdSet]),
            )
          : eq(codingTasks.mergeCommitSha, deployment.sha),
      )
      .orderBy(desc(codingTasks.createdAt));

    for (const task of shaTasks) {
      if (!reqIdSet.has(task.requirementId)) {
        continue;
      }
      targetReq = reqs.find((r) => r.id === task.requirementId) ?? null;
      targetTask = task;
      break;
    }
  }

  if (!targetReq && deployment.ref) {
    const defaultBranch = project.defaultBranch ?? "main";
    const ref = deployment.ref.trim();
    const refIsSha = isGitCommitSha(ref);
    if (ref && ref !== defaultBranch && ref !== "main" && !refIsSha) {
      const refTasks = await db
        .select()
        .from(codingTasks)
        .where(
          reqIdSet.size > 0
            ? and(
                eq(codingTasks.branchName, ref),
                inArray(codingTasks.requirementId, [...reqIdSet]),
              )
            : eq(codingTasks.branchName, ref),
        )
        .orderBy(desc(codingTasks.createdAt));

      for (const task of refTasks) {
        if (!reqIdSet.has(task.requirementId)) {
          continue;
        }
        targetReq = reqs.find((r) => r.id === task.requirementId) ?? null;
        targetTask = task;
        break;
      }
    }
  }

  if (!targetReq) {
    const eligible = reqs.filter((r) => ["DEPLOYING", "IN_REVIEW"].includes(r.status));
    if (eligible.length === 1) {
      targetReq = eligible[0];
      targetTask = await getPrimaryCodingTask(db, targetReq.id);
    }
  }

  if (!targetReq) {
    return `ignored: no matching requirement for deployment ${deployment.id}`;
  }

  const ghRunId = `gh-deploy-${deployment.id}`;
  const [existingDep] = await db
    .select()
    .from(deployments)
    .where(and(eq(deployments.requirementId, targetReq.id), eq(deployments.ghRunId, ghRunId)))
    .limit(1);

  if (existingDep) {
    const isStale =
      (existingDep.deployStatus === "live" && mapped.deployStatus !== "live") ||
      (existingDep.deployStatus === "failed" && mapped.deployStatus === "deploying");
    if (isStale) {
      return `ignored: stale deployment_status ${depStatus.state} for deployment ${deployment.id}`;
    }
  }

  const liveUrl =
    sanitizeHttpUrl(depStatus.environment_url) ?? sanitizeHttpUrl(depStatus.target_url);
  const runUrl =
    sanitizeHttpUrl(depStatus.log_url) ?? sanitizeHttpUrl(depStatus.target_url);
  const deployedAt = mapped.deployStatus === "live" ? new Date() : null;
  const deployProvider =
    inferDeployProvider([
      depStatus.environment_url,
      depStatus.target_url,
      depStatus.log_url,
    ]) ?? "vercel";

  await db
    .insert(deployments)
    .values({
      requirementId: targetReq.id,
      codingTaskId: targetTask?.id ?? null,
      commitSha: deployment.sha,
      ghRunId,
      ghRunUrl: runUrl,
      deployProvider,
      deployEnvironment: "production",
      stagingUrl: liveUrl,
      deployStatus: mapped.deployStatus,
      smokeTestStatus: mapped.smokeTestStatus,
      deployRunUrl: runUrl,
      deployedAt,
    })
    .onConflictDoUpdate({
      target: [deployments.requirementId, deployments.ghRunId],
      set: {
        ...(targetTask?.id ? { codingTaskId: targetTask.id } : {}),
        commitSha: deployment.sha,
        ...(runUrl ? { ghRunUrl: runUrl, deployRunUrl: runUrl } : {}),
        deployProvider,
        deployEnvironment: "production",
        ...(liveUrl ? { stagingUrl: liveUrl } : {}),
        deployStatus: mapped.deployStatus,
        smokeTestStatus: mapped.smokeTestStatus,
        ...(deployedAt ? { deployedAt } : {}),
      },
    });

  const failureMsg =
    mapped.reqCandidate === "FAILED"
      ? (depStatus.description ?? `Production deployment ${depStatus.state}`).slice(0, 300)
      : mapped.reqCandidate === "DEPLOYED"
        ? null
        : undefined;
  await updateRequirementStatus(db, targetReq, mapped.reqCandidate, failureMsg);

  return `recorded production deployment ${deployment.id} (${mapped.deployStatus}) for ${targetReq.slug}`;
}
