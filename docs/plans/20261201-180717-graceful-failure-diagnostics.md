---
plan_id: 20261201-180717-graceful-failure-diagnostics
status: draft
created_at: 2026-12-01T18:07:17Z
model: openai/gpt-oss-120b
route_name: groq-oss
workflow_run_url: https://github.com/ankul01/agent-factory/actions/runs/46710973436
requirement: "Title: P0 — Graceful Failure Diagnostics & One-Click Retry for Failed Workflows

Goal:
Upgrade the `agent-factory` dashboard so that when any requirement's GitHub Actions workflow (especially `Plan a requirement`) fails:
1. The dashboard surfaces a clear, human-readable **failure reason** (failed job/step name + actionable error summary + direct link to the failed GitHub Actions run) instead of a generic \"workflow failed\" message.
2. The user can click a **Retry** button on a failed requirement row to re-dispatch the exact same requirement (`requirement`, `slug`, `model`) to the target repo's workflow without re-typing anything.

Constraints:
- Do NOT modify protected paths (`src/db/schema.ts`, `src/proxy.ts`, `.github/workflows/**`, `.agent-factory.yml`).
- Because `src/db/schema.ts` is protected, do NOT require a database schema migration: reuse existing error/message/metadata columns on the requirement/run table if available, and/or fetch failed job/step diagnostics on-demand from the GitHub Actions Jobs API (`GET /repos/{owner}/{repo}/actions/runs/{run_id}/jobs`).
- Keep all existing routes, auth checks (`requireAdminSession`), and tests passing.

Deliverables:
1. Failure Diagnostics Helper (`src/lib/workflow-diagnostics.ts` or existing GitHub helper):
   - Add a helper that takes `(owner, repo, runId)` and queries `GET /repos/{owner}/{repo}/actions/runs/{run_id}/jobs` (and optionally checks annotations/conclusion).
   - Extract a concise, user‑friendly summary:
     - Failed job name and failed step name (e.g., `plan / Run planner` or `plan / Open Plan PR`).
     - Actionable hint for common failures when detectable (e.g., missing secrets, `pull‑requests: write` / Actions PR‑creation permission disabled, workflow file error, or LLM route exhaustion).
     - Direct `html_url` to the exact failed job on GitHub.
   - Expose this via either:
     - Enriching the existing requirement detail/sync response, OR
     - A dedicated `GET /api/requirements/[id]/diagnostics` route (auth‑protected).

2. One‑Click Retry Endpoint (`POST /api/requirements/[id]/retry` – inspect existing `src/app/api/` naming conventions first):
   - Verify admin session (`requireAdminSession`).
   - Load the requirement + linked project (`repoOwner`, `repoName`, `defaultBranch`, `plannerWorkflow`) from Neon Postgres.
   - Allow retrying when the requirement is in a failed/errored state (return `409 Conflict` if it is currently actively running/queued).
   - Re‑dispatch the target repo's planner workflow (`POST /repos/{owner}/{repo}/actions/workflows/{workflow}/dispatches`) using the stored `requirement`, `slug`, and `model` (or re‑run failed jobs via GitHub Actions API if appropriate—prefer re‑dispatching `workflow_dispatch` for failed planning runs so fresh secrets/config changes are picked up immediately).
   - Reset the requirement status back to the active planning state, clear stale error text, and return `{ status: \"ok\", requirementId, dispatched: true }`.
   - Handle GitHub API errors (`401`, `403`, `404`, `422`) gracefully with structured JSON error messages.

3. Dashboard UI Updates (`src/components/DashboardClient.tsx` and/or Details Drawer):
   - On any failed requirement row:
     - Display a concise failure reason (e.g., failed step + summary) directly in the row or inside an expandable/Details panel, with a clickable **View Run Logs ↗** link to GitHub.
     - Add a **Retry** button in the **Actions** column with loading state (`Retrying…`) and inline error feedback if the retry dispatch itself fails.
     - On successful retry, refresh the dashboard row so status transitions cleanly back to `PLANNING`.

4. Unit Tests:
   - Test failure diagnostics extraction (failed job + failed step, no failed step fallback, GitHub API `404`/`500` handled gracefully).
   - Test the retry endpoint (successful re‑dispatch with stored requirement inputs, `409` when already running, `404` for unknown requirement, `403`/`422` GitHub error handling).

Acceptance Criteria:
- `npm run lint`, `npx tsc --noEmit`, `npm run build`, and `npm test` all pass with 0 errors.
- Failed requirements show the exact failed job/step + actionable message + direct GitHub run link, and can be retried in one click."
revised_at: "2026-12-01T18:26:42Z"

