---
plan_id: 20261208-085751-os-04-agent-analytics-attribution
status: draft
created_at: 2026-12-08T08:57:51Z
---

# Draft Plan: 20261208-085751-os-04-agent-analytics-attribution

> **Human Review Required:** Merging this Pull Request to the default branch marks this exact file and commit SHA as approved for implementation.

## 1. Clarifying Questions and Assumptions

### Clarifying Questions
- How should requirement health buckets and the completion rate be defined from `requirements.status`? *(Recommended default: `backlog` = `BACKLOG`; `deployed` = `DEPLOYED` + `READY_FOR_LOCAL` (same pair `DashboardClient` already treats as deployed); `failed` = `FAILED`; `active` = `RECEIVED`, `PLANNING`, `AWAITING_PLAN_APPROVAL`, `PLAN_APPROVED`, `CODING`, `IN_REVIEW`, and `DEPLOYING`; any other status string increments `other` only. `total` is every row in the filter. `completionRate` = `deployed / total` when `total > 0`, else `0`. Backlog rows stay in the denominator.)*
- `coding_tasks` has no `model_used` column, and this change must not alter `src/db/schema.ts`. How should coding attribution appear? *(Recommended default: classify each coding task as `cursor` when `cursorAgentId` or `cursorTrackingUrl` is non-blank after trim, otherwise `fallback`. `fallbackRate` = `fallback / coding total`, or `0` when there are no coding tasks. Still send `modelUsed` on successful coding and code-fix callbacks — `CallbackPayload.modelUsed` and the workflow Zod schema already accept it — but do not persist it and do not change the coding upsert in `src/app/api/callbacks/workflow/route.ts`. The detail page shows a `cursor` or `fallback` badge from those same fields. Exact strings such as `cursor/composer-2.5` or `gemini_cli` are on the callback body only until a later nullable column exists.)*
- `review_runs.verdict` is only `PENDING`, `APPROVED`, or `CHANGES_REQUESTED`. There is no `FAILED` verdict. How should the review distribution count `FAILED`? *(Recommended default: mutually exclusive buckets, first match wins: `approved` if `verdict === "APPROVED"`; else `changesRequested` if `verdict === "CHANGES_REQUESTED"`; else `failed` if `testStatus === "FAILED"`; else `pending` if `verdict` is `PENDING` or blank; else `other`. An `APPROVED` row with `testStatus === "FAILED"` stays `approved`. `PENDING` stays visible so in-flight reviews are not labeled failures. Averages use every included review row.)*
- What should `GET /api/analytics` do with `?projectId=`? *(Recommended default: omit the param, or send an empty value, to include every project. A value matching `^[1-9]\d*$` filters `requirements.projectId` and child rows that belong to those requirements. Any other value returns `400` with `{ "error": "Invalid projectId" }` and does not query the database. A well-formed id that matches nothing returns `200` with a zeroed summary, not `404`.)*

