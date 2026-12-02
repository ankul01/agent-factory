---
plan_id: 20261202-064033-centralize-requirement-state-machine
status: draft
created_at: 2026-12-02T06:40:33Z
revised_at: "2026-12-02T06:55:59Z"
model: openai/gpt-oss-120b
route_name: groq-oss
workflow_run_url: https://github.com/ankul01/agent-factory/actions/runs/46826472164
requirement: "Title: Centralize Requirement State Machine & Prevent False FAILED Transitions\n\nGoal:\nEliminate false `FAILED` requirement statuses and stale-history `Sync` regressions by centralizing all requirement status transitions into a single, stage-aware state machine in `src/lib/status.ts` and wiring `webhook.ts`, `callbacks/workflow/route.ts`, and `sync/route.ts` to use it.\n\nSpecifically:\n1. Non-terminal PR checks (`pr-review.yml`, `ci.yml`, or any workflow matching `review`) must NEVER flip `requirements.status` to `\"FAILED\"`\u2014they should record failure details on `reviewRuns` only and keep `requirements.status` in `\"IN_REVIEW\"` (and never regress `\"DEPLOYING\"`, `\"DEPLOYED\"`, or `\"READY_FOR_LOCAL\"`).\n2. Reconciling workflow history in `Sync` must only evaluate the **latest run per workflow stage** so an older failed run in the 30-run history cannot overwrite a newer passing run, fix commit, or merged PR back to `\"FAILED\"`.\n3. Workflows on `plan/` branches must be filtered by classified stage so unrelated failing checks do not mark `planRuns` or `requirements` as `\"FAILED\"`.\n\nConstraints:\n- Do NOT modify protected paths (`src/db/schema.ts`, `src/proxy.ts`, `.github/workflows/**`, `.agent-factory.yml`).\n- No database schema changes.\n- Use `node:test` and `node:assert/strict` for all new unit tests (matching existing test files in `src/lib/`).\n- Keep all existing routes, auth checks, and non-state-transition behavior intact.\n\nDeliverables:\n1. Centralized Stage-Aware State Machine (`src/lib/status.ts`):\n   - Define explicit monotonic lifecycle stage ranks:\n     - `QUEUED`: 0\n     - `PLANNING`: 1\n     - `AWAITING_PLAN_APPROVAL`: 2\n     - `CODING`: 3\n     - `IN_REVIEW`: 4\n     - `DEPLOYING`: 5\n     - `DEPLOYED`: 6\n     - `READY_FOR_LOCAL`: 6\n   - Add a pure classifier `classifyWorkflowStage(workflowPath: string)` returning `\"planner\" | \"coder\" | \"review\" | \"deploy\" | \"ignored\"`:\n     - `\"planner\"`: matches `planner.yml`, `planner-revise.yml`, or `plan` workflow paths.\n     - `\"coder\"`: matches `trigger-coder.yml` or `coder` workflow paths.\n     - `\"review\"`: matches `pr-review.yml`, `ci.yml`, or `review` workflow paths.\n     - `\"deploy\"`: matches `deploy.yml` or `deploy` workflow paths.\n     - `\"ignored\"`: any other unrecognized workflow.\n   - Update `nextRequirementStatus(current, candidate, options?)` (preserving backward compatibility or adding a dedicated `transitionRequirementStatus` helper) to enforce:\n     - **Non-terminal review rule:** Failures from the `\"review\"` stage never transition `requirements.status` to `\"FAILED\"`; they keep `\"IN_REVIEW\"` when at rank <= 4 and never regress rank >= 5 (`DEPLOYING`, `DEPLOYED`, `READY_FOR_LOCAL`).\n     - **Stage-scoped failure guard:** Terminal failures (`\"planner\"` rank 2, `\"coder\"` rank 3, `\"deploy\"` rank 5) only transition `requirements.status` to `\"FAILED\"` if the requirement's current rank is `<= eventStageRank` (a stale failure from an earlier stage can never regress a requirement that has already progressed further).\n     - **Clean recovery:** Newer active/success events (`PLANNING` on retry, `CODING`, `IN_REVIEW` on PR open/sync, `DEPLOYING` / `READY_FOR_LOCAL` on PR merge, `DEPLOYED` on production deploy) cleanly transition out of `\"FAILED\"`.\n\n2. GitHub `workflow_run` Webhook (`src/lib/webhook.ts`):\n   - Use `classifyWorkflowStage(workflowPath)` on both feature branches and `plan/` branches.\n   - On `plan/` branches, only allow `\"planner\"` stage workflows to update `planRuns` / `requirements` (ignore unrelated workflows).\n   - On `\"review\"` stage failures (Priority b and Priority c), update `reviewRuns` only\u2014keep `requirements.status` in `\"IN_REVIEW\"` (or its higher current stage) instead of setting `\"FAILED\"`.\n   - Pass the event's stage rank when calling `updateRequirementStatus` so stale failures cannot regress later stages.\n\n3. Workflow Callback Route (`src/app/api/callbacks/workflow/route.ts`):\n   - For `stage === \"review\"`, keep `candidateStatus = \"IN_REVIEW\"` even when `data.status === \"FAILED\"` or `data.testStatus === \"FAILED\"` (record test failure on `reviewRuns` only).\n   - Pass stage rank into the shared state-transition helper.\n\n4. Manual Sync Route (`src/app/api/requirements/[id]/sync/route.ts`):\n   - In Section 3 (`workflowRuns` reconciliation), classify each run with `classifyWorkflowStage`, group by stage, and **only evaluate the single latest run per stage** (by `created_at` / `run_number` / `id`) rather than iterating all 30 historical runs and letting older failures overwrite newer state.\n   - Never call `advance(\"FAILED\", ...)` for `\"review\"` stage failures; only update `reviewRuns`.\n   - Enforce the stage-scoped failure guard so a failed `planner` or `coder` run cannot regress a requirement that is already in `IN_REVIEW`, `DEPLOYING`, `DEPLOYED`, or `READY_FOR_LOCAL`.\n\n5. Regression Unit Tests (`src/lib/status.test.ts` or existing status test file):\n   - `classifyWorkflowStage` correctly classifies `planner.yml`, `planner-revise.yml`, `trigger-coder.yml`, `pr-review.yml`, `ci.yml`, `deploy.yml`, and unknown workflows.\n   - `pr-review` / `ci` failure keeps `requirements.status` in `IN_REVIEW` (never `FAILED`) and never regresses `DEPLOYING` / `DEPLOYED` / `READY_FOR_LOCAL`.\n   - Stale `planner` failure (rank 2) or `coder` failure (rank 3) cannot regress `IN_REVIEW` (4), `DEPLOYING` (5), `DEPLOYED` (6), or `READY_FOR_LOCAL` (6) back to `FAILED`.\n   - Recovery from `FAILED` -> `PLANNING` (retry), `FAILED` -> `IN_REVIEW` (PR sync), and `FAILED` -> `DEPLOYING` (PR merge) succeeds.\n   - Latest-run-per-stage helper test: given an older failed run and a newer passing run for the same stage, only the newer passing run is selected.\n\nAcceptance Criteria:\n- `npm run lint`, `npx tsc --noEmit`, `npm run build`, and `npm test` all pass with 0 errors.\n- A failing `pr-review.yml` or `ci.yml` check leaves the requirement in `IN_REVIEW` (not `FAILED`).\n- Clicking `Sync` never regresses an `IN_REVIEW`, `DEPLOYING`, `DEPLOYED`, or `READY_FOR_LOCAL` requirement back to `FAILED` due to an older failed workflow run."
---

