---
plan_id: 20261202-064033-centralize-requirement-state-machine
status: draft
created_at: 2026-12-02T06:40:33Z
model: openai/gpt-oss-120b
route_name: groq-oss
workflow_run_url: https://github.com/ankul01/agent-factory/actions/runs/46826472164
requirement: "Title: Centralize Requirement State Machine & Prevent False FAILED Transitions\n\nGoal:\nEliminate false `FAILED` requirement statuses and stale-history `Sync` regressions by centralizing all requirement status transitions into a single, stage-aware state machine in `src/lib/status.ts` and wiring `webhook.ts`, `callbacks/workflow/route.ts`, and `sync/route.ts` to use it.\n\nSpecifically:\n1. Non-terminal PR checks (`pr-review.yml`, `ci.yml`, or any workflow matching `review`) must NEVER flip `requirements.status` to `\"FAILED\"`\u2014they should record failure details on `reviewRuns` only and keep `requirements.status` in `\"IN_REVIEW\"` (and never regress `\"DEPLOYING\"`, `\"DEPLOYED\"`, or `\"READY_FOR_LOCAL\"`).\n2. Reconciling workflow history in `Sync` must only evaluate the **latest run per workflow stage** so an older failed run in the 30-run history cannot overwrite a newer passing run, fix commit, or merged PR back to `\"FAILED\"`.\n3. Workflows on `plan/` branches must be filtered by classified stage so unrelated failing checks do not mark `planRuns` or `requirements` as `\"FAILED\"`.\n\nConstraints:\n- Do NOT modify protected paths (`src/db/schema.ts`, `src/proxy.ts`, `.github/workflows/**`, `.agent-factory.yml`).\n- No database schema changes.\n- Use `node:test` and `node:assert/strict` for all new unit tests (matching existing test files in `src/lib/`).\n- Keep all existing routes, auth checks, and non-state-transition behavior intact.\n\nDeliverables:\n1. Centralized Stage-Aware State Machine (`src/lib/status.ts`):\n   - Define explicit monotonic lifecycle stage ranks:\n     - `QUEUED`: 0\n     - `PLANNING`: 1\n     - `AWAITING_PLAN_APPROVAL`: 2\n     - `CODING`: 3\n     - `IN_REVIEW`: 4\n     - `DEPLOYING`: 5\n     - `DEPLOYED`: 6\n     - `READY_FOR_LOCAL`: 6\n   - Add a pure classifier `classifyWorkflowStage(workflowPath: string)` returning `\"planner\" | \"coder\" | \"review\" | \"deploy\" | \"ignored\"`:\n     - `\"planner\"`: matches `planner.yml`, `planner-revise.yml`, or `plan` workflow paths.\n     - `\"coder\"`: matches `trigger-coder.yml` or `coder` workflow paths.\n     - `\"review\"`: matches `pr-review.yml`, `ci.yml`, or `review` workflow paths.\n     - `\"deploy\"`: matches `deploy.yml` or `deploy` workflow paths.\n     - `\"ignored\"`: any other unrecognized workflow.\n   - Update `nextRequirementStatus(current, candidate, options?)` (preserving backward compatibility or adding a dedicated `transitionRequirementStatus` helper) to enforce:\n     - **Non-terminal review rule:** Failures from the `\"review\"` stage never transition `requirements.status` to `\"FAILED\"`; they keep `\"IN_REVIEW\"` when at rank <= 4 and never regress rank >= 5 (`DEPLOYING`, `DEPLOYED`, `READY_FOR_LOCAL`).\n     - **Stage-scoped failure guard:** Terminal failures (`\"planner\"` rank 2, `\"coder\"` rank 3, `\"deploy\"` rank 5) only transition `requirements.status` to `\"FAILED\"` if the requirement's current rank is `<= eventStageRank` (a stale failure from an earlier stage can never regress a requirement that has already progressed further).\n     - **Clean recovery:** Newer active/success events (`PLANNING` on retry, `CODING`, `IN_REVIEW` on PR open/sync, `DEPLOYING` / `READY_FOR_LOCAL` on PR merge, `DEPLOYED` on production deploy) cleanly transition out of `\"FAILED\"`.\n\n2. GitHub `workflow_run` Webhook (`src/lib/webhook.ts`):\n   - Use `classifyWorkflowStage(workflowPath)` on both feature branches and `plan/` branches.\n   - On `plan/` branches, only allow `\"planner\"` stage workflows to update `planRuns` / `requirements` (ignore unrelated workflows).\n   - On `\"review\"` stage failures (Priority b and Priority c), update `reviewRuns` only\u2014keep `requirements.status` in `\"IN_REVIEW\"` (or its higher current stage) instead of setting `\"FAILED\"`.\n   - Pass the event's stage rank when calling `updateRequirementStatus` so stale failures cannot regress later stages.\n\n3. Workflow Callback Route (`src/app/api/callbacks/workflow/route.ts`):\n   - For `stage === \"review\"`, keep `candidateStatus = \"IN_REVIEW\"` even when `data.status === \"FAILED\"` or `data.testStatus === \"FAILED\"` (record test failure on `reviewRuns` only).\n   - Pass stage rank into the shared state-transition helper.\n\n4. Manual Sync Route (`src/app/api/requirements/[id]/sync/route.ts`):\n   - In Section 3 (`workflowRuns` reconciliation), classify each run with `classifyWorkflowStage`, group by stage, and **only evaluate the single latest run per stage** (by `created_at` / `run_number` / `id`) rather than iterating all 30 historical runs and letting older failures overwrite newer state.\n   - Never call `advance(\"FAILED\", ...)` for `\"review\"` stage failures; only update `reviewRuns`.\n   - Enforce the stage-scoped failure guard so a failed `planner` or `coder` run cannot regress a requirement that is already in `IN_REVIEW`, `DEPLOYING`, `DEPLOYED`, or `READY_FOR_LOCAL`.\n\n5. Regression Unit Tests (`src/lib/status.test.ts` or existing status test file):\n   - `classifyWorkflowStage` correctly classifies `planner.yml`, `planner-revise.yml`, `trigger-coder.yml`, `pr-review.yml`, `ci.yml`, `deploy.yml`, and unknown workflows.\n   - `pr-review` / `ci` failure keeps `requirements.status` in `IN_REVIEW` (never `FAILED`) and never regresses `DEPLOYING` / `DEPLOYED` / `READY_FOR_LOCAL`.\n   - Stale `planner` failure (rank 2) or `coder` failure (rank 3) cannot regress `IN_REVIEW` (4), `DEPLOYING` (5), `DEPLOYED` (6), or `READY_FOR_LOCAL` (6) back to `FAILED`.\n   - Recovery from `FAILED` -> `PLANNING` (retry), `FAILED` -> `IN_REVIEW` (PR sync), and `FAILED` -> `DEPLOYING` (PR merge) succeeds.\n   - Latest-run-per-stage helper test: given an older failed run and a newer passing run for the same stage, only the newer passing run is selected.\n\nAcceptance Criteria:\n- `npm run lint`, `npx tsc --noEmit`, `npm run build`, and `npm test` all pass with 0 errors.\n- A failing `pr-review.yml` or `ci.yml` check leaves the requirement in `IN_REVIEW` (not `FAILED`).\n- Clicking `Sync` never regresses an `IN_REVIEW`, `DEPLOYING`, `DEPLOYED`, or `READY_FOR_LOCAL` requirement back to `FAILED` due to an older failed workflow run."
---

