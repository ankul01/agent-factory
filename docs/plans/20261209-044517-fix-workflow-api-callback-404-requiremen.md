---
plan_id: 20261209-044517-fix-workflow-api-callback-404-requiremen
status: draft
created_at: 2026-12-09T04:45:17Z
revised_at: "2026-12-09T05:25:11Z"
---

# Draft Plan: 20261209-044517-fix-workflow-api-callback-404-requiremen

> **Human Review Required:** Merging this Pull Request to the default branch marks this exact file and commit SHA as approved for implementation.

## 1. Clarifying Questions and Assumptions

### Clarifying Questions
- None

### Assumptions
- **Resolved Q1.** When `REQUIREMENT_ID` or `--requirement-id` is blank, whitespace-only, or not a UUID, omit `requirementId` and match the stored requirement through the recovered slug. A manual `/fix` run then returns `200` and upserts the existing `coding_tasks` row. When the value parses as a UUID, emit it as canonical `requirementId`.
- **Resolved Q2.** This autonomous PR does not edit `.github/workflows/reusable-code-fix.yml` or any other path under `.github/workflows/**`. ADR 0002 and `pr_review.py` treat that tree as immutable for autonomous changes. Adding optional `inputs.requirement_id` and step env `REQUIREMENT_ID` is a separate manual follow-up PR.
- `factory-engine fix-pr` already reads a requirement id through `_optional_id(args.requirement_id, "REQUIREMENT_ID")` in `engine/factory_engine/cli.py`, and `run_code_fix(..., requirement_id=...)` already passes that value into `_send_fix_callback`. This change does not add a new CLI flag. Callers that already set `REQUIREMENT_ID` or `--requirement-id` get canonical UUID behavior. Callers that set neither keep posting slug-only callbacks.
- Until the manual workflow follow-up lands, GitHub `/fix` jobs do not set `REQUIREMENT_ID`. Those runs return `200` only when the corrected slug equals `requirements.slug` for the callback's owner and repo.
- `POST /api/callbacks/workflow` already prefers `requirementId` (Zod `z.string().uuid().optional()`) and otherwise looks up `projects` by `repoOwner` + `repoName`, then `requirements` by `projectId` + `slug` (`requirements_project_slug_idx`), newest `createdAt` first. No route or schema change is required for a corrected slug or a canonical UUID to return `200`.
- Fix callbacks stay `stage: "coding"`. The route's `stage` enum has no `"fix"` value. `status: "RUNNING"` and `"NEEDS_HUMAN"` already fall through to candidate `CODING`; `"FAILED"` stays candidate `FAILED`. `requirements.status` continues to go through `nextRequirementStatus` / `callbackStageToWorkflowStage`.
- Slug recovery is a new pure helper in `engine/factory_engine/stages/code_fix.py`. Do not change `extract_slug_from_plan_id` in `planner_revise.py`; `trigger-coder` and `revise` keep their current plan-id parsing.
- Callback HTTP behavior stays in `post_workflow_callback` (`httpx.Timeout`, default 15s, Bearer `ORCHESTRATOR_CALLBACK_SECRET`, skip when URL or secret is unset). A callback HTTP failure remains a warning and does not fail the fix job.
- Tests stay offline in `engine/tests/test_code_fix.py` using the existing `respx` + `tmp_path` + `MagicMock` GitHub client style. No new package.
- Do not modify `src/lib/bootstrap-templates.ts`. This PR does not add a workflow input, so bootstrap templates and target-repo callers stay valid without a template edit.

## 2. Scope and Non-Goals

- **In Scope:**
  1. **D1 — Canonical UUID on the callback.** In `_send_fix_callback`, strip whitespace from `requirement_id`, parse with `uuid.UUID(...)`, and set `requirementId` to `str(parsed)` (lowercase, hyphenated). On blank or `ValueError`, pass `None` so `model_dump(exclude_none=True)` omits the key. Do not log the raw value. This consumes an id the CLI already forwarded. It does not add a workflow input.
  2. **D2 — Correct the callback slug.** In `run_code_fix`, stop using `extract_slug_from_plan_id(head_ref.split("/", 1)[-1])` alone. A branch `cursor/implement-20261204-041547-os-01-webhook-bootstrap-audit-ab12` must produce slug `os-01-webhook-bootstrap-audit`, not the 40-character truncation `implement-20261204-041547-os-01-webhook-`. The existing case `feat/20261128-120000-add-auth` must still produce `add-auth`.
  3. **D3 — Job status once the requirement matches.** No new status writer. After lookup succeeds, the existing route upserts `codingTasks` on `(requirementId, featureSlug)` with `status` equal to the callback `status`, then sets `requirements.status` through `nextRequirementStatus`. The corrected slug must equal the requirement slug so the upsert hits the coding task `trigger-coder` already created, instead of inserting a second row.
  4. **D4 — Offline tests** in `engine/tests/test_code_fix.py` covering branch shapes, UUID canonicalization, omission of a blank or invalid id, and forwarding on `RUNNING`, `FAILED`, and `NEEDS_HUMAN`.
