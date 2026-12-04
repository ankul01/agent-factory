---
plan_id: 20261204-041547-os-01-webhook-bootstrap-audit
status: draft
created_at: 2026-12-04T04:15:47Z
revised_at: "2026-12-04T04:46:18Z"
---

> **Human Review Required:** This plan is a draft. Review the scope, acceptance criteria, and implementation steps, then approve or request another `/revise` before coding starts.

# Plan: Harden post-merge transitions, deployment_status matching & bootstrap CI templates

Slug: `os-01-webhook-bootstrap-audit` · Single Wave-1 task (`depends_on: []`)

## 1. Clarifying Questions and Assumptions

### Clarifying Questions
- None

### Assumptions
- **Decision (human, 2026-12-04): `python-local` `ci.yml` becomes PR-only.** Remove its `push: branches: [main]` trigger. `ci.yml` keeps only `pull_request` and stays the PR "review"-stage check. The new `ci-main.yml` owns post-merge verification on `main`.
- **Decision (human): `generic-local` `ci-main.yml` without `test_command`.** When no `test_command:` is configured, emit `::notice::No test_command configured in .agent-factory.yml; skipping verification` and exit `0`. `ci-main.yml` never changes requirement status.
- **Decision (human): ambiguous production `deployment_status` events stay ignored.** If an event can't be matched by merge SHA or branch, and more than one requirement in the project is `DEPLOYING`/`IN_REVIEW`, the event is ignored, as it is today. Operators reconcile through the existing `POST /api/requirements/[id]/sync`.
- **Decision (human): keep the strict production gate.** A deployment counts as production only when `production_environment === true` OR `environment` equals `"production"` case-insensitively. The ops checklist documents what this means for Vercel and Render.
- **Decision (human): `coding_tasks.cursorTrackingUrl` holds only the coding agent's tracking URL.** When a plan PR merges, the seed `coding_tasks` insert keeps `cursorTrackingUrl: null`. The planner's tracking URL (stored in `plan_runs.mergeCommitSha`) is **not** copied over. Otherwise `$0`/fallback coder runs (for example `gemini_cli`) would show a finished planner session as the active coder link.
- **Decision (human): `isMerged = action === "closed" && pr.merged === true`.** The `prNumber` fallback lookup runs for the `closed`, `synchronize`, and `reopened` actions.
- Requirement statuses, ranks and transitions come from `src/lib/status.ts` (`REQUIREMENT_STATUSES`, `nextRequirementStatus`, `transitionRequirementStatus`). Deploy mode comes from `resolveDeployMode` / `mergeRequirementStatusForDeployMode` in `src/lib/factory-config.ts`. No new statuses or enum literals.
- The requirement names `src/lib/github/bootstrap-templates.ts`, but the existing files are **`src/lib/bootstrap-templates.ts`** and **`src/lib/bootstrap-templates.test.ts`**, and `npm test` runs `tsx --test src/lib/*.test.ts` (not recursive). All edits target the existing paths. New tests go in `src/lib/webhook.test.ts` so the test glob picks them up.
- Tests use the existing hand-rolled mock-`AppDb` pattern from `src/lib/status.test.ts` (call-index `select()` chains with `limit()`/`then()`, captured `insert().values()` and `update().set()`) and `setDeployModeResolverForTests`. No new test dependencies; everything runs offline.
- `plan_runs.merge_commit_sha` also stores the Cursor tracking URL while a plan PR is open (written by `src/app/api/callbacks/workflow/route.ts`, read by `getSafePlanTrackingUrl` in `src/lib/cursor.ts`). This overload is intentional and stays; no schema change.
- Bootstrap templates are string constants. Adding `".github/workflows/ci-main.yml"` to the map is **not** a change to this repo's protected `.github/workflows/**`.
- The reusable `reusable-pr-review.yml` already declares `CURSOR_API_KEY` as an optional `workflow_call` secret, so `secrets: inherit` in the caller template forwards it when configured.
- Zod is already used for payload validation in `webhook.ts`. Any new optional fields stay `.optional()`/`.nullable()` so existing payloads still parse.
- GitHub populates `pull_request.merge_commit_sha` for merge commits, squash merges, and rebase merges alike. With a squash merge it is the squash commit on `main`, which is the SHA Vercel deploys, so SHA matching works for both merge strategies.

## 2. Scope and Non-Goals

**In Scope**
1. `src/lib/webhook.ts`, `handlePullRequestWebhook`:
   - Treat a PR as merged only when `action === "closed"` and `pull_request.merged === true`.
   - Write `merge_commit_sha` (to `plan_runs` and `coding_tasks`) only when it is a valid git SHA.
   - Add a fallback that matches a coding PR by an existing `coding_tasks.prNumber` (for `closed`, `synchronize`, `reopened`), so events on unrecognized branch names aren't dropped.
   - Resolve deploy mode lazily, only on the merged coding-PR path.
   - When a plan PR merges, keep `cursorTrackingUrl: null` on the seed `coding_tasks` insert (no planner URL carry-over).
