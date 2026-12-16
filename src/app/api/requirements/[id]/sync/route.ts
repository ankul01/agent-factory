import { and, eq } from "drizzle-orm";
import { NextResponse } from "next/server";
import { z } from "zod";
import { getDb, getRequirementDetail } from "@/db";
import {
  codingTasks,
  deployments,
  planRuns,
  projects,
  requirements,
  reviewRuns,
} from "@/db/schema";
import { requireAdminSession } from "@/lib/auth";
import {
  listIssueComments as defaultListIssueComments,
  listRecentPullRequests as defaultListRecentPullRequests,
  listReleases as defaultListReleases,
  listWorkflowRuns as defaultListWorkflowRuns,
  searchPullRequestsBySlug as defaultSearchPullRequestsBySlug,
  type GitHubPullRequest,
  type GitHubWorkflowRun,
} from "@/lib/github";
import {
  mergeRequirementStatusForDeployMode,
  resolveDeployMode as defaultResolveDeployMode,
} from "@/lib/factory-config";
import {
  classifyWorkflowStage,
  codingPrCarriesPlanId,
  extractCursorTrackingUrl,
  isDeployWorkflow,
  isRequirementStatus,
  matchFeatureBranch,
  matchPlanBranch,
  matchPlanReferenceInBody,
  nextRequirementStatus,
  parseReviewComment,
  selectLatestRunPerStage,
  type RequirementStatus,
  type WorkflowStage,
} from "@/lib/status";
import {
  resolveSyncGetDb,
  resolveSyncGetRequirementDetail,
  resolveSyncListIssueComments,
  resolveSyncListRecentPullRequests,
  resolveSyncListReleases,
  resolveSyncListWorkflowRuns,
  resolveSyncRequireAdminSession,
  resolveSyncResolveDeployMode,
  resolveSyncSearchPullRequestsBySlug,
} from "@/lib/sync-route-deps";

const uuidSchema = z.string().uuid();