- **Non-Goals:**
  - Editing `.github/workflows/**`, including `.github/workflows/reusable-code-fix.yml` and `.github/workflows/code-fix.yml`. **Manual follow-up (not this PR):** a human-authored change may add optional `workflow_call` input `requirement_id` (`type: string`, `required: false`, `default: ""`, description in the style of `reusable-trigger-coder.yml`: `"Optional orchestrator requirement UUID"`) and set `REQUIREMENT_ID: ${{ inputs.requirement_id }}` on the existing "Dispatch Cursor fix agent via factory-engine" step `env:` only. That follow-up must not interpolate the input inside `run:`, must not print `ORCHESTRATOR_CALLBACK_SECRET` or `REQUIREMENT_ID`, and must not change permissions, `timeout-minutes`, checkout layout, secrets, `cache-dependency-glob`, or any other workflow. `code-fix.yml` still has no UUID to pass and keeps its current `with:` keys.
  - Editing `src/app/api/callbacks/workflow/route.ts`, `src/lib/status.ts`, `src/lib/webhook.ts`, `src/proxy.ts`, `src/db/schema.ts`, or `.agent-factory.yml`.
  - Changing bootstrap `CODE_FIX_YML`, planner, revise, trigger-coder, or review workflows.
  - Parsing `/fix` comment text or the PR body for a UUID.
  - Adding a `"fix"` stage, a new requirement status, a coding-task monotonic guard, or a database migration.
  - Making `requirement_id`, `ORCHESTRATOR_CALLBACK_SECRET`, or `CURSOR_API_KEY` required.
  - Logging secrets, the callback bearer token, or the raw requirement-id value.

## 3. Acceptance Criteria