# Draft Plan: 20261202-064033-centralize-requirement-state-machine

> **Human Review Required:** Merging this Pull Request to the default branch marks this exact file and commit SHA as approved for implementation.

## 1. Clarifying Questions and Assumptions

### Clarifying Questions
- None

### Assumptions
- The literal `"READY_FOR_LOCAL"` is used for that terminal/local-ready status (to be verified against the existing status union in `src/lib/status.ts` and `src/db/schema.ts`), and both `"DEPLOYED"` and `"READY_FOR_LOCAL"` map to lifecycle rank `6` in `stageRankMap`.
- When a `"review"`-stage workflow finishes with `conclusion: "cancelled"` (or any non-failed, non-success conclusion), `requirements.status` remains unchanged (no-op on `requirements.status`; the outcome is recorded on `reviewRuns` only).
- When a late `"review"` failure arrives after a requirement has already progressed to `"DEPLOYING"`, `"DEPLOYED"`, or `"READY_FOR_LOCAL"` (rank `>= 5`), it is a no-op on `requirements.status` (never regresses) while still recording the failure details on `reviewRuns`.
- The project already defines a `RequirementStatus` union (`"QUEUED" | "PLANNING" | "AWAITING_PLAN_APPROVAL" | "CODING" | "IN_REVIEW" | "DEPLOYING" | "DEPLOYED" | "READY_FOR_LOCAL" | "FAILED"`). We will extend `src/lib/status.ts` additively with stage-classification and transition logic without introducing new status literals or DB schema changes.
- Existing helper `nextRequirementStatus(current, candidate, options?)` in `src/lib/status.ts` will be preserved additively for backward compatibility alongside `transitionRequirementStatus`, so existing callers and exports continue to compile cleanly.
- The codebase uses strict TypeScript (zero `any`), Zod, and Node's built-in `node:test` and `node:assert/strict` for unit tests; no new runtime dependencies are required.