### Assumptions
- Admin gating uses `requireAdminSession()` from `src/lib/auth.ts`. `/analytics` and `/api/analytics` stay off `PUBLIC_EXACT_PATHS` in `src/proxy.ts`. Unauthenticated `/api/*` requests already receive `{ "error": "Unauthorized" }` with status `401` from `proxy()` before the route runs; the route still checks the session so a cookie whose subject is not `ADMIN_USERNAME` also gets `401`.
- Request validation uses Zod (`zod` is already a dependency). The project-id check can be a Zod string regex or the equivalent `^[1-9]\d*$` test. Do not add npm packages.
- Aggregation is a pure function over plain row objects. Database reads stay behind `getDb()` and run only after auth and query validation succeed. Tests import the pure function with `node:test` and `node:assert/strict`, matching `src/lib/backlog-priority.test.ts`. `npm test` is `tsx --test src/lib/*.test.ts`.
- Drizzle reads use `eq`, `desc`, `inArray`, and `.limit()`, the same builders already used in `src/db/index.ts` and `src/app/api/requirements/route.ts`. No raw SQL.
- Recent failure reasons come only from non-blank `failureReason` on rows whose `status === "FAILED"` in `requirements`, `planRuns`, and `codingTasks`. `review_runs` and `deployments` have no `failure_reason` column, so the plan does not invent a reason string for them. Deployment and smoke-test counts are reported separately from the columns that do exist: `deployStatus` and `smokeTestStatus`.
- `SKIPPED` smoke tests stay out of both the passed and failed smoke counts.
- Model strings are trimmed and grouped case-sensitively. Blank `modelUsed` groups as `"unknown"`. No alias map.
- The analytics read is capped at the 2000 most recently updated requirements (`orderBy desc(requirements.updatedAt)`, `limit(2001)`). If more than 2000 match, the response sets `truncated: true` and aggregates only those 2000 plus their plan, coding, review, and deployment rows. Child rows are loaded with `inArray` on the capped requirement ids, then review rows with `inArray` on those coding-task ids. This bounds the serverless read without a schema change.
- Rates use decimal ratios, not percents: `completionRate` and `fallbackRate` rounded to 4 decimal places via `Math.round(n * 10000) / 10000`. `avgP0` and `avgP1` rounded to 2 decimal places. Empty divisors yield `0`.
- UI styling copies the existing slate-950 header, slate-50 page, white KPI cards, and violet Backlog link from `DashboardClient.tsx` / `BacklogClient.tsx`. Interactive filtering lives in a `"use client"` leaf. No `dangerouslySetInnerHTML`. No chart library.
- The analytics page must not insert a default project. That seed insert lives only in `src/app/backlog/page.tsx`.
- Coding/fix `modelUsed` formatting is a pure helper next to `CoderResult` in `engine/factory_engine/coders/base.py`. Stage modules keep receiving clients and paths as arguments. New engine tests monkeypatch `post_workflow_callback` and stay offline.
- `CallbackPayload.model_dump(exclude_none=True)` already drops null fields. Pass `None` rather than `""` when no provider or model is known.

## 2. Scope and Non-Goals

**In Scope:**
1. Pure aggregator `summarizeAnalytics` in `src/lib/analytics.ts` and unit tests in `src/lib/analytics.test.ts` for requirement buckets, completion rate, plan/review model counts, coding cursor vs fallback, review verdict buckets, P0/P1 averages, deployment/smoke counts, and recent failure reasons.
2. Authenticated `GET` `src/app/api/analytics/route.ts` that returns that summary, with optional `?projectId=` and a truncation flag.
3. Server page `src/app/analytics/page.tsx` plus client `src/components/AnalyticsClient.tsx`, and an Analytics link in the `DashboardClient` header next to Backlog.
4. Model/provider badges on the existing Plan, Coding, and Review tables in `src/app/requirements/[id]/page.tsx`, using `modelUsed` where that column exists and cursor tracking fields for coding tasks.
5. Successful coding and code-fix callbacks include `modelUsed` when the router or legacy Cursor launch can name a provider or model. Additive offline tests cover that payload field.

**Non-Goals:**
- Any edit to `src/db/schema.ts`, `src/proxy.ts`, `.github/workflows/**`, root `.agent-factory.yml`, or `src/app/api/callbacks/workflow/route.ts`.
- A new `coding_tasks.model_used` column, backfill, or writing `modelUsed` into another coding column (`failureReason`, `cursorRunId`, `branchName`, and the rest stay semantic).
- Changing `nextRequirementStatus`, webhook upserts, unique indexes, or requirement status casing.
- New npm or Python runtime dependencies, chart libraries, or paid SaaS.
- Pagination UI, CSV export, time-range pickers, per-model cost, or editing `BacklogClient` navigation.
- Replacing the plan-run fallback label `waterfall` when `modelUsed` is null.

## 3. Acceptance Criteria