2. `src/lib/webhook.ts`, `handleDeploymentStatusWebhook`: add matching tiers after the existing primary-task SHA loop:
   - any coding task in the project with `mergeCommitSha === deployment.sha`;
   - `deployment.ref` equal to a coding task `branchName` (non-default branch only).
   - Also infer `deployProvider` (vercel/render) from the status URLs using strict hostname checks, instead of hardcoding `"vercel"`.
3. `src/app/api/webhooks/github/route.ts`: wrap handler dispatch so thrown errors are logged with the event name and `x-github-delivery` id. The error message has URL credentials scrubbed and is truncated to ≤300 chars; no secrets are logged. The route returns `500 { error: "Webhook handler failed" }`, so GitHub shows the delivery as failed and it can be redelivered instead of being lost silently. Add `delivery` to the success JSON.
4. `src/lib/bootstrap-templates.ts`:
   - add a `ci-main.yml` template for both presets;
   - harden the `pr-review.yml` triggers;
   - make python `ci.yml` PR-only.
5. `docs/operations/branch-protection-and-webhooks.md`: new operational checklist.
6. Offline tests: new `src/lib/webhook.test.ts` and extended `src/lib/bootstrap-templates.test.ts`.

**Non-Goals**
- No changes to `.github/workflows/**`, `src/db/schema.ts`, `src/proxy.ts`, root `.agent-factory.yml`, `engine/**`, or `package.json`.
- No DB migrations, no new columns, no new dependencies.
- No changes to `src/app/api/callbacks/workflow/route.ts`, `src/app/api/webhooks/deploy/route.ts`, or `src/app/api/requirements/[id]/sync/route.ts`. A late plan callback with `status !== "APPROVED"` can still overwrite a merged SHA with a tracking URL there; that is flagged under Risks as a follow-up.
- No changes to `handleWorkflowRunWebhook` correlation tiers, `handleReleaseWebhook`, or `handleIssueCommentWebhook`.
- No status-machine changes in `src/lib/status.ts`.
- No parameterizing templates by the project's default branch (templates keep `branches: [main]`).
- No carrying of planner tracking URLs into `coding_tasks.cursorTrackingUrl`.

## 3. Acceptance Criteria

1. **Merged PR, cloud lane.** Given a project with deploy mode `cloud` and a requirement in `IN_REVIEW` or `CODING`, when a `pull_request` webhook arrives with `action: "closed"`, `merged: true`, a matching feature branch (or PR body plan reference), and a 40-hex `merge_commit_sha`, then the `coding_tasks` upsert sets `status: "MERGED"` and `mergeCommitSha` to that SHA, the requirement update sets `status: "DEPLOYING"`, and the handler returns `processed coding PR #<n> for <slug>`.
2. **Merged PR, local lane.** Same as 1 with `setDeployModeResolverForTests(async () => "local")`: the requirement becomes `READY_FOR_LOCAL`. The existing test `handlePullRequestWebhook sets READY_FOR_LOCAL when deploy_mode is local` still passes with its assertions unchanged.
3. **PR-number fallback.** Given a PR event with action `closed`, `synchronize`, or `reopened` whose head ref doesn't match `matchFeatureBranch` and whose body has no plan reference, but a `coding_tasks` row in the same project already has `prNumber === pr.number`, the handler applies the same upsert/status logic as a branch match and returns `processed coding PR #<n> for <slug>`. For a merged `closed` event the requirement moves to `DEPLOYING`/`READY_FOR_LOCAL`. A `coding_tasks` row with the same `prNumber` that belongs to a **different project's** requirement is not matched, and the handler returns `ignored: no matching requirement for PR #<n>`. Actions `opened` and `ready_for_review` do not trigger the fallback query.
4. **Merged requires `closed` + `merged === true`.** A `closed` PR with `merged: false` (even if `merged_at` is set) is treated as not merged: `FAILED` with "Code PR closed without merging", and no SHA is written. A non-`closed` event (for example `synchronize`) carrying `merged: true` is not treated as merged: no `MERGED` status, no SHA written, no deploy-mode resolution.
5. **SHA validation.** A merged PR whose `merge_commit_sha` is `null` or not `/^[0-9a-f]{40}$|^[0-9a-f]{64}$/i` still transitions status, but the upsert `set` for `plan_runs`/`coding_tasks` contains no `mergeCommitSha` key, and the insert `values` use `null`.
6. **Plan PR `synchronize`/`opened`/`reopened`, and plan merge.** For an open plan PR, the `plan_runs` `onConflictDoUpdate.set` contains no `mergeCommitSha` key, so a stored Cursor tracking URL is preserved. On plan PR merge with a valid SHA, `set.mergeCommitSha` equals the SHA. The seed `coding_tasks` insert `values.cursorTrackingUrl` is `null`, even when `plan_runs.mergeCommitSha` previously held a safe Cursor tracking URL. It stays `onConflictDoNothing`, so existing tasks (and any coder tracking URL already on them) are untouched.
7. **Deployment success by SHA.** Given a requirement in `DEPLOYING` whose coding task `mergeCommitSha === deployment.sha`, a production `deployment_status` with `state: "success"` upserts `deployments` with `ghRunId: "gh-deploy-<id>"`, `deployStatus: "live"`, `smokeTestStatus: "SKIPPED"`, and sets the requirement to `DEPLOYED`. It returns `recorded production deployment <id> (live) for <slug>`.
8. **Deployment SHA on a non-primary task.** When the SHA matches a project coding task that is not the newest task of its requirement, the new tier still matches that requirement.
9. **Deployment failure.** `state: "failure"` or `"error"` on a matched requirement sets `deployStatus: "failed"`, `smokeTestStatus: "FAILED"`, and requirement `FAILED` with a `failureReason` ≤300 chars.
10. **End-to-end sequence.** On one in-memory mock DB, a merged PR moves the requirement `IN_REVIEW → DEPLOYING`, then `deployment_status: in_progress` keeps it `DEPLOYING`, then `deployment_status: success` (same SHA) makes it `DEPLOYED`.
11. **Out-of-order events:**
    - an `in_progress` or `failure` arriving after `live` for the same deployment id returns `ignored: stale deployment_status <state> for deployment <id>` with no insert;
    - `success` arriving **before** the merged-PR webhook (single eligible `IN_REVIEW` requirement) moves it to `DEPLOYED`, and the later merged-PR webhook leaves it `DEPLOYED`, because `nextRequirementStatus` never regresses `DEPLOYED`;
    - a `failure` for an older deployment id after the requirement is `DEPLOYED` leaves the requirement `DEPLOYED`.
