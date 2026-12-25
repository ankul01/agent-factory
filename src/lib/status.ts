export const REQUIREMENT_STATUSES = [
  "BACKLOG",
  "RECEIVED",
  "PLANNING",
  "AWAITING_PLAN_APPROVAL",
  "PLAN_APPROVED",
  "CODING",
  "IN_REVIEW",
  "DEPLOYING",
  "DEPLOYED",
  "READY_FOR_LOCAL",
  "FAILED",
] as const;

export type RequirementStatus = (typeof REQUIREMENT_STATUSES)[number];

export const PLAN_RUN_STATUSES = [
  "QUEUED",
  "RUNNING",
  "PR_OPEN",
  "APPROVED",
  "FAILED",
] as const;

export type PlanRunStatus = (typeof PLAN_RUN_STATUSES)[number];

export const CODING_TASK_STATUSES = [
  "QUEUED",
  "RUNNING",
  "PR_OPEN",
  "MERGED",
  "FAILED",
] as const;

export type CodingTaskStatus = (typeof CODING_TASK_STATUSES)[number];

export const TEST_STATUSES = ["PENDING", "PASSED", "FAILED"] as const;
export type TestStatus = (typeof TEST_STATUSES)[number];

export const REVIEW_VERDICTS = ["PENDING", "APPROVED", "CHANGES_REQUESTED"] as const;
export type ReviewVerdict = (typeof REVIEW_VERDICTS)[number];

export const SLUG_REGEX = /^[a-z0-9](?:[a-z0-9-]{0,38}[a-z0-9])?$/;

const LIFECYCLE_RANK: Record<Exclude<RequirementStatus, "FAILED">, number> = {
  BACKLOG: -2,
  RECEIVED: 0,
  PLANNING: 1,
  AWAITING_PLAN_APPROVAL: 2,
  PLAN_APPROVED: 3,
  CODING: 4,
  IN_REVIEW: 5,
  DEPLOYING: 6,
  DEPLOYED: 7,
  READY_FOR_LOCAL: 7,
};

export type WorkflowStage = "planner" | "coder" | "review" | "deploy" | "ignored";

export const stageRankMap: Record<RequirementStatus, number> = {
  BACKLOG: -2,
  RECEIVED: 0,
  PLANNING: 1,
  AWAITING_PLAN_APPROVAL: 2,
  PLAN_APPROVED: 3,
  CODING: 4,
  IN_REVIEW: 5,
  DEPLOYING: 6,
  DEPLOYED: 7,
  READY_FOR_LOCAL: 7,
  FAILED: -1,
};

export const workflowStageRankMap: Record<Exclude<WorkflowStage, "ignored">, number> = {
  planner: 2,
  coder: 4,
  review: 5,
  deploy: 6,
};

export function workflowFilenameFromPath(workflowPath: string): string {
  const trimmed = workflowPath.trim();
  const slash = trimmed.lastIndexOf("/");
  const basename = slash >= 0 ? trimmed.slice(slash + 1) : trimmed;
  return basename.replace(/@.*$/, "").toLowerCase();
}

/**
 * Classifies a GitHub Actions workflow path or filename into a factory stage.
 */
export function classifyWorkflowStage(workflowPath: string): WorkflowStage {
  const filename = workflowFilenameFromPath(workflowPath);
  if (!filename) {
    return "ignored";
  }

  if (
    filename === "planner.yml" ||
    filename === "planner.yaml" ||
    filename === "planner-revise.yml" ||
    filename === "planner-revise.yaml"
  ) {
    return "planner";
  }
  if (filename === "trigger-coder.yml" || filename === "trigger-coder.yaml") {
    return "coder";
  }
  if (
    filename === "pr-review.yml" ||
    filename === "pr-review.yaml" ||
    filename === "ci.yml" ||
    filename === "ci.yaml"
  ) {
    return "review";
  }
  if (filename === "deploy.yml" || filename === "deploy.yaml") {
    return "deploy";
  }

  if (
    filename === "qa-test.yml" ||
    filename === "qa-test.yaml" ||
    filename === "reusable-qa-test.yml" ||
    filename === "reusable-qa-test.yaml"
  ) {
    return "ignored";
  }

  if (
    filename === "plan-review.yml" ||
    filename === "plan-review.yaml" ||
    filename === "reusable-plan-review.yml" ||
    filename === "reusable-plan-review.yaml"
  ) {
    return "ignored";
  }

  if (filename.includes("plan")) {
    return "planner";
  }
  if (filename.includes("coder")) {
    return "coder";
  }
  if (filename.includes("review")) {
    return "review";
  }
  if (filename.includes("deploy")) {
    return "deploy";
  }

  return "ignored";
}

export interface WorkflowRunLike {
  id: number;
  path?: string | null;
  name?: string | null;
  created_at: string;
  run_number?: number;
}

