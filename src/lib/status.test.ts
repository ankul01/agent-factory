import assert from "node:assert/strict";
import test from "node:test";
import { computeHmacSha256Hex } from "./crypto";
import {
  classifyWorkflowStage,
  extractCursorTrackingUrl,
  isDeployWorkflow,
  codingPrCarriesPlanId,
  matchFeatureBranch,
  matchPlanBranch,
  matchPlanReferenceInBody,
  nextRequirementStatus,
  parseReviewComment,
  selectLatestRunPerStage,
  SLUG_REGEX,
  slugifyTitle,
  transitionRequirementStatus,
} from "./status";
import {
  handleDeploymentStatusWebhook,
  handleWorkflowRunWebhook,
  isSkippedWorkflowRunPayload,
  mapDeploymentStatusState,
  sanitizeHttpUrl,
  verifyGitHubWebhookSignature,
} from "./webhook";

test("SLUG_REGEX enforces <=40 char kebab-case and slugifyTitle truncates cleanly", () => {
  assert.equal(SLUG_REGEX.test("api-version-endpoint"), true);
  assert.equal(SLUG_REGEX.test("a".repeat(40)), true);
  assert.equal(SLUG_REGEX.test("a".repeat(41)), false);
  assert.equal(SLUG_REGEX.test("-bad-slug"), false);
  assert.equal(SLUG_REGEX.test("Bad_Slug"), false);

  const longSlug = slugifyTitle("Add a very long feature title that exceeds forty characters easily");
  assert.ok(longSlug.length <= 40);
  assert.equal(SLUG_REGEX.test(longSlug), true);
});

const PLAN_ID = "20261216-045512-fixed-plan-contract-for-insta-automation";
const PLAN_SLUG = "fixed-plan-contract-for-insta-automation";

test("fixed plan contract feature branches match plan id and slug guards", () => {
  assert.equal(
    matchFeatureBranch(
      `feature/${PLAN_ID}`,
      PLAN_SLUG,
      PLAN_ID,
    ),
    true,
  );
  assert.equal(
    matchFeatureBranch(
      `feature/${PLAN_ID}-task-task-plan-contract`,
      PLAN_SLUG,
      PLAN_ID,
    ),
    true,
  );
  assert.equal(matchFeatureBranch(`feature/${PLAN_ID}`, "auth", PLAN_ID), false);
  assert.equal(
    matchFeatureBranch(`feature/${PLAN_SLUG}`, PLAN_SLUG, PLAN_ID),
    true,
  );
  assert.equal(
    codingPrCarriesPlanId(`feature/${PLAN_ID}`, null, PLAN_SLUG, PLAN_ID),
    true,
  );
  assert.equal(
    codingPrCarriesPlanId(
      "feature/ai-abc",
      `Implements docs/plans/${PLAN_ID}.md`,
      PLAN_SLUG,
      PLAN_ID,
    ),
    true,
  );
  assert.equal(
    codingPrCarriesPlanId(
      "feature/ai-abc",
      `Plan: ${PLAN_ID}`,
      PLAN_SLUG,
      PLAN_ID,
    ),
    false,
  );
  assert.equal(
    codingPrCarriesPlanId(
      `feature/${PLAN_SLUG}`,
      null,
      PLAN_SLUG,
      PLAN_ID,
    ),
    false,
  );
});