---

## 2. Scope and Non-Goals

**In Scope**
1. **Edit `src/lib/status.ts` additively** to introduce:
   - Monotonic lifecycle stage ranks (`QUEUED: 0`, `PLANNING: 1`, `AWAITING_PLAN_APPROVAL: 2`, `CODING: 3`, `IN_REVIEW: 4`, `DEPLOYING: 5`, `DEPLOYED: 6`, `READY_FOR_LOCAL: 6`, and `FAILED: -1`) and `stageRankMap`.
   - Workflow stage rank mapping (`planner: 2`, `coder: 3`, `review: 4`, `deploy: 5`).
   - Pure `classifyWorkflowStage(workflowPath: string): WorkflowStage` (`"planner" | "coder" | "review" | "deploy" | "ignored"`) matching workflow filenames.
   - Stage-aware monotonic `transitionRequirementStatus` helper (and compatible `nextRequirementStatus` signature/wrapper) enforcing the non-terminal review rule, stage-scoped failure guard, ignored-stage no-op, and clean recovery from `"FAILED"`.
   - A pure helper for selecting the latest workflow run per classified stage (by `created_at` / `run_number` / `id`) for use by `sync` and unit tests.
2. **Webhook handling (`src/lib/webhook.ts`)**:
   - Classify `workflowPath` with `classifyWorkflowStage` on both feature branches and `plan/` branches.
   - Explicitly filter `plan/` branch `workflow_run` events so only `"planner"`-stage workflows can update `planRuns` or `requirements` (unrelated workflows are ignored).
   - Keep `"review"`-stage failures (and non-success/non-failed conclusions like `"cancelled"`) scoped to `reviewRuns` only, never transitioning `requirements.status` to `"FAILED"` and never regressing higher stages.
   - Pass the classified stage / stage rank into the centralized transition helper so stale failures cannot regress later stages.
3. **Workflow callback route (`src/app/api/callbacks/workflow/route.ts`)**:
   - For `stage === "review"`, keep `candidateStatus = "IN_REVIEW"` even when `data.status === "FAILED"` or `data.testStatus === "FAILED"` (recording test failure on `reviewRuns` only).
   - Pass the stage / stage rank into the shared monotonic transition helper so rank `>= 5` statuses are never regressed.
4. **Manual sync route (`src/app/api/requirements/[id]/sync/route.ts`)**:
   - Inspect the exact GitHub Actions workflow run path property name (`run.path` vs `run.workflow_path`) used by the sync route, classify each run with `classifyWorkflowStage`, group runs by stage, and evaluate **only the single latest run per stage** (by `created_at` / `run_number` / `id`).
   - Never call `advance("FAILED", ...)` for `"review"`-stage failures; update `reviewRuns` only.
   - Enforce the stage-scoped failure guard and monotonic progression via the shared helper so stale `planner` or `coder` failures cannot regress `IN_REVIEW`, `DEPLOYING`, `DEPLOYED`, or `READY_FOR_LOCAL`.