# Draft Plan: 20261202-064033-centralize-requirement-state-machine

> **Human Review Required:** Merging this Pull Request to the default branch marks this exact file and commit SHA as approved for implementation.

## 1. Clarifying Questions and Assumptions  

### Clarifying Questions  
- **What exact status string should be used for the “READY_FOR_LOCAL” stage?** *(Recommended default: use the literal `"READY_FOR_LOCAL"` as defined in the existing enum.)*  
- **When a “review”‑stage run finishes with `conclusion: "cancelled"` (or any non‑failed, non‑success state), should the requirement status stay unchanged, or be forced to `"IN_REVIEW"`?** *(Recommended default: leave the status unchanged – only explicit `"FAILED"` outcomes are guarded.)*  
- **Should the state‑machine treat a `"FAILED"` event from a “review” stage that arrives **after** the requirement has already progressed to a higher stage (e.g., `DEPLOYING`) as a no‑op, or should it be logged as an error?** *(Recommended default: no‑op – the transition is ignored but the failure is still recorded in `reviewRuns`.)*  

### Assumptions  
- The project already defines a `RequirementStatus` union (`"QUEUED" | "PLANNING" | … | "FAILED"`). We will extend it only with logic, not new literal values.  
- Existing helper `nextRequirementStatus(current, candidate, options?)` is pure and returns the new status string; we will keep its signature for backward compatibility and add a thin wrapper `transitionRequirementStatus` that injects stage‑rank logic.  
- All route files (`src/lib/webhook.ts`, `src/app/api/callbacks/workflow/route.ts`, `src/app/api/requirements/[id]/sync/route.ts`) already import `nextRequirementStatus`. We will replace those imports with the new wrapper where needed.  
- The codebase uses Tailwind, Zod, and strict TypeScript; no additional runtime dependencies are required.  
- Unit tests run with Node’s built‑in `node:test` and `node:assert/strict`; we will follow the same pattern for new tests.  