test("anchored branch matching prevents substring collisions", () => {
  const exactPlan = matchPlanBranch("plan/20261125-170000-auth", "auth");
  assert.equal(exactPlan.matched, true);
  assert.equal(exactPlan.planId, "20261125-170000-auth");

  // Substring collision check: 'auth' must NOT match 'plan/20261125-170000-auth-v2'
  const collisionPlan = matchPlanBranch("plan/20261125-170000-auth-v2", "auth");
  assert.equal(collisionPlan.matched, false);
  assert.equal(collisionPlan.planId, null);

  assert.equal(matchFeatureBranch("feat/20261125-170000-auth", "auth", "20261125-170000-auth"), true);
  assert.equal(matchFeatureBranch("feat/20261125-170000-auth-task-ui", "auth", "20261125-170000-auth"), true);
  assert.equal(matchFeatureBranch("feat/20261125-170000-auth-task-ui", "auth"), true);
  assert.equal(matchFeatureBranch("cursor/implement-20261125-170000-auth-task-api-ac3c", "auth"), true);
  assert.equal(matchFeatureBranch("feat/20261125-170000-auth-v2", "auth"), false);
  assert.equal(
    matchFeatureBranch("cursor/implement-20261125-171459-api-ping-endpoint-ac3c", "api-ping-endpoint"),
    true,
  );
  assert.equal(
    matchFeatureBranch("cursor/20261125-171459-api-ping-endpoint", "api-ping-endpoint"),
    true,
  );
  assert.equal(
    matchFeatureBranch("cursor/implement-20261125-171459-auth-v2-ac3c", "auth"),
    false,
  );
  assert.equal(
    matchPlanReferenceInBody("Implements docs/plans/20261125-170000-auth.md", "auth", "20261125-170000-auth"),
    true,
  );
  assert.equal(
    matchPlanReferenceInBody("Implements docs/plans/20261125-170000-auth-v2.md", "auth"),
    false,
  );
});

test("isDeployWorkflow identifies deploy workflow paths and names accurately", () => {
  assert.equal(
    isDeployWorkflow(".github/workflows/deploy.yml", "Package, Smoke Test, and Deploy Staging"),
    true,
  );
  assert.equal(isDeployWorkflow(".github/workflows/deploy.yml@main", "CI"), true);
  assert.equal(isDeployWorkflow(".github/workflows/pr-review.yml", "PR Review"), false);
});

test("nextRequirementStatus enforces monotonic progression, failure propagation, and recovery", () => {
  assert.equal(nextRequirementStatus("PLANNING", "AWAITING_PLAN_APPROVAL"), "AWAITING_PLAN_APPROVAL");
  assert.equal(nextRequirementStatus("PLAN_APPROVED", "PLANNING"), "PLAN_APPROVED");
  assert.equal(nextRequirementStatus("DEPLOYED", "IN_REVIEW"), "DEPLOYED");
  assert.equal(nextRequirementStatus("DEPLOYED", "FAILED"), "DEPLOYED");
  assert.equal(nextRequirementStatus("IN_REVIEW", "FAILED"), "FAILED");
  assert.equal(nextRequirementStatus("FAILED", "DEPLOYING"), "DEPLOYING");
});

test("BACKLOG ignores FAILED and advances to PLANNING", () => {
  assert.equal(nextRequirementStatus("BACKLOG", "FAILED"), "BACKLOG");
  assert.equal(nextRequirementStatus("BACKLOG", "PLANNING"), "PLANNING");
  assert.equal(transitionRequirementStatus("BACKLOG", "FAILED", "planner"), "BACKLOG");
  assert.equal(transitionRequirementStatus("BACKLOG", "PLANNING", "planner"), "PLANNING");
});

test("classifyWorkflowStage maps standard workflow filenames and ignores unknown paths", () => {
  assert.equal(classifyWorkflowStage(".github/workflows/planner.yml"), "planner");
  assert.equal(classifyWorkflowStage(".github/workflows/planner-revise.yml"), "planner");
  assert.equal(classifyWorkflowStage(".github/workflows/trigger-coder.yml"), "coder");
  assert.equal(classifyWorkflowStage(".github/workflows/pr-review.yml"), "review");
  assert.equal(classifyWorkflowStage(".github/workflows/ci.yml"), "review");
  assert.equal(classifyWorkflowStage(".github/workflows/deploy.yml"), "deploy");
  assert.equal(classifyWorkflowStage(".github/workflows/qa-test.yml"), "ignored");
  assert.equal(classifyWorkflowStage(".github/workflows/qa-test.yaml"), "ignored");
  assert.equal(classifyWorkflowStage(".github/workflows/reusable-qa-test.yml"), "ignored");
  assert.equal(classifyWorkflowStage(".github/workflows/reusable-qa-test.yaml"), "ignored");
  assert.equal(classifyWorkflowStage(".github/workflows/plan-review.yml"), "ignored");
  assert.equal(classifyWorkflowStage(".github/workflows/plan-review.yaml"), "ignored");
  assert.equal(classifyWorkflowStage(".github/workflows/reusable-plan-review.yml"), "ignored");
  assert.equal(
    classifyWorkflowStage(".github/workflows/reusable-plan-review.yaml"),
    "ignored",
  );
  assert.equal(classifyWorkflowStage(".github/workflows/release.yml"), "ignored");
  assert.equal(classifyWorkflowStage(""), "ignored");
});