5. **Unit tests (`src/lib/status.test.ts` or existing status test file)**:
   - `classifyWorkflowStage` coverage for standard `.github/workflows/*.yml` filenames and unknown workflows.
   - Monotonic progression, non-terminal review rule, stage-scoped failure guard, recovery from `FAILED`, and latest-run-per-stage selection tests using `node:test` and `node:assert/strict`.
6. Verification (`npm run lint`, `npx tsc --noEmit`, `npm run build`, `npm test`).

**Non-Goals**
- Modifying any protected path (`src/db/schema.ts`, `src/proxy.ts`, `.github/workflows/**`, `.agent-factory.yml`).
- Changing authentication/authorization middleware or request validation contracts.
- Introducing new database columns, tables, or migrations.
- Refactoring unrelated business logic (e.g., plan generation, coder dispatch).

---

## 3. Acceptance Criteria

1. **Compilation, Lint & Build** – `npm run lint`, `npx tsc --noEmit`, and `npm run build` complete with zero errors.
2. **Unit Tests** – `npm test` runs all existing tests plus the new regression tests using `node:test` and `node:assert/strict`, all passing.
3. **Workflow Filename Classification** – `classifyWorkflowStage(workflowPath)` matches against the workflow filename (e.g., stripping directory prefixes like `.github/workflows/` and inspecting the basename case-insensitively):
   - `planner.yml`, `planner-revise.yml`, or filenames matching `plan` → `"planner"`
   - `trigger-coder.yml`, or filenames matching `coder` → `"coder"`
   - `pr-review.yml`, `ci.yml`, or filenames matching `review` → `"review"`
   - `deploy.yml`, or filenames matching `deploy` → `"deploy"`
   - Any other unrecognized workflow filename or empty path → `"ignored"`
4. **Non-Terminal Review Rule** – When a `"review"`-stage workflow (`pr-review.yml`, `ci.yml`, etc.) reports failure (or `"cancelled"` / non-success), `requirements.status` never transitions to `"FAILED"`: it stays `"IN_REVIEW"` (advancing from `"CODING"` or `"FAILED"` to `"IN_REVIEW"` on failure/check updates where appropriate, or remaining unchanged on `"cancelled"`) and never regresses `"DEPLOYING"`, `"DEPLOYED"`, or `"READY_FOR_LOCAL"` (rank `>= 5`). Failure details are recorded only on `reviewRuns`.
5. **Monotonic Progression & Stage-Scoped Failure Guard** – In `transitionRequirementStatus`:
   - If `stage === "ignored"`, always returns `current`.
   - If `candidate === "FAILED"` and `stage === "review"`, never returns `"FAILED"` (keeps `current`, or transitions to `"IN_REVIEW"` only when `current` is `"CODING"` or `"FAILED"`).
   - If `candidate === "FAILED"` and `stage !== "review"`, returns `"FAILED"` **only if** `stageRankMap[current] <= stageRankForWorkflow(stage)` (`planner`: 2, `coder`: 3, `deploy`: 5); otherwise returns `current`.
   - For non-`"FAILED"` candidates, only advances when `stageRankMap[candidate] > stageRankMap[current]`, returning `current` otherwise (preventing out-of-order late webhooks from regressing later stages).
6. **Recovery Paths** – Because `"FAILED"` has rank `-1` in `stageRankMap`, a requirement in `"FAILED"` cleanly transitions to any newer active/success stage (`"FAILED"` → `"PLANNING"` on retry, `"FAILED"` → `"IN_REVIEW"` on PR open/sync, `"FAILED"` → `"DEPLOYING"` / `"READY_FOR_LOCAL"` on PR merge, `"FAILED"` → `"DEPLOYED"` on production deploy).
7. **`plan/` Branch Filtering** – On `plan/` branches in `src/lib/webhook.ts`, only `"planner"`-classified workflows update `planRuns` or `requirements`; unrelated workflows are ignored.
8. **Sync Route Stability** – Executing `POST /api/requirements/:id/sync` evaluates only the single latest run per classified stage and never regresses an `"IN_REVIEW"`, `"DEPLOYING"`, `"DEPLOYED"`, or `"READY_FOR_LOCAL"` requirement back to `"FAILED"` due to an older failed workflow run in history.
9. **No Unintended Side-Effects** – All existing routes, auth checks, and non-state-transition behavior remain intact.

