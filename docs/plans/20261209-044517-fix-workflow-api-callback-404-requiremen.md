---
plan_id: 20261209-044517-fix-workflow-api-callback-404-requiremen
status: draft
created_at: 2026-12-09T04:45:17Z
---

# Draft Plan: 20261209-044517-fix-workflow-api-callback-404-requiremen

> **Human Review Required:** Merging this Pull Request to the default branch marks this exact file and commit SHA as approved for implementation.

## 1. Clarifying Questions and Assumptions

### Clarifying Questions
- A `/fix` run is an `issue_comment` on an open PR. `github.event` does not contain a requirement UUID, and `buildDispatchInputs` in `src/lib/requirement-workflow.ts` does not send one. When `REQUIREMENT_ID` is blank, should the callback still return 200 by sending the requirement slug recovered from the head branch, or keep returning 404 until some caller supplies a UUID? *(Recommended default: return 200 without a UUID. Add an optional `requirement_id` input that is forwarded only when it is a UUID, and when it is blank omit `requirementId` and send the corrected slug so the existing owner/repo/slug lookup matches `requirements.slug`.)*
- ADR 0002 forbids autonomous edits under `.github/workflows/**`. The engine invocation that omits `REQUIREMENT_ID` lives in `reusable-code-fix.yml`, not in the thin caller `code-fix.yml`. Should this PR edit that protected workflow? *(Recommended default: yes, and only there — add an optional string input `requirement_id` with default `""`, and set step env `REQUIREMENT_ID` from that input on the existing `factory-engine fix-pr` step. Do not change permissions, timeout, checkout layout, secrets, or any other workflow. Do not edit `src/db/schema.ts`, `src/proxy.ts`, or the root `.agent-factory.yml`.)*

### Assumptions
- `factory-engine fix-pr` already reads a requirement id through `_optional_id(args.requirement_id, "REQUIREMENT_ID")` in `engine/factory_engine/cli.py` and `run_code_fix(..., requirement_id=...)` already places it on `CallbackPayload.requirementId` in `_send_fix_callback`. This change does not add a new CLI flag.
- `POST /api/callbacks/workflow` already prefers `requirementId` (Zod `z.string().uuid().optional()`) and otherwise looks up `projects` by `repoOwner` + `repoName`, then `requirements` by `projectId` + `slug` (`requirements_project_slug_idx`), newest `createdAt` first. No route or schema change is required for a corrected slug or a valid UUID to return 200.
- Fix callbacks stay `stage: "coding"`. The route's `stage` enum has no `"fix"` value. `status: "RUNNING"` and `"NEEDS_HUMAN"` already fall through to candidate `CODING`; `"FAILED"` stays candidate `FAILED`. `requirements.status` continues to go through `nextRequirementStatus` / `callbackStageToWorkflowStage`.
- Slug recovery is a new pure helper in `engine/factory_engine/stages/code_fix.py`. Do not change `extract_slug_from_plan_id` in `planner_revise.py`; `trigger-coder` and `revise` keep their current plan-id parsing.
- Callback HTTP behavior stays in `post_workflow_callback` (`httpx.Timeout`, default 15s, Bearer `ORCHESTRATOR_CALLBACK_SECRET`, skip when URL or secret is unset). A callback HTTP failure remains a warning and does not fail the fix job.
- Tests stay offline in `engine/tests/test_code_fix.py` using the existing `respx` + `tmp_path` + `MagicMock` GitHub client style. No new package.
- Bootstrap templates and target-repo callers that omit `requirement_id` keep working because the new workflow input defaults to `""`. Do not modify `src/lib/bootstrap-templates.ts` in this PR.

## 2. Scope and Non-Goals

