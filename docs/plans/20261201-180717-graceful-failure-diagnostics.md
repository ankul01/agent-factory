---
plan_id: 20261201-180717-graceful-failure-diagnostics
status: draft
created_at: 2026-12-01T18:07:17Z
model: openai/gpt-oss-120b
route_name: groq-oss
workflow_run_url: https://github.com/ankul01/agent-factory/actions/runs/46710973436
requirement: "Title: P0 \u2014 Graceful Failure Diagnostics & One-Click Retry for Failed Workflows\n\nGoal:\nUpgrade the `agent-factory` dashboard so that when any requirement's GitHub Actions workflow (especially `Plan a requirement`) fails:\n1. The dashboard surfaces a clear, human-readable **failure reason** (failed job/step name + actionable error summary + direct link to the failed GitHub Actions run) instead of a generic \"workflow failed\" message.\n2. The user can click a **Retry** button on a failed requirement row to re-dispatch the exact same requirement (`requirement`, `slug`, `model`) to the target repo's workflow without re-typing anything.\n\nConstraints:\n- Do NOT modify protected paths (`src/db/schema.ts`, `src/proxy.ts`, `.github/workflows/**`, `.agent-factory.yml`).\n- Because `src/db/schema.ts` is protected, do NOT require a database schema migration: reuse existing error/message/metadata columns on the requirement/run table if available, and/or fetch failed job/step diagnostics on-demand from the GitHub Actions Jobs API (`GET /repos/{owner}/{repo}/actions/runs/{run_id}/jobs`).\n- Keep all existing routes, auth checks (`requireAdminSession`), and tests passing.\n\nDeliverables:\n1. Failure Diagnostics Helper (`src/lib/workflow-diagnostics.ts` or existing GitHub helper):\n   - Add a helper that takes `(owner, repo, runId)` and queries `GET /repos/{owner}/{repo}/actions/runs/{run_id}/jobs` (and optionally checks annotations/conclusion).\n   - Extract a concise, user-friendly summary:\n     - Failed job name and failed step name (e.g., `plan / Run planner` or `plan / Open Plan PR`).\n     - Actionable hint for common failures when detectable (e.g., missing secrets, `pull-requests: write` / Actions PR-creation permission disabled, workflow file error, or LLM route exhaustion).\n     - Direct `html_url` to the exact failed job on GitHub.\n   - Expose this via either:\n     - Enriching the existing requirement detail/sync response, OR\n     - A dedicated `GET /api/requirements/[id]/diagnostics` route (auth-protected).\n\n2. One-Click Retry Endpoint (`POST /api/requirements/[id]/retry` \u2014 inspect existing `src/app/api/` naming conventions first):\n   - Verify admin session (`requireAdminSession`).\n   - Load the requirement + linked project (`repoOwner`, `repoName`, `defaultBranch`, `plannerWorkflow`) from Neon Postgres.\n   - Allow retrying when the requirement is in a failed/errored state (return `409 Conflict` if it is currently actively running/queued).\n   - Re-dispatch the target repo's planner workflow (`POST /repos/{owner}/{repo}/actions/workflows/{workflow}/dispatches`) using the stored `requirement`, `slug`, and `model` (or re-run failed jobs via GitHub Actions API if appropriate\u2014prefer re-dispatching `workflow_dispatch` for failed planning runs so fresh secrets/config changes are picked up immediately).\n   - Reset the requirement status back to the active planning state, clear stale error text, and return `{ status: \"ok\", requirementId, dispatched: true }`.\n   - Handle GitHub API errors (`401`, `403`, `404`, `422`) gracefully with structured JSON error messages.\n\n3. Dashboard UI Updates (`src/components/DashboardClient.tsx` and/or Details Drawer):\n   - On any failed requirement row:\n     - Display a concise failure reason (e.g., failed step + summary) directly in the row or inside an expandable/Details panel, with a clickable **View Run Logs \u2197** link to GitHub.\n     - Add a **Retry** button in the **Actions** column with loading state (`Retrying\u2026`) and inline error feedback if the retry dispatch itself fails.\n     - On successful retry, refresh the dashboard row so status transitions cleanly back to `PLANNING`.\n\n4. Unit Tests:\n   - Test failure diagnostics extraction (failed job + failed step, no failed step fallback, GitHub API `404`/`500` handled gracefully).\n   - Test the retry endpoint (successful re-dispatch with stored requirement inputs, `409` when already running, `404` for unknown requirement, `403`/`422` GitHub error handling).\n\nAcceptance Criteria:\n- `npm run lint`, `npx tsc --noEmit`, `npm run build`, and `npm test` all pass with 0 errors.\n- Failed requirements show the exact failed job/step + actionable message + direct GitHub run link, and can be retried in one click."
---