1. **Canonical UUID on every fix callback status.** Given `run_code_fix` is called with `requirement_id` equal to `11111111-1111-4111-8111-111111111111`, `11111111-1111-4111-8111-111111111111`.upper(), `11111111111141118111111111111111`, or `  11111111-1111-4111-8111-111111111111  `, each posted JSON body includes `requirementId` equal to `11111111-1111-4111-8111-111111111111` and `stage` equal to `"coding"`. The same canonical id is present on the `RUNNING` dispatch callback, the `FAILED` callback when dispatch raises, and the `NEEDS_HUMAN` callback when `trigger_source="auto"` is already at `max_retries`.
2. **Blank or invalid id stays off the body.** Given `requirement_id` is `None`, `""`, whitespace, or `not-a-uuid`, the posted JSON has no `requirementId` key. The fix job still completes its existing dispatch path. The parse failure does not log the raw value.
3. **Cursor implement slug.** Given `head_ref` is `cursor/implement-20261204-041547-os-01-webhook-bootstrap-audit-ab12`, the callback `slug` is `os-01-webhook-bootstrap-audit` (length ≤ 40, matches `SLUG_REGEX` `/^[a-z0-9](?:[a-z0-9-]{0,38}[a-z0-9])?$/` in `src/lib/status.ts`). It is not `implement-20261204-041547-os-01-webhook-`.
4. **Hex-only suffix stays non-empty.** Given `head_ref` is `cursor/implement-20261204-041547-ab12`, the callback `slug` is `ab12`. It is not `""`.
5. **Truncation does not end in a hyphen.** Given the recovered slug before the length cap is `abcd-` repeated 10 times (50 characters) from head ref `cursor/implement-20261204-041547-abcd-abcd-abcd-abcd-abcd-abcd-abcd-abcd-abcd-abcd-`, the callback `slug` is `abcd-abcd-abcd-abcd-abcd-abcd-abcd-abcd` (39 characters, no trailing `-`, matches `SLUG_REGEX`).
6. **Existing timestamped feature branch.** Given `head_ref` is `feat/20261128-120000-add-auth`, the callback `slug` remains `add-auth` (preserves the assertion already in `engine/tests/test_code_fix.py`). `FEAT/20261128-120000-ADD-AUTH` yields the same slug. `feature/my-slug-ab12` stays `my-slug-ab12` (trailing hex is not stripped).
7. **Callback 200 on slug match.** Given a stored requirement whose `slug` is `os-01-webhook-bootstrap-audit` for the callback's `repoOwner`/`repoName`, a `/fix` callback with that slug and no `requirementId` takes the existing slug branch in `POST` and responds `200` with `{ ok: true, requirementId: <that row's id>, status: <nextRequirementStatus result> }`. It does not respond `404` `{ error: "Requirement not found" }`.
8. **Callback 200 on id match.** Given `requirementId` is that row's canonical UUID, the route loads `requirements.id` and returns `200` even if `slug` would not match. An unknown UUID still returns `404` with the same error string.
9. **Job row updated, not duplicated.** The `codingTasks` upsert uses `featureSlug: data.slug` and `onConflictDoUpdate` on `coding_tasks_req_feature_idx` `(requirementId, featureSlug)`. For callback `status: "RUNNING"`, that row's `status` becomes `"RUNNING"`. `requirements.status` becomes `nextRequirementStatus(current, "CODING", { stage: "coder" })`. For callback `status: "FAILED"`, the task status becomes `"FAILED"` and the requirement candidate is `"FAILED"`, still passed through `nextRequirementStatus` (so `BACKLOG` is not moved to `FAILED`, and `DEPLOYED` / `READY_FOR_LOCAL` are not regressed when the stage-aware helper refuses the move).
10. **Auth and validation unchanged.** Missing `ORCHESTRATOR_CALLBACK_SECRET` still returns `500`. A bearer token that fails `safeEqual` still returns `401` `{ error: "Unauthorized" }` before JSON parse and before any database read. Invalid JSON still returns `400`. A non-UUID `requirementId` that somehow arrives still returns `400` `{ error: "Validation failed" }`.
11. **Protected paths untouched.** The diff does not modify `.github/workflows/**`, `src/db/schema.ts`, `src/proxy.ts`, or the root `.agent-factory.yml`. `owned_paths` are only `engine/factory_engine/stages/code_fix.py` and `engine/tests/test_code_fix.py`. Existing `reusable-code-fix.yml` inputs, secrets, permissions, timeout, and early exits (`plan/*` heads, non-OPEN PRs, fork heads) stay as they are on the base branch.
12. **Engine tests.** `cd engine && uv run ruff check . && uv run pytest -v` passes with no live network.

## 4. Proposed Implementation Steps

Protected paths: this PR edits none of `.github/workflows/**`, `src/db/schema.ts`, `src/proxy.ts`, or the root `.agent-factory.yml`. The `reusable-code-fix.yml` input is the manual follow-up in Non-Goals, not a step below.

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
- `plan/*` head refs never reach `fix-pr` (existing early exit in `reusable-code-fix.yml`, unchanged by this PR).
- Empty `head_ref` is already rejected by the CLI before `run_code_fix`. The helper's `pr-<number>` fallback is for a direct `run_code_fix` call with a blank ref only.
- A trailing-hex strip that would leave an empty string keeps the pre-strip value. `cursor/implement-20261204-041547-ab12` stays `ab12`.
- A 40-character slice that ends in `-` is `rstrip("-")`'d before it is posted, so Zod's stored slug and `SLUG_REGEX` still match.

| Step | File | Change | Trace | Test |
|---|---|---|---|---|
| 1 | `engine/factory_engine/stages/code_fix.py` | Add `slug_from_fix_head_ref(head_ref: str, pr_number: int) -> str` and call it from `run_code_fix` instead of the current `raw_tail` / `extract_slug_from_plan_id` pair. Keep `extract_slug_from_plan_id` imported only if something else in this module still needs it; otherwise drop the unused import. Algorithm: strip whitespace and lowercase; when the first path segment is `cursor`, `feat`, `feature`, or `fix`, drop that one segment; if the remainder starts with `implement-`, remove that prefix once and remember that a marker was stripped; if the remainder matches `^\d{8}-\d{6}-(.+)$`, keep the captured group and remember that a marker was stripped; only when a marker was stripped, remove one trailing `-[a-f0-9]{4,8}`, but if that removal leaves an empty string keep the pre-strip value; then take `[:40].rstrip("-")`. If the result is empty, return `f"pr-{pr_number}"[:40]`. Do not strip a trailing hex when neither `implement-` nor a timestamp was removed, so `feature/my-slug-ab12` stays `my-slug-ab12`. In `_send_fix_callback`, post `slug[:40].rstrip("-")`, and if that is empty post `f"pr-{pr_number}"[:40]`, so a second slice cannot put a trailing `-` on the wire. | D2, D3, AC3, AC4, AC5, AC6, AC9 | `test_fix_slug_from_cursor_implement_branch`, `test_fix_slug_hex_only_suffix_not_empty`, `test_fix_slug_truncation_strips_trailing_hyphen`, `test_fix_slug_from_feat_timestamp_unchanged` |
| 2 | `engine/factory_engine/stages/code_fix.py` | In `_send_fix_callback`, set `requirementId` only after `requirement_id.strip()` parses with `uuid.UUID(...)`. Emit `str(parsed)`. Otherwise pass `None` so `model_dump(exclude_none=True)` omits the key. On `ValueError`, do not log the raw value. Leave `stage="coding"` and the existing non-fatal `except` around `post_workflow_callback`. `run_code_fix` must pass the same `requirement_id` it already passes on the `RUNNING`, `FAILED`, and `NEEDS_HUMAN` callback paths. | D1, AC1, AC2, AC8 | `test_fix_callback_canonicalizes_uuid`, `test_fix_callback_omits_blank_and_non_uuid`, `test_fix_callback_requirement_id_on_running_failed_needs_human` |
| 3 | `engine/tests/test_code_fix.py` | Add offline tests. Do not delete the existing `feat/20261128-120000-add-auth` → `add-auth` assertion. New cases call `slug_from_fix_head_ref` and/or `run_code_fix` with `respx` mocking the callback URL: (a) `cursor/implement-20261204-041547-os-01-webhook-bootstrap-audit-ab12` → slug `os-01-webhook-bootstrap-audit` and that slug on the posted JSON; (b) `feat/20261128-120000-add-auth` and `FEAT/20261128-120000-ADD-AUTH` → `add-auth`; (c) uppercase, unhyphenated, and whitespace-padded forms of `11111111-1111-4111-8111-111111111111` → JSON `requirementId` is the canonical hyphenated lowercase string; (d) `requirement_id=None`, `""`, whitespace, and `"not-a-uuid"` → posted JSON has no `requirementId`; (e) `feature/my-slug-ab12` → `my-slug-ab12`; (f) `cursor/implement-20261204-041547-ab12` → `ab12`, not `""`; (g) the 50-character `abcd-` fixture in AC5 → `abcd-abcd-abcd-abcd-abcd-abcd-abcd-abcd`; (h) the same canonical `requirementId` is posted for `RUNNING` (dispatch succeeds), `FAILED` (dispatch raises), and `NEEDS_HUMAN` (`trigger_source="auto"` already at `max_retries`), and is absent on those three statuses when the id is blank or invalid. Keep HTTP mocked. Do not call `api.cursor.com` or GitHub for real. | D4, AC1, AC2, AC3, AC4, AC5, AC6, AC12 | The tests named above |

Do not change `src/app/api/callbacks/workflow/route.ts`. AC7–AC10 are the route's current behavior once the payload slug or canonical UUID matches. Confirm that behavior by reading the route while implementing; do not re-implement it.

`code_fix.py` exports that must keep working: `run_code_fix`, `CodeFixResult`, `CodeFixError`, `TriggerSource`, and the prompt/comment helpers already imported by tests. `slug_from_fix_head_ref` is a new export used by tests.

## 5. Verification, Risks & Rollback

- **Verification:**
  - `cd engine && uv run ruff check . && uv run pytest -v`
  - Do not run workflow YAML parsing or `actionlint`. This plan does not touch `.github/workflows/**`.
  - Do not run `npm run lint`, `npx tsc --noEmit`, or `npm run build`. This plan does not touch `src/`.
- **Risks & Mitigations:**
  - **Auth:** The callback route stays fail-closed on `ORCHESTRATOR_CALLBACK_SECRET` and `safeEqual`. Do not log the raw requirement id, the bearer token, or secrets. A blank or non-UUID is omitted so the route does not answer `400`. Uppercase, unhyphenated, and padded UUIDs are rewritten to `str(uuid.UUID(...))` before they are posted, so Zod `z.string().uuid()` accepts them.
  - **Workflow contract / ADR 0002:** This PR does not edit a protected path. `reusable-code-fix.yml` stays as on `main`, so callers pinned to `@main` keep validating. Do not set `required: true` on `CURSOR_API_KEY`, `ORCHESTRATOR_CALLBACK_SECRET`, or a new `requirement_id` input. The manual follow-up, if opened later, binds `inputs.requirement_id` only through step `env:` and does not expand it inside `run:`.
  - **Slug match without a UUID:** GitHub `/fix` still omits `REQUIREMENT_ID` until that follow-up. D2 is what makes those callbacks hit `requirements.slug` and the existing coding-task row.
  - **Schema / migration:** No Drizzle change, no `drizzle-kit push`, no new column. Rollback does not touch Neon.
  - **Backward compatibility:** `extract_slug_from_plan_id` is unchanged, so planner and coder slugs stay the same. Hex stripping runs only after `implement-` or a timestamp was removed, and a strip that would leave `""` is discarded, so `cursor/implement-20261204-041547-ab12` stays `ab12` and ordinary feature slugs that end in hex are unchanged. The posted slug is `[:40].rstrip("-")`, which matches `SLUG_REGEX` and the route lookup value.
  - **Wrong job row:** If the slug stayed `implement-20261204-041547-os-01-webhook-` while a UUID lookup succeeded, `onConflictDoUpdate` would insert a second `codingTasks` row. D2 and D3 require the recovered slug to be the requirement slug whenever the head ref has the `implement-` + timestamp shape, including when a UUID is also present.
  - **Timeouts:** Leave `post_workflow_callback` at 15s. No new HTTP retry loop. The fix job timeout is unchanged because the workflow file is not edited.
  - **External callback:** Unset `FACTORY_CALLBACK_URL` and `ORCHESTRATOR_URL` still skip the callback (`None`) for standalone repos. That path does not become a hard failure.
- **Rollback:** Revert the merge commit. There is no migration and no workflow edit, so `reusable-code-fix.yml@main` is unchanged and in-flight callers keep parsing. Already-written `codingTasks.status` values stay as they were; reverting code does not rewrite them.

```json plan-manifest
{
  "plan_id": "20261209-044517-fix-workflow-api-callback-404-requiremen",
  "slug": "fix-workflow-api-callback-404-requiremen",
  "requirement": "The manual /fix workflow callback to POST /api/callbacks/workflow returns 404 Requirement not found because factory-engine fix-pr sends no requirement id and builds the wrong slug from cursor/implement-<timestamp>-<slug> branch names. When REQUIREMENT_ID or --requirement-id parses as a UUID, emit the canonical requirementId; when it is blank or invalid, omit requirementId and send the corrected requirement slug so a /fix callback returns 200 and updates the existing coding-task row. Do not edit .github/workflows/** in this autonomous PR; adding optional inputs.requirement_id and env REQUIREMENT_ID on reusable-code-fix.yml is a separate manual follow-up.",
  "tasks": [
    {
      "id": "task-fix-callback-requirement-match",
      "title": "Canonicalize requirement id and correct the /fix callback slug",
      "type": "engine",
      "description": "Canonicalize a requirement id already supplied via REQUIREMENT_ID or --requirement-id onto the coding callback when it parses as a UUID, and omit requirementId when it is blank or invalid. Derive the requirement slug from cursor/implement-<timestamp>-<slug> branches in code_fix.py, including the empty-hex and 40-character truncation edges, and cover the payload with offline tests. Do not edit .github/workflows/**, the callback route, schema, proxy, or .agent-factory.yml. Adding inputs.requirement_id on reusable-code-fix.yml is a separate manual follow-up.",
      "depends_on": [],
      "owned_paths": [
        "engine/factory_engine/stages/code_fix.py",
        "engine/tests/test_code_fix.py"
      ],
      "skills": ["fullstack-next"],
      "acceptance_criteria": [
        "A UUID supplied via REQUIREMENT_ID or --requirement-id is posted as canonical requirementId on stage coding for RUNNING, FAILED, and NEEDS_HUMAN",
        "Uppercase, unhyphenated, and whitespace-padded UUIDs are canonicalized; a blank or invalid id is omitted from the callback JSON",
        "cursor/implement-20261204-041547-os-01-webhook-bootstrap-audit-ab12 yields slug os-01-webhook-bootstrap-audit",
        "cursor/implement-20261204-041547-ab12 yields slug ab12 and does not collapse to an empty string",
        "A recovered slug longer than 40 characters is truncated with no trailing hyphen",
        "feat/20261128-120000-add-auth still yields slug add-auth",
        "cd engine && uv run ruff check . && uv run pytest -v passes offline"
      ]
    }
  ]
}
```