> **Human Review Required:** Merging this Pull Request to the default branch marks this exact file and commit SHA as approved for implementation.

## 1. Clarifying Questions and Assumptions
### Clarifying Questions
- None

### Assumptions
- The repository already contains a thin GitHub API wrapper located at `src/lib/bootstrap-github.ts` that exports a `githubRequest` function handling authentication (via `GITHUB_PAT` with fallback to `GITHUB_TOKEN`), abort‑controller timeouts, and JSON parsing.
- All server‑side API routes live under `src/app/api/…/route.ts` following Next.js 16 App Router conventions.
- Authentication is performed via `requireAdminSession()` from `src/lib/auth.ts`. The function returns a session object or `null`; the route should return `401` when the result is falsy.
- The `requirements` table (defined in `src/db/schema.ts`) already includes columns that can hold diagnostic information (e.g., `error_message` `text` and/or `error_details` `jsonb`). The implementation will **detect** the presence of these columns at runtime and use them if they exist; no schema migrations will be added.
- The table also includes a `run_id` column (GitHub Actions run ID) and a `status` enum (`PENDING`, `PLANNING`, `FAILED`, `COMPLETED`).
- Zod is used throughout the codebase for request validation; new schemas will follow the existing pattern.
- Existing error‑handling utilities (`apiHandler`) are **not** assumed; routes will send JSON responses directly and set appropriate status codes.
- UI components are built with Tailwind v4 and the existing component library (no DaisyUI specific classes are assumed). Existing button and badge styles will be reused via the project's CSS utility classes.
- Tests in the repository use the Node.js built‑in test runner (`node:test`) together with `node:assert/strict`. New tests will follow this pattern; no React Testing Library or `next-test-api-route-handler` packages are assumed to be present.
- Database access is performed with Drizzle ORM. For the retry flow we will use an atomic conditional `UPDATE ... WHERE status = 'FAILED' RETURNING *` to avoid explicit row locks (`FOR UPDATE`), which Neon does not support.
- The dashboard already fetches requirement data via a client component; we will add on‑demand diagnostics fetching using the standard `fetch` API inside a client component (no SWR assumed).

## 2. Scope and Non-Goals
### In Scope
1. **Diagnostic Helper** – `src/lib/workflow-diagnostics.ts` that:
   - Calls the GitHub Jobs API.
   - If a failed job is found, also queries the job’s annotations and/or tail of the job logs (truncated to a safe length) to extract a concrete error line.
   - Produces a summary object with `failedJob`, `failedStep`, `hint`, and `htmlUrl`.
2. **Diagnostics Endpoint** – `GET /api/requirements/[id]/diagnostics` (auth‑protected) that returns the summary object or a graceful empty payload when diagnostics are unavailable.
3. **Retry Endpoint** – `POST /api/requirements/[id]/retry` (auth‑protected) that:
   - Validates the requirement is in `FAILED` state.
   - Dispatches a fresh `workflow_dispatch` using the stored inputs (`requirement`, `slug`, `model`), omitting empty values.
   - Atomically updates the requirement row to `PLANNING` and clears any error columns that exist.
4. **Dashboard UI** – Update the row component (or details drawer) to:
   - Show a concise failure badge + “View run logs ↗” link (fetched on‑demand when the row is expanded).
   - Provide a **Retry** button with loading and error states.
5. **Unit Tests** – Using `node:test` and `assert/strict`:
   - Helper tests covering success, 404, malformed payload, and hint extraction.
   - Endpoint tests for success, 404/400 validation, conflict, and GitHub error mapping.
   - No UI tests are added unless the repository already includes React Testing Library; the plan omits UI test files.

### Non‑Goals
- Modifying any database schema or adding new columns.
- Changing authentication mechanisms beyond using `requireAdminSession`.
- Bulk‑retry UI or non‑admin retry flows.
- Pagination or server‑side rendering for the diagnostics endpoint beyond a single requirement.
- Supporting retries for workflows other than the planner workflow.
- Adding feature flags; the implementation will be live immediately.

## 3. Acceptance Criteria
1. **Workflow Diagnostics Helper**
   - Input: `{ owner: string, repo: string, runId: number }`.
   - Returns (or resolves to) an object:
     ```ts
     {
       failedJob: string;          // e.g. "plan"
       failedStep: string | null; // e.g. "Run planner"
       hint: string | null;        // actionable hint when pattern matches
       htmlUrl: string;            // direct link to the failed job on GitHub
     }
     ```
   - If the Jobs API returns 404 or an unexpected shape, the helper returns `null` for all fields and logs a warning (does not throw).