1. **Unauthenticated API.** Given no session, `GET /api/analytics` and `GET /api/analytics?projectId=1` respond `401` with `{ "error": "Unauthorized" }` and do not run the analytics queries. Given a session whose subject is not `ADMIN_USERNAME`, the route also responds `401` with that same body.
2. **Invalid filter.** Given an admin session and `projectId` of `0`, `-3`, `1.5`, `abc`, or `1e2`, the route responds `400` with `{ "error": "Invalid projectId" }` and does not call `getDb()`.
3. **Empty and unknown project.** Given an admin session and no rows, or a positive integer `projectId` that matches no requirement, the JSON `requirements` counts are all `0`, `completionRate` is `0`, model arrays are empty, coding counts and `fallbackRate` are `0`, review counts and averages are `0`, deployment counts are `0`, `recentFailures` arrays are empty, and `truncated` is `false`. HTTP status is `200`.
4. **Buckets and completion.** Given rows in `BACKLOG`, `RECEIVED`, `PLANNING`, `AWAITING_PLAN_APPROVAL`, `PLAN_APPROVED`, `CODING`, `IN_REVIEW`, `DEPLOYING`, `DEPLOYED`, `READY_FOR_LOCAL`, `FAILED`, and one unknown status, the summary counts backlog `1`, active `7`, deployed `2`, failed `1`, other `1`, total `12`, and `completionRate` `0.1667`. Child rows whose requirement is outside the filter are excluded.
5. **Models and coding fallback.** Plan rows with `modelUsed` `claude-opus-5-5`, `  claude-opus-5-5 `, null, and `""` yield counts `claude-opus-5-5: 2` and `unknown: 2`. Review rows group the same way on `reviewRuns.modelUsed`. A coding task with a non-blank `cursorAgentId` or `cursorTrackingUrl` counts as `cursor`; a task with both blank counts as `fallback`. Three cursor and one fallback yield `fallbackRate` `0.25`.
6. **Review distribution.** Given one `APPROVED` (even if `testStatus` is `FAILED`), one `CHANGES_REQUESTED`, one `PENDING` with `testStatus` `FAILED`, one `PENDING` with `testStatus` `PASSED`, and one unrecognized verdict with `testStatus` `PENDING`, counts are approved `1`, changesRequested `1`, failed `1`, pending `1`, other `1`. `avgP0` and `avgP1` are the mean of `p0Count` and `p1Count` across all five rows, rounded to 2 decimal places. Zero review rows yield averages `0`.
7. **Deployments and skipped smoke.** `deployStatus` `live`, `deploying`, and `failed` increment those counters. Null or any other `deployStatus` increments `unknown` and does not increment `failed`. `smokeTestStatus` `PASSED`, `FAILED`, `PENDING`, and `SKIPPED` increment only their own counters. `SKIPPED` does not increment passed or failed.
8. **Failure reasons.** Only `FAILED` rows with a non-blank trimmed `failureReason` appear, under `requirement`, `plan`, or `coding`. Each stage keeps at most 8 reasons, newest `updatedAt` first, reasons sliced to 300 characters, `updatedAt` as an ISO string. Blank reasons and non-`FAILED` rows are omitted. Review and deployment rows do not add synthetic reasons.
9. **Truncation.** When more than 2000 requirements match, `truncated` is `true` and totals describe only the 2000 newest by `updatedAt`. At 2000 or fewer, `truncated` is `false`.
10. **UI.** `/analytics` redirects to `/login` when `requireAdminSession()` returns null, exports `dynamic = "force-dynamic"`, and for an admin renders KPI cards, a plan model table, a review model table, coding cursor/fallback counts with fallback rate, a CSS review bar, deployment/smoke counts, grouped failure reasons, and a project `<select>` with `All Projects` plus each project `repoOwner/repoName`. Changing the select refetches `GET /api/analytics` (`?projectId=` only when not `all`) with `cache: "no-store"`. Status `401` sends the browser to `/login`. The header links to `/` and `/backlog`. An empty selection shows zeros, not an error banner. Fetch failures show the same rose banner pattern as `DashboardClient`.
11. **Dashboard nav.** `DashboardClient` header contains a link whose `href` is `/analytics` and whose label is `Analytics`, placed with the existing Backlog link. Backlog, project settings, refresh, new requirement, and logout behavior stay as they are.
12. **Detail badges.** On the requirement detail page, a plan run with non-blank `modelUsed` shows that string in a badge; a null `modelUsed` still shows the text `waterfall`. A review run with non-blank `modelUsed` shows a badge and still shows `P0` / `P1` counts. A coding task shows `cursor` or `fallback` from the same rule as the aggregator. Existing Cursor, PR, and Actions links stay.
13. **Engine payloads.** After a successful `run_code_fix` dispatch, the `RUNNING` callback includes `modelUsed`. After a successful `run_trigger_coder` dispatch, each `RUNNING` callback includes `modelUsed`. `FAILED` and auto-fix limit (`NEEDS_HUMAN`) callbacks omit `modelUsed`. Provider `cursor` plus model `composer-2.5` encodes as `cursor/composer-2.5`. Provider `gemini_cli` with no model encodes as `gemini_cli`. A model that already contains `/` is sent unchanged. No callback field already set today (`stage`, `status`, `slug` length, cursor ids, `failureReason`) changes meaning.
14. **Verification commands.** `npm run lint`, `npx tsc --noEmit`, `npm run build`, and `npm test` pass. `cd engine && uv run ruff check . && uv run pytest -v` passes. The diff does not touch the protected paths listed below.