- **In Scope:**
  1. **D1 — Forward `REQUIREMENT_ID`.** In `.github/workflows/reusable-code-fix.yml` only, add optional `workflow_call` input `requirement_id` (`type: string`, `required: false`, `default: ""`) and set `REQUIREMENT_ID: ${{ inputs.requirement_id }}` on the existing "Dispatch Cursor fix agent via factory-engine" step `env:` block. Do not interpolate it inside `run:`.
  2. **D2 — Correct the callback slug.** In `run_code_fix`, stop using `extract_slug_from_plan_id(head_ref.split("/", 1)[-1])` alone. A branch `cursor/implement-20261204-041547-os-01-webhook-bootstrap-audit-ab12` must produce slug `os-01-webhook-bootstrap-audit`, not the 40-character truncation `implement-20261204-041547-os-01-webhook-`. The existing case `feat/20261128-120000-add-auth` must still produce `add-auth`.
  3. **D3 — Put a UUID on the callback only when it is a UUID.** `_send_fix_callback` must set `requirementId` when the value parses as a UUID and omit the field otherwise (blank or non-UUID), so Zod does not answer 400.
  4. **D4 — Job status once the requirement matches.** No new status writer. After lookup succeeds, the existing route upserts `codingTasks` on `(requirementId, featureSlug)` with `status` equal to the callback `status`, then sets `requirements.status` through `nextRequirementStatus`. The corrected slug must equal the requirement slug so the upsert hits the coding task `trigger-coder` already created, instead of inserting a second row.
  5. **D5 — Offline tests** in `engine/tests/test_code_fix.py` covering the branch shapes, UUID forwarding, and omission of a non-UUID.
- **Non-Goals:**
  - Editing `src/app/api/callbacks/workflow/route.ts`, `src/lib/status.ts`, `src/lib/webhook.ts`, `src/proxy.ts`, `src/db/schema.ts`, or `.agent-factory.yml`.
  - Editing `.github/workflows/code-fix.yml` (the `issue_comment` caller). It does not run `factory-engine`. It keeps calling `reusable-code-fix.yml@main` with the current `with:` keys. It has no UUID to pass.
  - Changing bootstrap `CODE_FIX_YML`, planner, revise, trigger-coder, or review workflows.
  - Parsing `/fix` comment text or the PR body for a UUID.
  - Adding a `"fix"` stage, a new requirement status, a coding-task monotonic guard, or a database migration.
  - Making `requirement_id`, `ORCHESTRATOR_CALLBACK_SECRET`, or `CURSOR_API_KEY` required.
  - Logging secrets, the callback bearer token, or the raw requirement-id value.

## 3. Acceptance Criteria