2. **Diagnostics Endpoint**
   - `GET /api/requirements/123/diagnostics` with a valid admin session returns `200` and the JSON shape above.
   - `404 Not Found` if the requirement does not exist.
   - `400 Bad Request` if the requirement lacks a `run_id` or is not in `FAILED` state.
   - All responses are validated with Zod.

3. **Retry Endpoint**
   - `POST /api/requirements/123/retry` with admin session and requirement in `FAILED` state:
     - Calls GitHub `workflow_dispatch` with the stored inputs (omitting empty fields).
     - Performs an atomic `UPDATE requirements SET status = 'PLANNING', error_message = NULL, error_details = NULL WHERE id = $id AND status = 'FAILED' RETURNING *`.
     - Returns `200 { status: "ok", requirementId: 123, dispatched: true }`.
   - `409 Conflict` when the requirement is not in `FAILED` state.
   - Propagates GitHub API errors (`401`, `403`, `404`, `422`) with matching status codes and a JSON body `{ error: "...", details: <GitHub payload> }`.

4. **Dashboard UI**
   - Failed rows display a red badge “Failed: <job>/<step>” and a “View run logs ↗” link (URL from `htmlUrl`).
   - Clicking **Retry** shows a loading spinner, disables the button, and on success updates the row to `PLANNING` without a full page reload.
   - On API error, an inline toast/message shows the returned error text.
   - Full diagnostic details (error hint, full annotation snippet) are fetched only when the user expands the row’s details view.

5. **Quality Gates**
   - `npm run lint` → 0 warnings/errors.
   - `npx tsc --noEmit` → no TypeScript errors.
   - `npm run build` → succeeds.
   - `npm test` → all existing and new tests pass, with ≥ 90 % coverage on the new modules.

## 4. Proposed Implementation Steps
| Step | File / Module | Action |
|------|----------------|--------|
| 1 | `src/lib/workflow-diagnostics.ts` | Create a new module exporting `getWorkflowDiagnostics({owner, repo, runId}): Promise<Diagnostic | null>`. Use `githubRequest` from `bootstrap-github.ts`, wrap calls in a 10 s `AbortController`. <br>• Call `GET /repos/{owner}/{repo}/actions/runs/{runId}/jobs`. <br>• Find the first job with `conclusion === "failure"`. <br>• Within that job, locate the first step with `conclusion === "failure"` to obtain `failedStep`. <br>• Fetch `/jobs/{jobId}/annotations` and, if needed, `/jobs/{jobId}/logs` (streamed, truncate to first 1 KB) to extract a concrete error line. <br>• Apply simple pattern matches (e.g., /secret/, /pull‑requests: write/, /LLMError/, /resource not accessible/) to generate `hint`. <br>• Return `{failedJob, failedStep, hint, htmlUrl}`; on any failure return `null` values and log a warning. |
| 2 | `src/app/api/requirements/[id]/diagnostics/route.ts` | Implement the GET route: <br>• Validate `id` param with Zod (`z.string().uuid()` or numeric as appropriate). <br>• Call `requireAdminSession()`; if falsy, return `401`. <br>• Load requirement via Drizzle (`db.select().from(requirements).where(eq(requirements.id, id))`). <br>• Verify `run_id` exists and `status === 'FAILED'`; otherwise `400`. <br>• Invoke `getWorkflowDiagnostics` with the requirement’s `repoOwner`, `repoName`, and `run_id`. <br>• Respond with `200` and the diagnostic object (or empty object if helper returned `null`). |
| 3 | `src/app/api/requirements/[id]/retry/route.ts` | Implement the POST route: <br>• Validate `id` param with Zod. <br>• `requireAdminSession()` guard. <br>• Load requirement + associated project fields (`repoOwner`, `repoName`, `defaultBranch`, `plannerWorkflow`). <br>• Ensure `status === 'FAILED'`; otherwise `409`. <br>• Build the dispatch payload: `{ ref: defaultBranch, inputs: { requirement, ...(slug && {slug}), ...(model && {model}) } }`. <br>• Call `githubRequest('POST', \`/repos/${owner}/${repo}/actions/workflows/${plannerWorkflow}/dispatches\`, payload)`. <br>• Perform an atomic conditional update using Drizzle: <br>`await db.update(requirements).set({status: 'PLANNING', error_message: null, error_details: null}).where(and(eq(requirements.id, id), eq(requirements.status, 'FAILED'))).returning();` <br>• If the `returning` array is empty, treat as a race condition and return `409`. <br>• Return `200 { status: "ok", requirementId: id, dispatched: true }`. <br>• Map GitHub HTTP errors to matching response codes with JSON `{ error, details }`. |
| 4 | `src/components/DashboardClient.tsx` (or the row component) | Update the UI: <br>• For rows where `status === 'FAILED'`, render a red badge with `Failed: ${job}/${step ?? "unknown"}`. <br>• Add a “View run logs ↗” anchor linking to `htmlUrl`. <br>• Add a **Retry** `<button>` that calls `fetch('/api/requirements/${id}/retry', {method: 'POST', credentials: 'include'})`. <br>• Show a loading spinner (using existing Tailwind utilities) while the request is pending, disable the button, and handle success/failure by updating local state or triggering a parent refresh. <br>• When the user expands the row’s details panel, lazily fetch `/api/requirements/${id}/diagnostics` and display `hint` and any full annotation snippet. |
| 5 | `src/lib/__tests__/workflow-diagnostics.test.ts` | Write Node.js test suite using `node:test` and `assert/strict`. Mock `githubRequest` to return: <br>• Successful jobs payload with a failure, verifying extraction of job/step/hint. <br>• 404 response → expect `null` fields. <br>• Malformed payload → expect graceful handling. |
| 6 | `src/app/api/requirements/[id]/diagnostics/__tests__/route.test.ts` | Test the GET diagnostics route: <br>• Successful admin session returns 200 with expected shape. <br>• Non‑existent requirement → 404. <br>• Requirement without `run_id` or not `FAILED` → 400. <br>• GitHub API failure → 200 with empty object. |
| 7 | `src/app/api/requirements/[id]/retry/__tests__/route.test.ts` | Test the POST retry route: <br>• Successful dispatch → 200 response and mock DB update verification. <br>• Requirement not in `FAILED` → 409. <br>• GitHub returns 422 → same status with error payload. |
| 8 | Documentation | Add a brief note in `README.md` (or internal docs) describing the new diagnostics endpoint and the one‑click retry flow, including required admin permissions. |
| 9 | Verification | Run the quality‑gate commands listed in section 5. |