function compareWorkflowRuns<T extends WorkflowRunLike>(a: T, b: T): number {
  const aCreated = Date.parse(a.created_at);
  const bCreated = Date.parse(b.created_at);
  const aTime = Number.isNaN(aCreated) ? 0 : aCreated;
  const bTime = Number.isNaN(bCreated) ? 0 : bCreated;
  if (aTime !== bTime) {
    return aTime - bTime;
  }
  const aNum = a.run_number ?? 0;
  const bNum = b.run_number ?? 0;
  if (aNum !== bNum) {
    return aNum - bNum;
  }
  return a.id - b.id;
}

export function workflowRunDedupKey(run: WorkflowRunLike): string | null {
  const stage = classifyWorkflowStage(run.path ?? run.name ?? "");
  if (stage === "ignored") {
    return null;
  }
  if (stage === "review") {
    const filename = workflowFilenameFromPath(run.path ?? run.name ?? "");
    return filename ? `review:${filename}` : "review:unknown";
  }
  return stage;
}

/**
 * Returns the latest workflow run per dedup key (stage, or per review workflow file).
 */
export function selectLatestRunPerStage<T extends WorkflowRunLike>(runs: T[]): Map<string, T> {
  const byKey = new Map<string, T>();
  for (const run of runs) {
    const key = workflowRunDedupKey(run);
    if (!key) {
      continue;
    }
    const existing = byKey.get(key);
    if (!existing || compareWorkflowRuns(run, existing) > 0) {
      byKey.set(key, run);
    }
  }
  return byKey;
}

export interface NextRequirementStatusOptions {
  stage?: WorkflowStage;
}

/**
 * Stage-aware monotonic transition for requirement status.
 */
export function transitionRequirementStatus(
  current: RequirementStatus,
  candidate: RequirementStatus,
  stage: WorkflowStage,
): RequirementStatus {
  if (stage === "ignored") {
    return current;
  }

  if (current === "BACKLOG" && candidate === "FAILED") {
    return current;
  }

  if (candidate === "FAILED") {
    if (stage === "review") {
      if (current === "CODING" || current === "FAILED") {
        return "IN_REVIEW";
      }
      return current;
    }
    const eventRank = workflowStageRankMap[stage];
    if (stageRankMap[current] <= eventRank) {
      return "FAILED";
    }
    return current;
  }

  if (current === "FAILED" && stage === "review") {
    return current;
  }

  if (stageRankMap[candidate] > stageRankMap[current]) {
    return candidate;
  }
  return current;
}

export function callbackStageToWorkflowStage(
  stage: "plan" | "coding" | "review" | "deploy",
): Exclude<WorkflowStage, "ignored"> {
  switch (stage) {
    case "plan":
      return "planner";
    case "coding":
      return "coder";
    case "review":
      return "review";
    case "deploy":
      return "deploy";
  }
}

function escapeRegExp(input: string): string {
  return input.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

/**
 * Normalizes arbitrary text into a valid <=40 char kebab-case slug.
 */
export function slugifyTitle(input: string): string {
  return input
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 40)
    .replace(/-+$/g, "");
}

/**
 * Anchored match for plan branches:
 * - plan/<YYYYMMDD-HHMMSS>-<slug>
 * - plan/<slug>
 */
export function matchPlanBranch(
  branchName: string | null | undefined,
  slug: string,
): { matched: boolean; planId: string | null } {
  if (!branchName || !SLUG_REGEX.test(slug)) {
    return { matched: false, planId: null };
  }

  const escaped = escapeRegExp(slug);
  const timestamped = new RegExp(`^plan/(\\d{8}-\\d{6}-${escaped})$`);
  const tsMatch = timestamped.exec(branchName);
  if (tsMatch) {
    return { matched: true, planId: tsMatch[1] };
  }

  const exact = new RegExp(`^plan/(${escaped})$`);
  const exactMatch = exact.exec(branchName);
  if (exactMatch) {
    return { matched: true, planId: exactMatch[1] };
  }

  return { matched: false, planId: null };
}

/**
 * Anchored match for coding feature branches:
 * - feat/<planId> (when planId is known)
 * - ^(?:cursor|feat|feature|fix)/(?:implement-)?(?:\d{8}-\d{6}-)?<slug>(?:-[a-f0-9]{4,8})?$
 */
export function matchFeatureBranch(
  branchName: string | null | undefined,
  slug: string,
  planId?: string | null,
): boolean {
  if (!branchName || !SLUG_REGEX.test(slug)) {
    return false;
  }

  if (
    planId &&
    (branchName === `feat/${planId}` || branchName.startsWith(`feat/${planId}-`))
  ) {
    return true;
  }

  const escaped = escapeRegExp(slug);
  const re = new RegExp(
    `^(?:cursor|feat|feature|fix)/(?:implement-)?(?:\\d{8}-\\d{6}-)?${escaped}(?:-task-[a-z0-9_-]+)?(?:-[a-f0-9]{4,8})?$`,
  );
  return re.test(branchName);
}

/**
 * Identifies whether a GitHub Actions workflow run belongs to a deploy workflow.
 */
