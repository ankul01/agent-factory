---
plan_id: 20261208-085751-os-04-agent-analytics-attribution
status: draft
created_at: 2026-12-08T08:57:51Z
revised_at: "2026-12-09T03:13:35Z"
---

# Draft Plan: 20261208-085751-os-04-agent-analytics-attribution

> **Human Review Required:** Merging this Pull Request to the default branch marks this exact file and commit SHA as approved for implementation.

## 1. Clarifying Questions and Assumptions

### Clarifying Questions
- None

### Assumptions
- Admin gating uses `requireAdminSession()` from `src/lib/auth.ts`. `/analytics` and `/api/analytics` stay off `PUBLIC_EXACT_PATHS` in `src/proxy.ts`. Unauthenticated `/api/*` requests already receive `{ "error": "Unauthorized" }` with status `401` from `proxy()` before the route runs; the route still checks the session so a cookie whose subject is not `ADMIN_USERNAME` also gets `401`.
- Requirement health buckets are: `backlog` = `BACKLOG`; `deployed` = `DEPLOYED` and `READY_FOR_LOCAL` (the same pair `DashboardClient` already treats as deployed); `failed` = `FAILED`; `active` = `RECEIVED`, `PLANNING`, `AWAITING_PLAN_APPROVAL`, `PLAN_APPROVED`, `CODING`, `IN_REVIEW`, and `DEPLOYING`; any other status string increments `other` only. `total` is every row in the filter. `pipelineTotal` = `total - backlog`. `completionRate` = `deployed / pipelineTotal` when `pipelineTotal > 0`, else `0`. Backlog rows stay in `total` and in the backlog bucket. They stay out of the completion denominator so queued, unstarted ideas do not lower pipeline completion.
- Coding attribution does not add a column. `classifyCodingProvider` returns `"cursor"` only when `cursorAgentId` is non-blank after trim, or when `cursorTrackingUrl` parses safely (`try/catch` around `new URL(...)`) as an `https:` URL whose hostname is `cursor.com`, `cursor.sh`, or a subdomain of either (hostname equal to those names or ending with `.cursor.com` / `.cursor.sh`, compared case-insensitively). A GitHub pull-request URL, an `http:` URL, a blank value, and a malformed string are `"fallback"`, including when a local coder (`gemini_cli`, `custom_cli`) stored `agent_id=None` and `tracking_url` set to the GitHub PR URL. `fallbackRate` = `fallback / coding total`, or `0` when there are no coding tasks. Successful coding and code-fix callbacks still send `modelUsed` — `CallbackPayload.modelUsed` and the workflow Zod schema already accept it — but the route does not persist it and does not change the coding upsert in `src/app/api/callbacks/workflow/route.ts`. The detail page badge uses the same classifier. Exact strings such as `cursor/composer-2.5` or `gemini_cli` stay on the callback body until a later nullable column exists.
- Review distribution is mutually exclusive, first match wins: `approved` if `verdict === "APPROVED"`; else `changesRequested` if `verdict === "CHANGES_REQUESTED"`; else `failed` if `testStatus === "FAILED"`; else `pending` if `verdict` is `PENDING` or blank; else `other`. An `APPROVED` row with `testStatus === "FAILED"` stays `approved`. `PENDING` stays visible so in-flight reviews are not labeled failures. `avgP0` and `avgP1` use every included review row.
- `GET /api/analytics` without `projectId`, or with an empty value, includes every project. A value that `parseAnalyticsProjectId` accepts filters `requirements.projectId` and child rows that belong to those requirements. Any other value returns `400` with `{ "error": "Invalid projectId" }` and does not query the database. Accepted ids are base-10 integers in `1..2147483647` (PostgreSQL signed 32-bit), with no sign, decimal, exponent, or leading zero. `"2147483648"` and `"99999999999999999999"` are invalid. A well-formed id that matches nothing returns `200` with a zeroed summary, not `404`.
- Request validation goes through `parseAnalyticsProjectId`. A Zod schema may call that helper (`zod` is already a dependency) and must not accept an arbitrarily long digit string on its own. Do not add npm packages.
- Aggregation is a pure function over plain row objects. Database reads stay behind `getDb()` and run only after auth and query validation succeed. Tests import the pure function with `node:test` and `node:assert/strict`, matching `src/lib/backlog-priority.test.ts`. `npm test` is `tsx --test src/lib/*.test.ts`.
- Drizzle reads use `eq`, `desc`, `inArray`, and `.limit()`, the same builders already used in `src/db/index.ts` and `src/app/api/requirements/route.ts`. No raw SQL.
- Recent failure reasons come only from non-blank `failureReason` on rows whose `status === "FAILED"` in `requirements`, `planRuns`, and `codingTasks`. `review_runs` and `deployments` have no `failure_reason` column, so the plan does not invent a reason string for them. Deployment and smoke-test counts are reported separately from the columns that do exist: `deployStatus` and `smokeTestStatus`.
- `SKIPPED` smoke tests stay out of both the passed and failed smoke counts.
- Model strings are trimmed and grouped case-sensitively. Blank `modelUsed` groups as `"unknown"`. No alias map.
- The analytics read is capped at the 2000 most recently updated requirements (`orderBy desc(requirements.updatedAt)`, `limit(2001)`). If more than 2000 match, the response sets `truncated: true` and aggregates only those 2000 plus their plan, coding, review, and deployment rows. Child rows are loaded with `inArray` on the capped requirement ids, then review rows with `inArray` on those coding-task ids. This bounds the serverless read without a schema change.
- Rates use decimal ratios, not percents: `completionRate` and `fallbackRate` rounded to 4 decimal places via `Math.round(n * 10000) / 10000`. `avgP0` and `avgP1` rounded to 2 decimal places. Empty divisors yield `0`. `completionRate` divides by `pipelineTotal`, not by `total`.
- UI styling copies the existing slate-950 header, slate-50 page, white KPI cards, and violet Backlog link from `DashboardClient.tsx` / `BacklogClient.tsx`. Interactive filtering lives in a `"use client"` leaf. No `dangerouslySetInnerHTML`. No chart library.
- The analytics page must not insert a default project. That seed insert lives only in `src/app/backlog/page.tsx`.
- `CoderResult` in `engine/factory_engine/coders/base.py` gains `model: str | None = None` (default `None` so existing constructors stay valid). `CoderRouter.dispatch` in `engine/factory_engine/coders/router.py` copies that call's `effective_model` onto the returned result. Callbacks read `format_coder_model_used(launch.provider, launch.model or router.last_used_model)` so a later wave cannot replace the model captured for an earlier result when `max_parallel > 1`. `format_coder_model_used` is a pure helper next to `CoderResult` and does not read `os.environ`. The legacy `use_router=False` branch of `_dispatch_coder` sets `model` from the `model` argument it already receives. Stage modules keep receiving clients and paths as arguments.
- Engine attribution tests call `run_trigger_coder` and `run_code_fix` with mocked `GitHubClient`, `CoderRouter`, and `respx`, and with `post_workflow_callback` patched. A direct call to `_send_coding_callback` or `_send_fix_callback` does not satisfy those tests.
- `CallbackPayload.model_dump(exclude_none=True)` already drops null fields. Pass `None` rather than `""` when no provider or model is known.