---

## 2. Scope and Non‑Goals  

**In Scope**  
1. **`src/lib/status.ts`** – introduce:
   - `StageRank` enum (0‑6) and `stageRankMap`.
   - Pure `classifyWorkflowStage(workflowPath: string): "planner" | "coder" | "review" | "deploy" | "ignored"`.
   - Updated `nextRequirementStatus` (or new `transitionRequirementStatus`) implementing the stage‑aware rules.  
2. **Webhook handling** (`src/lib/webhook.ts`):
   - Apply `classifyWorkflowStage`.
   - Guard “review” failures from mutating `requirements.status`.
   - Pass stage rank to the transition helper.  
3. **Workflow callback route** (`src/app/api/callbacks/workflow/route.ts`):
   - Enforce the same “review” rule and forward stage rank.  
4. **Manual sync route** (`src/app/api/requirements/[id]/sync/route.ts`):
   - Group workflow runs by `classifyWorkflowStage`.
   - For each stage pick the **single most recent run** (by `run_number` or `created_at`).
   - Use the stage‑ranked transition helper; never call `advance("FAILED", …)` for `"review"` failures.  
5. **Unit tests** (`src/lib/status.test.ts`):
   - Classification coverage.
   - Transition matrix covering all rules listed in the requirement.  
6. Lint, type‑check, build, and test validation.  

**Non‑Goals**  
- Modifying any protected path (`src/db/schema.ts`, `.github/workflows/**`, etc.).  
- Changing authentication/authorization middleware.  
- Introducing new database columns or migrations.  
- Refactoring unrelated business logic (e.g., plan generation, coder execution).  

---

## 3. Acceptance Criteria  

1. **Compilation & Lint** – `npm run lint`, `npx tsc --noEmit`, and `npm run build` complete with zero errors.  
2. **Unit Tests** – `npm test` runs all existing tests *plus* the new status tests, all passing.  
3. **Classification** – `classifyWorkflowStage` returns the correct bucket for each of the following inputs:  
   - `planner.yml`, `planner-revise.yml`, any path containing `/plan/` → `"planner"`  
   - `trigger-coder.yml`, any path containing `/coder/` → `"coder"`  
   - `pr-review.yml`, `ci.yml`, any path containing `/review/` → `"review"`  
   - `deploy.yml`, any path containing `/deploy/` → `"deploy"`  
   - Anything else → `"ignored"`  
4. **Non‑terminal Review Rule** – When a `workflow_run` event for a `"review"` stage reports `conclusion: "failure"` (or `"cancelled"`), the requirement’s `status` **remains** `"IN_REVIEW"` (or whatever higher stage it is already in). The failure is recorded only in `reviewRuns`.  
5. **Stage‑Scoped Failure Guard** – A `"FAILED"` event from a stage with rank *R* updates `requirements.status` to `"FAILED"` **only if** the current status rank ≤ *R*. Example: a `planner` (rank 2) failure cannot move a requirement currently in `"IN_REVIEW"` (rank 4) to `"FAILED"`.  
6. **Recovery Paths** – A requirement currently in `"FAILED"` can transition to any later stage when a succeeding run of the appropriate (or higher) stage arrives, e.g.:  
   - `"FAILED"` → `"PLANNING"` on a fresh planner success.  
   - `"FAILED"` → `"IN_REVIEW"` on a review‑stage success.  
   - `"FAILED"` → `"DEPLOYING"` on a deploy‑stage success.  