12. **Unchanged behavior** for preview deployments (`ignored: non-production deployment`), unknown states (`ignored: deployment_status state <s>`), ambiguous fallbacks (`ignored: no matching requirement for deployment <id>`), and the `PLAN_APPROVED`/`CODING` no-match case. Every existing **assertion** in `src/lib/status.test.ts` stays unchanged and passes: no assertion is added, removed, loosened, or edited. The only edits allowed in that file are to mock `select()` call-index routing, and only if the appended Tier-2/Tier-3 queries shift call indices in call-order mocks.
13. **Webhook route.** Bad signature returns `401`, bad JSON returns `400`, missing secret returns `500`, all as today. When a handler throws, the route returns `500 { error: "Webhook handler failed" }` and logs `event`, the delivery id, and an error message that has URL credentials replaced (`://user:pass@host` → `://***@host`) and is then truncated to 300 chars. The response never contains stack traces, error messages, or secrets. A test or helper-level check confirms that an error message containing `https://user:token@example.com` is logged as `https://***@example.com`.
14. **Bootstrap templates:**
    - `getBootstrapTemplates("python-local")` returns 10 files and `getBootstrapTemplates("generic-local")` returns 7. Both include `.github/workflows/ci-main.yml` with `on: push: branches: [main]`, `permissions: contents: read`, `timeout-minutes`, and no `pull_request` trigger.
    - The python variant runs `uv run ruff check .` and `uv run pytest -q`.
    - The generic variant:
      - guards `[ -f .agent-factory.yml ]`;
      - extracts `test_command` only from lines matching `^[[:space:]]*test_command:[[:space:]]*`, so `#`-commented lines are ignored;
      - appends `|| true` to the extraction pipeline so a missing match doesn't fail under `set -euo pipefail`;
      - runs the command when present, or emits `::notice::` and exits 0 when the file or key is absent.
    - `classifyWorkflowStage(".github/workflows/ci-main.yml") === "ignored"` and `isDeployWorkflow(".github/workflows/ci-main.yml", <ci-main name>) === false`.
    - Python `ci.yml` has no `push:` trigger and keeps `pull_request: branches: [main]`.
15. **`pr-review.yml` template:** triggers on `pull_request` types `[opened, synchronize, reopened, ready_for_review]` against `main`, with no `branches-ignore`/head-branch allowlist. The only job guard is `!startsWith(github.head_ref, 'plan/')`, so `cursor/*`, `feature/*`, `feat/*`, `fix/*` all run. It keeps `secrets: inherit` (forwards `CURSOR_API_KEY`), and it does not interpolate `${{ }}` inside any `run:` block.
16. **`docs/operations/branch-protection-and-webhooks.md` exists** and covers:
    - the `pull_request`, `issue_comment`, `workflow_run`, and `deployment_status` webhook events;
    - the `main` branch-protection settings;
    - the Vercel GitHub-integration checks and the strict production gate for Vercel and Render;
    - a warning that making `PR Tests and AI Code Review` a mandatory check can leave `plan/*` PRs stuck in "Expected";
    - a statement that both merge commits and squash merges populate `merge_commit_sha` for deployment SHA matching.
17. `npm run lint && npx tsc --noEmit && npm run build && npm test` pass with zero errors.

## 4. Proposed Implementation Steps