## 2. Scope and Non-Goals

**In Scope:**
1. Pure aggregator `summarizeAnalytics` in `src/lib/analytics.ts` and unit tests in `src/lib/analytics.test.ts` for requirement buckets, completion rate (`deployed / pipelineTotal`), plan/review model counts, coding cursor vs fallback (Cursor agent id or `https` `cursor.com` / `cursor.sh` URL only), review verdict buckets, P0/P1 averages, deployment/smoke counts, and recent failure reasons.
2. Authenticated `GET` `src/app/api/analytics/route.ts` that returns that summary, with optional `?projectId=` limited to PostgreSQL int4 (`1..2147483647`) and a truncation flag.
3. Server page `src/app/analytics/page.tsx` plus client `src/components/AnalyticsClient.tsx`, and an Analytics link in the `DashboardClient` header next to Backlog. The Completion card subtitle shows `deployed/pipelineTotal`.
4. Model/provider badges on the existing Plan, Coding, and Review tables in `src/app/requirements/[id]/page.tsx`, using `modelUsed` where that column exists and `classifyCodingProvider` for coding tasks.
5. `CoderResult.model` populated by `CoderRouter.dispatch`. Successful coding and code-fix callbacks include `modelUsed` from `launch.model`, falling back to `router.last_used_model` only when the result field is missing. Additive offline tests drive `run_trigger_coder` and `run_code_fix`.

**Non-Goals:**
- Any edit to `src/db/schema.ts`, `src/proxy.ts`, `.github/workflows/**`, root `.agent-factory.yml`, or `src/app/api/callbacks/workflow/route.ts`.
- A new `coding_tasks.model_used` column, backfill, or writing `modelUsed` into another coding column (`failureReason`, `cursorRunId`, `branchName`, and the rest stay semantic).
- Changing `nextRequirementStatus`, webhook upserts, unique indexes, or requirement status casing.
- New npm or Python runtime dependencies, chart libraries, or paid SaaS.
- Pagination UI, CSV export, time-range pickers, per-model cost, or editing `BacklogClient` navigation.
- Replacing the plan-run fallback label `waterfall` when `modelUsed` is null.

## 3. Acceptance Criteria