export function isDeployWorkflow(
  path?: string | null,
  name?: string | null,
): boolean {
  const normalizedPath = (path ?? "").toLowerCase().replace(/@.*$/, "");
  if (
    normalizedPath === "deploy.yml" ||
    normalizedPath === "deploy.yaml" ||
    normalizedPath.endsWith("/deploy.yml") ||
    normalizedPath.endsWith("/deploy.yaml")
  ) {
    return true;
  }

  return (name ?? "").toLowerCase().includes("deploy");
}

/**
 * Fallback match for PR bodies referencing an approved plan file:
 * docs/plans/<planId>.md or docs/plans/(<YYYYMMDD-HHMMSS>-)?<slug>.md
 */
/**
 * Whether a linked coding PR carries the requirement's plan id on the branch or body.
 */
export function codingPrCarriesPlanId(
  headRef: string | null | undefined,
  prBody: string | null | undefined,
  slug: string,
  planId?: string | null,
): boolean {
  if (!planId || planId.trim() === "") {
    return true;
  }
  if (headRef && headRef.includes(planId)) {
    return true;
  }
  return matchPlanReferenceInBody(prBody, slug, planId);
}

export function matchPlanReferenceInBody(
  prBody: string | null | undefined,
  slug: string,
  planId?: string | null,
): boolean {
  if (!prBody || !SLUG_REGEX.test(slug)) {
    return false;
  }

  if (planId && prBody.includes(`docs/plans/${planId}.md`)) {
    return true;
  }

  const escaped = escapeRegExp(slug);
  const re = new RegExp(`docs/plans/(?:\\d{8}-\\d{6}-)?${escaped}\\.md`);
  return re.test(prBody);
}

/**
 * Monotonic state transition guard preventing out-of-order webhooks or sync
 * from regressing requirement status.
 */
export function nextRequirementStatus(
  current: RequirementStatus,
  candidate: RequirementStatus,
  options?: NextRequirementStatusOptions,
): RequirementStatus {
  if (options?.stage) {
    return transitionRequirementStatus(current, candidate, options.stage);
  }

  if (current === "DEPLOYED" || current === "READY_FOR_LOCAL") {
    return current;
  }
  if (current === "BACKLOG" && candidate === "FAILED") {
    return current;
  }
  if (candidate === "FAILED") {
    return "FAILED";
  }
  if (current === "FAILED") {
    return candidate;
  }

  return LIFECYCLE_RANK[candidate] >= LIFECYCLE_RANK[current] ? candidate : current;
}

export function isRequirementStatus(value: string): value is RequirementStatus {
  return (REQUIREMENT_STATUSES as readonly string[]).includes(value);
}

export interface ParsedReviewComment {
  isReviewComment: boolean;
  verdict: ReviewVerdict;
  p0Count: number;
  p1Count: number;
  modelUsed: string | null;
}

/**
 * Parses automated PR review comments posted by GitHub Actions workflows.
 */
export function parseReviewComment(body: string | null | undefined): ParsedReviewComment {
  if (!body) {
    return {
      isReviewComment: false,
      verdict: "PENDING",
      p0Count: 0,
      p1Count: 0,
      modelUsed: null,
    };
  }

  const hasMarker =
    /Verdict:/i.test(body) ||
    /Automated Code Review/i.test(body) ||
    /AI Code Review/i.test(body) ||
    /\[P0\]|\[P1\]/i.test(body);

  if (!hasMarker) {
    return {
      isReviewComment: false,
      verdict: "PENDING",
      p0Count: 0,
      p1Count: 0,
      modelUsed: null,
    };
  }

  let verdict: ReviewVerdict = "PENDING";
  if (/\bCHANGES_REQUESTED\b/i.test(body)) {
    verdict = "CHANGES_REQUESTED";
  } else if (/\bAPPROVED\b/i.test(body)) {
    verdict = "APPROVED";
  }

  const p0Matches = body.match(/\[P0\]/gi);
  const p1Matches = body.match(/\[P1\]/gi);

  let modelUsed: string | null = null;
  const modelMatch = /\*?\*?Model:?\*?\*?\s*`([^`]+)`/i.exec(body);
  if (modelMatch) {
    modelUsed = modelMatch[1].trim();
  }

  return {
    isReviewComment: true,
    verdict,
    p0Count: p0Matches ? p0Matches.length : 0,
    p1Count: p1Matches ? p1Matches.length : 0,
    modelUsed,
  };
}

/**
 * Extracts Cursor Cloud Agent tracking URL and agent ID from PR comments.
 */
export function extractCursorTrackingUrl(body: string | null | undefined): {
  cursorTrackingUrl: string | null;
  cursorAgentId: string | null;
} {
  if (!body) {
    return { cursorTrackingUrl: null, cursorAgentId: null };
  }

  const urlMatch = /(https:\/\/cursor\.com\/agents[^\s)]+)/i.exec(body);
  const cursorTrackingUrl = urlMatch ? urlMatch[1] : null;

  let cursorAgentId: string | null = null;
  if (cursorTrackingUrl) {
    const idMatch = /\/agents\/([A-Za-z0-9_-]+)/.exec(cursorTrackingUrl);
    if (idMatch) {
      cursorAgentId = idMatch[1];
    }
  }

  return { cursorTrackingUrl, cursorAgentId };
}