## 4. Proposed Implementation Steps

### Traceability

| Requirement item | Step | Unit test |
|---|---|---|
| Deliverable 1, aggregator | Step 1 | `src/lib/analytics.test.ts`: empty, mixed status, models, reviews, deployments, failures |
| Deliverable 2, `GET /api/analytics` | Step 2 | `parseAnalyticsProjectId` cases in `analytics.test.ts`; route auth asserted by the acceptance checks above (no HTTP harness in `npm test`) |
| Deliverable 3, `/analytics` UI and nav | Steps 3–4 | DTO shape test in `analytics.test.ts` (keys the page renders); `npm run build` typechecks the client |
| Deliverable 4, detail badges | Step 5 | `classifyCodingProvider` cases in `analytics.test.ts` |
| Deliverable 5, callback `modelUsed` | Step 6 | `engine/tests/test_coder_model_attribution.py` |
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

### Negative / Out-of-Order Cases
- Missing session or non-admin session: `401`, no database read in the route.
- Malformed `projectId`: `400`, no database read.
- Unknown project id, empty tables, or requirements with no children: `200` zero summary. Missing child rows are zeros, not `500`.
- Null `modelUsed`, null cursor fields, and null `failureReason` are data, not errors.
- `smokeTestStatus === "SKIPPED"` is not success and is not a smoke failure.
- Duplicate webhook rows are whatever is already stored. The aggregator does not deduplicate beyond the rows it is given. Re-reading the endpoint is idempotent.
- A coding callback that now includes `modelUsed` must still succeed against the current Zod schema (`modelUsed` is already optional). Omit the field when unknown so older consumers see the same body as today.
- Do not treat a later `FAILED` callback as a reason to clear a previously sent `modelUsed` in the database. Nothing new is stored on coding rows.
- Cap overflow sets `truncated: true` rather than scanning the full table.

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

- `requirements`: `{ total, active, backlog, deployed, failed, other, completionRate }` numbers
- `models.plan` and `models.review`: `{ model: string, count: number }[]`, sorted by `count` descending then `model` ascending
- `models.coding`: `{ cursor, fallback, total, fallbackRate }`
- `reviews`: `{ total, approved, changesRequested, failed, pending, other, avgP0, avgP1 }`
- `deployments`: `{ total, live, deploying, failed, unknown, smokePassed, smokeFailed, smokePending, smokeSkipped, smokeOther }`
- `recentFailures`: `{ requirement, plan, coding }`, each an array of `{ reason: string, updatedAt: string }` (ISO from `Date.toISOString()`)

Export:

- `classifyCodingProvider(task: Pick<AnalyticsCodingTask, "cursorAgentId" | "cursorTrackingUrl">): "cursor" | "fallback"` using the trim rule in Clarifying Question 2.
- `parseAnalyticsProjectId(raw: string | null): { ok: true, projectId: number | null } | { ok: false }`. `null` or `""` → `{ ok: true, projectId: null }`. Regex `^[1-9]\d*$` → `{ ok: true, projectId: Number.parseInt(raw, 10) }`. Anything else → `{ ok: false }`.
- `summarizeAnalytics(input: AnalyticsInput): AnalyticsSummary` implementing Acceptance Criteria 4–8. Active statuses are exactly the seven strings in Clarifying Question 1. Deployed statuses are exactly `DEPLOYED` and `READY_FOR_LOCAL`. Use a `Set` or a const array local to this file. Do not import `REQUIREMENT_STATUSES` if that would pull extra behavior; duplicating the literal strings in this module is acceptable and keeps the helper free to count unknown statuses as `other`.
- Model key helper: trim; empty → `"unknown"`.
- Failure helper: trim `failureReason`; skip when status is not exactly `FAILED` or the trimmed reason is empty; slice to 300; sort `updatedAt` descending then `reason` ascending; keep 8 per stage.
- Deployment counters: `live` / `deploying` / `failed` only for those exact lowercase strings; everything else including `null` increments `unknown`. Smoke counters only for exact `PASSED`, `FAILED`, `PENDING`, `SKIPPED`; any other string increments `smokeOther`.

`summarizeAnalytics` does not set `truncated`. The route adds that field.

### Step 2 — `GET` `src/app/api/analytics/route.ts`
New file. Export `GET` only.

Order of operations:

1. `const session = await requireAdminSession()`. If `!session`, return `NextResponse.json({ error: "Unauthorized" }, { status: 401 })`.
2. Read `projectId` with `new URL(request.url).searchParams.get("projectId")` and `parseAnalyticsProjectId`. On `{ ok: false }`, return `NextResponse.json({ error: "Invalid projectId" }, { status: 400 })`.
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

- KPI strip `grid grid-cols-2 gap-4 sm:grid-cols-5`: Active, Deployed, Failed, Backlog, Completion. Completion text is `` `${(summary.requirements.completionRate * 100).toFixed(1)}%` `` and a second line `deployed/total` counts. Card classes match the dashboard KPI cards (`rounded-xl border border-slate-200 bg-white p-4 shadow-sm`).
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
- Coding table: add a `Model` column (header plus cell, and bump the empty-row `colSpan` from `5` to `6`). Cell badge uses `classifyCodingProvider`. `cursor` uses the sky badge classes. `fallback` uses `rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[11px] text-slate-700`.
- Review findings cell: keep `P0: {rev.p0Count} · P1: {rev.p1Count}`. When `rev.modelUsed?.trim()`, add the sky badge after the counts instead of appending the raw string with a middle dot. When `modelUsed` is null, do not add a badge.

Do not change `getRequirementDetail`, `getSafeCursorUrl`, or `getSafePlanTrackingUrl` call sites.

### Step 6 — Engine callback `modelUsed`
`CallbackPayload` in `engine/factory_engine/github/callback.py` already has `modelUsed: str | None = None`. Do not add another field and do not change `post_workflow_callback`.

Add `format_coder_model_used(provider: str | None, model: str | None) -> str | None` to `engine/factory_engine/coders/base.py` next to `CoderResult`:

- Trim both. Treat empty as missing.
- If `model` contains `/`, return `model` unchanged.
- Else if both are present, return `f"{provider}/{model}"`.
- Else return whichever one is present, or `None`.

`engine/factory_engine/stages/code_fix.py`:

- Add an optional `model_used: str | None = None` argument to `_send_fix_callback`.
- Include `modelUsed=model_used` on the `CallbackPayload(...)` call only when `model_used` is non-None. Passing `None` is also fine because `exclude_none=True` drops it; do not pass `""`.
- On the successful dispatch path, after `launch = router.dispatch(...)`, compute `format_coder_model_used(router.last_used_provider or launch.provider, router.last_used_model)` and pass it to the `RUNNING` `_send_fix_callback`. `CoderResult.provider` is the field on `launch`.
- Leave the `FAILED` callback inside the `except` block and the `NEEDS_HUMAN` limit callback without `model_used`.
- Do not change prompt text, attempt counting, protected-path rules, or `stage="coding"`.