1. **Unauthenticated API.** Given no session, `GET /api/analytics` and `GET /api/analytics?projectId=1` respond `401` with `{ "error": "Unauthorized" }` and do not run the analytics queries. Given a session whose subject is not `ADMIN_USERNAME`, the route also responds `401` with that same body.
2. **Invalid filter.** Given an admin session and `projectId` of `0`, `-3`, `1.5`, `abc`, `1e2`, `2147483648`, or `99999999999999999999`, the route responds `400` with `{ "error": "Invalid projectId" }` and does not call `getDb()`. `2147483647` is a valid id and is allowed to reach the database.
3. **Empty and unknown project.** Given an admin session and no rows, or a positive integer `projectId` that matches no requirement, the JSON `requirements` counts (`total`, `active`, `backlog`, `deployed`, `failed`, `other`, `pipelineTotal`) are all `0`, `completionRate` is `0`, model arrays are empty, coding counts and `fallbackRate` are `0`, review counts and averages are `0`, deployment counts are `0`, `recentFailures` arrays are empty, and `truncated` is `false`. HTTP status is `200`.
4. **Buckets and completion.** Given rows in `BACKLOG`, `RECEIVED`, `PLANNING`, `AWAITING_PLAN_APPROVAL`, `PLAN_APPROVED`, `CODING`, `IN_REVIEW`, `DEPLOYING`, `DEPLOYED`, `READY_FOR_LOCAL`, `FAILED`, and one unknown status, the summary counts backlog `1`, active `7`, deployed `2`, failed `1`, other `1`, total `12`, pipelineTotal `11`, and `completionRate` `0.1818` (`2 / 11`, rounded to 4 decimal places). A set of only `BACKLOG` rows yields `completionRate` `0` and `pipelineTotal` `0`. Child rows whose requirement is outside the filter are excluded.
5. **Models and coding fallback.** Plan rows with `modelUsed` `claude-opus-5-5`, `  claude-opus-5-5 `, null, and `""` yield counts `claude-opus-5-5: 2` and `unknown: 2`. Review rows group the same way on `reviewRuns.modelUsed`. A coding task with a non-blank `cursorAgentId` counts as `cursor` even when `cursorTrackingUrl` is a GitHub PR URL. A task with a null `cursorAgentId` and `cursorTrackingUrl` `https://cursor.com/agents/bc_1` or `https://api.cursor.sh/x` counts as `cursor`. A task with a null `cursorAgentId` and `https://github.com/octo/example/pull/8`, `http://cursor.com/agents/bc_1`, or `not a url` counts as `fallback`. Whitespace-only `cursorAgentId` does not count as `cursor` by itself. Three cursor and one fallback yield `fallbackRate` `0.25`.
6. **Review distribution.** Given one `APPROVED` (even if `testStatus` is `FAILED`), one `CHANGES_REQUESTED`, one `PENDING` with `testStatus` `FAILED`, one `PENDING` with `testStatus` `PASSED`, and one unrecognized verdict with `testStatus` `PENDING`, counts are approved `1`, changesRequested `1`, failed `1`, pending `1`, other `1`. `avgP0` and `avgP1` are the mean of `p0Count` and `p1Count` across all five rows, rounded to 2 decimal places. Zero review rows yield averages `0`.
7. **Deployments and skipped smoke.** `deployStatus` `live`, `deploying`, and `failed` increment those counters. Null or any other `deployStatus` increments `unknown` and does not increment `failed`. `smokeTestStatus` `PASSED`, `FAILED`, `PENDING`, and `SKIPPED` increment only their own counters. `SKIPPED` does not increment passed or failed.
8. **Failure reasons.** Only `FAILED` rows with a non-blank trimmed `failureReason` appear, under `requirement`, `plan`, or `coding`. Each stage keeps at most 8 reasons, newest `updatedAt` first, reasons sliced to 300 characters, `updatedAt` as an ISO string. Blank reasons and non-`FAILED` rows are omitted. Review and deployment rows do not add synthetic reasons.
9. **Truncation.** When more than 2000 requirements match, `truncated` is `true` and totals describe only the 2000 newest by `updatedAt`. At 2000 or fewer, `truncated` is `false`.
10. **UI.** `/analytics` redirects to `/login` when `requireAdminSession()` returns null, exports `dynamic = "force-dynamic"`, and for an admin renders KPI cards, a plan model table, a review model table, coding cursor/fallback counts with fallback rate, a CSS review bar, deployment/smoke counts, grouped failure reasons, and a project `<select>` with `All Projects` plus each project `repoOwner/repoName`. The Completion card shows the percent to one decimal and a second line `deployed/pipelineTotal`. Changing the select refetches `GET /api/analytics` (`?projectId=` only when not `all`) with `cache: "no-store"`. Status `401` sends the browser to `/login`. The header links to `/` and `/backlog`. An empty selection shows zeros, not an error banner. Fetch failures show the same rose banner pattern as `DashboardClient`.
11. **Dashboard nav.** `DashboardClient` header contains a link whose `href` is `/analytics` and whose label is `Analytics`, placed with the existing Backlog link. Backlog, project settings, refresh, new requirement, and logout behavior stay as they are.
12. **Detail badges.** On the requirement detail page, a plan run with non-blank `modelUsed` shows that string in a badge; a null `modelUsed` still shows the text `waterfall`. A review run with non-blank `modelUsed` shows a badge and still shows `P0` / `P1` counts. A coding task shows `cursor` or `fallback` from the same rule as the aggregator, so a GitHub PR `cursorTrackingUrl` with a null `cursorAgentId` shows `fallback`, and `https://cursor.com/...` with a null agent id shows `cursor`. Existing Cursor, PR, and Actions links stay.
13. **Engine payloads.** `CoderRouter.dispatch` returns a `CoderResult` whose `model` is that call's `effective_model`. After a successful `run_code_fix` dispatch, the `RUNNING` callback includes `modelUsed` from `format_coder_model_used(launch.provider, launch.model or router.last_used_model)`. After a successful `run_trigger_coder` dispatch, each `RUNNING` callback (router path and `use_router=False`) includes `modelUsed` from that same expression. `FAILED` and auto-fix limit (`NEEDS_HUMAN`) callbacks omit `modelUsed`. Provider `cursor` plus model `composer-2.5` encodes as `cursor/composer-2.5`. Provider `gemini_cli` with no model encodes as `gemini_cli`. A model that already contains `/` is sent unchanged. Two wave tasks that return different `CoderResult.model` values produce two `RUNNING` payloads with those models even when `router.last_used_model` is a different string. No callback field already set today (`stage`, `status`, `slug` length, cursor ids, `failureReason`) changes meaning. `engine/tests/test_coder_model_attribution.py` proves this by calling `run_trigger_coder` and `run_code_fix`, not by calling `_send_coding_callback` or `_send_fix_callback` directly.
14. **Verification commands.** `npm run lint`, `npx tsc --noEmit`, `npm run build`, and `npm test` pass. `cd engine && uv run ruff check . && uv run pytest -v` passes. The diff does not touch the protected paths listed below.

## 4. Proposed Implementation Steps

### Traceability

| Requirement item | Step | Unit test |
|---|---|---|
| Deliverable 1, aggregator | Step 1 | `src/lib/analytics.test.ts`: empty, mixed status, pipelineTotal, models, reviews, deployments, failures |
| Deliverable 2, `GET /api/analytics` | Step 2 | `parseAnalyticsProjectId` cases in `analytics.test.ts`, including `"2147483647"` and `"2147483648"`; route auth asserted by the acceptance checks above (no HTTP harness in `npm test`) |
| Deliverable 3, `/analytics` UI and nav | Steps 3–4 | DTO shape test in `analytics.test.ts` (keys the page renders, including `pipelineTotal`); `npm run build` typechecks the client |
| Deliverable 4, detail badges | Step 5 | `classifyCodingProvider` cases in `analytics.test.ts`, including a GitHub PR URL |
| Deliverable 5, callback `modelUsed` | Step 6 | `engine/tests/test_coder_model_attribution.py` calling `run_trigger_coder` and `run_code_fix` |
| Constraint: no schema migration | Steps 1–2, 6 | Coding tests use `cursorAgentId` / `cursorTrackingUrl` only |
| Constraint: do not edit `src/proxy.ts`, workflows, or `.agent-factory.yml` | Step 2 | Diff review; those paths are not in the task `owned_paths` |
| Constraint: no new npm dependencies | Steps 3–4 | `package.json` untouched; bars are Tailwind width utilities |
| Acceptance: lint, tsc, build, npm test, ruff, pytest | Step 7 | Commands in section 5 |

