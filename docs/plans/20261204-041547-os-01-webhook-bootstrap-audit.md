---
plan_id: 20261204-041547-os-01-webhook-bootstrap-audit
status: draft
created_at: 2026-12-04T04:15:47Z
---

# Plan: Harden post-merge transitions, deployment_status matching & bootstrap CI templates

Slug: `os-01-webhook-bootstrap-audit` · Single Wave-1 task (`depends_on: []`)

## 1. Clarifying Questions and Assumptions

### Clarifying Questions
- When the `python-local` preset now gets a dedicated `ci-main.yml` (on `push` to `main`), should the existing `ci.yml` template drop its `push: branches: [main]` trigger so each merge doesn't run lint and tests twice? *(Recommended default: yes. `ci.yml` keeps only `pull_request` and stays the PR "review"-stage check. `ci-main.yml` owns post-merge verification.)*
- For the `generic-local` preset (its `.agent-factory.yml` has no `test_command`), what should `ci-main.yml` do when no `test_command:` line is found? *(Recommended default: emit a `::notice::` saying no `test_command` is configured and exit 0. The job stays green on day 1, and `ci-main.yml` never changes requirement status.)*
- When a production `deployment_status` cannot be matched by merge SHA, PR number, or branch, and more than one requirement in the project is `DEPLOYING`/`IN_REVIEW`, should the event be ignored or applied to the most recently updated one? *(Recommended default: ignore, which is today's behavior. A wrong guess could mark the wrong requirement `DEPLOYED`. Operators reconcile through the existing `POST /api/requirements/[id]/sync`.)*
- Should `deployment_status` events from environments not named `Production` (for example, Render environments named after the service) count as production deploys? *(Recommended default: no. Keep the current gate, `production_environment === true` OR environment equals `production` case-insensitively, and document in the ops checklist that Render/Vercel must mark the deployment as production.)*

### Assumptions
- Requirement statuses, ranks and transitions come from `src/lib/status.ts` (`REQUIREMENT_STATUSES`, `nextRequirementStatus`, `transitionRequirementStatus`). Deploy mode comes from `resolveDeployMode` / `mergeRequirementStatusForDeployMode` in `src/lib/factory-config.ts`. No new statuses or enum literals.
- The requirement names `src/lib/github/bootstrap-templates.ts`, but the existing files are **`src/lib/bootstrap-templates.ts`** and **`src/lib/bootstrap-templates.test.ts`**, and `npm test` runs `tsx --test src/lib/*.test.ts` (not recursive). All edits target the existing paths. New tests go in `src/lib/webhook.test.ts` so the test glob picks them up.
- Tests use the existing hand-rolled mock-`AppDb` pattern from `src/lib/status.test.ts` (call-index `select()` chains with `limit()`/`then()`, captured `insert().values()` and `update().set()`) and `setDeployModeResolverForTests`. No new test dependencies; everything runs offline.
- `plan_runs.merge_commit_sha` also stores the Cursor tracking URL while a plan PR is open (written by `src/app/api/callbacks/workflow/route.ts`, read by `getSafePlanTrackingUrl` in `src/lib/cursor.ts`). This overload is intentional and stays; no schema change.
- Bootstrap templates are string constants. Adding `".github/workflows/ci-main.yml"` to the map is **not** a change to this repo's protected `.github/workflows/**`.
- The reusable `reusable-pr-review.yml` already declares `CURSOR_API_KEY` as an optional `workflow_call` secret, so `secrets: inherit` in the caller template forwards it when configured.
- Zod is already used for payload validation in `webhook.ts`. Any new optional fields stay `.optional()`/`.nullable()` so existing payloads still parse.

## 2. Scope and Non-Goals

**In Scope**
1. `src/lib/webhook.ts`, `handlePullRequestWebhook`:
   - Treat a PR as merged only when `pull_request.merged === true`.
   - Write `merge_commit_sha` (to `plan_runs` and `coding_tasks`) only when it is a valid git SHA.
   - Add a fallback that matches a merged or closed coding PR by an existing `coding_tasks.prNumber`, so merges on unrecognized branch names aren't dropped.
   - Resolve deploy mode lazily, only on the merged coding-PR path.
   - When a plan PR merges, copy the Cursor tracking URL into the new `coding_tasks` row before the SHA overwrites it.
2. `src/lib/webhook.ts`, `handleDeploymentStatusWebhook`: add matching tiers after the existing primary-task SHA loop:
   - any coding task in the project with `mergeCommitSha === deployment.sha`;
   - `deployment.ref` equal to a coding task `branchName` (non-default branch only).
   - Also infer `deployProvider` (vercel/render/null) from the status URLs instead of hardcoding `"vercel"`.
3. `src/app/api/webhooks/github/route.ts`: wrap handler dispatch so thrown errors are logged with the event name and `x-github-delivery` id (no secrets, message ≤300 chars) and return `500 { error: "Webhook handler failed" }`. GitHub then shows the delivery as failed and it can be redelivered instead of being lost silently. Add `delivery` to the success JSON.
4. `src/lib/bootstrap-templates.ts`:
   - add a `ci-main.yml` template for both presets;
   - harden the `pr-review.yml` triggers;
   - make python `ci.yml` PR-only (per the default above).
5. `docs/operations/branch-protection-and-webhooks.md`: new operational checklist.
6. Offline tests: new `src/lib/webhook.test.ts` and extended `src/lib/bootstrap-templates.test.ts`.

**Non-Goals**
- No changes to `.github/workflows/**`, `src/db/schema.ts`, `src/proxy.ts`, root `.agent-factory.yml`, `engine/**`, or `package.json`.
- No DB migrations, no new columns, no new dependencies.
- No changes to `src/app/api/callbacks/workflow/route.ts`, `src/app/api/webhooks/deploy/route.ts`, or `src/app/api/requirements/[id]/sync/route.ts`. A late plan callback with `status !== "APPROVED"` can still overwrite a merged SHA with a tracking URL there; that is flagged under Risks as a follow-up.
- No changes to `handleWorkflowRunWebhook` correlation tiers, `handleReleaseWebhook`, or `handleIssueCommentWebhook`.
- No status-machine changes in `src/lib/status.ts`.
- No parameterizing templates by the project's default branch (templates keep `branches: [main]`).

## 3. Acceptance Criteria

1. **Merged PR, cloud lane.** Given a project with deploy mode `cloud` and a requirement in `IN_REVIEW` or `CODING`, when a `pull_request` webhook arrives with `action: "closed"`, `merged: true`, a matching feature branch (or PR body plan reference), and a 40-hex `merge_commit_sha`, then the `coding_tasks` upsert sets `status: "MERGED"` and `mergeCommitSha` to that SHA, the requirement update sets `status: "DEPLOYING"`, and the handler returns `processed coding PR #<n> for <slug>`.
2. **Merged PR, local lane.** Same as 1 with `setDeployModeResolverForTests(async () => "local")`: the requirement becomes `READY_FOR_LOCAL`. The existing test `handlePullRequestWebhook sets READY_FOR_LOCAL when deploy_mode is local` still passes unchanged.
3. **PR-number fallback.** Given a merged PR whose head ref doesn't match `matchFeatureBranch` and whose body has no plan reference, but a `coding_tasks` row in the same project already has `prNumber === pr.number`, the requirement still moves to `DEPLOYING`/`READY_FOR_LOCAL` and the returned string is `processed coding PR #<n> for <slug>`. A `coding_tasks` row with the same `prNumber` that belongs to a **different project's** requirement is not matched, and the handler returns `ignored: no matching requirement for PR #<n>`.
4. **Merged flag only.** A `closed` PR with `merged: false` (even if `merged_at` is set) is treated as not merged: `FAILED` with "Code PR closed without merging", and no SHA is written.
5. **SHA validation.** A merged PR whose `merge_commit_sha` is `null` or not `/^[0-9a-f]{40}$|^[0-9a-f]{64}$/i` still transitions status, but the upsert `set` for `plan_runs`/`coding_tasks` contains no `mergeCommitSha` key, and the insert `values` use `null`.
6. **Plan PR `synchronize`/`opened`/`reopened`.** For an open plan PR, the `plan_runs` `onConflictDoUpdate.set` contains no `mergeCommitSha` key, so a stored Cursor tracking URL is preserved. On plan PR merge with a valid SHA, `set.mergeCommitSha` equals the SHA. The `coding_tasks` insert `values.cursorTrackingUrl` equals the previously stored safe Cursor URL from `getSafePlanTrackingUrl(latestPlan)`, or `null` if none. It stays `onConflictDoNothing`, so existing tasks are untouched.
7. **Deployment success by SHA.** Given a requirement in `DEPLOYING` whose coding task `mergeCommitSha === deployment.sha`, a production `deployment_status` with `state: "success"` upserts `deployments` with `ghRunId: "gh-deploy-<id>"`, `deployStatus: "live"`, `smokeTestStatus: "SKIPPED"`, and sets the requirement to `DEPLOYED`. It returns `recorded production deployment <id> (live) for <slug>`.
8. **Deployment SHA on a non-primary task.** When the SHA matches a project coding task that is not the newest task of its requirement, the new tier still matches that requirement.
9. **Deployment failure.** `state: "failure"` or `"error"` on a matched requirement sets `deployStatus: "failed"`, `smokeTestStatus: "FAILED"`, and requirement `FAILED` with a `failureReason` ≤300 chars.
10. **End-to-end sequence.** On one in-memory mock DB, a merged PR moves the requirement `IN_REVIEW → DEPLOYING`, then `deployment_status: in_progress` keeps it `DEPLOYING`, then `deployment_status: success` (same SHA) makes it `DEPLOYED`.
11. **Out-of-order events:**
    - an `in_progress` or `failure` arriving after `live` for the same deployment id returns `ignored: stale deployment_status <state> for deployment <id>` with no insert;
    - `success` arriving **before** the merged-PR webhook (single eligible `IN_REVIEW` requirement) moves it to `DEPLOYED`, and the later merged-PR webhook leaves it `DEPLOYED`, because `nextRequirementStatus` never regresses `DEPLOYED`;
    - a `failure` for an older deployment id after the requirement is `DEPLOYED` leaves the requirement `DEPLOYED`.
12. **Unchanged behavior** for preview deployments (`ignored: non-production deployment`), unknown states (`ignored: deployment_status state <s>`), ambiguous fallbacks (`ignored: no matching requirement for deployment <id>`), and the `PLAN_APPROVED`/`CODING` no-match case. All existing tests in `src/lib/status.test.ts` pass **without modification**.
13. **Webhook route.** Bad signature returns `401`, bad JSON returns `400`, missing secret returns `500`, all as today. When a handler throws, the route returns `500 { error: "Webhook handler failed" }` and logs `event`, the delivery id, and an error message truncated to 300 chars. The response never contains stack traces or secrets.
14. **Bootstrap templates:**
    - `getBootstrapTemplates("python-local")` returns 10 files and `getBootstrapTemplates("generic-local")` returns 7. Both include `.github/workflows/ci-main.yml` with `on: push: branches: [main]`, `permissions: contents: read`, `timeout-minutes`, and no `pull_request` trigger.
    - The python variant runs `uv run ruff check .` and `uv run pytest -q`. The generic variant reads `test_command:` from `.agent-factory.yml` and runs it, or emits `::notice::` and exits 0 when absent.
    - `classifyWorkflowStage(".github/workflows/ci-main.yml") === "ignored"` and `isDeployWorkflow(".github/workflows/ci-main.yml", <ci-main name>) === false`.
15. **`pr-review.yml` template:** triggers on `pull_request` types `[opened, synchronize, reopened, ready_for_review]` against `main`, with no `branches-ignore`/head-branch allowlist. The only job guard is `!startsWith(github.head_ref, 'plan/')`, so `cursor/*`, `feature/*`, `feat/*`, `fix/*` all run. It keeps `secrets: inherit` (forwards `CURSOR_API_KEY`), and it does not interpolate `${{ }}` inside any `run:` block.
16. `docs/operations/branch-protection-and-webhooks.md` exists and lists the `pull_request`, `issue_comment`, `workflow_run`, and `deployment_status` webhook events, the `main` branch-protection settings, and the Vercel GitHub-integration checks.
17. `npm run lint && npx tsc --noEmit && npm run build && npm test` pass with zero errors.

## 4. Proposed Implementation Steps

> **Protected paths, do not modify:** `.github/workflows/**`, `src/db/schema.ts`, `src/proxy.ts`, root `.agent-factory.yml`.
>
> **Preserved exports from `src/lib/webhook.ts`:** `verifyGitHubWebhookSignature`, `pullRequestWebhookSchema`, `workflowRunWebhookSchema`, `issueCommentWebhookSchema`, `releaseWebhookSchema`, `deploymentStatusWebhookSchema`, `handlePullRequestWebhook`, `isSkippedWorkflowRunPayload`, `handleWorkflowRunWebhook`, `handleIssueCommentWebhook`, `handleReleaseWebhook`, `MappedDeploymentStatus`, `sanitizeHttpUrl`, `mapDeploymentStatusState`, `handleDeploymentStatusWebhook`. Signatures and existing return strings stay unchanged.
>
> **Preserved export from `src/lib/bootstrap-templates.ts`:** `BootstrapPreset`, `getBootstrapTemplates`.

| # | File | Change | Traces to |
|---|---|---|---|
| 1 | `src/lib/webhook.ts` | Add exported pure helper `isGitCommitSha(value: string \| null \| undefined): boolean`, which matches `/^(?:[0-9a-f]{40}\|[0-9a-f]{64})$/i`. Add exported pure helper `inferDeployProvider(urls: Array<string \| null \| undefined>): "vercel" \| "render" \| null`. It parses each URL already passed through `sanitizeHttpUrl` and returns `"vercel"` when the host is `vercel.com`/`*.vercel.app`, `"render"` when the host is `render.com`/`*.onrender.com`, otherwise `null`. | D1, AC5, AC7 |
| 2 | `src/lib/webhook.ts`, `handlePullRequestWebhook` | (a) Set `isMerged = pr.merged === true` (drop the `merged_at` fallback). (b) Compute `mergeSha = isMerged && isGitCommitSha(pr.merge_commit_sha) ? pr.merge_commit_sha : null`, and use it in **both** the plan and coding `values` (`mergeCommitSha: mergeSha`) and in `set` (`...(mergeSha ? { mergeCommitSha: mergeSha } : {})`). Open, synchronize, and reopened events therefore never put `mergeCommitSha` in `set`. (c) Move the `resolveDeployMode(...)` call so it runs only inside the coding-PR `isMerged` branch, right before `mergeRequirementStatusForDeployMode`. This removes the up-to-8s GitHub fetch from plan-PR and open-PR events. (d) On plan merge, compute `carriedTrackingUrl = getSafePlanTrackingUrl(latestPlan)` (import from `./cursor`) **before** the upsert, and pass `cursorTrackingUrl: carriedTrackingUrl` in the existing `codingTasks` insert `values`. Keep `.onConflictDoNothing` so existing tasks are never overwritten. | D1, AC1, AC2, AC4, AC5, AC6 |
| 3 | `src/lib/webhook.ts`, `handlePullRequestWebhook` coding-PR path | After the existing branch/body loop finds no match, and only for `action` `closed` or `synchronize`: run **one** query `db.select().from(codingTasks).where(eq(codingTasks.prNumber, pr.number)).orderBy(desc(codingTasks.createdAt))`. Keep only rows whose `requirementId` is in the already-loaded project `reqs` (build a `Map` by id; this blocks cross-project collisions, since `prNumber` is not unique across repos). Take the first match and run the **same** upsert and status logic as the branch match. Extract that body into a local `applyCodingPr(req, latestPlan)` closure so both paths share it. Return the same `processed coding PR #<n> for <slug>` string. If nothing matches, return the existing ignore string unchanged. | D1, AC3 |
| 4 | `src/lib/webhook.ts`, `handleDeploymentStatusWebhook` | **Append only; do not reorder existing queries** (the existing mock tests depend on select call order). After the existing per-req `getPrimaryCodingTask` SHA loop and **before** the single-eligible fallback, add:<br>• **Tier 2:** one query `select().from(codingTasks).where(eq(codingTasks.mergeCommitSha, deployment.sha)).orderBy(desc(codingTasks.createdAt))`, filtered in memory to the project's `reqs` ids. Take the first match as `targetReq`/`targetTask`.<br>• **Tier 3:** if `deployment.ref` is set, isn't `project.defaultBranch` or `"main"`, and isn't the SHA itself, query `codingTasks` by `eq(codingTasks.branchName, deployment.ref)` with the same project filter.<br>Keep the existing `eligible.length === 1` fallback (`DEPLOYING`/`IN_REVIEW` only) and the stale guard untouched. Replace the hardcoded `deployProvider: "vercel"` in both `values` and `set` with `inferDeployProvider([depStatus.environment_url, depStatus.target_url, depStatus.log_url]) ?? "vercel"`, so the column never regresses to `null` for existing Vercel rows. | D1, AC7, AC8, AC9, AC11, AC12 |
| 5 | `src/lib/webhook.ts`, invariants | Every requirement update still goes through `updateRequirementStatus`, which calls `nextRequirementStatus` (monotonic; `DEPLOYED`/`READY_FOR_LOCAL` terminal without a stage; the `BACKLOG` guard stays). Every write stays an `onConflictDoUpdate`/`onConflictDoNothing` on the existing unique indexes: `plan_runs_req_version_idx`, `coding_tasks_req_feature_idx`, `deployments_req_gh_run_idx`. `deployStatus` stays lowercase (`deploying`/`live`/`failed`) and `smokeTestStatus` stays uppercase. | D1, Constraints |
| 6 | `src/app/api/webhooks/github/route.ts` | Keep the order: secret check (500), `request.text()`, `verifyGitHubWebhookSignature` (401) **before** `JSON.parse` (400), then the skipped workflow_run short-circuit. Read `const delivery = request.headers.get("x-github-delivery") ?? null`. Wrap the `switch` in `try/catch`. On catch, `console.error("[webhooks/github] handler failed", { event, delivery, message: String(err instanceof Error ? err.message : err).slice(0, 300) })` and return `NextResponse.json({ error: "Webhook handler failed", event, delivery }, { status: 500 })`. Success response becomes `{ ok: true, event, delivery, result }`, which is additive. Do not log headers, raw body, or the secret. | D1, AC13 |
| 7 | `src/lib/bootstrap-templates.ts` | (a) Add a `ciMainYml(preset)` template, `name: CI (main)`. Avoid the words "deploy", "review", "plan", and "coder" in both the filename and the name so `classifyWorkflowStage`/`isDeployWorkflow` treat it as `ignored`. Content: `on: push: branches: [main]`, top-level `permissions: contents: read`, `concurrency: { group: ci-main-${{ github.ref }}, cancel-in-progress: true }`, job `verify` on `ubuntu-latest`, `timeout-minutes: 15`, `actions/checkout@v4`. **python-local:** `astral-sh/setup-uv@v5` (`python-version: "3.12"`, `enable-cache: true`, `cache-dependency-glob: "pyproject.toml"`), then `uv sync --group dev`, `uv run ruff check .`, `uv run pytest -q`, matching `test_command`. **generic-local:** one bash step that extracts the `test_command:` value from `.agent-factory.yml` with `sed`/`grep` (strip quotes and trailing `# comment`). If empty, it prints `::notice::No test_command configured in .agent-factory.yml; skipping verification` and exits 0; otherwise it runs it with `bash -c "$TEST_COMMAND"`. No `${{ }}` inside `run:`. (b) Register `".github/workflows/ci-main.yml"` in `shared` for both presets. (c) `prReviewYml`: types become `[opened, synchronize, reopened, ready_for_review]`. Keep `branches: [main]`, `paths-ignore: ['docs/plans/**']`, the `!startsWith(github.head_ref, 'plan/')` guard, `runtime`, and `secrets: inherit`. Add no head-branch allowlist. (d) `CI_YML` (python `ci.yml`): remove the `push: branches: [main]` trigger and keep `pull_request: branches: [main]`, per the default answer to the first clarifying question. The output stays lexically sorted. | D2, AC14, AC15 |
| 8 | `src/lib/bootstrap-templates.test.ts` | Update counts (python-local **10**, generic-local **7**). Exclude `ci-main.yml` (along with `ci.yml`) from the "uses reusable + secrets: inherit" loop. Add tests: ci-main present for both presets, push-only trigger on `main`, `contents: read`, `timeout-minutes`, python commands, generic `test_command` extraction and `::notice::` fallback, no `${{` inside `run:` lines; `classifyWorkflowStage(".github/workflows/ci-main.yml") === "ignored"` and `isDeployWorkflow` is false (import from `./status`); `pr-review.yml` contains `ready_for_review`, `!startsWith(github.head_ref, 'plan/')`, `secrets: inherit`, and no `branches-ignore`; python `ci.yml` has no `push:` trigger. Verify `src/lib/bootstrap-repo.test.ts` still passes; it uses `paths.length` dynamically. | D2, D4, AC14, AC15 |
| 9 | `src/lib/webhook.test.ts` (**new**) | Offline `node:test` suite using a small reusable **stateful** in-memory mock `AppDb`. It stores `requirements`, `codingTasks`, and `deployments` arrays, answers `select` by call order the same way the `status.test.ts` mocks do, and applies `update().set()` to the requirement row so status carries across calls. Cases: **AC1** cloud merge → `DEPLOYING` with SHA; **AC2** local merge → `READY_FOR_LOCAL`; **AC3** PR-number fallback match, plus the cross-project negative; **AC4** `merged:false` + `merged_at` set → `FAILED`, no SHA; **AC5** invalid/null SHA → no `mergeCommitSha` in `set`; **AC6** plan `synchronize` → no `mergeCommitSha` in `set`, plan merge carries the tracking URL; **AC7/AC10** merge → `in_progress` → `success` → `DEPLOYED`; **AC8** tier-2 SHA on a non-primary task; **AC9** failure → `FAILED` with ≤300-char reason; **AC11** stale `in_progress` after `live`, success-before-merge stays `DEPLOYED`, old failure after `DEPLOYED` stays `DEPLOYED`; `isGitCommitSha` and `inferDeployProvider` unit tables. Always reset with `setDeployModeResolverForTests(null)` in `finally`. | D4, AC1–AC11 |
| 10 | `src/lib/status.test.ts` | **No edits expected.** Existing deployment_status and PR tests must pass as-is (AC12). If Step 4 call ordering forces a mock change, adjust only the mock call indices and keep every assertion identical. | AC12 |
| 11 | `docs/operations/branch-protection-and-webhooks.md` (**new**; creates `docs/operations/`) | Checklist sections. **GitHub webhook:** payload URL `<app>/api/webhooks/github`, content type `application/json`, secret equals `GITHUB_WEBHOOK_SECRET`, events `pull_request`, `issue_comment`, `workflow_run`, `deployment_status` (plus `release` optional, `ping`), verify a green `ping` and use **Redeliver** for 500s. **Branch protection on `main`:** require PRs, require the `PR Tests and AI Code Review` / `CI` status checks, dismiss stale approvals, block force-push/deletion, keep "Allow GitHub Actions to create and approve PRs" consistent with the planner, and don't require linear history if merge commits are used (since `merge_commit_sha` drives correlation). **Vercel GitHub integration:** the repo is connected, the production branch is `main`, GitHub Deployments are enabled so `deployment_status` events fire, and the environment name is `Production` / `production_environment: true` (preview deploys are ignored). **Render:** the deployment is marked production, or use the `/api/webhooks/deploy` path. **Troubleshooting:** a requirement stuck in `IN_REVIEW` or `DEPLOYING` means checking webhook deliveries and then running `POST /api/requirements/[id]/sync`. Document env var **names only**, never values. | D3, AC16 |

**Preserved Invariants**
- Signature verification happens on the raw body with `crypto.timingSafeEqual` (via `safeEqual`) before JSON parsing or any DB access. Existing HTTP codes 401/400/500 and the `{ ok, event, result }` keys are kept.
- `requirements.status` changes only through `updateRequirementStatus` → `nextRequirementStatus`. No regression from `DEPLOYED`/`READY_FOR_LOCAL`, and `BACKLOG` is untouched.
- Upserts stay aligned with the existing unique indexes, and `NOT NULL` columns (`requirementId`, `ghRunId`, `featureSlug`) are always populated.
- The `plan_runs.mergeCommitSha` dual-use (tracking URL while open, SHA after merge) is preserved. Only a validated SHA on `merged === true` overwrites it.
- Preview deployments, unknown states, and ambiguous fallbacks stay ignored with the same return strings.

**Negative / Out-of-Order Cases**
- Unknown repo returns `ignored: unknown repository`. Invalid payload returns `ignored: invalid … payload`. Unsupported PR actions (`edited`, `labeled`) return `ignored: pull_request action <a>`.
- A duplicate merged-PR delivery is an idempotent upsert, and the status is already `DEPLOYING` (same rank, no-op).
- A duplicate `deployment_status: success` is an idempotent upsert on `(requirementId, gh-deploy-<id>)`, and `DEPLOYED` is terminal.
- `in_progress`/`failure` after `live` (same deployment) are ignored as stale. `pending` after `failed` is ignored as stale.
- `success` before merge-PR: the single-eligible fallback gives `DEPLOYED`, and the later merge can't regress it. If ambiguous, it's ignored, the merge later sets `DEPLOYING`, and the operator runs `/sync` (documented).
- Cross-project `prNumber`/SHA collisions are filtered out by the project requirement-id set.
- A GitHub contents API failure inside `resolveDeployMode` already returns `null`, which falls back to cached mode or `"cloud"`, so the webhook never throws on it.

## 5. Verification, Risks & Rollback

**Verification**
```bash
npm run lint
npx tsc --noEmit
npm run build
npm test            # tsx --test src/lib/*.test.ts (includes new src/lib/webhook.test.ts)
git diff --name-only origin/main -- .github/workflows src/db/schema.ts src/proxy.ts .agent-factory.yml   # must be empty
```
Optionally, validate the generated template YAML in a scratch script (do not commit). Parse each `getBootstrapTemplates(...)` value that ends in `.yml` with `python3 -c 'import yaml,sys; yaml.safe_load(sys.stdin)'` after dumping it to a temp file.

**Risks & Mitigations**
| Risk | Mitigation |
|---|---|
| Changing select-call order in `handleDeploymentStatusWebhook` breaks existing call-index mock tests | Append new tiers **after** existing queries. New queries resolve to `[]` in the old mocks (their default branch), so the old assertions hold. |
| PR-number fallback matches a different repo's task (`prNumber` not globally unique) | Filter in memory by the current project's requirement ids. Covered by a negative test. |
| Tier-2/3 deployment matching attaches a deploy to the wrong requirement | SHA is an exact full-SHA equality. The ref tier excludes the default branch, `main`, and SHA-like refs. Ambiguous fallback stays ignored. |
| Tightening `isMerged` to `merged === true` misses merges | GitHub always sends a boolean `merged` on `pull_request.closed`. The sync route (which uses `merged_at` from the list API) is untouched. |
| Dropping `push` from python `ci.yml` removes post-merge CI for repos bootstrapped before this change | Only affects newly bootstrapped or re-bootstrapped repos. Bootstrap skips existing files, so existing repos are unchanged. The new `ci-main.yml` covers `push` for new repos. |
| Generic `ci-main.yml` runs a repo-defined `test_command` | It runs only on `push` to the protected `main` branch with `contents: read`. The command comes from the repo's own trusted file. No untrusted `${{ }}` in `run:`. |
| `ci-main.yml` runs get misclassified by `handleWorkflowRunWebhook` | The filename and `name` avoid stage keywords, so they classify as `ignored`. Asserted in tests. |
| Late plan callback (`/api/callbacks/workflow`) with non-APPROVED status overwrites a merged SHA with a tracking URL | Out of scope here (route not in deliverables). Tracked as a follow-up. This change doesn't make it worse. |
| External timeouts | No new network calls. `resolveDeployMode` now runs less often, and the existing 8s `AbortController` in `fetchRepositoryFileText` still bounds it. |
| Secret leakage in new error logging | Log only event name, delivery id, and an error message truncated to 300 chars. No headers, body, or env values. |

**Rollback**
Revert the single PR commit(s) and redeploy on Vercel. There are no schema or migration changes and no new env vars, so rollback is zero-downtime. Webhook handlers return to prior matching behavior, and any `deployments`/`coding_tasks` rows written in the meantime use existing columns and stay valid. Repos already bootstrapped with `ci-main.yml` keep a self-contained, read-only workflow that the control plane ignores; it can be deleted from the target repo if unwanted.

```json plan-manifest
{
  "tasks": [
    {
      "id": "task-os-01-webhook-bootstrap-audit",
      "title": "Harden post-merge transitions, deployment_status matching, and bootstrap CI templates",
      "type": "api",
      "description": "Harden handlePullRequestWebhook (merged===true, SHA validation, PR-number fallback, lazy deploy-mode resolution, tracking-URL carry-over) and handleDeploymentStatusWebhook (project-wide SHA tier, branch-ref tier, provider inference) in src/lib/webhook.ts; add handler error logging with delivery id in the GitHub webhook route; add ci-main.yml and harden pr-review.yml in src/lib/bootstrap-templates.ts; add the ops checklist doc; add offline tests in src/lib/webhook.test.ts and src/lib/bootstrap-templates.test.ts.",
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
        "Merged feature PR transitions requirement to DEPLOYING (cloud) or READY_FOR_LOCAL (local) and records the validated merge_commit_sha, including via PR-number fallback scoped to the project",
        "Production deployment_status success matching the merge SHA transitions requirement to DEPLOYED; failure/error transitions to FAILED; stale and out-of-order events never regress status",
        "Open plan PR synchronize webhooks never include mergeCommitSha in the plan_runs upsert set",
        "Bootstrap templates include ci-main.yml for both presets and pr-review.yml triggers on opened/synchronize/reopened/ready_for_review for non-plan branches with secrets: inherit",
        "docs/operations/branch-protection-and-webhooks.md documents webhook events, main branch protection, and Vercel integration checks",
        "No changes to .github/workflows/**, src/db/schema.ts, src/proxy.ts, or root .agent-factory.yml",
        "npm run lint && npx tsc --noEmit && npm run build && npm test pass with zero errors"
      ]
    }
  ]
}
```