test("transitionRequirementStatus returns current when stage is ignored", () => {
  assert.equal(transitionRequirementStatus("DEPLOYING", "IN_REVIEW", "ignored"), "DEPLOYING");
  assert.equal(transitionRequirementStatus("FAILED", "CODING", "ignored"), "FAILED");
});

test("transitionRequirementStatus ignores out-of-order lower-rank non-failure events", () => {
  assert.equal(transitionRequirementStatus("DEPLOYING", "IN_REVIEW", "review"), "DEPLOYING");
  assert.equal(transitionRequirementStatus("DEPLOYED", "CODING", "coder"), "DEPLOYED");
});

test("transitionRequirementStatus preserves FAILED when a delayed review event arrives", () => {
  assert.equal(transitionRequirementStatus("FAILED", "IN_REVIEW", "review"), "FAILED");
});

test("transitionRequirementStatus enforces review non-terminal rule and stage-scoped failures", () => {
  assert.equal(transitionRequirementStatus("IN_REVIEW", "FAILED", "review"), "IN_REVIEW");
  assert.equal(transitionRequirementStatus("CODING", "FAILED", "review"), "IN_REVIEW");
  assert.equal(transitionRequirementStatus("FAILED", "FAILED", "review"), "IN_REVIEW");
  assert.equal(transitionRequirementStatus("DEPLOYING", "FAILED", "review"), "DEPLOYING");
  assert.equal(transitionRequirementStatus("DEPLOYED", "FAILED", "review"), "DEPLOYED");
  assert.equal(transitionRequirementStatus("READY_FOR_LOCAL", "FAILED", "review"), "READY_FOR_LOCAL");

  assert.equal(transitionRequirementStatus("IN_REVIEW", "FAILED", "planner"), "IN_REVIEW");
  assert.equal(transitionRequirementStatus("IN_REVIEW", "FAILED", "coder"), "IN_REVIEW");
  assert.equal(transitionRequirementStatus("DEPLOYING", "FAILED", "planner"), "DEPLOYING");
  assert.equal(transitionRequirementStatus("DEPLOYED", "FAILED", "coder"), "DEPLOYED");

  assert.equal(transitionRequirementStatus("FAILED", "PLANNING", "planner"), "PLANNING");
  assert.equal(transitionRequirementStatus("FAILED", "DEPLOYING", "deploy"), "DEPLOYING");
  assert.equal(transitionRequirementStatus("FAILED", "DEPLOYED", "deploy"), "DEPLOYED");
});

test("selectLatestRunPerStage keeps the newest run per workflow stage and review workflow file", () => {
  const runs = [
    {
      id: 1,
      path: ".github/workflows/pr-review.yml",
      created_at: "2026-01-01T00:00:00Z",
      conclusion: "failure",
      status: "completed",
    },
    {
      id: 2,
      path: ".github/workflows/pr-review.yml",
      created_at: "2026-01-02T00:00:00Z",
      conclusion: "success",
      status: "completed",
    },
    {
      id: 3,
      path: ".github/workflows/ci.yml",
      created_at: "2026-01-02T12:00:00Z",
      conclusion: "failure",
      status: "completed",
    },
    {
      id: 4,
      path: ".github/workflows/ci.yml",
      created_at: "2026-01-01T00:00:00Z",
      conclusion: "success",
      status: "completed",
    },
    {
      id: 5,
      path: ".github/workflows/planner.yml",
      created_at: "2026-01-01T00:00:00Z",
      status: "completed",
    },
  ];

  const latest = selectLatestRunPerStage(runs);
  assert.equal(latest.get("review:pr-review.yml")?.id, 2);
  assert.equal(latest.get("review:ci.yml")?.id, 3);
  assert.equal(latest.get("planner")?.id, 5);
});