### Preserved Invariants
- `proxy()` public-path set and `{ "error": "Unauthorized" }` / `401` for unauthenticated `/api/*` stay unchanged. This route is not added to `PUBLIC_EXACT_PATHS`.
- `GET /api/requirements` project-filter behavior stays as it is (it ignores a non-numeric `projectId`). Analytics is stricter on purpose and does not change that route.
- Requirement status writes continue to go through `nextRequirementStatus` in the callback route. This change does not write `requirements.status`.
- Plan and review callback upserts already persist `modelUsed` on `plan_runs.model_used` and `review_runs.model_used`. Leave those upserts, conflict targets (`plan_runs_req_version_idx`, `review_runs_task_gh_run_idx`, `coding_tasks_req_feature_idx`, `deployments_req_gh_run_idx`), and `NOT NULL` population alone.
- Coding callback upserts continue to ignore `modelUsed` because there is no column. Cursor id and tracking URL behavior in `resolveCallbackCursorFields` stays as it is.
- Detail page auth (`requireAdminSession` then `redirect("/login")`), `z.string().uuid()` path check, `notFound()`, and `export const dynamic = "force-dynamic"` stay. `getRequirementDetail` is unchanged.
- `DashboardClient` named export, props, KPI math, retry, sync, and logout stay. Only the header gains the Analytics link.
- Callback `stage="coding"` and existing status strings (`RUNNING`, `FAILED`, `NEEDS_HUMAN`) stay. `slug[:40]` stays.
- `CoderRouter` still assigns `last_used_provider`, `last_used_model`, and the fallback flags for existing logs and PR comments. The code-fix `provider_line` that reads `router.last_used_model` stays as it is. Callback `modelUsed` is the path that must prefer `launch.model`.

### Negative / Out-of-Order Cases
- Missing session or non-admin session: `401`, no database read in the route.
- Malformed `projectId`, including `2147483648` and `99999999999999999999`: `400`, no database read.
- Unknown project id, empty tables, or requirements with no children: `200` zero summary. Missing child rows are zeros, not `500`.
- Null `modelUsed`, null cursor fields, and null `failureReason` are data, not errors.
- A GitHub PR `cursorTrackingUrl` with a null `cursorAgentId` is `fallback`. `http://cursor.com/...` and strings that throw from `new URL` are `fallback`.
- `smokeTestStatus === "SKIPPED"` is not success and is not a smoke failure.
- Duplicate webhook rows are whatever is already stored. The aggregator does not deduplicate beyond the rows it is given. Re-reading the endpoint is idempotent.
- A coding callback that now includes `modelUsed` must still succeed against the current Zod schema (`modelUsed` is already optional). Omit the field when unknown so older consumers see the same body as today.
- Do not treat a later `FAILED` callback as a reason to clear a previously sent `modelUsed` in the database. Nothing new is stored on coding rows.
- Cap overflow sets `truncated: true` rather than scanning the full table.
- A shared `router.last_used_model` that changes after a dispatch must not change the `modelUsed` already determined from that dispatch's `CoderResult.model`.

### Step 1 — Pure summary module `src/lib/analytics.ts`
Add this file. Do not import `@/db` here; keep it free of I/O so `src/lib/analytics.test.ts` stays offline.

Export these input types, all fields optional only where noted, no `any`:

- `AnalyticsRequirement`: `status: string`, `failureReason: string | null`, `updatedAt: Date`
- `AnalyticsPlanRun`: `modelUsed: string | null`, `status: string`, `failureReason: string | null`, `updatedAt: Date`
- `AnalyticsCodingTask`: `status: string`, `failureReason: string | null`, `cursorAgentId: string | null`, `cursorTrackingUrl: string | null`, `updatedAt: Date`
- `AnalyticsReviewRun`: `verdict: string`, `testStatus: string`, `p0Count: number`, `p1Count: number`, `modelUsed: string | null`
- `AnalyticsDeployment`: `deployStatus: string | null`, `smokeTestStatus: string`
- `AnalyticsInput`: those five arrays

Export `AnalyticsSummary` with:

- `requirements`: `{ total, active, backlog, deployed, failed, other, pipelineTotal, completionRate }` numbers
- `models.plan` and `models.review`: `{ model: string, count: number }[]`, sorted by `count` descending then `model` ascending
- `models.coding`: `{ cursor, fallback, total, fallbackRate }`
- `reviews`: `{ total, approved, changesRequested, failed, pending, other, avgP0, avgP1 }`
- `deployments`: `{ total, live, deploying, failed, unknown, smokePassed, smokeFailed, smokePending, smokeSkipped, smokeOther }`
- `recentFailures`: `{ requirement, plan, coding }`, each an array of `{ reason: string, updatedAt: string }` (ISO from `Date.toISOString()`)

Export:

- `classifyCodingProvider(task: Pick<AnalyticsCodingTask, "cursorAgentId" | "cursorTrackingUrl">): "cursor" | "fallback"`. Trim `cursorAgentId`; a non-empty value returns `"cursor"`. Otherwise trim `cursorTrackingUrl` and, inside `try/catch`, parse it with `new URL`. Return `"cursor"` only when that parse succeeds, `url.protocol === "https:"`, and `url.hostname` lowercased is `cursor.com`, `cursor.sh`, or ends with `.cursor.com` or `.cursor.sh`. Every thrown parse, non-`https` URL, other host (including `github.com`), and blank value returns `"fallback"`.
- `parseAnalyticsProjectId(raw: string | null): { ok: true, projectId: number | null } | { ok: false }`. `null` or `""` → `{ ok: true, projectId: null }`. If `raw` matches `^[1-9]\d*$`, parse with `Number.parseInt(raw, 10)` and accept only when `Number.isInteger(parsed)`, `String(parsed) === raw`, and `1 <= parsed <= 2147483647`. That accepts `"2147483647"` and rejects `"2147483648"` and `"99999999999999999999"`. Anything else → `{ ok: false }`.
- `summarizeAnalytics(input: AnalyticsInput): AnalyticsSummary` implementing Acceptance Criteria 4–8. Active statuses are exactly the seven strings in the assumptions. Deployed statuses are exactly `DEPLOYED` and `READY_FOR_LOCAL`. Use a `Set` or a const array local to this file. Do not import `REQUIREMENT_STATUSES` if that would pull extra behavior; duplicating the literal strings in this module is acceptable and keeps the helper free to count unknown statuses as `other`. `pipelineTotal` is `total - backlog`. `completionRate` is `deployed / pipelineTotal` when `pipelineTotal > 0`, else `0`, then rounded to 4 decimal places. The acceptance fixture (`deployed` 2, `total` 12, `backlog` 1) yields `0.1818`.
- Model key helper: trim; empty → `"unknown"`.
- Failure helper: trim `failureReason`; skip when status is not exactly `FAILED` or the trimmed reason is empty; slice to 300; sort `updatedAt` descending then `reason` ascending; keep 8 per stage.
- Deployment counters: `live` / `deploying` / `failed` only for those exact lowercase strings; everything else including `null` increments `unknown`. Smoke counters only for exact `PASSED`, `FAILED`, `PENDING`, `SKIPPED`; any other string increments `smokeOther`.