7. **Sync Route Stability** – Executing `POST /api/requirements/:id/sync` never regresses a requirement that is already at rank ≥ 4 back to `"FAILED"` because the algorithm only evaluates the **latest run per stage**. An older failed run is ignored if a newer successful run of the same stage exists.  
8. **No Side‑Effects** – All existing routes, auth checks, and non‑state‑transition behavior remain unchanged.  

---

## 4. Proposed Implementation Steps  

| Step | File / Module | Action | Key Invariants / Notes |
|------|----------------|--------|------------------------|
| 1 | `src/lib/status.ts` | Create (or replace) file. | - Export `enum StageRank { QUEUED=0, PLANNING=1, … READY_FOR_LOCAL=6 }` <br> - Export `type WorkflowStage = "planner" | "coder" | "review" | "deploy" | "ignored"` <br> - Implement `classifyWorkflowStage(workflowPath: string): WorkflowStage` using case‑insensitive `includes` / RegExp. |
| 2 | `src/lib/status.ts` | Add `stageRankMap: Record<RequirementStatus, number>` mapping each status to its rank (same values as spec). | - `"FAILED"` gets a special rank of `-1` (so any failure can set it). |
| 3 | `src/lib/status.ts` | Add `function transitionRequirementStatus(current: RequirementStatus, candidate: RequirementStatus, stage: WorkflowStage): RequirementStatus` implementing: <br> • If `candidate === "FAILED"` && `stage === "review"` → return `current` (or `"IN_REVIEW"` if current rank ≤ 4). <br> • Else if `candidate === "FAILED"` && `stage !== "review"` → allow transition only when `stageRankMap[current] <= stageRankMapFromStage(stage)`. <br> • Otherwise return `candidate`. | - Preserve backward compatibility by re‑exporting `nextRequirementStatus` as a thin wrapper calling this helper. |
| 4 | `src/lib/webhook.ts` | Import `classifyWorkflowStage` and `transitionRequirementStatus`. <br> - After extracting `workflowPath` from the webhook payload, compute `stage`. <br> - When building the status update payload, call `transitionRequirementStatus(currentStatus, candidateStatus, stage)`. <br> - Ensure `review`‑stage failures only update `reviewRuns`. |
| 5 | `src/app/api/callbacks/workflow/route.ts` | Same pattern as step 4. <br> - For `stage === "review"` force `candidateStatus = "IN_REVIEW"` regardless of `data.status`. |
| 6 | `src/app/api/requirements/[id]/sync/route.ts` | Inside the “reconcile workflow runs” block: <br> - Map each run → `stage = classifyWorkflowStage(run.workflow_path)`. <br> - Group runs by `stage`. <br> - For each group pick the run with the highest `run_number` (or `created_at`). <br> - Feed only those latest runs into the status transition helper. <br> - Skip any `"review"`‑stage run that would produce `"FAILED"` – just push to `reviewRuns`. |
| 7 | `src/lib/status.test.ts` | Add a test suite: <br> - `test('classifyWorkflowStage')` covering all known workflow filenames and an unknown case. <br> - `test('review failures never set FAILED')` – simulate current `"IN_REVIEW"` and candidate `"FAILED"` with stage `"review"` and assert result stays `"IN_REVIEW"`. <br> - `test('stage‑scoped failure guard')` – iterate over each stage rank, ensure a failure cannot regress a higher‑rank status. <br> - `test('recovery from FAILED')` – verify transitions from `"FAILED"` to later stages succeed. <br> - `test('latest‑run‑per‑stage selection')` – construct an array of two runs for same stage (old FAILED, new SUCCESS) and assert only the newer run determines the final status. |
| 8 | `package.json` (if needed) | Add a script alias `test:status` pointing to the new test file (optional). |
| 9 | Run **verification** (see section 5). |
| 10 | Open PR – ensure no changes to protected paths. |