> **Protected paths, do not modify:** `.github/workflows/**`, `src/db/schema.ts`, `src/proxy.ts`, root `.agent-factory.yml`.
>
> **Preserved exports from `src/lib/webhook.ts`:** `verifyGitHubWebhookSignature`, `pullRequestWebhookSchema`, `workflowRunWebhookSchema`, `issueCommentWebhookSchema`, `releaseWebhookSchema`, `deploymentStatusWebhookSchema`, `handlePullRequestWebhook`, `isSkippedWorkflowRunPayload`, `handleWorkflowRunWebhook`, `handleIssueCommentWebhook`, `handleReleaseWebhook`, `MappedDeploymentStatus`, `sanitizeHttpUrl`, `mapDeploymentStatusState`, `handleDeploymentStatusWebhook`. Signatures and existing return strings stay unchanged.
>
> **Preserved export from `src/lib/bootstrap-templates.ts`:** `BootstrapPreset`, `getBootstrapTemplates`.

| # | File | Change | Traces to |
|---|---|---|---|
| 1 | `src/lib/webhook.ts` | Add exported pure helper `isGitCommitSha(value: string \| null \| undefined): boolean`, which matches `/^(?:[0-9a-f]{40}\|[0-9a-f]{64})$/i`.<br>Add exported pure helper `inferDeployProvider(urls: Array<string \| null \| undefined>): "vercel" \| "render" \| null`:<br>• pass each URL through `sanitizeHttpUrl`, then parse it with `new URL(...)` inside `try/catch`;<br>• lowercase `hostname` (port excluded);<br>• return `"vercel"` when `host === "vercel.com" \|\| host.endsWith(".vercel.com") \|\| host.endsWith(".vercel.app")`;<br>• return `"render"` when `host === "render.com" \|\| host.endsWith(".render.com") \|\| host.endsWith(".onrender.com")`;<br>• otherwise return `null`.<br>Use no substring/`includes` matching, so `evilvercel.app`, `vercel.app.attacker.com`, and `notrender.com` do **not** match. | D1, AC5, AC7 |
| 2 | `src/lib/webhook.ts`, `handlePullRequestWebhook` | (a) Set `isMerged = action === "closed" && pr.merged === true` (drop the `merged_at` fallback).<br>(b) Compute `mergeSha = isMerged && isGitCommitSha(pr.merge_commit_sha) ? pr.merge_commit_sha : null`. Use it in **both** the plan and coding `values` (`mergeCommitSha: mergeSha`) and in `set` (`...(mergeSha ? { mergeCommitSha: mergeSha } : {})`). Open, synchronize, and reopened events therefore never put `mergeCommitSha` in `set`.<br>(c) Move the `resolveDeployMode(...)` call so it runs only inside the coding-PR `isMerged` branch, right before `mergeRequirementStatusForDeployMode`. This removes the up-to-8s GitHub fetch from plan-PR and open-PR events.<br>(d) On plan merge, keep the existing seed `codingTasks` insert with `cursorTrackingUrl: null` (set explicitly or left at the column default). **Do not** read `getSafePlanTrackingUrl(latestPlan)` or copy `plan_runs.mergeCommitSha` into it. Keep `.onConflictDoNothing` so existing tasks and their coder tracking URLs are never overwritten. | D1, AC1, AC2, AC4, AC5, AC6 |
| 3 | `src/lib/webhook.ts`, `handlePullRequestWebhook` coding-PR path | Runs after the existing branch/body loop finds no match, and only for `action` in `["closed", "synchronize", "reopened"]`.<br>• Run **one** query: `db.select().from(codingTasks).where(eq(codingTasks.prNumber, pr.number)).orderBy(desc(codingTasks.createdAt))`.<br>• Keep only rows whose `requirementId` is in the already-loaded project `reqs` (build a `Map` by id). This blocks cross-project collisions, since `prNumber` is not unique across repos.<br>• Take the first match and run the **same** upsert and status logic as the branch match. Extract that body into a local `applyCodingPr(req, latestPlan)` closure so both paths share it. Merged-only effects (SHA write, `MERGED`, deploy-mode resolution) still require `isMerged`.<br>• Return the same `processed coding PR #<n> for <slug>` string. If nothing matches, return the existing ignore string unchanged. | D1, AC3 |
| 4 | `src/lib/webhook.ts`, `handleDeploymentStatusWebhook` | **Append only; do not reorder existing queries.** The existing mock tests depend on select call order.<br>After the existing per-req `getPrimaryCodingTask` SHA loop, and **before** the single-eligible fallback, add:<br>• **Tier 2:** one query `select().from(codingTasks).where(eq(codingTasks.mergeCommitSha, deployment.sha)).orderBy(desc(codingTasks.createdAt))`, filtered in memory to the project's `reqs` ids. Take the first match as `targetReq`/`targetTask`. Skip this tier unless `isGitCommitSha(deployment.sha)`.<br>• **Tier 3:** if `deployment.ref` is set, isn't `project.defaultBranch` or `"main"`, and isn't the SHA itself, query `codingTasks` by `eq(codingTasks.branchName, deployment.ref)` with the same project filter.<br>Keep the existing `eligible.length === 1` fallback (`DEPLOYING`/`IN_REVIEW` only), the production gate, and the stale guard untouched.<br>Replace the hardcoded `deployProvider: "vercel"` in both `values` and `set` with `inferDeployProvider([depStatus.environment_url, depStatus.target_url, depStatus.log_url]) ?? "vercel"`, so the column never regresses to `null` for existing Vercel rows. | D1, AC7, AC8, AC9, AC11, AC12 |
| 5 | `src/lib/webhook.ts`, invariants | Every requirement update still goes through `updateRequirementStatus`, which calls `nextRequirementStatus` (monotonic; `DEPLOYED`/`READY_FOR_LOCAL` terminal without a stage; the `BACKLOG` guard stays). Every write stays an `onConflictDoUpdate`/`onConflictDoNothing` on the existing unique indexes: `plan_runs_req_version_idx`, `coding_tasks_req_feature_idx`, `deployments_req_gh_run_idx`. `deployStatus` stays lowercase (`deploying`/`live`/`failed`) and `smokeTestStatus` stays uppercase. | D1, Constraints |
| 6 | `src/app/api/webhooks/github/route.ts` | Keep the order: secret check (500), `request.text()`, `verifyGitHubWebhookSignature` (401) **before** `JSON.parse` (400), then the skipped workflow_run short-circuit.<br>Read `const delivery = request.headers.get("x-github-delivery") ?? null`.<br>Wrap the `switch` in `try/catch`. On catch:<br>• compute `const raw = err instanceof Error ? err.message : String(err)`;<br>• scrub credentials with `raw.replace(/:\/\/[^@\s\/]+@/g, "://***@")`, **then** `.slice(0, 300)` (scrub before truncating so a credential cut off at the boundary can't leak);<br>• `console.error("[webhooks/github] handler failed", { event, delivery, message })`;<br>• return `NextResponse.json({ error: "Webhook handler failed", event, delivery }, { status: 500 })`.<br>Optionally extract the scrub+truncate into a small exported pure helper in `src/lib/webhook.ts` (for example `sanitizeErrorMessage`) so it can be unit-tested offline. Success response becomes `{ ok: true, event, delivery, result }`, which is additive. Do not log headers, raw body, the stack, or the secret. | D1, AC13 |
| 7 | `src/lib/bootstrap-templates.ts` | **(a) New `ciMainYml(preset)` template**, `name: CI (main)`.<br>• Avoid the words "deploy", "review", "plan", and "coder" in both the filename and the name, so `classifyWorkflowStage`/`isDeployWorkflow` treat it as `ignored`.<br>• Shared content: `on: push: branches: [main]`, top-level `permissions: contents: read`, `concurrency: { group: ci-main-${{ github.ref }}, cancel-in-progress: true }`, job `verify` on `ubuntu-latest`, `timeout-minutes: 15`, `actions/checkout@v4`.<br>• **python-local:** `astral-sh/setup-uv@v5` (`python-version: "3.12"`, `enable-cache: true`, `cache-dependency-glob: "pyproject.toml"`), then `uv sync --group dev`, `uv run ruff check .`, `uv run pytest -q`, matching `test_command`.<br>• **generic-local:** one `bash` step with `set -euo pipefail` that:<br>&nbsp;&nbsp;1. if `[ ! -f .agent-factory.yml ]`, prints `::notice::No .agent-factory.yml found; skipping verification` and exits 0;<br>&nbsp;&nbsp;2. extracts with `TEST_COMMAND="$(grep -E '^[[:space:]]*test_command:[[:space:]]*' .agent-factory.yml \| head -n1 \| sed -E 's/^[[:space:]]*test_command:[[:space:]]*//; s/[[:space:]]+#.*$//; s/^["'\'']//; s/["'\'']$//' \|\| true)"`. The anchored pattern ignores `# test_command:` comment lines, and `\|\| true` keeps a missing match from failing under `pipefail`;<br>&nbsp;&nbsp;3. if `TEST_COMMAND` is empty, prints `::notice::No test_command configured in .agent-factory.yml; skipping verification` and exits 0;<br>&nbsp;&nbsp;4. otherwise runs `bash -c "$TEST_COMMAND"`.<br>• No `${{ }}` inside any `run:` block.<br>**(b)** Register `".github/workflows/ci-main.yml"` in `shared` for both presets.<br>**(c) `prReviewYml`:** types become `[opened, synchronize, reopened, ready_for_review]`. Keep `branches: [main]`, `paths-ignore: ['docs/plans/**']`, the `!startsWith(github.head_ref, 'plan/')` guard, `runtime`, and `secrets: inherit`. Add no head-branch allowlist.<br>**(d) `CI_YML` (python `ci.yml`):** remove the `push: branches: [main]` trigger and keep `pull_request: branches: [main]`.<br>The output stays lexically sorted. | D2, AC14, AC15 |
| 8 | `src/lib/bootstrap-templates.test.ts` | Update counts (python-local **10**, generic-local **7**). Exclude `ci-main.yml` (along with `ci.yml`) from the "uses reusable + secrets: inherit" loop.<br>Add tests for `ci-main.yml`:<br>• present for both presets, push-only trigger on `main`, `contents: read`, `timeout-minutes`;<br>• python commands;<br>• generic: contains the `[ -f .agent-factory.yml ]` guard, the anchored `^[[:space:]]*test_command:` pattern, `\|\| true` on the extraction, and the `::notice::` fallback;<br>• no `${{` inside `run:` lines;<br>• `classifyWorkflowStage(".github/workflows/ci-main.yml") === "ignored"` and `isDeployWorkflow` is false (import from `./status`).<br>Add tests for the other templates:<br>• `pr-review.yml` contains `ready_for_review`, `!startsWith(github.head_ref, 'plan/')`, `secrets: inherit`, and no `branches-ignore`;<br>• python `ci.yml` has no `push:` trigger.<br>Verify `src/lib/bootstrap-repo.test.ts` still passes; it uses `paths.length` dynamically. | D2, D4, AC14, AC15 |
| 9 | `src/lib/webhook.test.ts` (**new**) | Offline `node:test` suite using a small reusable **stateful** in-memory mock `AppDb`. It stores `requirements`, `codingTasks`, and `deployments` arrays, answers `select` by call order the same way the `status.test.ts` mocks do, and applies `update().set()` to the requirement row so status carries across calls.<br>Cases:<br>• **AC1** cloud merge → `DEPLOYING` with SHA.<br>• **AC2** local merge → `READY_FOR_LOCAL`.<br>• **AC3** PR-number fallback for `closed` (merged), `synchronize`, and `reopened`; cross-project negative; `opened` performs no fallback query.<br>• **AC4** `merged:false` + `merged_at` set → `FAILED`, no SHA; `synchronize` with `merged:true` → not treated as merged.<br>• **AC5** invalid/null SHA → no `mergeCommitSha` in `set`.<br>• **AC6** plan `synchronize` → no `mergeCommitSha` in `set`; plan merge with a stored safe Cursor URL in `plan_runs.mergeCommitSha` → seed `coding_tasks` insert has `cursorTrackingUrl: null`.<br>• **AC7/AC10** merge → `in_progress` → `success` → `DEPLOYED`.<br>• **AC8** tier-2 SHA on a non-primary task.<br>• **AC9** failure → `FAILED` with ≤300-char reason.<br>• **AC11** stale `in_progress` after `live`; success-before-merge stays `DEPLOYED`; old failure after `DEPLOYED` stays `DEPLOYED`.<br>• Unit tables for `isGitCommitSha`.<br>• Unit tables for `inferDeployProvider`, including the negatives `https://evilvercel.app`, `https://vercel.app.attacker.com`, `https://notrender.com`, `javascript:` URLs, and malformed strings.<br>• If the route's scrub helper is extracted, a test for credential scrubbing before truncation.<br>Always reset with `setDeployModeResolverForTests(null)` in `finally`. | D4, AC1–AC11, AC13 |
| 10 | `src/lib/status.test.ts` | **Assertions are frozen.** Do not add, remove, loosen, or edit any assertion. If the appended Tier-2/Tier-3 queries in Step 4 (or the Step 3 fallback query) shift `select()` call indices in existing call-order mocks, adjust **only** the mock call-index routing (for example, return `[]` for the new tier queries) so every existing assertion passes as written. Prefer making new tier queries resolve to `[]` through the mocks' existing default branch so no edit is needed. | AC12 |
| 11 | `docs/operations/branch-protection-and-webhooks.md` (**new**; creates `docs/operations/`) | Checklist sections:<br>• **GitHub webhook:** payload URL `<app>/api/webhooks/github`, content type `application/json`, secret equals `GITHUB_WEBHOOK_SECRET`, events `pull_request`, `issue_comment`, `workflow_run`, `deployment_status` (plus `release` optional, `ping`). Verify a green `ping` and use **Redeliver** for 500s.<br>• **Branch protection on `main`:** require PRs, require the `CI` / `PR Tests and AI Code Review` status checks, dismiss stale approvals, block force-push/deletion, and keep "Allow GitHub Actions to create and approve PRs" consistent with the planner.<br>• **Required-check caveat:** `pr-review.yml` skips `plan/*` head branches (job guard) and `docs/plans/**`-only changes (`paths-ignore`). If `PR Tests and AI Code Review` is a mandatory check, plan PRs can sit in "Expected — Waiting for status to be reported" forever. Either don't make it mandatory, use a ruleset that excludes `plan/*`, or rely on the plan-approval flow for plan PRs.<br>• **Merge strategy:** merge commits and squash merges both populate `pull_request.merge_commit_sha` (with squash, it is the squash commit on `main` that Vercel deploys), so deployment SHA matching works with either. Linear history may be required if squash merges are used.<br>• **Vercel GitHub integration:** the repo is connected, the production branch is `main`, and GitHub Deployments are enabled so `deployment_status` events fire. Only deployments with `production_environment: true` or environment name `Production` (case-insensitive) count; preview deploys are ignored.<br>• **Render:** the GitHub deployment must be marked production (`production_environment: true` or environment named `production`). Render environments named after the service are ignored by the strict gate; otherwise use the `/api/webhooks/deploy` path.<br>• **Ambiguous events:** unmatched production deployments with multiple eligible requirements are ignored by design. A requirement stuck in `IN_REVIEW` or `DEPLOYING` means checking webhook deliveries and then running `POST /api/requirements/[id]/sync`.<br>Document env var **names only**, never values. | D3, AC16 |

**Preserved Invariants**
- Signature verification happens on the raw body with `crypto.timingSafeEqual` (via `safeEqual`) before JSON parsing or any DB access. Existing HTTP codes 401/400/500 and the `{ ok, event, result }` keys are kept.
- `requirements.status` changes only through `updateRequirementStatus` → `nextRequirementStatus`. No regression from `DEPLOYED`/`READY_FOR_LOCAL`, and `BACKLOG` is untouched.
- Upserts stay aligned with the existing unique indexes, and `NOT NULL` columns (`requirementId`, `ghRunId`, `featureSlug`) are always populated.
- The `plan_runs.mergeCommitSha` dual-use (tracking URL while open, SHA after merge) is preserved. Only a validated SHA on `action === "closed" && merged === true` overwrites it.
- `coding_tasks.cursorTrackingUrl` is only ever written from coding-agent sources (existing callback/workflow paths). It is never written from planner tracking URLs.
- Preview deployments, unknown states, and ambiguous fallbacks stay ignored with the same return strings.

**Negative / Out-of-Order Cases**
- Unknown repo returns `ignored: unknown repository`. Invalid payload returns `ignored: invalid … payload`. Unsupported PR actions (`edited`, `labeled`) return `ignored: pull_request action <a>`.
- A duplicate merged-PR delivery is an idempotent upsert, and the status is already `DEPLOYING` (same rank, no-op).
- A duplicate `deployment_status: success` is an idempotent upsert on `(requirementId, gh-deploy-<id>)`, and `DEPLOYED` is terminal.
- `in_progress`/`failure` after `live` (same deployment) are ignored as stale. `pending` after `failed` is ignored as stale.
- `success` before merge-PR: the single-eligible fallback gives `DEPLOYED`, and the later merge can't regress it. If ambiguous, it's ignored, the merge later sets `DEPLOYING`, and the operator runs `/sync` (documented).
- Cross-project `prNumber`/SHA collisions are filtered out by the project requirement-id set.
- Lookalike provider hosts (`evilvercel.app`, `vercel.app.attacker.com`) don't infer a provider and fall back to `"vercel"`; the provider label never gates status.
- A GitHub contents API failure inside `resolveDeployMode` already returns `null`, which falls back to cached mode or `"cloud"`, so the webhook never throws on it.
- A generic repo with no `.agent-factory.yml`, or only a commented `# test_command:` line, gets a green `ci-main.yml` run with a `::notice::`.

## 5. Verification, Risks & Rollback

**Verification**
```bash
npm run lint
npx tsc --noEmit
npm run build
npm test            # tsx --test src/lib/*.test.ts (includes new src/lib/webhook.test.ts)
git diff --name-only origin/main -- .github/workflows src/db/schema.ts src/proxy.ts .agent-factory.yml   # must be empty
git diff origin/main -- src/lib/status.test.ts | grep -E '^[-+].*assert' || true   # must print nothing (assertions frozen)
```
Optionally, validate the generated template YAML in a scratch script (do not commit). Dump each `getBootstrapTemplates(...)` value that ends in `.yml` to a temp file and parse it with `python3 -c 'import yaml,sys; yaml.safe_load(sys.stdin)'`. Also run the generic `ci-main.yml` bash step locally against three temp dirs: no `.agent-factory.yml`, a commented-only `test_command`, and a real `test_command: "echo ok"`.

**Risks & Mitigations**
| Risk | Mitigation |
|---|---|
| Changing select-call order in `handleDeploymentStatusWebhook` breaks existing call-index mock tests | Append new tiers **after** existing queries. New queries resolve to `[]` in the old mocks (their default branch), so the old assertions hold. If indices still shift, only mock routing in `status.test.ts` may change; assertions stay frozen (AC12). |
| PR-number fallback matches a different repo's task (`prNumber` not globally unique) | Filter in memory by the current project's requirement ids. Covered by a negative test. |
| PR-number fallback on `synchronize`/`reopened` adds a query per unmatched event | One indexed-equality query, only after branch/body matching fails, only for three actions. No network calls. |
| Tier-2/3 deployment matching attaches a deploy to the wrong requirement | SHA is an exact full-SHA equality (validated by `isGitCommitSha`). The ref tier excludes the default branch, `main`, and SHA-like refs. Ambiguous fallback stays ignored. |
| Tightening `isMerged` to `action === "closed" && merged === true` misses merges | GitHub always sends a boolean `merged` on `pull_request.closed`. The sync route (which uses `merged_at` from the list API) is untouched. |
| Seed `coding_tasks` rows on plan merge no longer show a tracking link until the coder reports one | Intended: avoids showing a finished planner session as the active coder link (especially for `$0`/`gemini_cli` fallback runs). The planner link stays reachable via `plan_runs`. |
| Provider inference spoofed by lookalike hosts | Strict `===`/`endsWith(".<domain>")` hostname checks on parsed URLs, plus negative tests. The provider is a display label only and never gates status. |
| Dropping `push` from python `ci.yml` removes post-merge CI for repos bootstrapped before this change | Only affects newly bootstrapped or re-bootstrapped repos. Bootstrap skips existing files, so existing repos are unchanged. The new `ci-main.yml` covers `push` for new repos. |
| Generic `ci-main.yml` runs a repo-defined `test_command` | It runs only on `push` to the protected `main` branch with `contents: read`. The command comes from the repo's own trusted file. No untrusted `${{ }}` in `run:`. |
| Generic extraction fails the job on missing file/key under `set -euo pipefail` | File-existence guard, anchored `grep`, and `\|\| true` on the pipeline, exercised by the local three-dir check. |
| `ci-main.yml` runs get misclassified by `handleWorkflowRunWebhook` | The filename and `name` avoid stage keywords, so they classify as `ignored`. Asserted in tests. |
| Required `PR Tests and AI Code Review` check blocks `plan/*` PRs | Documented caveat in the ops checklist with recommended configurations. |
| Late plan callback (`/api/callbacks/workflow`) with non-APPROVED status overwrites a merged SHA with a tracking URL | Out of scope here (route not in deliverables). Tracked as a follow-up. This change doesn't make it worse. |
| External timeouts | No new network calls. `resolveDeployMode` now runs less often, and the existing 8s `AbortController` in `fetchRepositoryFileText` still bounds it. |
| Secret leakage in new error logging | Log only event name, delivery id, and an error message with URL credentials scrubbed (`://***@`) **before** truncating to 300 chars. No headers, body, stack, or env values; the HTTP response never includes the message. |

**Rollback**
Revert the single PR commit(s) and redeploy on Vercel. There are no schema or migration changes and no new env vars, so rollback is zero-downtime. Webhook handlers return to prior matching behavior, and any `deployments`/`coding_tasks` rows written in the meantime use existing columns and stay valid. Repos already bootstrapped with `ci-main.yml` keep a self-contained, read-only workflow that the control plane ignores; it can be deleted from the target repo if unwanted.

```json plan-manifest
{
  "tasks": [
    {
      "id": "task-os-01-webhook-bootstrap-audit",
      "title": "Harden post-merge transitions, deployment_status matching, and bootstrap CI templates",
      "type": "api",
      "description": "Harden handlePullRequestWebhook (isMerged = action closed && merged === true, SHA validation, project-scoped PR-number fallback for closed/synchronize/reopened, lazy deploy-mode resolution, no planner tracking-URL carry-over into coding_tasks) and handleDeploymentStatusWebhook (project-wide SHA tier, branch-ref tier, strict-hostname provider inference) in src/lib/webhook.ts; add handler error logging with delivery id and credential-scrubbed, 300-char-truncated messages in the GitHub webhook route; add ci-main.yml (with hardened generic test_command extraction) and harden pr-review.yml in src/lib/bootstrap-templates.ts; make python ci.yml PR-only; add the ops checklist doc; add offline tests in src/lib/webhook.test.ts and src/lib/bootstrap-templates.test.ts while keeping src/lib/status.test.ts assertions frozen.",
      "depends_on": [],
      "owned_paths": [
        "src/lib/webhook.ts",
        "src/lib/webhook.test.ts",
        "src/lib/status.test.ts",
        "src/app/api/webhooks/github/route.ts",
        "src/lib/bootstrap-templates.ts",
        "src/lib/bootstrap-templates.test.ts",
        "docs/operations/branch-protection-and-webhooks.md"
      ],
      "skills": ["fullstack-next"],
      "acceptance_criteria": [
        "Merged feature PR (action closed && merged === true) transitions requirement to DEPLOYING (cloud) or READY_FOR_LOCAL (local) and records the validated merge_commit_sha, including via PR-number fallback (closed/synchronize/reopened) scoped to the project",
        "Production deployment_status success matching the merge SHA transitions requirement to DEPLOYED; failure/error transitions to FAILED; stale and out-of-order events never regress status",
        "Open plan PR synchronize webhooks never include mergeCommitSha in the plan_runs upsert set, and plan-merge seed coding_tasks inserts keep cursorTrackingUrl null",
        "inferDeployProvider uses strict hostname equality/suffix checks and rejects lookalike hosts",
        "GitHub webhook route logs handler failures with event, delivery id, and a credential-scrubbed message truncated to 300 chars, returning 500 without leaking details",
        "Bootstrap templates include ci-main.yml for both presets (generic variant guards missing file, ignores commented test_command, tolerates no match), python ci.yml is pull_request-only, and pr-review.yml triggers on opened/synchronize/reopened/ready_for_review for non-plan branches with secrets: inherit",
        "docs/operations/branch-protection-and-webhooks.md documents webhook events, main branch protection (including the plan/* required-check caveat and merge/squash SHA behavior), the strict production gate, and Vercel/Render integration checks",
        "Existing assertions in src/lib/status.test.ts are unchanged; only mock call-index routing may be adjusted",
        "No changes to .github/workflows/**, src/db/schema.ts, src/proxy.ts, or root .agent-factory.yml",
        "npm run lint && npx tsc --noEmit && npm run build && npm test pass with zero errors"
      ]
    }
  ]
}
```