`summarizeAnalytics` does not set `truncated`. The route adds that field.

### Step 2 — `GET` `src/app/api/analytics/route.ts`
New file. Export `GET` only.

Order of operations:

1. `const session = await requireAdminSession()`. If `!session`, return `NextResponse.json({ error: "Unauthorized" }, { status: 401 })`.
2. Read `projectId` with `new URL(request.url).searchParams.get("projectId")` and `parseAnalyticsProjectId`. On `{ ok: false }`, return `NextResponse.json({ error: "Invalid projectId" }, { status: 400 })`. This includes integers above `2147483647`, so Postgres never sees an out-of-range int4.
3. Only then call `getDb()`.
4. Load requirements: `eq(requirements.projectId, projectId)` when `projectId` is a number; otherwise no project predicate. `.orderBy(desc(requirements.updatedAt)).limit(2001)`. If `length > 2000`, `truncated = true` and use the first 2000. If `length === 0`, return the JSON object produced by spreading `summarizeAnalytics` of five empty arrays plus `truncated: false`.
5. Load `planRuns`, `codingTasks`, and `deployments` with `inArray(..., requirementIds)`. Load `reviewRuns` with `inArray(reviewRuns.codingTaskId, taskIds)` when there is at least one task; otherwise use `[]`. Map rows into the `AnalyticsInput` shapes. Pass `updatedAt` through as `Date`.
6. Return `NextResponse.json({ ...summarizeAnalytics(input), truncated })` with status `200`.

Do not log `failureReason`, cookies, or `SESSION_SECRET`. Do not catch database errors into a `200`. Let them surface as the framework `500`. No `POST`.

Protected paths: do not edit `src/proxy.ts`, `src/db/schema.ts`, `src/app/api/callbacks/workflow/route.ts`, `.github/workflows/**`, or `.agent-factory.yml`.

### Step 3 — `src/app/analytics/page.tsx` and `src/components/AnalyticsClient.tsx`
`page.tsx` is a Server Component:

- `export const dynamic = "force-dynamic"`.
- `requireAdminSession()`; `redirect("/login")` when null. Import `redirect` from `next/navigation`.
- Load projects with `getDb().select().from(projects).orderBy(asc(projects.id))`. Do not insert a project when the table is empty.
- Map them to `ProjectOption` from `src/components/NewRequirementModal.tsx` (`id`, `name`, `repoOwner`, `repoName` only).
- Load the unfiltered dataset with the same query helper used by the route. Put that shared loader in `src/lib/analytics-data.ts` (not `analytics.ts`) so the pure module stays I/O-free. The loader exports `loadAnalyticsDataset(projectId: number | null): Promise<{ summary: AnalyticsSummary, truncated: boolean }>` and contains the Drizzle reads from Step 2. The route calls this loader after auth and `parseAnalyticsProjectId`. The page calls it with `null`.
- Render `<AnalyticsClient initialProjects={...} initialSummary={...} initialTruncated={...} />`.

`AnalyticsClient.tsx` starts with `"use client"`. Props are the initial projects, the initial `AnalyticsSummary`, and `initialTruncated`.

Header (same shell as `BacklogClient`: `min-h-screen bg-slate-50`, `border-b border-slate-800 bg-slate-950`, `mx-auto flex max-w-7xl`):

- `Link` `href="/"` with the existing `AF` mark.
- Title `Analytics` and subtitle `Pipeline health and model attribution`.
- `Link` `href="/"` label `Dashboard`, slate border classes already used on the Backlog page Dashboard link.
- `Link` `href="/backlog"` label `Backlog`, violet classes already used on `DashboardClient`.
- `<select aria-label="Filter by project">` with `All Projects` (`value="all"`) and one option per project (`value={String(p.id)}`, label `` `${p.repoOwner}/${p.repoName}` ``). Classes match the dashboard select.
- A Refresh button that refetches the current filter.

On filter change and refresh, `fetch("/api/analytics" + qs, { cache: "no-store" })`. `qs` is `?projectId=` plus `encodeURIComponent` when the value is not `all`, otherwise `""`. Status `401` → `router.push("/login")`. Other non-OK responses set a rose banner `Failed to load analytics (${status})` using the dashboard banner classes. Do not render `error` HTML from the server as markup; interpolate the status number only.

Body, all server-provided numbers as React text:

- KPI strip `grid grid-cols-2 gap-4 sm:grid-cols-5`: Active, Deployed, Failed, Backlog, Completion. Completion text is `` `${(summary.requirements.completionRate * 100).toFixed(1)}%` `` and a second line `deployed/pipelineTotal` using `summary.requirements.deployed` and `summary.requirements.pipelineTotal` (the acceptance fixture renders `2/11`). Card classes match the dashboard KPI cards (`rounded-xl border border-slate-200 bg-white p-4 shadow-sm`).
- When `truncated` is true, a slate info line: `Showing the 2000 most recently updated requirements.`
- Plan model table and review model table: columns Model and Count. Empty copy: `No plan models recorded.` / `No review models recorded.`
- Coding card: cursor count, fallback count, total, and fallback rate as a percent with one decimal.
- Review bar: four segments (Approved, Changes requested, Failed, Pending) plus an Other count as text. Segment width is `(count / reviews.total) * 100` percent when `reviews.total > 0`, else a single slate track at full width with label `No review runs recorded.` Implement width with Tailwind arbitrary values or a single `style={{ width: ... }}` on an empty decorative `div` with `aria-hidden`. Do not install a chart package. Colors: emerald, amber, rose, sky. Show `avgP0` and `avgP1` beside the bar.
- Deployment card: the ten counters from the summary, labeled with the raw status strings (`live`, `deploying`, `failed`, `PASSED`, `FAILED`, `PENDING`, `SKIPPED`).
- Three failure lists headed Requirement, Plan, and Coding. Render `reason` as text. Empty copy: `No failure reasons recorded.`