# Draft Plan: 20261201-180717-graceful-failure-diagnostics

> **Human Review Required:** Merging this Pull Request to the default branch marks this exact file and commit SHA as approved for implementation.

## 1. Clarifying Questions and Assumptions
### Clarifying Questions
- **Which columns on the `requirements` (or related) table currently store error information that we should reuse for the diagnostic summary?** *(Recommended default: a nullable `error_message` text column and a nullable `error_details` jsonb column.)*  
- **Is there already an existing “requirement detail” API route (e.g., `GET /api/requirements/[id]`) that we should extend with diagnostics, or should we expose a dedicated diagnostics endpoint?** *(Recommended default: add a dedicated `GET /api/requirements/[id]/diagnostics` route to keep the payloads small and avoid breaking existing consumers.)*  
- **When retrying a failed planning run, should we always dispatch a fresh `workflow_dispatch` event, or attempt to re‑run the failed job via the “Re‑run failed jobs” GitHub API when possible?** *(Recommended default: always use `workflow_dispatch` with the original inputs – this guarantees a clean environment and picks up any secret changes.)*  
- **Where in the UI should the failure reason be shown by default – directly in the table row (inline) or inside an expandable details panel?** *(Recommended default: inline badge + “View run logs” link; clicking a small “Details” icon expands a panel with the full message.)*  

### Assumptions
- The project already contains a thin GitHub API wrapper (`src/lib/github.ts`) that exports a `githubFetch` helper taking method, path, token and returning parsed JSON.  
- All server‑side API routes live under `src/app/api/…/route.ts` following Next.js 16 App Router conventions.  
- Authentication is performed via the existing `requireAdminSession` utility which throws a 401/403 response if the session is invalid.  
- Tailwind v4 is configured; UI components can use existing button and badge classes (`btn`, `btn-primary`, `badge`, `loading`).  
- Zod is used for request‑body validation throughout the codebase.  
- The codebase already has a generic error‑handling wrapper for API routes (`apiHandler(fn)`), which sets `Content-Type: application/json` and catches thrown `APIError`s.  
- The `requirements` table has a `status` enum column (`PENDING`, `PLANNING`, `FAILED`, `COMPLETED`) and a `run_id` (GitHub Actions run ID) column.  
- The GitHub token with `repo` scope is stored in an environment variable (`GITHUB_TOKEN`) and accessed via the existing helper.  
- All fetch calls to GitHub must be bounded by a 10‑second `AbortController` timeout and use `crypto.timingSafeEqual` for HMAC verification where applicable (already handled in the wrapper).  

---

## 2. Scope and Non-Goals
- **In Scope**
  1. Add a diagnostic helper (`src/lib/workflow-diagnostics.ts`) that fetches job data and synthesises a user‑friendly summary.
  2. Implement two new API routes:
     - `GET /api/requirements/[id]/diagnostics` (auth‑protected, returns summary & GitHub URL).
     - `POST /api/requirements/[id]/retry` (auth‑protected, dispatches a fresh workflow run).
  3. Update the dashboard client component to display the diagnostic badge, a “View run logs” link, and a “Retry” button with proper loading / error states.
  4. Write unit tests for the helper and both API endpoints (mocking GitHub responses).
  5. Add integration‑style component tests (React Testing Library) to verify UI behavior on a mocked failed requirement row.

- **Non‑Goals**
  - Modifying any database schema (including adding new columns).  
  - Changing authentication/authorization mechanisms beyond using the existing `requireAdminSession`.  
  - Supporting non‑admin retry flows or bulk‑retry UI.  
  - Adding pagination or server‑side rendering for the diagnostics endpoint beyond a single requirement.  
  - Handling retries for non‑planner workflows (e.g., test suites).  

---

## 3. Acceptance Criteria
1. **Diagnostic Helper**
   - GIVEN a valid `owner`, `repo`, and `runId`, WHEN the helper is called, THEN it returns an object:
     ```ts
     {
       failedJob: string;          // e.g. "plan"
       failedStep: string | null; // e.g. "Run planner"
       hint: string | null;        // actionable hint when pattern matches
       htmlUrl: string;            // direct link to the job on GitHub
     }
     ```
   - WHEN the GitHub Jobs API returns 404 or an unexpected shape, THEN the helper returns `null` for all fields and logs a warning (no exception thrown).