---

## 4. Proposed Implementation Steps

| Step | File / Module | Action | Key Invariants / Notes |
|------|---------------|--------|------------------------|
| 1 | `src/lib/status.ts` | **Edit existing `src/lib/status.ts` additively**, preserving all existing exported types and functions (`RequirementStatus`, `nextRequirementStatus`, etc.). | - Export `WorkflowStage = "planner" \| "coder" \| "review" \| "deploy" \| "ignored"`. <br> - Export `classifyWorkflowStage(workflowPath: string): WorkflowStage`: extract the workflow filename (e.g., basename after final `/`, lowercased) and match exact filenames (`planner.yml`, `planner-revise.yml`, `trigger-coder.yml`, `pr-review.yml`, `ci.yml`, `deploy.yml`) and stage tokens (`plan`, `coder`, `review`, `deploy`) in filename rather than subdirectory names like `/plan/` or `/review/`. |
| 2 | `src/lib/status.ts` | Define explicit monotonic rank maps: `stageRankMap` for `RequirementStatus` (`QUEUED: 0`, `PLANNING: 1`, `AWAITING_PLAN_APPROVAL: 2`, `CODING: 3`, `IN_REVIEW: 4`, `DEPLOYING: 5`, `DEPLOYED: 6`, `READY_FOR_LOCAL: 6`, `FAILED: -1`) and `workflowStageRankMap` (`planner: 2`, `coder: 3`, `review: 4`, `deploy: 5`). | - Verify `"READY_FOR_LOCAL"` matches the exact literal in `src/lib/status.ts` / `src/db/schema.ts`. <br> - Also export a pure `selectLatestRunPerStage` helper (sorting/comparing by `created_at` / `run_number` / `id`) for `sync` and unit tests. |
| 3 | `src/lib/status.ts` | Add `transitionRequirementStatus(current: RequirementStatus, candidate: RequirementStatus, stage: WorkflowStage): RequirementStatus` and update `nextRequirementStatus(current, candidate, options?)` to preserve backward compatibility while delegating/supporting stage-aware guards. | - **Strictly enforce monotonic progression (do NOT fall back to returning `candidate` unconditionally):** <br> 1. If `stage === "ignored"`, always return `current`. <br> 2. If `candidate === "FAILED"`: <br> &nbsp;&nbsp;• If `stage === "review"`, never return `"FAILED"`—return `"IN_REVIEW"` only if `current === "CODING" \|\| current === "FAILED"`, otherwise return `current`. <br> &nbsp;&nbsp;• Else (`planner`, `coder`, `deploy`), return `"FAILED"` **only if** `stageRankMap[current] <= workflowStageRankMap[stage]`; otherwise return `current`. <br> 3. For non-`"FAILED"` candidates: only return `candidate` when `stageRankMap[candidate] > stageRankMap[current]`; otherwise return `current`. (With `"FAILED"` at rank `-1`, recovery from `"FAILED"` to any active stage succeeds automatically while late out-of-order events cannot regress later stages.) |
| 4 | `src/lib/webhook.ts` | Import `classifyWorkflowStage` and `transitionRequirementStatus` (or updated `nextRequirementStatus` with stage options). | - Compute `stage = classifyWorkflowStage(workflowPath)` on **both** `plan/` branches and feature branches. <br> - **On `plan/` branches:** filter `workflow_run` events with `classifyWorkflowStage` and return early / ignore any workflow where `stage !== "planner"` so unrelated checks cannot mark `planRuns` or `requirements` as `"FAILED"`. <br> - **On feature branches:** ignore `"ignored"` stages; for `"review"` stage failures (Priority b and Priority c), update `reviewRuns` only and keep `requirements.status` in `"IN_REVIEW"` (or its higher current stage via `transitionRequirementStatus`), and for `"cancelled"` / non-failed, non-success review conclusions leave `requirements.status` unchanged. <br> - Pass the classified `stage` / stage rank to `updateRequirementStatus` so stale `planner`/`coder` failures cannot regress later stages. |
| 5 | `src/app/api/callbacks/workflow/route.ts` | Wire `transitionRequirementStatus` / stage-aware `nextRequirementStatus` into the callback status update path. | - For `stage === "review"`, set `candidateStatus = "IN_REVIEW"` even when `data.status === "FAILED"` or `data.testStatus === "FAILED"` (record test failure details on `reviewRuns` only). <br> - Pass `stage` (or stage rank) into the shared transition helper so rank `>= 5` (`DEPLOYING`, `DEPLOYED`, `READY_FOR_LOCAL`) is never regressed and `FAILED` / `CODING` advances cleanly to `IN_REVIEW`. |
| 6 | `src/app/api/requirements/[id]/sync/route.ts` | Inspect the exact GitHub Actions workflow run path field name in `sync/route.ts` (e.g., `run.path` vs `run.workflow_path`) and update Section 3 (`workflowRuns` reconciliation) to use `classifyWorkflowStage`, `selectLatestRunPerStage`, and the shared transition helper. | - Classify each fetched run using `classifyWorkflowStage` on the verified run path property, discarding `"ignored"` runs. <br> - Group runs by stage and evaluate **only the single latest run per stage** (ordered by `created_at` / `run_number` / `id`) rather than iterating all 30 historical runs. <br> - Never call `advance("FAILED", ...)` for `"review"` stage failures; update `reviewRuns` only. <br> - Enforce the stage-scoped failure guard and monotonic progression so stale failed `planner` or `coder` runs cannot regress `IN_REVIEW`, `DEPLOYING`, `DEPLOYED`, or `READY_FOR_LOCAL`. |
| 7 | `src/lib/status.test.ts` (or existing status test file) | Add comprehensive unit tests using `node:test` and `node:assert/strict`. | - `classifyWorkflowStage`: `.github/workflows/planner.yml`, `planner-revise.yml`, `trigger-coder.yml`, `pr-review.yml`, `ci.yml`, `deploy.yml`, and unknown workflows returning `"ignored"`. <br> - Review non-terminal rule: `pr-review`/`ci` failure keeps `IN_REVIEW` (never `FAILED`), advances `CODING`/`FAILED` → `IN_REVIEW` when appropriate, leaves `DEPLOYING`/`DEPLOYED`/`READY_FOR_LOCAL` untouched, and leaves status unchanged on `"cancelled"`. <br> - Monotonic & stage-scoped failure guard: stale `planner` (2) or `coder` (3) failure cannot regress `IN_REVIEW` (4), `DEPLOYING` (5), `DEPLOYED` (6), or `READY_FOR_LOCAL` (6), and out-of-order lower-rank non-failure events cannot regress higher-rank statuses. <br> - Recovery from `FAILED`: `FAILED` → `PLANNING`, `FAILED` → `IN_REVIEW`, `FAILED` → `DEPLOYING` / `READY_FOR_LOCAL` / `DEPLOYED`. <br> - Latest-run-per-stage selection: given an older failed run and a newer passing run for the same stage, only the newer passing run is selected. |
| 8 | Verification | Run `npm run lint`, `npx tsc --noEmit`, `npm run build`, and `npm test`, and verify `git diff` touches no protected paths (`src/db/schema.ts`, `src/proxy.ts`, `.github/workflows/**`, `.agent-factory.yml`). | - All checks must exit with code `0`. |