No `dangerouslySetInnerHTML`.

### Step 4 — Analytics link in `src/components/DashboardClient.tsx`
Inside the header’s right-hand cluster, immediately after the existing Backlog `Link` and before the conditional Project settings link, add:

```tsx
<Link
  href="/analytics"
  className="rounded-lg border border-sky-500/50 bg-sky-500/10 px-3 py-1.5 text-sm font-medium text-sky-200 hover:bg-sky-500/20"
>
  Analytics
</Link>
```

Do not change `DashboardClient` props, the `kpis` memo, fetch URLs, or button handlers. The named export `DashboardClient` stays.

### Step 5 — Badges on `src/app/requirements/[id]/page.tsx`
Keep every existing section, link, and `waterfall` fallback. Additive display only:

- Import `classifyCodingProvider` from `@/lib/analytics`.
- Plan “Model / Qs” cell: when `plan.modelUsed?.trim()`, render a `span` badge `rounded bg-sky-100 px-1.5 py-0.5 font-mono text-[11px] text-sky-900` with that trimmed string. Otherwise keep `<span>waterfall</span>`. Keep the open-questions suffix.
- Coding table: add a `Model` column (header plus cell, and bump the empty-row `colSpan` from `5` to `6`). Cell badge uses `classifyCodingProvider`. `cursor` uses the sky badge classes. `fallback` uses `rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[11px] text-slate-700`. A GitHub PR URL with a null `cursorAgentId` renders `fallback`.
- Review findings cell: keep `P0: {rev.p0Count} · P1: {rev.p1Count}`. When `rev.modelUsed?.trim()`, add the sky badge after the counts instead of appending the raw string with a middle dot. When `modelUsed` is null, do not add a badge.

Do not change `getRequirementDetail`, `getSafeCursorUrl`, or `getSafePlanTrackingUrl` call sites.

### Step 6 — Engine callback `modelUsed`
`CallbackPayload` in `engine/factory_engine/github/callback.py` already has `modelUsed: str | None = None`. Do not add another field and do not change `post_workflow_callback`.

Add `model: str | None = None` to the frozen `CoderResult` dataclass in `engine/factory_engine/coders/base.py`. Keep the default `None`.

Add `format_coder_model_used(provider: str | None, model: str | None) -> str | None` to `engine/factory_engine/coders/base.py` next to `CoderResult`:

- Trim both. Treat empty as missing.
- If `model` contains `/`, return `model` unchanged.
- Else if both are present, return `f"{provider}/{model}"`.
- Else return whichever one is present, or `None`.

`engine/factory_engine/coders/router.py` (add this path to `owned_paths`):

- After a successful `provider.dispatch`, keep `self.last_used_provider = provider.name` and `self.last_used_model = effective_model`.
- Return `replace(result, model=effective_model)` from `dataclasses` so the frozen result carries the model resolved for this call. Do not mutate the object the provider returned.
- Leave fallback bookkeeping and the failure path unchanged. `effective_model` may be `None`; store that `None` on the result as well.

`engine/factory_engine/stages/code_fix.py`:

- Add an optional `model_used: str | None = None` argument to `_send_fix_callback`.
- Include `modelUsed=model_used` on the `CallbackPayload(...)` call only when `model_used` is non-None. Passing `None` is also fine because `exclude_none=True` drops it; do not pass `""`.
- On the successful dispatch path, after `launch = router.dispatch(...)`, compute `format_coder_model_used(launch.provider, launch.model or router.last_used_model)` and pass it to the `RUNNING` `_send_fix_callback`.
- Leave the `FAILED` callback inside the `except` block and the `NEEDS_HUMAN` limit callback without `model_used`.
- Do not change prompt text, attempt counting, protected-path rules, the existing `provider_line` log, or `stage="coding"`.

`engine/factory_engine/stages/trigger_coder.py`:

- Add the same optional argument to `_send_coding_callback` and set `CallbackPayload.modelUsed`.
- There are four call sites. The two `status="FAILED"` calls (the `CoderTriggerError` handlers in the per-task loop and the single-task path) stay without a model. The two `status="RUNNING"` calls (per-task loop and single-task path) pass `format_coder_model_used(launch.provider, launch.model or router.last_used_model)`.
- In `_dispatch_coder`, when `use_router` is false, set `model` on the returned `CoderResult` to the `model` argument already passed into `_dispatch_coder` (empty or whitespace-only becomes `None`). The router path returns `router.dispatch(...)` unchanged so the model stamped in `router.py` is what the callback sees.
- Do not change feature slug truncation, `stage="coding"`, cursor id fields, or parallel-eligibility rules.

New file `engine/tests/test_coder_model_attribution.py`. Offline only (`monkeypatch`, `respx`, `tmp_path`, no live HTTP). Calling `_send_coding_callback` or `_send_fix_callback` directly does not count. Patch `factory_engine.stages.trigger_coder.post_workflow_callback` and `factory_engine.stages.code_fix.post_workflow_callback` and assert the `CallbackPayload` passed to the patched poster via `model_dump(exclude_none=True)`.

Pure helper and router stamp, in this same file:

- `format_coder_model_used("cursor", "composer-2.5") == "cursor/composer-2.5"`.
- `format_coder_model_used("gemini_cli", None) == "gemini_cli"`.
- `format_coder_model_used("cursor", "cursor/composer-2.5") == "cursor/composer-2.5"`.
- `format_coder_model_used(None, None) is None`.
- A real `CoderRouter` whose stub provider has `name="cursor"`, `model="composer-2.5"`, and `dispatch` returning a `CoderResult` without `model`. After `router.dispatch(...)`, the returned result's `model` is `"composer-2.5"`, `router.last_used_model` is `"composer-2.5"`, and the object the stub returned still has `model is None`.