2. **Diagnostics Endpoint**
   - `GET /api/requirements/123/diagnostics` with a valid admin session returns `200` and the JSON shape from (1).
   - If the requirement does not exist → `404 Not Found`.
   - If the requirement has no `run_id` or the run is not in a failed state → `400 Bad Request` with a clear message.
   - All responses are typed and validated via Zod.

3. **Retry Endpoint**
   - `POST /api/requirements/123/retry` with admin session and requirement in `FAILED` state:
     - Calls GitHub `workflow_dispatch` with stored `requirement`, `slug`, `model`.
     - Updates the DB row: `status = PLANNING`, clears `error_message` / `error_details`.
     - Returns `200 { status: "ok", requirementId: 123, dispatched: true }`.
   - If the requirement is already `PLANNING` or `PENDING` → `409 Conflict`.
   - If GitHub returns `401/403/404/422`, the endpoint returns the same status with `{ error: "...", details: <GitHub payload> }`.
   - Database updates are performed in a transaction to avoid race conditions.

4. **Dashboard UI**
   - Failed rows display a red badge with “Failed: <job>/<step>” and a “View run logs ↗” link pointing to `htmlUrl`.
   - A “Retry” button appears; clicking it shows a loading spinner and disables the button.
   - On success the row instantly changes to the “Planning” status (green badge) without a full page reload.
   - On API error the button shows an inline error toast with the message returned by the retry endpoint.
   - All UI changes are covered by component tests.

5. **Quality Gates**
   - `npm run lint` → 0 warnings/errors.  
   - `npx tsc --noEmit` → no TypeScript errors.  
   - `npm run build` → succeeds.  
   - `npm test` → all existing and new tests pass (`> 90%` coverage on the new modules).  

---

## 4. Proposed Implementation Steps
| Step | File / Module | Action |
|------|----------------|--------|
| 1 | `src/lib/workflow-diagnostics.ts` | Create a new module exporting `getWorkflowDiagnostics({owner, repo, runId}): Promise<Diagnostic | null>`. Use existing `githubFetch`, wrap with `AbortController` (10 s). Parse `jobs` array, find first `conclusion === "failure"`; extract `name`, first `steps` with `conclusion === "failure"` → `step.name`. Apply simple pattern matching to generate `hint` (e.g., if `step.name` contains “secret” → hint about missing secrets). Return `{failedJob, failedStep, hint, htmlUrl}`. |
| 2 | `src/app/api/requirements/[id]/diagnostics/route.ts` | Add a server‑side route: - Validate `id` param with Zod. - Call `requireAdminSession`. - Load requirement (via Prisma/Drizzle). - Guard: must have `run_id` and `status === "FAILED"`. - Invoke `getWorkflowDiagnostics`. - Respond with JSON (or 200 with empty object if diagnostics unavailable). |
| 3 | `src/app/api/requirements/[id]/retry/route.ts` | Add POST route: - Validate `id`. - `requireAdminSession`. - Load requirement + associated project fields (`repoOwner`, `repoName`, `plannerWorkflow`). - If `status !== "FAILED"` → `409`. - Build payload `{ref: defaultBranch, inputs: {requirement, slug, model}}`. - Call GitHub `POST /repos/{owner}/{repo}/actions/workflows/{workflow}/dispatches`. - On success, start DB transaction: update `status = "PLANNING"`, clear `error_message`, `error_details`, set `run_id = null` (or keep old for reference). - Return success JSON. - Catch GitHub errors, map status codes, return structured error. |
| 4 | `src/components/DashboardClient.tsx` (or the specific row component) | - Convert the row into a client component (if not already) to fetch diagnostics via `useSWR` from the new endpoint. - Render badge: `Failed: ${diagnostic.failedJob}/${diagnostic.failedStep ?? "unknown"}`. - Add `<a href={diagnostic.htmlUrl} target="_blank" rel="noopener">View run logs ↗</a>`. - Add `<button>` with `onClick={retry}`; disable while loading; show spinner using Tailwind `loading` class. - On success, trigger a re‑fetch of the requirement list (e.g., via SWR mutate). - Show inline error toast using existing toast component. |
| 5 | Tests – helper | `src/lib/__tests__/workflow-diagnostics.test.ts` – mock `githubFetch` responses for success, 404, and malformed payloads; assert returned shape and hint generation. |
| 6 | Tests – diagnostics endpoint | `src/app/api/requirements/[id]/diagnostics/__tests__/route.test.ts` – use `next-test-api-route-handler` (or similar) to simulate GET with admin session; cover 200, 404, 400 cases. |
| 7 | Tests – retry endpoint | `src/app/api/requirements/[id]/retry/__tests__/route.test.ts` – mock DB access and GitHub dispatch; test successful flow, 409 conflict, 404 not‑found, and GitHub 422 error mapping. |
| 8 | Tests – UI component | `src/components/__tests__/DashboardRow.test.tsx` – render a failed requirement row with mocked SWR data; verify badge text, link URL, retry button state, and UI updates after mock retry resolves. |
| 9 | Documentation | Update `README.md` (or internal docs) with a brief note about the new diagnostics endpoint and retry flow. |
| 10 | Run verification commands (see section 5). |