**Protected Paths Reminder** – Do **not** edit any files under:  
- `src/db/schema.ts`  
- `src/proxy.ts`  
- `.github/workflows/**`  
- `.agent-factory.yml`  

If any of the above appear in a diff, abort and flag as a violation.

---

## 5. Verification, Risks & Rollback  

### Verification  
```bash
# 1. Lint & type‑check
npm run lint
npx tsc --noEmit

# 2. Build
npm run build

# 3. Unit tests (including new status tests)
npm test            # runs all node:test suites
# optional focused run
node --test src/lib/status.test.ts
```
All commands must exit with code 0 and produce no warnings.

### Risks & Mitigations  

| Risk | Impact | Mitigation |
|------|--------|------------|
| **Incorrect stage classification** (e.g., a `plan-foo.yml` not caught) | False‑positive `"FAILED"` transitions or missed updates. | Unit‑test every known pattern; use case‑insensitive `includes` and fall back to `"ignored"`; add comment describing the matching logic. |
| **Forgot to update one of the three callers** (webhook, callback, sync) | Inconsistent behavior; some routes may still set `"FAILED"` on review failures. | Search for `nextRequirementStatus(` after the change and verify each import is replaced with the wrapper. Add a lint rule (`no-restricted-imports`) if needed. |
| **Stage rank mismatch** (e.g., `READY_FOR_LOCAL` rank ambiguous) | Guard logic may treat it as lower rank, allowing regressions. | Explicitly map both `"DEPLOYED"` and `"READY_FOR_LOCAL"` to rank 6 in `stageRankMap`. Clarify with question 1 if needed. |
| **Performance impact when grouping runs** | Sync on a heavily used requirement could be slower. | Grouping is O(n) over the (max ~30) runs – negligible. Ensure we use native array methods, no extra DB calls. |
| **Regression of existing tests** | CI failures. | Run full test suite before committing; keep old test files unchanged. |
| **Future workflow addition** (new stage) not covered | New stage may incorrectly be `"ignored"` and not update status. | Document the classifier function clearly; future devs add a new `if` branch. |

### Rollback Strategy  
1. **Git revert** – If any CI check fails after merging, revert the commit(s) that touch the four files (`status.ts`, `webhook.ts`, `workflow/route.ts`, `sync/route.ts`) using `git revert <sha>`.  
2. **Feature flag (optional)** – Wrap the new transition call behind a runtime flag (`process.env.ENABLE_STAGE_MACHINE === "true"`). Deploy with flag off, then enable after verification.  
3. Since no DB schema changes are involved, rolling back the code restores the original state‑machine behavior instantly, with zero downtime.  

---  

**Optional DAG Manifest** (not required but provided for parallel execution):

```json plan-manifest
{
  "tasks": [
    {
      "id": "task-status",
      "title": "Create centralized status machine",
      "type": "general",
      "description": "Add StageRank, classifyWorkflowStage, and transitionRequirementStatus in src/lib/status.ts.",
      "depends_on": [],
      "owned_paths": ["src/lib/status.ts", "src/lib/status.test.ts"]
    },
    {
      "id": "task-webhook",
      "title": "Wire webhook to use new state machine",
      "type": "api",
      "description": "Update src/lib/webhook.ts to classify workflow stage and call transitionRequirementStatus.",
      "depends_on": ["task-status"],
      "owned_paths": ["src/lib/webhook.ts"]
    },
    {
      "id": "task-callback",
      "title": "Update workflow callback route",
      "type": "api",
      "description": "Modify src/app/api/callbacks/workflow/route.ts to respect review‑stage rule.",
      "depends_on": ["task-status"],
      "owned_paths": ["src/app/api/callbacks/workflow/route.ts"]
    },
    {
      "id": "task-sync",
      "title": "Enhance sync route with latest‑run‑per‑stage logic",
      "type": "api",
      "description": "Change src/app/api/requirements/[id]/sync/route.ts to group runs by stage and select the newest.",
      "depends_on": ["task-status"],
      "owned_paths": ["src/app/api/requirements/[id]/sync/route.ts"]
    }
  ]
}
```

This plan isolates each logical change, allowing the CI to run them in parallel after the status module is in place.