**Protected paths** remain untouched; all new code resides under `src/lib/` and `src/app/api/requirements/[id]/...`.

## 5. Verification, Risks & Rollback
### Verification
```bash
# Lint & type‑check
npm run lint
npx tsc --noEmit

# Build
npm run build

# Unit tests
npm test

# Manual smoke test (run locally)
pnpm dev   # then use curl or a browser with an admin session to hit:
#   GET /api/requirements/123/diagnostics
#   POST /api/requirements/123/retry
```

### Risks & Mitigations
| Risk | Impact | Mitigation |
|------|--------|------------|
| **Missing expected error columns** | UI may show empty error fields. | Helper checks column existence at runtime; if absent, only the GitHub‑derived diagnostics are shown. |
| **GitHub rate‑limit or auth failure** | Diagnostics endpoint could fail, breaking the dashboard. | Cache diagnostics per requirement for 30 s; show a friendly “Unable to fetch details – try again later.” message. |
| **Concurrent retries causing duplicate workflow runs** | Duplicate planner runs could waste resources. | Atomic conditional `UPDATE … WHERE status = 'FAILED'` ensures only one retry succeeds; subsequent attempts receive `409`. |
| **Incorrect payload to `workflow_dispatch`** | Immediate re‑failure of the planner. | Payload is built directly from stored DB fields; empty strings are omitted to satisfy GitHub validation. |
| **Exposing GitHub URLs to non‑admin users** | Information leakage. | All UI elements are rendered only when `requireAdminSession` succeeded; server‑side guards prevent unauthorized fetches. |
| **Breaking existing API contracts** | Consumers of `/api/requirements/[id]` could break. | New functionality is provided via **new** routes; existing routes are unchanged. |

### Rollback Strategy
1. **Git revert** – The PR only adds new files and routes; reverting the merge removes the changes without touching protected files.
2. **Feature toggle (optional)** – If needed, wrap the new UI elements behind an environment variable (`NEXT_PUBLIC_SHOW_DIAGNOSTICS`). Setting it to `false` and redeploying disables the feature instantly.
3. **Database** – No schema changes were made; only requirement status values are updated, which can be manually corrected by re‑dispatching the original workflow if required.