`run_trigger_coder` fixtures follow the offline shape already used by `engine/tests/test_trigger_coder.py`: `tmp_path` plan markdown, factory coder prompt file, `monkeypatch.delenv("FACTORY_CALLBACK_URL", raising=False)`, `repo` containing `/`, and no live socket.

- Router path: pass a `CoderRouter` subclass whose `dispatch` returns `CoderResult(provider="cursor", model="composer-2.5", agent_id=..., tracking_url="https://cursor.com/agents/bc_1", ...)` and sets `self.last_used_model = "stale-model"` before returning. The recorded `RUNNING` payload's `modelUsed` is `"cursor/composer-2.5"`.
- Two-task wave: a companion `.plan.json` that `PlanManifest` accepts (each task has `description`, `depends_on: []`, and disjoint `owned_paths`, task count within `max_parallel`). The stub returns a different `model` per task (`composer-2.5`, then `composer-2.5-fast`) while `last_used_model` stays `"stale-model"`. The two `RUNNING` payloads carry `cursor/composer-2.5` and `cursor/composer-2.5-fast` in dispatch order.
- Legacy path: `use_router=False`, `respx` mocking the Cursor agents URL, `cursor_model="composer-2.5"`. The recorded `RUNNING` payload's `modelUsed` is `"cursor/composer-2.5"`.
- A `FAILED` dispatch (`dispatch` raises, or the legacy client returns an error the stage already maps to `CoderTriggerError`) records a payload with `status="FAILED"` and no `modelUsed` key. Expect the stage to re-raise.

`run_code_fix` fixtures follow `engine/tests/test_code_fix.py`: `tmp_path` workspace, `MagicMock` GitHub client (`list_pr_comments`, `comment_on_pr`), patched poster, `respx` if the legacy Cursor URL would otherwise be called.

- Success: stub `dispatch` returns `CoderResult(provider="cursor", model="composer-2.5", ...)`. The `RUNNING` payload's `modelUsed` is `"cursor/composer-2.5"`. A second success with `CoderResult(provider="gemini_cli", model=None)` and `router.last_used_model is None` yields `modelUsed` `"gemini_cli"`.
- Error: `dispatch` raises. The recorded payload has `status="FAILED"` and no `modelUsed` key, and the error propagates.
- Limit: `trigger_source="auto"`, `max_retries=2`, and `list_pr_comments` returns comments whose bodies include enough `<!-- factory-autofix-attempt: N -->` markers that `count_autofix_attempts` is at least 2. The recorded payload has `status="NEEDS_HUMAN"` and no `modelUsed` key. `dispatch` is not called.

Do not modify stage files outside `code_fix.py` and `trigger_coder.py`. The coder-module edits are `base.py` and `router.py` only. Do not read `os.environ` from the new helper.

### Step 7 — Tests in `src/lib/analytics.test.ts`
Use `node:test` and `node:assert/strict`. Cover, as separate `test()` calls:

- Empty input: every count `0`, `pipelineTotal` `0`, both rates `0`, both averages `0`, model arrays empty, failure arrays empty.
- Mixed requirement statuses including `READY_FOR_LOCAL`, `BACKLOG`, and `"ARCHIVED"`: counts, `pipelineTotal` `11`, and `completionRate` `0.1818` from Acceptance Criterion 4.
- All-backlog input: `completionRate` `0` and `pipelineTotal` `0`.
- Plan/review model trim and `unknown` grouping; array order when counts tie (model name ascending).
- Coding cursor vs fallback and `fallbackRate` `0.25`, including whitespace-only cursor ids as fallback.
- A null `cursorAgentId` with `cursorTrackingUrl` `https://github.com/octo/example/pull/8` classifies as `fallback`. `https://cursor.com/agents/bc_1` and `https://api.cursor.sh/x` classify as `cursor`. `http://cursor.com/agents/bc_1` and `not a url` classify as `fallback`. A non-blank `cursorAgentId` with a GitHub PR URL still classifies as `cursor`.
- Review buckets from Acceptance Criterion 6, including approved-plus-failed-tests staying approved, and averages.
- Deployment status and `SKIPPED` smoke isolation.
- Failure cap of 8, 300-character slice, blank skip, non-`FAILED` skip, and newest-first order.
- `parseAnalyticsProjectId`: `null`, `""`, `"3"`, `"2147483647"` (ok, id `2147483647`), `"0"`, `"-1"`, `"1.5"`, `"abc"`, `"2147483648"`, `"99999999999999999999"` (all not ok).
- A shape test that `summarizeAnalytics`’s return value has the keys `requirements`, `models`, `reviews`, `deployments`, and `recentFailures`, and that `requirements` includes `pipelineTotal`, so the page and route cannot drift from the DTO.

Do not import `analytics-data.ts` from the test file.

## 5. Verification, Risks & Rollback

**Verification:**

From the repository root, before opening the implementation PR:

```bash
npm run lint
npx tsc --noEmit
npm run build
npm test
cd engine && uv run ruff check . && uv run pytest -v
```

`npm test` does not boot Next.js, so the `401` / `400` HTTP statuses are verified by code inspection against `requireAdminSession()` and `parseAnalyticsProjectId`, plus `npx tsc --noEmit`. There is no component test runner in `package.json`; the UI is typechecked by `tsc` and `npm run build`. `pytest` must include `engine/tests/test_coder_model_attribution.py` covering `run_trigger_coder` (router and `use_router=False`) and `run_code_fix` (`RUNNING`, `FAILED`, `NEEDS_HUMAN`).

Confirm the diff does not contain `src/db/schema.ts`, `src/proxy.ts`, `src/app/api/callbacks/workflow/route.ts`, `.github/workflows/**`, `.agent-factory.yml`, or `package.json`. Confirm `engine/factory_engine/coders/router.py` is included.

**Risks & Mitigations:**