test("parseReviewComment and extractCursorTrackingUrl extract metadata accurately", () => {
  const review = parseReviewComment(`
## Automated Code Review Summary
- **Verdict:** \`CHANGES_REQUESTED\`
- [P0] Missing auth check
- [P1] Unbounded query
- **Model:** \`gemini-4-hydrogen\`
  `);
  assert.equal(review.isReviewComment, true);
  assert.equal(review.verdict, "CHANGES_REQUESTED");
  assert.equal(review.p0Count, 1);
  assert.equal(review.p1Count, 1);
  assert.equal(review.modelUsed, "gemini-4-hydrogen");

  const cursor = extractCursorTrackingUrl(
    "Cursor Cloud Agent started: https://cursor.com/agents/agent_abc123",
  );
  assert.equal(cursor.cursorTrackingUrl, "https://cursor.com/agents/agent_abc123");
  assert.equal(cursor.cursorAgentId, "agent_abc123");
});

test("verifyGitHubWebhookSignature validates HMAC-SHA256 and rejects malformed headers", () => {
  const secret = "webhook-secret-1234567890";
  const body = JSON.stringify({ action: "opened" });
  const sig = `sha256=${computeHmacSha256Hex(body, secret)}`;

  assert.equal(verifyGitHubWebhookSignature(body, sig, secret), true);
  assert.equal(verifyGitHubWebhookSignature(body, "sha256=deadbeef", secret), false);
  assert.equal(verifyGitHubWebhookSignature(body, "invalid-prefix", secret), false);
  assert.equal(verifyGitHubWebhookSignature(body, sig, ""), false);
  assert.equal(verifyGitHubWebhookSignature(body, undefined, secret), false);
});

test("isSkippedWorkflowRunPayload and handleWorkflowRunWebhook short-circuit skipped runs", async () => {
  const skippedPayload = {
    action: "completed",
    repository: { name: "agent-factory", owner: { login: "ankul01" } },
    workflow_run: { id: 123, conclusion: "skipped" },
  };
  const neutralPayload = {
    action: "completed",
    repository: { name: "agent-factory", owner: { login: "ankul01" } },
    workflow_run: { id: 124, conclusion: "neutral" },
  };
  const successPayload = {
    action: "completed",
    repository: { name: "agent-factory", owner: { login: "ankul01" } },
    workflow_run: { id: 125, conclusion: "success" },
  };

  assert.equal(isSkippedWorkflowRunPayload(skippedPayload), true);
  assert.equal(isSkippedWorkflowRunPayload(neutralPayload), true);
  assert.equal(isSkippedWorkflowRunPayload(successPayload), false);

  const unusedDb = {} as Parameters<typeof handleWorkflowRunWebhook>[0];
  assert.equal(
    await handleWorkflowRunWebhook(unusedDb, skippedPayload),
    "ignored: skipped_workflow_run",
  );
  assert.equal(
    await handleWorkflowRunWebhook(unusedDb, neutralPayload),
    "ignored: skipped_workflow_run",
  );
});