`engine/factory_engine/stages/trigger_coder.py`:

- Add the same optional argument to `_send_coding_callback` and set `CallbackPayload.modelUsed`.
- There are four call sites. The two `status="FAILED"` calls (around the `CoderTriggerError` handlers) stay without a model. The two `status="RUNNING"` calls (per-task loop and single-task path) pass a model string.
- For the router path, `launch` is a `CoderResult`. Use `format_coder_model_used(launch.provider, router.last_used_model)`.
- For `use_router=False`, `_dispatch_coder` already returns `CoderResult(provider="cursor", ...)`. Use `format_coder_model_used(launch.provider, model)` where `model` is the same `effective_cursor_model` / `model` argument passed into `_dispatch_coder`.
- Do not change feature slug truncation, `stage="coding"`, or cursor id fields.

New file `engine/tests/test_coder_model_attribution.py`. Offline only (`monkeypatch`, no live HTTP):

- `format_coder_model_used("cursor", "composer-2.5") == "cursor/composer-2.5"`.
- `format_coder_model_used("gemini_cli", None) == "gemini_cli"`.
- `format_coder_model_used("cursor", "cursor/composer-2.5") == "cursor/composer-2.5"`.
- `format_coder_model_used(None, None) is None`.
- Monkeypatch `factory_engine.stages.code_fix.post_workflow_callback` and `factory_engine.stages.trigger_coder.post_workflow_callback` to record payloads. Drive the existing success-path fixtures those modules’ tests already use (stub `CoderRouter.dispatch` to return a `CoderResult` and set `last_used_provider` / `last_used_model` on the router). Assert the recorded `RUNNING` payload’s `modelUsed` and assert `FAILED` payloads have no `modelUsed` key (`model_dump(exclude_none=True)`). If constructing a full `run_trigger_coder` / `run_code_fix` call is too entangled with GitHub, call `_send_coding_callback` / `_send_fix_callback` directly with `repo="octo/example"` and assert the `CallbackPayload` passed to the patched poster. That still proves the wire field. Prefer one full `run_*` success path per stage if the current tests already stub `GitHubClient` and the router; do not open a network socket.

Do not modify stage files outside `code_fix.py` and `trigger_coder.py`. Do not read `os.environ` from the new helper.

### Step 7 — Tests in `src/lib/analytics.test.ts`
Use `node:test` and `node:assert/strict`. Cover, as separate `test()` calls:

- Empty input: every count `0`, both rates `0`, both averages `0`, model arrays empty, failure arrays empty.
- Mixed requirement statuses including `READY_FOR_LOCAL`, `BACKLOG`, and `"ARCHIVED"`: counts and `completionRate` from Acceptance Criterion 4.
- Plan/review model trim and `unknown` grouping; array order when counts tie (model name ascending).
- Coding cursor vs fallback and `fallbackRate` `0.25`, including whitespace-only cursor ids as fallback.
- Review buckets from Acceptance Criterion 6, including approved-plus-failed-tests staying approved, and averages.
- Deployment status and `SKIPPED` smoke isolation.
- Failure cap of 8, 300-character slice, blank skip, non-`FAILED` skip, and newest-first order.
- `parseAnalyticsProjectId`: `null`, `""`, `"3"`, `"0"`, `"-1"`, `"1.5"`, `"abc"`.
- A shape test that `summarizeAnalytics`’s return value has the keys `requirements`, `models`, `reviews`, `deployments`, and `recentFailures` so the page and route cannot drift from the DTO.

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

`npm test` does not boot Next.js, so the `401` / `400` HTTP statuses are verified by code inspection against `requireAdminSession()` and `parseAnalyticsProjectId`, plus `npx tsc --noEmit`. There is no component test runner in `package.json`; the UI is typechecked by `tsc` and `npm run build`.