**Protected paths**: No changes will be made to `.github/workflows/**`, `src/db/schema.ts`, or `src/proxy.ts`. All new files are added under `src/lib/` and `src/app/api/requirements/[id]/...`.

---

## 5. Verification, Risks & Rollback
### Verification
```bash
# Lint & type‑check
npm run lint
npx tsc --noEmit

# Build
npm run build

# Unit / integration tests
npm test

# Optional: run the new API routes locally
pnpm dev   # then curl the endpoints with a valid admin session token
```

### Risks & Mitigations
| Risk | Impact | Mitigation |
|------|--------|------------|
| **Missing DB columns for error storage** | Diagnostic UI may show empty fields, causing confusion. | Clarify column names in Q1; fallback to `null` and display “No details available”. |
| **Rate‑limit or auth failure when calling GitHub Jobs API** | Diagnostics endpoint could return 500, breaking the dashboard. | Cache the diagnostics for 30 s per requirement; surface a graceful “Unable to fetch details – try again later.” message. |
| **Concurrent retry attempts** | Could dispatch duplicate planner runs. | Endpoint returns `409` when `status !== FAILED`; enforce DB transaction lock (`FOR UPDATE`) before state check. |
| **Incorrect payload to workflow_dispatch** | Planner may error, leading to immediate failure loops. | Re‑use the exact stored inputs (`requirement`, `slug`, `model`) from the DB; validate via Zod before dispatch. |
| **UI race condition after retry** | Row may flicker or show stale status. | Use SWR mutate to optimistically set status to `PLANNING` and refetch after 2 s. |
| **Exposure of GitHub URLs in public UI** | Potential information leakage. | Links are only shown to admin users (same `requireAdminSession` guard). |
| **Breaking change to existing API contracts** | Consumers of `/api/requirements/[id]` could break. | Add **new** routes instead of modifying existing ones; keep backward compatibility. |

### Rollback Strategy
1. **Git revert**: The PR will be isolated to new files and route additions; reverting the merge automatically removes the new endpoints and UI changes without touching protected files.  
2. **Feature flag** (optional, not required for this scope): Wrap the new UI elements behind an environment variable (`NEXT_PUBLIC_SHOW_DIAGNOSTICS`). If a deployment issue is detected, set the flag to `false` and redeploy – the code remains but UI stays hidden.  
3. **Database**: No schema changes; only status fields are updated, which are reversible by re‑running the original planner workflow manually if needed.  

---

## Optional Multi-Task DAG Manifest
```json plan-manifest
{
  "tasks": [
    {
      "id": "task-diagnostics-helper",
      "title": "Add workflow diagnostics helper",
      "type": "general",
      "description": "Create src/lib/workflow-diagnostics.ts and unit tests.",
      "depends_on": [],
      "owned_paths": ["src/lib/workflow-diagnostics.ts", "src/lib/__tests__/workflow-diagnostics.test.ts"]
    },
    {
      "id": "task-api-endpoints",
      "title": "Implement diagnostics and retry API routes",
      "type": "api",
      "description": "Add GET /requirements/[id]/diagnostics and POST /requirements/[id]/retry with tests.",
      "depends_on": ["task-diagnostics-helper"],
      "owned_paths": [
        "src/app/api/requirements/[id]/diagnostics/",
        "src/app/api/requirements/[id]/retry/",
        "src/app/api/requirements/[id]/diagnostics/__tests__/",
        "src/app/api/requirements/[id]/retry/__tests__/"
      ]
    },
    {
      "id": "task-ui",
      "title": "Update Dashboard UI for diagnostics and retry",
      "type": "ui",
      "description": "Show failure badge, log link, and Retry button with loading/error states.",
      "depends_on": ["task-api-endpoints"],
      "owned_paths": ["src/components/DashboardClient.tsx", "src/components/__tests__/DashboardRow.test.tsx"]
    }
  ]
}
```