test("handleDeploymentStatusWebhook ignores preview deployments and tracks production states", async () => {
  const unusedDb = {} as Parameters<typeof handleDeploymentStatusWebhook>[0];
  const previewResult = await handleDeploymentStatusWebhook(unusedDb, {
    repository: { name: "agent-factory", owner: { login: "ankul01" } },
    deployment: {
      id: 1001,
      sha: "abc123",
      environment: "Preview",
      production_environment: false,
    },
    deployment_status: {
      state: "success",
      environment_url: "https://preview.vercel.app",
    },
  });
  assert.equal(previewResult, "ignored: non-production deployment");

  assert.deepEqual(mapDeploymentStatusState("in_progress"), {
    deployStatus: "deploying",
    smokeTestStatus: "PENDING",
    reqCandidate: "DEPLOYING",
  });
  assert.deepEqual(mapDeploymentStatusState("success"), {
    deployStatus: "live",
    smokeTestStatus: "SKIPPED",
    reqCandidate: "DEPLOYED",
  });
  assert.deepEqual(mapDeploymentStatusState("failure"), {
    deployStatus: "failed",
    smokeTestStatus: "FAILED",
    reqCandidate: "FAILED",
  });
  assert.equal(mapDeploymentStatusState("inactive"), null);

  const insertedRows: Array<Record<string, unknown>> = [];
  const updatedReqSets: Array<Record<string, unknown>> = [];
  let selectCall = 0;

  const mockDb = {
    select() {
      selectCall += 1;
      const callIdx = selectCall;
      const chain = {
        from() {
          return chain;
        },
        where() {
          return chain;
        },
        orderBy() {
          return chain;
        },
        limit() {
          if (callIdx === 1) {
            return Promise.resolve([{ id: 1, repoOwner: "ankul01", repoName: "agent-factory" }]);
          }
          if (callIdx === 3) {
            return Promise.resolve([{ id: "task-1", mergeCommitSha: "sha-prod-1" }]);
          }
          return Promise.resolve([]);
        },
        then(resolve: (val: unknown) => void) {
          if (callIdx === 2) {
            resolve([{ id: "req-1", projectId: 1, slug: "vercel-deploy", status: "IN_REVIEW" }]);
            return;
          }
          resolve([]);
        },
      };
      return chain;
    },
    insert() {
      return {
        values(row: Record<string, unknown>) {
          insertedRows.push(row);
          return {
            onConflictDoUpdate() {
              return Promise.resolve();
            },
          };
        },
      };
    },
    update() {
      return {
        set(vals: Record<string, unknown>) {
          updatedReqSets.push(vals);
          return {
            where() {
              return Promise.resolve();
            },
          };
        },
      };
    },
  } as unknown as Parameters<typeof handleDeploymentStatusWebhook>[0];

  const okRes = await handleDeploymentStatusWebhook(mockDb, {
    repository: { name: "agent-factory", owner: { login: "ankul01" } },
    deployment: {
      id: 9001,
      sha: "sha-prod-1",
      environment: "Production",
      production_environment: true,
    },
    deployment_status: {
      state: "success",
      environment_url: "https://agent-factory-weld.vercel.app",
      target_url: "https://vercel.com/ankul4/agent-factory/123",
      log_url: "https://vercel.com/ankul4/agent-factory/123/logs",
    },
  });

  assert.equal(okRes, "recorded production deployment 9001 (live) for vercel-deploy");
  assert.equal(insertedRows.length, 1);
  assert.equal(insertedRows[0].ghRunId, "gh-deploy-9001");
  assert.equal(insertedRows[0].stagingUrl, "https://agent-factory-weld.vercel.app");
  assert.equal(insertedRows[0].deployStatus, "live");
  assert.equal(insertedRows[0].smokeTestStatus, "SKIPPED");
  assert.equal(updatedReqSets.length, 1);
  assert.equal(updatedReqSets[0].status, "DEPLOYED");
});

test("handleDeploymentStatusWebhook does not match PLAN_APPROVED or CODING on fallback", async () => {
  let insertCalled = false;
  let updateCalled = false;
  let selectCall = 0;

  const mockDb = {
    select() {
      selectCall += 1;
      const callIdx = selectCall;
      const chain = {
        from() {
          return chain;
        },
        where() {
          return chain;
        },
        orderBy() {
          return chain;
        },
        limit() {
          if (callIdx === 1) {
            return Promise.resolve([{ id: 1, repoOwner: "ankul01", repoName: "agent-factory" }]);
          }
          if (callIdx === 3 || callIdx === 4) {
            return Promise.resolve([{ id: "task-1", mergeCommitSha: "other-sha" }]);
          }
          return Promise.resolve([]);
        },
        then(resolve: (val: unknown) => void) {
          if (callIdx === 2) {
            resolve([
              { id: "req-1", projectId: 1, slug: "unmerged-1", status: "PLAN_APPROVED" },
              { id: "req-2", projectId: 1, slug: "unmerged-2", status: "CODING" },
            ]);
            return;
          }
          resolve([]);
        },
      };
      return chain;
    },
    insert() {
      insertCalled = true;
      return {
        values() {
          return {
            onConflictDoUpdate() {
              return Promise.resolve();
            },
          };
        },
      };
    },
    update() {
      updateCalled = true;
      return {
        set() {
          return {
            where() {
              return Promise.resolve();
            },
          };
        },
      };
    },
  } as unknown as Parameters<typeof handleDeploymentStatusWebhook>[0];

  const res = await handleDeploymentStatusWebhook(mockDb, {
    repository: { name: "agent-factory", owner: { login: "ankul01" } },
    deployment: {
      id: 9002,
      sha: "unrelated-main-sha",
      environment: "Production",
      production_environment: true,
    },
    deployment_status: {
      state: "success",
      environment_url: "https://agent-factory-weld.vercel.app",
    },
  });

  assert.equal(res, "ignored: no matching requirement for deployment 9002");
  assert.equal(insertCalled, false);
  assert.equal(updateCalled, false);
});