Confirm the diff does not contain `src/db/schema.ts`, `src/proxy.ts`, `src/app/api/callbacks/workflow/route.ts`, `.github/workflows/**`, `.agent-factory.yml`, or `package.json`.

**Risks & Mitigations:**

- **Auth.** A missing `requireAdminSession()` check would expose pipeline counts and failure text. The route checks the session before `getDb()`. The path stays off `PUBLIC_EXACT_PATHS`. Failure reasons are returned only to the admin session and sliced to 300 characters. They are not written to logs.
- **Authorization.** This app has a single admin session (`ADMIN_USERNAME`), not per-project roles. The `projectId` filter is a data filter, not an ACL. Do not add the route to the public set.
- **Schema.** Persisting coding `modelUsed` would need a nullable column. That is forbidden here. Coding health uses columns that already exist. Callback `modelUsed` is optional and omitted when unknown, so current orchestrator Zod validation still accepts the body.
- **Backward compatibility.** New pages and a new `GET` do not change existing JSON. Detail tables gain a column and badges; existing links remain. `waterfall` remains the null plan label. Engine callbacks add one optional JSON field on the success path only.
- **Timeouts and payload size.** The handler performs a fixed number of indexed reads (requirements plus four `inArray` lookups) and stops at 2000 requirements. It does not call GitHub, an LLM, or `fetch`. No new `AbortController` is required because there is no outbound HTTP. `truncated: true` tells the operator the ratios are partial.
- **Skipped smoke tests.** Mapping `SKIPPED` to passed would hide a gap. The counter keeps `SKIPPED` in its own field.
- **Out-of-order callbacks.** This PR does not consume webhooks. A coding `modelUsed` that arrives on a later event is not stored and cannot move `requirements.status`.
- **Workspace isolation.** Engine edits only add a callback field. They do not write files under `target_dir` or `factory_dir`.

**Rollback:**

Revert the commit. There is no migration, no new environment variable, and no workflow contract change. Existing rows stay valid. In-flight callbacks that include `modelUsed` remain valid if the control plane is rolled back first, because that field is already optional on `callbackSchema`. Rolling back the engine alone simply stops sending the extra field.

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
      "description": "Add a pure summarizeAnalytics helper and node:test coverage; add an admin-only GET /api/analytics with optional projectId and a 2000-row cap; add /analytics and a DashboardClient nav link using existing Tailwind cards; badge plan/review modelUsed and coding cursor vs fallback on the requirement detail page; pass modelUsed on successful code_fix and trigger_coder RUNNING callbacks. Do not modify src/db/schema.ts, src/proxy.ts, the workflow callback route, .github/workflows/**, or root .agent-factory.yml.",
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
        "engine/factory_engine/stages/code_fix.py",
        "engine/factory_engine/stages/trigger_coder.py",
        "engine/tests/test_coder_model_attribution.py"
      ],
      "skills": ["fullstack-next"],
      "acceptance_criteria": [
        "GET /api/analytics returns 401 when requireAdminSession() is null, 400 for a projectId that is not a positive integer, and 200 with zeroed metrics when the filter matches nothing",
        "Summaries count BACKLOG, active pipeline statuses, DEPLOYED plus READY_FOR_LOCAL, and FAILED separately, with completionRate = deployed / total",
        "Plan and review modelUsed values group by trimmed string, blank values as unknown; coding tasks split into cursor vs fallback from cursorAgentId and cursorTrackingUrl with no schema change",
        "Review buckets are mutually exclusive across APPROVED, CHANGES_REQUESTED, testStatus FAILED, PENDING, and other; SKIPPED smoke tests are not counted as passed or failed",
        "/analytics renders KPI cards, model tables, a CSS review bar, and project filtering, and links to / and /backlog; DashboardClient links to /analytics",
        "Successful RUNNING coding and code-fix callbacks include modelUsed such as cursor/composer-2.5 or gemini_cli; FAILED and NEEDS_HUMAN callbacks omit it",
        "npm run lint, npx tsc --noEmit, npm run build, npm test, and cd engine && uv run ruff check . && uv run pytest -v pass with zero errors"
      ]
    }
  ]
}
```