1. **UUID forwarded.** Given reusable `code-fix` is called with `requirement_id: "11111111-1111-4111-8111-111111111111"`, the `factory-engine fix-pr` process environment contains `REQUIREMENT_ID` set from that input via step `env:`, and the JSON posted to `/api/callbacks/workflow` includes `requirementId` with that exact value and `stage` equal to `"coding"`.
2. **Blank id stays off the body.** Given `REQUIREMENT_ID` is unset or `""`, the posted JSON has no `requirementId` key. Given `REQUIREMENT_ID` is `not-a-uuid`, the posted JSON also has no `requirementId` key, and the fix job still completes its existing dispatch path.
3. **Cursor implement slug.** Given `head_ref` is `cursor/implement-20261204-041547-os-01-webhook-bootstrap-audit-ab12`, the callback `slug` is `os-01-webhook-bootstrap-audit` (length ≤ 40, matches `SLUG_REGEX` in `src/lib/status.ts`). It is not `implement-20261204-041547-os-01-webhook-`.
4. **Existing timestamped feature branch.** Given `head_ref` is `feat/20261128-120000-add-auth`, the callback `slug` remains `add-auth` (preserves the assertion already in `engine/tests/test_code_fix.py`).
5. **Callback 200 on slug match.** Given a stored requirement whose `slug` is `os-01-webhook-bootstrap-audit` for the callback's `repoOwner`/`repoName`, a `/fix` callback with that slug and no `requirementId` takes the existing slug branch in `POST` and responds `200` with `{ ok: true, requirementId: <that row's id>, status: <nextRequirementStatus result> }`. It does not respond `404` `{ error: "Requirement not found" }`.
6. **Callback 200 on id match.** Given `requirementId` is that row's UUID, the route loads `requirements.id` and returns `200` even if `slug` would not match. An unknown UUID still returns `404` with the same error string.
7. **Job row updated, not duplicated.** The `codingTasks` upsert uses `featureSlug: data.slug` and `onConflictDoUpdate` on `coding_tasks_req_feature_idx` `(requirementId, featureSlug)`. For callback `status: "RUNNING"`, that row's `status` becomes `"RUNNING"`. `requirements.status` becomes `nextRequirementStatus(current, "CODING", { stage: "coder" })`. For callback `status: "FAILED"`, the task status becomes `"FAILED"` and the requirement candidate is `"FAILED"`, still passed through `nextRequirementStatus` (so `BACKLOG` is not moved to `FAILED`, and `DEPLOYED` / `READY_FOR_LOCAL` are not regressed when the stage-aware helper refuses the move).
8. **Auth and validation unchanged.** Missing `ORCHESTRATOR_CALLBACK_SECRET` still returns `500`. A bearer token that fails `safeEqual` still returns `401` `{ error: "Unauthorized" }` before JSON parse and before any database read. Invalid JSON still returns `400`. A non-UUID `requirementId` that somehow arrives still returns `400` `{ error: "Validation failed" }`.
9. **Workflow contract.** Existing inputs `pr_number`, `comment_body`, `cursor_model`, and `factory_ref` keep their names and required flags. `requirement_id` is optional. `secrets.CURSOR_API_KEY` and `secrets.ORCHESTRATOR_CALLBACK_SECRET` stay `required: false`. The `run:` script remains only the `uv run --project ../factory/engine factory-engine fix-pr ...` invocation. `plan/*` heads, non-OPEN PRs, and fork heads still exit 0 before the engine step.
10. **Engine tests.** `cd engine && uv run ruff check . && uv run pytest -v` passes with no live network.

## 4. Proposed Implementation Steps

Protected paths: this PR may edit `.github/workflows/reusable-code-fix.yml` only for D1, as the explicit ADR 0002 exception in Clarifying Question 2. Do not edit any other file under `.github/workflows/**`, and do not edit `src/db/schema.ts`, `src/proxy.ts`, or `.agent-factory.yml`.

Preserved invariants:
- Callback auth order stays: secret configured → `safeEqual` on the bearer token → JSON parse → Zod → database.
- Lookup order stays: UUID when `requirementId` is present, otherwise `projects.repoOwner` + `projects.repoName`, then `requirements.projectId` + `requirements.slug`.
- `requirements.status` is written only by the existing `nextRequirementStatus(currentReqStatus, candidateStatus, { stage: workflowStage })` call.
- `codingTasks` writes stay `.onConflictDoUpdate` on `[codingTasks.requirementId, codingTasks.featureSlug]` with `requirementId` and `featureSlug` always set.
- Fix callbacks remain `stage: "coding"`. Response `200` body stays `{ ok: true, requirementId, status }`.
- Engine callback failures stay non-fatal. `factory_dir` stays read-only. No file writes are added under `target_dir`.

Negative / out-of-order cases:
- Stale or duplicate `/fix` callbacks upsert the same coding task when the slug is stable. They must not `insert` a second row and must not throw `23505`.
- `RUNNING` after the requirement is already `IN_REVIEW`, `DEPLOYING`, `DEPLOYED`, or `READY_FOR_LOCAL` must not move `requirements.status` backwards. The coding-task `status` column continues to be overwritten with the callback `status` (existing route behavior; do not add a new guard).
- `FAILED` from this callback must not move `BACKLOG` to `FAILED` and must not leave `DEPLOYED` or `READY_FOR_LOCAL` when `transitionRequirementStatus` refuses it.
- Unknown UUID → `404`. Slug that matches neither `requirements.slug` nor a UUID → `404`. Non-UUID `requirementId` on the wire → `400`. Wrong bearer → `401`. Unconfigured secret → `500`.
- `plan/*` head refs never reach `fix-pr` (existing early exit in `reusable-code-fix.yml`).
- Empty `head_ref` is already rejected by the CLI before `run_code_fix`. The helper's `pr-<number>` fallback is for a direct `run_code_fix` call with a blank ref only.

| Step | File | Change | Trace | Test |
|---|---|---|---|---|
| 1 | `engine/factory_engine/stages/code_fix.py` | Add `slug_from_fix_head_ref(head_ref: str, pr_number: int) -> str` and call it from `run_code_fix` instead of the current `raw_tail` / `extract_slug_from_plan_id` pair. Keep `extract_slug_from_plan_id` imported only if something else in this module still needs it; otherwise drop the unused import. Algorithm: take the segment after the first `/` when the first segment is `cursor`, `feat`, `feature`, or `fix`; if that tail starts with `implement-`, remove that prefix; if the remainder matches `^\d{8}-\d{6}-(.+)$`, keep the captured group (same rule as `extract_slug_from_plan_id`); if either `implement-` or the timestamp was stripped, also remove one trailing `-[a-f0-9]{4,8}`; then truncate to 40 characters. If the ref is empty, return `pr-<pr_number>` truncated to 40. Do not strip a trailing hex when neither prefix was present, so a plain `feature/my-slug-ab12` stays `my-slug-ab12`. | D2, D4, AC3, AC4, AC7 | `test_fix_slug_from_cursor_implement_branch`, `test_fix_slug_from_feat_timestamp_unchanged` |
| 2 | `engine/factory_engine/stages/code_fix.py` | In `_send_fix_callback`, set `requirementId` only when `requirement_id` is non-blank and `uuid.UUID(requirement_id)` succeeds. Otherwise pass `None` so `model_dump(exclude_none=True)` omits the key. On failure, do not log the raw value. Leave `stage="coding"`, `slug=slug[:40]`, and the existing non-fatal `except` around `post_workflow_callback`. `run_code_fix` must pass the same `requirement_id` it already passes on the `RUNNING`, `FAILED`, and `NEEDS_HUMAN` callback paths. | D3, AC1, AC2, AC6 | `test_fix_callback_includes_requirement_uuid`, `test_fix_callback_omits_blank_and_non_uuid` |
| 3 | `.github/workflows/reusable-code-fix.yml` | Under `on.workflow_call.inputs`, add `requirement_id` after `factory_ref`, copying the description style of `reusable-trigger-coder.yml` (`"Optional orchestrator requirement UUID"`, `required: false`, `type: string`, `default: ""`). On the dispatch step `env:` map, add `REQUIREMENT_ID: ${{ inputs.requirement_id }}` next to the existing `HEAD_REF` / `COMMENT_BODY` entries. Do not mention `REQUIREMENT_ID` inside `run:`. Do not print `ORCHESTRATOR_CALLBACK_SECRET`. Leave `timeout-minutes: 10`, permissions, sparse-checkout, and `cache-dependency-glob: "factory/engine/pyproject.toml"` as they are. | D1, AC1, AC9 | Workflow YAML parse; engine test proves the process env contract via `run_code_fix(requirement_id=...)` because the YAML cannot be executed offline |
| 4 | `engine/tests/test_code_fix.py` | Add offline tests. Do not delete the existing `feat/20261128-120000-add-auth` → `add-auth` assertion. New cases call `slug_from_fix_head_ref` and/or `run_code_fix` with `respx` mocking the callback URL: (a) `cursor/implement-20261204-041547-os-01-webhook-bootstrap-audit-ab12` → slug `os-01-webhook-bootstrap-audit` and that slug on the posted JSON; (b) `feat/20261128-120000-add-auth` → `add-auth`; (c) `requirement_id="11111111-1111-4111-8111-111111111111"` → JSON `requirementId` equals that string; (d) `requirement_id=None` and `requirement_id="not-a-uuid"` → posted JSON has no `requirementId`; (e) `feature/my-slug-ab12` → `my-slug-ab12` (hex not stripped). Keep HTTP mocked. Do not call `api.cursor.com` or GitHub for real. | D5, AC2, AC3, AC4, AC10 | The tests named above |

Do not change `src/app/api/callbacks/workflow/route.ts`. AC5–AC8 are the route's current behavior once the payload slug or UUID matches. Confirm that behavior by reading the route while implementing; do not re-implement it.

`code_fix.py` exports that must keep working: `run_code_fix`, `CodeFixResult`, `CodeFixError`, `TriggerSource`, and the prompt/comment helpers already imported by tests. `slug_from_fix_head_ref` is a new export used by tests.

## 5. Verification, Risks & Rollback

- **Verification:**
  - `cd engine && uv run ruff check . && uv run pytest -v`
  - `python3 -c 'import glob, yaml; [yaml.safe_load(open(f)) for f in glob.glob(".github/workflows/*.yml")]'`
  - If `actionlint` is installed: `actionlint .github/workflows/reusable-code-fix.yml`
  - Do not run `npm run lint`, `npx tsc --noEmit`, or `npm run build` unless a file under `src/` is touched. This plan does not touch `src/`.
- **Risks & Mitigations:**
  - **Auth:** The callback route stays fail-closed on `ORCHESTRATOR_CALLBACK_SECRET` and `safeEqual`. The workflow must not echo the secret or `REQUIREMENT_ID`. A non-UUID must be omitted so the route does not 400.
  - **Authorization / workflow contract:** New input is optional with default `""`. Callers pinned to `reusable-code-fix.yml@main` that do not pass `requirement_id` still validate. Do not set `required: true` on `CURSOR_API_KEY`, `ORCHESTRATOR_CALLBACK_SECRET`, or `requirement_id`.
  - **Shell injection:** `inputs.requirement_id` is bound only through step `env:`. The `run:` block is unchanged and does not expand `${{ inputs.requirement_id }}`.
  - **Schema / migration:** No Drizzle change, no `drizzle-kit push`, no new column. Rollback does not touch Neon.
  - **Backward compatibility:** `extract_slug_from_plan_id` is unchanged, so planner and coder slugs stay the same. Hex stripping runs only after `implement-` or a timestamp was removed, so ordinary feature slugs that end in hex are unchanged. The 40-character cap still matches the route's slug and `slug[:40]` in `_send_fix_callback`.
  - **Wrong job row:** If the slug stayed `implement-20261204-041547-os-01-webhook-` while a UUID lookup succeeded, `onConflictDoUpdate` would insert a second `codingTasks` row. D2 and D4 require the recovered slug to be the requirement slug whenever the head ref has the `implement-` + timestamp shape, including when a UUID is also present.
  - **Timeouts:** Leave `post_workflow_callback` at 15s and the job at `timeout-minutes: 10`. No new HTTP retry loop.
  - **External callback:** Unset `FACTORY_CALLBACK_URL` and `ORCHESTRATOR_URL` still skip the callback (`None`) for standalone repos. That path does not become a hard failure.
  - **ADR 0002:** The workflow edit is limited to the one optional input and one env line. Any larger workflow diff is out of scope.
- **Rollback:** Revert the merge commit. There is no migration and no required workflow input, so in-flight callers keep parsing. The next `/fix` run uses whatever `reusable-code-fix.yml@main` points at after the revert. Already-written `codingTasks.status` values stay as they were; reverting code does not rewrite them.

```json plan-manifest
{
  "plan_id": "20261209-044517-fix-workflow-api-callback-404-requiremen",
  "slug": "fix-workflow-api-callback-404-requiremen",
  "tasks": [
    {
      "id": "task-fix-callback-requirement-match",
      "title": "Forward REQUIREMENT_ID and correct the /fix callback slug",
      "type": "engine",
      "description": "Add optional requirement_id on reusable-code-fix.yml and map it to REQUIREMENT_ID env. Derive the requirement slug from cursor/implement-<timestamp>-<slug> branches in code_fix.py, omit non-UUID requirement ids, and cover the payload with offline tests. Do not change the callback route, schema, proxy, or other workflows.",
      "depends_on": [],
      "owned_paths": [
        ".github/workflows/reusable-code-fix.yml",
        "engine/factory_engine/stages/code_fix.py",
        "engine/tests/test_code_fix.py"
      ],
      "skills": ["fullstack-next"],
      "acceptance_criteria": [
        "A UUID requirement_id input is posted as requirementId on stage coding",
        "A blank or non-UUID REQUIREMENT_ID is omitted from the callback JSON",
        "cursor/implement-20261204-041547-os-01-webhook-bootstrap-audit-ab12 yields slug os-01-webhook-bootstrap-audit",
        "feat/20261128-120000-add-auth still yields slug add-auth",
        "cd engine && uv run ruff check . && uv run pytest -v passes offline"
      ]
    }
  ]
}
```