test("sanitizeHttpUrl, ambiguous fallback rejection, and stale deployment_status guard", async () => {
  assert.equal(sanitizeHttpUrl("https://app.vercel.app"), "https://app.vercel.app");
  assert.equal(sanitizeHttpUrl("http://localhost:3000"), "http://localhost:3000");
  assert.equal(sanitizeHttpUrl("javascript:alert(1)"), null);
  assert.equal(sanitizeHttpUrl("data:text/html,hi"), null);
  assert.equal(sanitizeHttpUrl("not-a-url"), null);

  // Ambiguous fallback (2 IN_REVIEW/DEPLOYING requirements, no SHA match) must be ignored
  let selectCall = 0;
  let insertCalled = false;
  const ambiguousDb = {
    select() {
      selectCall += 1;
      const callIdx = selectCall;
      const chain = {
        from: () => chain,
        where: () => chain,
        orderBy: () => chain,
        limit() {
          if (callIdx === 1) {
            return Promise.resolve([{ id: 1, repoOwner: "ankul01", repoName: "agent-factory" }]);
          }
          return Promise.resolve([]);
        },
        then(resolve: (val: unknown) => void) {
          if (callIdx === 2) {
            resolve([
              { id: "req-1", projectId: 1, slug: "one", status: "IN_REVIEW" },
              { id: "req-2", projectId: 1, slug: "two", status: "DEPLOYING" },
            ]);
            return;
          }
          resolve([]);
        },
      };
      return chain;
    },
    insert() {
      insertCalled = true;
      return { values: () => ({ onConflictDoUpdate: () => Promise.resolve() }) };
    },
  } as unknown as Parameters<typeof handleDeploymentStatusWebhook>[0];

  const ambiguousRes = await handleDeploymentStatusWebhook(ambiguousDb, {
    repository: { name: "agent-factory", owner: { login: "ankul01" } },
    deployment: { id: 9003, sha: "no-match", environment: "Production" },
    deployment_status: { state: "success", environment_url: "https://app.vercel.app" },
  });
  assert.equal(ambiguousRes, "ignored: no matching requirement for deployment 9003");
  assert.equal(insertCalled, false);

  // Stale in_progress/failure after existing live deployment must be ignored
  let staleSelect = 0;
  let staleInsert = false;
  const staleDb = {
    select() {
      staleSelect += 1;
      const callIdx = staleSelect;
      const chain = {
        from: () => chain,
        where: () => chain,
        orderBy: () => chain,
        limit() {
          if (callIdx === 1) {
            return Promise.resolve([{ id: 1, repoOwner: "ankul01", repoName: "agent-factory" }]);
          }
          if (callIdx === 3) {
            return Promise.resolve([{ id: "task-1", mergeCommitSha: "sha-live" }]);
          }
          if (callIdx === 4) {
            return Promise.resolve([{ id: "dep-1", deployStatus: "live" }]);
          }
          return Promise.resolve([]);
        },
        then(resolve: (val: unknown) => void) {
          if (callIdx === 2) {
            resolve([{ id: "req-1", projectId: 1, slug: "one", status: "DEPLOYED" }]);
            return;
          }
          resolve([]);
        },
      };
      return chain;
    },
    insert() {
      staleInsert = true;
      return { values: () => ({ onConflictDoUpdate: () => Promise.resolve() }) };
    },
  } as unknown as Parameters<typeof handleDeploymentStatusWebhook>[0];

  const staleRes = await handleDeploymentStatusWebhook(staleDb, {
    repository: { name: "agent-factory", owner: { login: "ankul01" } },
    deployment: { id: 9004, sha: "sha-live", environment: "Production" },
    deployment_status: { state: "in_progress" },
  });
  assert.equal(staleRes, "ignored: stale deployment_status in_progress for deployment 9004");
  assert.equal(staleInsert, false);
});