**Protected Paths Reminder** – Do **not** edit any files under:
- `src/db/schema.ts`
- `src/proxy.ts`
- `.github/workflows/**`
- `.agent-factory.yml`

---

## 5. Verification, Risks & Rollback

### Verification
```bash
# 1. Lint & type-check
npm run lint
npx tsc --noEmit

# 2. Build
npm run build

# 3. Unit tests (including new status machine tests)
npm test
# Optional focused run
node --test src/lib/status.test.ts
```
All commands must exit with code `0` and produce zero TypeScript or lint errors.

### Risks & Mitigations

| Risk | Impact | Mitigation |
|------|--------|------------|
| **Workflow path format mismatch in `classifyWorkflowStage` or `sync/route.ts`** (e.g., `run.path` vs `run.workflow_path`, or full `.github/workflows/<name>.yml` paths) | Runs misclassified as `"ignored"` or missed during sync. | Inspect the exact GitHub API run property in `src/app/api/requirements/[id]/sync/route.ts` before wiring; extract the filename in `classifyWorkflowStage` case-insensitively and unit-test `.github/workflows/*.yml` and bare filenames. |
| **Breaking existing callers of `nextRequirementStatus`** | Type errors or altered behavior in unexamined call sites. | Edit `src/lib/status.ts` additively, keep `nextRequirementStatus` backward-compatible, and verify every caller via `npx tsc --noEmit` and grep across `src/`. |
| **Missed state-transition caller** across webhook, callback, and sync | One route could still transition `IN_REVIEW` or `DEPLOYED` to `"FAILED"`. | Audit all callers of `nextRequirementStatus` / `updateRequirementStatus` across `src/lib/webhook.ts`, `src/app/api/callbacks/workflow/route.ts`, and `src/app/api/requirements/[id]/sync/route.ts`. |
| **Non-monotonic regression from late out-of-order webhooks** | A late `CODING` or `IN_REVIEW` event overwriting `DEPLOYING` / `DEPLOYED` / `READY_FOR_LOCAL`. | Enforce `stageRankMap[candidate] > stageRankMap[current]` for all non-`"FAILED"` candidates (with `"FAILED"` at `-1` for recovery) and cover out-of-order cases in unit tests. |
| **Tie-breaking in latest-run-per-stage selection** | Two runs in the same stage with identical timestamps could pick the wrong winner. | Compare deterministically by `created_at` (epoch ms), falling back to `run_number` and `id`. |