- **Auth.** A missing `requireAdminSession()` check would expose pipeline counts and failure text. The route checks the session before `getDb()`. The path stays off `PUBLIC_EXACT_PATHS`. Failure reasons are returned only to the admin session and sliced to 300 characters. They are not written to logs.
- **Authorization.** This app has a single admin session (`ADMIN_USERNAME`), not per-project roles. The `projectId` filter is a data filter, not an ACL. Do not add the route to the public set.
- **Schema.** Persisting coding `modelUsed` would need a nullable column. That is forbidden here. Coding health uses columns that already exist. Callback `modelUsed` is optional and omitted when unknown, so current orchestrator Zod validation still accepts the body.
- **Backward compatibility.** New pages and a new `GET` do not change existing JSON. Detail tables gain a column and badges; existing links remain. `waterfall` remains the null plan label. Engine callbacks add one optional JSON field on the success path only. `CoderResult.model` defaults to `None`, so existing `CoderResult(...)` constructors stay valid.
- **Timeouts and payload size.** The handler performs a fixed number of indexed reads (requirements plus four `inArray` lookups) and stops at 2000 requirements. It does not call GitHub, an LLM, or `fetch`. No new `AbortController` is required because there is no outbound HTTP. `truncated: true` tells the operator the ratios are partial.
- **Skipped smoke tests.** Mapping `SKIPPED` to passed would hide a gap. The counter keeps `SKIPPED` in its own field.
- **Out-of-order callbacks.** This PR does not consume webhooks. A coding `modelUsed` that arrives on a later event is not stored and cannot move `requirements.status`.
- **Workspace isolation.** Engine edits only add a result field and a callback field. They do not write files under `target_dir` or `factory_dir`.
- **Int4 project ids.** A digit string larger than `2147483647` would reach Postgres as an out-of-range integer and surface as `500`. `parseAnalyticsProjectId` rejects it with `400` before `getDb()`.
- **Shared router model.** `router.last_used_model` is one field on a shared router. Overlapping wave dispatches would otherwise label every callback with whichever call wrote the field last. `CoderResult.model` is set on the result of that dispatch, and the callback reads `launch.model` before `router.last_used_model`.
- **Tracking URL false friends.** Local fallback coders store a GitHub PR URL and a null agent id. Treating every non-blank `cursorTrackingUrl` as Cursor would count those runs as `cursor`. The classifier requires a non-blank `cursorAgentId` or an `https` host under `cursor.com` / `cursor.sh`.

**Rollback:**

Revert the commit. There is no migration, no new environment variable, and no workflow contract change. Existing rows stay valid. In-flight callbacks that include `modelUsed` remain valid if the control plane is rolled back first, because that field is already optional on `callbackSchema`. Rolling back the engine alone simply stops sending the extra field. `CoderResult.model` disappearing on rollback is safe because no stored column depends on it.

```json plan-manifest
{
  "plan_id": "20261208-085751-os-04-agent-analytics-attribution",
  "slug": "os-04-agent-analytics-attribution",
  "requirement": "Surface per-stage model and provider attribution and pipeline health in the control plane without a database migration: pure analytics summary, admin GET /api/analytics, /analytics dashboard, detail-page badges, and modelUsed on successful coding and code-fix callbacks.",
  "tasks": [
    {
      "id": "task-analytics-attribution",
      "title": "Admin analytics summary, UI, detail badges, and coding callback modelUsed",
      "type": "general",
      "description": "Add a pure summarizeAnalytics helper and node:test coverage; add an admin-only GET /api/analytics with optional projectId capped to PostgreSQL int4 (1..2147483647) and a 2000-row cap; completionRate is deployed/(total-backlog); add /analytics and a DashboardClient nav link using existing Tailwind cards; badge plan/review modelUsed and coding cursor vs fallback (cursor.com/cursor.sh https URLs or a non-blank cursorAgentId only) on the requirement detail page; stamp CoderResult.model in CoderRouter and pass modelUsed from that field on successful code_fix and trigger_coder RUNNING callbacks. Do not modify src/db/schema.ts, src/proxy.ts, the workflow callback route, .github/workflows/**, or root .agent-factory.yml.",
      "depends_on": [],
      "owned_paths": [
        "src/lib/analytics.ts",
        "src/lib/analytics.test.ts",
        "src/lib/analytics-data.ts",
        "src/app/api/analytics/route.ts",
        "src/app/analytics/page.tsx",
        "src/components/AnalyticsClient.tsx",
        "src/components/DashboardClient.tsx",
        "src/app/requirements/[id]/page.tsx",
        "engine/factory_engine/coders/base.py",
        "engine/factory_engine/coders/router.py",
        "engine/factory_engine/stages/code_fix.py",
        "engine/factory_engine/stages/trigger_coder.py",
        "engine/tests/test_coder_model_attribution.py"
      ],
      "skills": ["fullstack-next"],
      "acceptance_criteria": [
        "GET /api/analytics returns 401 when requireAdminSession() is null, 400 for a projectId outside 1..2147483647 (including 0, negatives, decimals, and 2147483648), and 200 with zeroed metrics when the filter matches nothing",
        "Summaries count BACKLOG, active pipeline statuses, DEPLOYED plus READY_FOR_LOCAL, and FAILED separately, with completionRate = deployed / (total - backlog) when total > backlog, else 0",
        "Plan and review modelUsed values group by trimmed string, blank values as unknown; coding tasks count as cursor only for a non-blank cursorAgentId or an https URL on cursor.com, cursor.sh, or a subdomain, and GitHub PR tracking URLs count as fallback, with no schema change",
        "Review buckets are mutually exclusive across APPROVED, CHANGES_REQUESTED, testStatus FAILED, PENDING, and other; SKIPPED smoke tests are not counted as passed or failed",
        "/analytics renders KPI cards, model tables, a CSS review bar, and project filtering, and links to / and /backlog; the Completion card shows deployed/pipelineTotal; DashboardClient links to /analytics",
        "CoderRouter stamps CoderResult.model; successful RUNNING coding and code-fix callbacks include modelUsed from that field (for example cursor/composer-2.5 or gemini_cli) even if router.last_used_model differs; FAILED and NEEDS_HUMAN callbacks omit modelUsed",
        "npm run lint, npx tsc --noEmit, npm run build, npm test, and cd engine && uv run ruff check . && uv run pytest -v pass with zero errors"
      ]
    }
  ]
}
```