test("parseDeployModeFromAgentFactoryYaml and mergeRequirementStatusForDeployMode", async () => {
  const {
    buildLocalTestCommand,
    mergeRequirementStatusForDeployMode,
    parseDeployModeFromAgentFactoryYaml,
    setDeployModeResolverForTests,
  } = await import("./factory-config");

  assert.equal(parseDeployModeFromAgentFactoryYaml("deploy_mode: local\n"), "local");
  assert.equal(parseDeployModeFromAgentFactoryYaml("deploy_mode: local # offline only\n"), "local");
  assert.equal(parseDeployModeFromAgentFactoryYaml("deploy_mode: cloud\n"), "cloud");
  assert.equal(parseDeployModeFromAgentFactoryYaml("archetype: general\n"), "cloud");
  assert.equal(
    buildLocalTestCommand("feat/x", false, "develop"),
    "git fetch && git checkout feat/x",
  );
  assert.equal(buildLocalTestCommand(null, true, "develop"), "git pull origin develop");
  assert.equal(mergeRequirementStatusForDeployMode("local"), "READY_FOR_LOCAL");
  assert.equal(mergeRequirementStatusForDeployMode("cloud"), "DEPLOYING");

  setDeployModeResolverForTests(async () => "local");
  try {
    assert.equal(nextRequirementStatus("IN_REVIEW", "READY_FOR_LOCAL"), "READY_FOR_LOCAL");
  } finally {
    setDeployModeResolverForTests(null);
  }

});

test("handlePullRequestWebhook sets READY_FOR_LOCAL when deploy_mode is local", async () => {
  const { handlePullRequestWebhook } = await import("./webhook");
  const { setDeployModeResolverForTests } = await import("./factory-config");

  setDeployModeResolverForTests(async () => "local");

  const updatedReqSets: Array<Record<string, unknown>> = [];
  let selectCall = 0;

  const mockDb = {
    select() {
      selectCall += 1;
      const callIdx = selectCall;
      const chain = {
        from() {
          return chain;
        },
        where() {
          return chain;
        },
        orderBy() {
          return chain;
        },
        limit() {
          if (callIdx === 1) {
            return Promise.resolve([
              {
                id: 1,
                repoOwner: "ankul01",
                repoName: "local-app",
                defaultBranch: "main",
              },
            ]);
          }
          return Promise.resolve([]);
        },
        then(resolve: (val: unknown) => void) {
          if (callIdx === 2) {
            resolve([
              {
                id: "req-local",
                projectId: 1,
                slug: "offline-cli",
                status: "IN_REVIEW",
              },
            ]);
            return;
          }
          resolve([]);
        },
      };
      return chain;
    },
    insert() {
      return {
        values() {
          return {
            onConflictDoUpdate() {
              return Promise.resolve([{ id: "plan-1" }]);
            },
            returning() {
              return Promise.resolve([]);
            },
          };
        },
      };
    },
    update() {
      return {
        set(vals: Record<string, unknown>) {
          updatedReqSets.push(vals);
          return { where: () => Promise.resolve() };
        },
      };
    },
  } as unknown as Parameters<typeof handlePullRequestWebhook>[0];

  const payload = {
    action: "closed",
    repository: { name: "local-app", owner: { login: "ankul01" } },
    pull_request: {
      number: 12,
      html_url: "https://github.com/ankul01/local-app/pull/12",
      body: "Implements docs/plans/20261129-offline-cli.md",
      state: "closed",
      merged: true,
      merged_at: "2026-11-30T00:00:00Z",
      merge_commit_sha: "abc999",
      head: { ref: "feat/20261129-120000-offline-cli", sha: "abc999" },
    },
  };

  try {
    const result = await handlePullRequestWebhook(mockDb, payload);
    assert.match(result, /processed coding PR/);
    assert.equal(updatedReqSets.length, 1);
    assert.equal(updatedReqSets[0].status, "READY_FOR_LOCAL");
  } finally {
    setDeployModeResolverForTests(null);
  }
});