export async function POST(
  _request: Request,
  context: { params: Promise<{ id: string }> },
) {
  const session = await resolveSyncRequireAdminSession(requireAdminSession);
  if (!session) {
    return NextResponse.json({ error: "Unauthorized" }, { status: 401 });
  }

  const { id } = await context.params;
  if (!uuidSchema.safeParse(id).success) {
    return NextResponse.json({ error: "Invalid requirement ID" }, { status: 400 });
  }

  const db = resolveSyncGetDb(getDb);
  const getRequirementDetailResolved = resolveSyncGetRequirementDetail(
    getRequirementDetail,
  );
  const searchPullRequestsBySlug = resolveSyncSearchPullRequestsBySlug(
    defaultSearchPullRequestsBySlug,
  );
  const listRecentPullRequests = resolveSyncListRecentPullRequests(
    defaultListRecentPullRequests,
  );
  const listWorkflowRuns = resolveSyncListWorkflowRuns(defaultListWorkflowRuns);
  const listReleases = resolveSyncListReleases(defaultListReleases);
  const listIssueComments = resolveSyncListIssueComments(defaultListIssueComments);
  const resolveDeployMode = resolveSyncResolveDeployMode(defaultResolveDeployMode);
  const [req] = await db
    .select()
    .from(requirements)
    .where(eq(requirements.id, id))
    .limit(1);

  if (!req) {
    return NextResponse.json({ error: "Requirement not found" }, { status: 404 });
  }

  if (req.status === "BACKLOG") {
    const backlogDetail = await getRequirementDetailResolved(req.id);
    return NextResponse.json({ requirement: backlogDetail });
  }

  const [project] = await db
    .select()
    .from(projects)
    .where(eq(projects.id, req.projectId))
    .limit(1);

  if (!project) {
    return NextResponse.json({ error: "Project not found" }, { status: 404 });
  }

  const owner = project.repoOwner;
  const repo = project.repoName;
  const deployMode = await resolveDeployMode(owner, repo, project.defaultBranch);
  let currentStatus: RequirementStatus = isRequirementStatus(req.status)
    ? req.status
    : "RECEIVED";
  let failureReason: string | null = req.failureReason;
  let codingPrPlanIdLinkRejected = false;

  const advance = (
    candidate: RequirementStatus,
    reason?: string | null,
    stage?: WorkflowStage,
  ) => {
    currentStatus = nextRequirementStatus(
      currentStatus,
      candidate,
      stage ? { stage } : undefined,
    );
    if (reason === null) {
      failureReason = null;
    } else if (reason !== undefined && currentStatus === "FAILED") {
      failureReason = reason;
    }
  };

  // Fetch PRs (search + recent fallback), workflow runs, and releases in parallel
  const [searchedPrs, recentPrs, workflowRuns, releases] = await Promise.all([
    searchPullRequestsBySlug(owner, repo, req.slug).catch(() => []),
    listRecentPullRequests(owner, repo, 20).catch(() => []),
    listWorkflowRuns(owner, repo, 30).catch(() => []),
    listReleases(owner, repo, 15).catch(() => []),
  ]);

  const prMap = new Map<number, GitHubPullRequest>();
  for (const pr of [...searchedPrs, ...recentPrs]) {
    prMap.set(pr.number, pr);
  }
  const candidatePrs = Array.from(prMap.values());

  const detailBefore = await getRequirementDetailResolved(req.id);
  let latestPlan = detailBefore?.planRuns[0] ?? null;
  let primaryTask = detailBefore?.codingTasks[0] ?? null;

  // 1. Reconcile Plan PR
  for (const pr of candidatePrs) {
    const planMatch = matchPlanBranch(pr.head.ref, req.slug);
    if (!planMatch.matched) continue;

    const isMerged = Boolean(pr.merged_at);
    const version = latestPlan?.version ?? 1;
    const planId = planMatch.planId ?? latestPlan?.planId ?? null;
    const planPath = planId ? `docs/plans/${planId}.md` : latestPlan?.planPath ?? null;

    const [upsertedPlan] = await db
      .insert(planRuns)
      .values({
        requirementId: req.id,
        version,
        planId,
        planPath,
        branchName: pr.head.ref,
        prNumber: pr.number,
        prUrl: pr.html_url,
        mergeCommitSha: isMerged ? pr.merge_commit_sha ?? null : null,
        status: isMerged ? "APPROVED" : pr.state === "open" ? "PR_OPEN" : "FAILED",
        failureReason: !isMerged && pr.state === "closed" ? "Plan PR closed without merging" : null,
      })
      .onConflictDoUpdate({
        target: [planRuns.requirementId, planRuns.version],
        set: {
          planId,
          planPath,
          branchName: pr.head.ref,
          prNumber: pr.number,
          prUrl: pr.html_url,
          ...(isMerged && pr.merge_commit_sha ? { mergeCommitSha: pr.merge_commit_sha } : {}),
          status: isMerged ? "APPROVED" : pr.state === "open" ? "PR_OPEN" : "FAILED",
          failureReason:
            !isMerged && pr.state === "closed" ? "Plan PR closed without merging" : null,
          updatedAt: new Date(),
        },
      })
      .returning();

    latestPlan = upsertedPlan;

    if (isMerged) {
      const [upsertedTask] = await db
        .insert(codingTasks)
        .values({
          requirementId: req.id,
          planRunId: upsertedPlan.id,
          featureSlug: req.slug,
          status: "QUEUED",
        })
        .onConflictDoUpdate({
          target: [codingTasks.requirementId, codingTasks.featureSlug],
          set: {
            planRunId: upsertedPlan.id,
            updatedAt: new Date(),
          },
        })
        .returning();
      primaryTask = upsertedTask;
      advance("PLAN_APPROVED", null);
    } else if (pr.state === "open") {
      advance("AWAITING_PLAN_APPROVAL", null);
    } else {
      advance("FAILED", "Plan PR closed without merging");
    }

    // Inspect Plan PR comments for Cursor tracking URL
    const planComments = await listIssueComments(owner, repo, pr.number).catch(() => []);
    for (const comment of planComments) {
      const cursor = extractCursorTrackingUrl(comment.body);
      if (cursor.cursorTrackingUrl) {
        const [updatedTask] = await db
          .insert(codingTasks)
          .values({
            requirementId: req.id,
            planRunId: upsertedPlan.id,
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
              status: primaryTask?.status === "MERGED" || primaryTask?.status === "PR_OPEN" ? primaryTask.status : "RUNNING",
              updatedAt: new Date(),
            },
          })
          .returning();
        primaryTask = updatedTask;
        advance("CODING");
      }
    }
    break;
  }

  // 2. Reconcile Coding PR
  for (const pr of candidatePrs) {
    if (pr.head.ref.startsWith("plan/")) continue;
    const branchMatched = matchFeatureBranch(pr.head.ref, req.slug, latestPlan?.planId);
    const bodyMatched = matchPlanReferenceInBody(pr.body, req.slug, latestPlan?.planId);
    if (!branchMatched && !bodyMatched) continue;

    const storedPlanId = latestPlan?.planId;
    if (
      storedPlanId &&
      storedPlanId.trim() !== "" &&
      !codingPrCarriesPlanId(pr.head.ref, pr.body, req.slug, storedPlanId)
    ) {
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
        const [upsertedFailed] = await db
          .insert(codingTasks)
          .values({
            requirementId: req.id,
            planRunId: latestPlan?.id ?? null,
            featureSlug: req.slug,
            branchName: pr.head.ref,
            prNumber: pr.number,
            prUrl: pr.html_url,
            status: "FAILED",
            failureReason,
          })
          .onConflictDoUpdate({
            target: [codingTasks.requirementId, codingTasks.featureSlug],
            set: {
              branchName: pr.head.ref,
              prNumber: pr.number,
              prUrl: pr.html_url,
              status: "FAILED",
              failureReason,
              updatedAt: new Date(),
            },
          })
          .returning();
        primaryTask = upsertedFailed;
      }
      codingPrPlanIdLinkRejected = true;
      break;
    }

    const isMerged = Boolean(pr.merged_at);
    const [upsertedTask] = await db
      .insert(codingTasks)
      .values({
        requirementId: req.id,
        planRunId: latestPlan?.id ?? null,
        featureSlug: req.slug,
        branchName: pr.head.ref,
        prNumber: pr.number,
        prUrl: pr.html_url,
        mergeCommitSha: isMerged ? pr.merge_commit_sha ?? null : null,
        status: isMerged ? "MERGED" : pr.state === "open" ? "PR_OPEN" : "FAILED",
        failureReason: !isMerged && pr.state === "closed" ? "Code PR closed without merging" : null,
      })
      .onConflictDoUpdate({
        target: [codingTasks.requirementId, codingTasks.featureSlug],
        set: {
          branchName: pr.head.ref,
          prNumber: pr.number,
          prUrl: pr.html_url,
          ...(isMerged && pr.merge_commit_sha ? { mergeCommitSha: pr.merge_commit_sha } : {}),
          status: isMerged ? "MERGED" : pr.state === "open" ? "PR_OPEN" : "FAILED",
          failureReason:
            !isMerged && pr.state === "closed" ? "Code PR closed without merging" : null,
          updatedAt: new Date(),
        },
      })
      .returning();

    primaryTask = upsertedTask;

    if (isMerged) {
      advance(mergeRequirementStatusForDeployMode(deployMode), null);
    } else if (pr.state === "open") {
      advance("IN_REVIEW", null);
    } else {
      advance("FAILED", "Code PR closed without merging");
    }

    // Inspect Code PR comments for AI review verdict
    const codeComments = await listIssueComments(owner, repo, pr.number).catch(() => []);
    for (const comment of codeComments) {
      const parsedReview = parseReviewComment(comment.body);
      if (!parsedReview.isReviewComment) continue;

      await db
        .insert(reviewRuns)
        .values({
          codingTaskId: upsertedTask.id,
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
    }
    break;
  }

  // 3. Reconcile Workflow Runs — latest run per classified stage only
  let matchedDeployRun = false;

  const workflowFailureConclusions = [
    "failure",
    "timed_out",
    "cancelled",
    "startup_failure",
  ] as const;

  const isRunFailure = (run: GitHubWorkflowRun): boolean => {
    const conclusion = run.conclusion ?? null;
    return (
      run.status === "completed" &&
      conclusion !== null &&
      (workflowFailureConclusions as readonly string[]).includes(conclusion)
    );
  };

  const relevantWorkflowRuns: GitHubWorkflowRun[] = [];
  for (const run of workflowRuns) {
    const stage = classifyWorkflowStage(run.path ?? run.name ?? "");
    if (stage === "ignored") {
      continue;
    }

    const ghRunId = String(run.id);
    const planBranchMatch = matchPlanBranch(run.head_branch, req.slug).matched;

    if (latestPlan?.ghRunId === ghRunId || (planBranchMatch && stage === "planner")) {
      relevantWorkflowRuns.push(run);
      continue;
    }

    if (
      stage === "coder" &&
      latestPlan?.mergeCommitSha &&
      latestPlan.mergeCommitSha === run.head_sha
    ) {
      relevantWorkflowRuns.push(run);
      continue;
    }

    const prNumbers = new Set((run.pull_requests ?? []).map((p) => p.number));
    if (
      stage === "review" &&
      primaryTask &&
      (primaryTask.branchName === run.head_branch ||
        matchFeatureBranch(run.head_branch, req.slug, latestPlan?.planId) ||
        (primaryTask.prNumber !== null && prNumbers.has(primaryTask.prNumber)))
    ) {
      relevantWorkflowRuns.push(run);
      continue;
    }

    if (
      stage === "deploy" &&
      isDeployWorkflow(run.path, run.name) &&
      primaryTask &&
      ((primaryTask.mergeCommitSha && primaryTask.mergeCommitSha === run.head_sha) ||
        (primaryTask.branchName && primaryTask.branchName === run.head_branch))
    ) {
      relevantWorkflowRuns.push(run);
    }
  }

  const latestByKey = selectLatestRunPerStage(relevantWorkflowRuns);

  const plannerRun = latestByKey.get("planner");
  if (plannerRun && latestPlan) {
    const ghRunId = String(plannerRun.id);
    const conclusion = plannerRun.conclusion ?? null;
    const isFailure = isRunFailure(plannerRun);
    const failureMsg = isFailure ? `Workflow ${plannerRun.name ?? ghRunId} ${conclusion}` : null;

    if (latestPlan.ghRunId === ghRunId || matchPlanBranch(plannerRun.head_branch, req.slug).matched) {
      if (isFailure) {
        await db
          .update(planRuns)
          .set({
            ghRunId,
            ghRunUrl: plannerRun.html_url,
            status: "FAILED",
            failureReason: failureMsg,
            updatedAt: new Date(),
          })
          .where(eq(planRuns.id, latestPlan.id));
        advance("FAILED", failureMsg, "planner");
      }
    }
  }

  const coderRun = latestByKey.get("coder");
  if (coderRun && latestPlan?.mergeCommitSha === coderRun.head_sha) {
    const ghRunId = String(coderRun.id);
    const conclusion = coderRun.conclusion ?? null;
    const isFailure = isRunFailure(coderRun);
    const failureMsg = isFailure ? `Workflow ${coderRun.name ?? ghRunId} ${conclusion}` : null;

    await db
      .insert(codingTasks)
      .values({
        requirementId: req.id,
        planRunId: latestPlan.id,
        featureSlug: req.slug,
        ghRunId,
        ghRunUrl: coderRun.html_url,
        status: isFailure ? "FAILED" : "RUNNING",
        failureReason: failureMsg,
      })
      .onConflictDoUpdate({
        target: [codingTasks.requirementId, codingTasks.featureSlug],
        set: {
          ghRunId,
          ghRunUrl: coderRun.html_url,
          ...(isFailure
            ? { status: "FAILED", failureReason: failureMsg }
            : primaryTask?.status === "QUEUED"
              ? { status: "RUNNING" }
              : {}),
          updatedAt: new Date(),
        },
      });
    advance(isFailure ? "FAILED" : "CODING", isFailure ? failureMsg : undefined, "coder");
  }

  for (const [dedupKey, reviewRun] of latestByKey) {
    if (!dedupKey.startsWith("review:") || !primaryTask) {
      continue;
    }
    const ghRunId = String(reviewRun.id);
    const conclusion = reviewRun.conclusion ?? null;
    const isReviewCancelled = reviewRun.status === "completed" && conclusion === "cancelled";
    const testStatus =
      reviewRun.status === "completed" ? (conclusion === "success" ? "PASSED" : "FAILED") : "PENDING";

    await db
      .insert(reviewRuns)
      .values({
        codingTaskId: primaryTask.id,
        ghRunId,
        ghRunUrl: reviewRun.html_url,
        testStatus,
      })
      .onConflictDoUpdate({
        target: [reviewRuns.codingTaskId, reviewRuns.ghRunId],
        set: {
          ghRunUrl: reviewRun.html_url,
          testStatus,
          updatedAt: new Date(),
        },
      });

    if (!isReviewCancelled) {
      advance("IN_REVIEW", null, "review");
    }
  }

  const deployRun = latestByKey.get("deploy");
  if (
    deployRun &&
    primaryTask &&
    ((primaryTask.mergeCommitSha && primaryTask.mergeCommitSha === deployRun.head_sha) ||
      (primaryTask.branchName && primaryTask.branchName === deployRun.head_branch))
  ) {
    matchedDeployRun = true;
    const ghRunId = String(deployRun.id);
    const conclusion = deployRun.conclusion ?? null;
    const isFailure = isRunFailure(deployRun);
    const failureMsg = isFailure ? `Workflow ${deployRun.name ?? ghRunId} ${conclusion}` : null;
    const smokeTestStatus =
      deployRun.status === "completed" ? (conclusion === "success" ? "PASSED" : "FAILED") : "PENDING";

    await db
      .insert(deployments)
      .values({
        requirementId: req.id,
        codingTaskId: primaryTask.id,
        commitSha: deployRun.head_sha,
        ghRunId,
        ghRunUrl: deployRun.html_url,
        smokeTestStatus,
        deployedAt: smokeTestStatus === "PASSED" ? new Date(deployRun.updated_at) : null,
      })
      .onConflictDoUpdate({
        target: [deployments.requirementId, deployments.ghRunId],
        set: {
          ghRunUrl: deployRun.html_url,
          smokeTestStatus,
          ...(smokeTestStatus === "PASSED"
            ? { deployedAt: new Date(deployRun.updated_at) }
            : {}),
        },
      });

    if (isFailure) {
      advance("FAILED", failureMsg, "deploy");
    } else if (smokeTestStatus === "PASSED") {
      advance("DEPLOYED", null, "deploy");
    } else {
      advance("DEPLOYING", undefined, "deploy");
    }
  }

  // Fallback for MERGED coding task with no matched deploy run yet
  if (!matchedDeployRun && primaryTask?.status === "MERGED") {
    if (deployMode === "local") {
      advance("READY_FOR_LOCAL", null);
    } else {
    const mergedAtMs = primaryTask.updatedAt.getTime();
    const fallbackDeployRun = workflowRuns.find(
      (run) =>
        isDeployWorkflow(run.path, run.name) &&
        run.status === "completed" &&
        (new Date(run.created_at).getTime() >= mergedAtMs - 60_000 ||
          (primaryTask?.branchName !== null && run.head_branch === primaryTask?.branchName)),
    );

    if (fallbackDeployRun) {
      const ghRunId = String(fallbackDeployRun.id);
      const conclusion = fallbackDeployRun.conclusion ?? null;
      const isFailure =
        conclusion !== null &&
        ["failure", "timed_out", "cancelled", "startup_failure"].includes(conclusion);
      const smokeTestStatus = conclusion === "success" ? "PASSED" : "FAILED";
      const failureMsg = isFailure
        ? `Workflow ${fallbackDeployRun.name ?? ghRunId} ${conclusion}`
        : null;

      await db
        .insert(deployments)
        .values({
          requirementId: req.id,
          codingTaskId: primaryTask.id,
          commitSha: fallbackDeployRun.head_sha,
          ghRunId,
          ghRunUrl: fallbackDeployRun.html_url,
          smokeTestStatus,
          deployedAt:
            smokeTestStatus === "PASSED" ? new Date(fallbackDeployRun.updated_at) : null,
        })
        .onConflictDoUpdate({
          target: [deployments.requirementId, deployments.ghRunId],
          set: {
            ghRunUrl: fallbackDeployRun.html_url,
            smokeTestStatus,
            ...(smokeTestStatus === "PASSED"
              ? { deployedAt: new Date(fallbackDeployRun.updated_at) }
              : {}),
          },
        });

      if (isFailure) {
        advance("FAILED", failureMsg, "deploy");
      } else if (smokeTestStatus === "PASSED") {
        advance("DEPLOYED", null, "deploy");
      }
    }
    }
  }

  // 4. Reconcile Releases
  if (primaryTask?.mergeCommitSha || primaryTask?.status === "MERGED") {
    const matchingRelease =
      (primaryTask.mergeCommitSha
        ? releases.find((rel) => rel.target_commitish === primaryTask?.mergeCommitSha)
        : undefined) ??
      releases.find(
        (rel) =>
          primaryTask &&
          new Date(rel.created_at).getTime() >= primaryTask.updatedAt.getTime() - 60_000,
      );

    if (matchingRelease) {
      const existingDeps = await db
        .select()
        .from(deployments)
        .where(eq(deployments.requirementId, req.id));
      const missingReleaseDep = existingDeps.find((d) => !d.releaseTag);
      const deployedAt = matchingRelease.published_at
        ? new Date(matchingRelease.published_at)
        : new Date(matchingRelease.created_at);

      if (missingReleaseDep) {
        await db
          .update(deployments)
          .set({
            releaseTag: matchingRelease.tag_name,
            releaseUrl: matchingRelease.html_url,
            commitSha: missingReleaseDep.commitSha ?? matchingRelease.target_commitish,
            smokeTestStatus: "PASSED",
            deployedAt: missingReleaseDep.deployedAt ?? deployedAt,
          })
          .where(eq(deployments.id, missingReleaseDep.id));
      } else {
        await db
          .insert(deployments)
          .values({
            requirementId: req.id,
            codingTaskId: primaryTask.id,
            releaseTag: matchingRelease.tag_name,
            releaseUrl: matchingRelease.html_url,
            commitSha: matchingRelease.target_commitish,
            ghRunId: `release-${matchingRelease.tag_name}`,
            smokeTestStatus: "PASSED",
            deployedAt,
          })
          .onConflictDoUpdate({
            target: [deployments.requirementId, deployments.ghRunId],
            set: {
              releaseTag: matchingRelease.tag_name,
              releaseUrl: matchingRelease.html_url,
              commitSha: matchingRelease.target_commitish,
              smokeTestStatus: "PASSED",
              deployedAt,
            },
          });
      }
      advance("DEPLOYED", null);
    }
  }

  if (!codingPrPlanIdLinkRejected) {
    await db
      .update(requirements)
      .set({
        status: currentStatus,
        failureReason: currentStatus === "FAILED" ? failureReason : null,
        updatedAt: new Date(),
      })
      .where(eq(requirements.id, req.id));
  }

  const updatedDetail = await getRequirementDetailResolved(req.id);
  return NextResponse.json({ requirement: updatedDetail });
}