### Rollback Strategy
1. **Git revert** – Because there are no database schema changes or migrations, reverting the commit(s) touching `src/lib/status.ts`, `src/lib/status.test.ts`, `src/lib/webhook.ts`, `src/app/api/callbacks/workflow/route.ts`, and `src/app/api/requirements/[id]/sync/route.ts` via `git revert <sha>` restores prior behavior immediately with zero downtime.
2. **Pre-merge validation** – Verify `git status` / `git diff --name-only` contains zero changes to protected paths before merging.

---

**Optional DAG Manifest** (for parallel execution after the shared state machine is implemented):

```json plan-manifest
{
  "tasks": [
    {
      "id": "task-status",
      "title": "Add stage-aware monotonic state machine in status.ts",
      "type": "general",
      "description": "Edit src/lib/status.ts additively to add classifyWorkflowStage, stageRankMap, workflowStageRankMap, transitionRequirementStatus, and selectLatestRunPerStage; add unit tests in src/lib/status.test.ts.",
      "depends_on": [],
      "owned_paths": ["src/lib/status.ts", "src/lib/status.test.ts"]
    },
    {
      "id": "task-webhook",
      "title": "Wire webhook.ts to stage-aware state machine and plan/ filtering",
      "type": "api",
      "description": "Update src/lib/webhook.ts to filter plan/ branches to planner workflows only, keep review failures on reviewRuns only, and pass workflow stage into the centralized transition helper.",
      "depends_on": ["task-status"],
      "owned_paths": ["src/lib/webhook.ts"]
    },
    {
      "id": "task-callback",
      "title": "Wire workflow callback route to stage-aware state machine",
      "type": "api",
      "description": "Update src/app/api/callbacks/workflow/route.ts so review-stage failures record on reviewRuns only, keep candidateStatus IN_REVIEW, and pass stage into the shared transition helper.",
      "depends_on": ["task-status"],
      "owned_paths": ["src/app/api/callbacks/workflow/route.ts"]
    },
    {
      "id": "task-sync",
      "title": "Update sync route to evaluate latest run per stage",
      "type": "api",
      "description": "Update src/app/api/requirements/[id]/sync/route.ts using the verified run path field to classify runs, evaluate only the single latest run per stage, never set FAILED on review failures, and enforce monotonic stage-scoped guards.",
      "depends_on": ["task-status"],
      "owned_paths": ["src/app/api/requirements/[id]/sync/route.ts"]
    }
  ]
}
```
