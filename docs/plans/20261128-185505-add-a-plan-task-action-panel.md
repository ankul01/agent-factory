---
plan_id: 20261128-185505-add-a-plan-task-action-panel
status: draft
created_at: 2026-11-28T18:55:05Z
model: gemini-4-hydrogen
route_name: gemini-hydrogen
workflow_run_url: https://github.com/ankul01/agent-factory/actions/runs/46177457304
requirement: "Add a Plan Task & Action Panel to the agent-factory dashboard so users can inspect the atomic tasks from a plan's `.plan.json` manifest and trigger plan/code actions directly from the UI without leaving the dashboard.\n\nScope & Deliverables:\n1. API Route (`src/app/api/plans/manifest/route.ts`):\n   - `GET /api/plans/manifest?owner=<owner>&repo=<repo>&planPath=<path>&ref=<branch>`: Fetches the companion `.plan.json` file for a plan from GitHub using the existing server-side GitHub token, validates the response with Zod (matching `plan_id`, `slug`, `requirement`, and `tasks[]` with `id`, `title`, `type`, `description`, `depends_on`, `owned_paths`, `skills`, `acceptance_criteria`), and returns `{ manifest, available: true }` (or `{ manifest: null, available: false }` cleanly on 404).\n   - `POST /api/plans/actions/route.ts` (or `POST` handler in the same route group): Accepts `{ owner, repo, prNumber, action: \"revise\" | \"fix\" | \"approve-merge\", feedback?: string }`, validates with Zod, and triggers the corresponding GitHub PR action (posting `/revise <feedback>`, posting `/fix <feedback>`, or merging the approved Plan PR via GitHub API) with explicit `AbortController` timeouts and user-safe error responses.\n\n2. UI Component (`src/components/plan-task-panel.tsx`):\n   - Renders the parsed `.plan.json` task list for a requirement, showing each task's `id`, `title`, color-coded `type` badge (`ui`, `api`, `db`, `engine`, `infra`, `general`), `depends_on` chips, `owned_paths`, and collapsible `acceptance_criteria`.\n   - Includes an inline action bar allowing the user to submit `/revise` feedback on a draft Plan PR, approve & merge the Plan PR to trigger coding agents, or submit `/fix` feedback on an open Code PR\u2014with explicit loading, empty (no `.plan.json` yet), and error states.\n   - Mobile-first responsive layout using existing Tailwind v4 design tokens and full keyboard/ARIA accessibility.\n\nHard Constraints:\n- Do NOT modify `.github/workflows/**`, `.agent-factory.yml`, `src/proxy.ts`, or `src/db/schema.ts`.\n- Decompose the plan into 2 independent Wave-1 tasks in the `json plan-manifest` block (`task-api` owning `src/app/api/plans/**` and `task-ui` owning `src/components/plan-task-panel.tsx`) so both can run in parallel cleanly."
---

# Draft Plan: 20261128-185505-add-a-plan-task-action-panel

> **Human Review Required:** Merging this Pull Request to the default branch marks this exact file and commit SHA as approved for implementation.

## 1. Clarifying Questions and Assumptions

### Clarifying Questions
- None (all behavioral defaults below are safely bounded and reversible; if an existing dashboard page must mount `<PlanTaskPanel />` in this same PR, a third integration task owning that page route can be added after Wave 1).

### Assumptions
1. **Authentication & Route Protection:** The existing `src/proxy.ts` gate protects dashboard and `/api/*` routes at the edge, and must not be modified. As defense-in-depth, both new API route handlers will verify the active dashboard session (using the repository's existing server-side auth utility) before calling GitHub and fail closed with `401 Unauthorized` if unauthenticated.
2. **Server-Side GitHub Credentials:** A server-side GitHub token (e.g., `GITHUB_TOKEN` or the project's existing GitHub API helper) is available in the Next.js server runtime and is never exposed via `NEXT_PUBLIC_*` variables or error payloads.
3. **Parallel Wave-1 Contract:** Because `task-api` (`src/app/api/plans/**`) and `task-ui` (`src/components/plan-task-panel.tsx`) execute concurrently with disjoint `owned_paths`, both tasks implement the exact HTTP request/response JSON contracts defined in Section 4 without introducing cross-task imports or modifying shared files outside their owned paths.
4. **Manifest Path Normalization:** `planPath` passed to `GET /api/plans/manifest` may point either to the markdown plan file (e.g., `docs/plans/my-feature.md`) or directly to the companion `.plan.json` file (e.g., `docs/plans/my-feature.plan.json`); the server normalizes `.md` to `.plan.json` after validating against path traversal.
5. **Merge Behavior:** The `"approve-merge"` action merges the Plan PR directly via the GitHub Pull Requests Merge API (`PUT /repos/{owner}/{repo}/pulls/{pull_number}/merge`) using the configured server-side token, assuming repository merge settings permit API merges once required checks pass.
6. **Dashboard Mounting Boundary:** Within the two-task Wave-1 constraint (`src/app/api/plans/**` and `src/components/plan-task-panel.tsx`), `task-ui` delivers the self-contained, exported `<PlanTaskPanel />` component; wiring `<PlanTaskPanel />` into an existing `src/app/**` dashboard page is deferred unless scheduled as a downstream integration step.

## 2. Scope and Non-Goals

- **In Scope:**
  - `GET /api/plans/manifest` (`src/app/api/plans/manifest/route.ts`): Validates query params (`owner`, `repo`, `planPath`, `ref`) with Zod, fetches the companion `.plan.json` from the GitHub Contents API with an explicit `AbortController` timeout, validates the parsed manifest schema with Zod, and returns `{ manifest, available: true }` or `{ manifest: null, available: false }` cleanly on 404.
  - `POST /api/plans/actions` (`src/app/api/plans/actions/route.ts`): Validates JSON body (`owner`, `repo`, `prNumber`, `action`, `feedback`) with Zod, enforces action-specific feedback rules, executes GitHub PR issue comments (`/revise <feedback>`, `/fix <feedback>`) or PR merge (`approve-merge`) with explicit `AbortController` timeouts, and returns structured, user-safe JSON responses.
  - `PlanTaskPanel` (`src/components/plan-task-panel.tsx`): Accessible, mobile-first `"use client"` component displaying parsed `.plan.json` tasks (`id`, `title`, color-coded `type` badge, `description`, `depends_on` chips, `owned_paths`, collapsible `acceptance_criteria`) and an inline action bar for `/revise`, `approve-merge`, and `/fix` with loading, empty, and error states.
- **Non-Goals:**
  - Modifying `.github/workflows/**`, `.agent-factory.yml`, `src/proxy.ts`, or `src/db/schema.ts`.
  - Modifying `engine/` Python stages or `.plan.json` generation logic.
  - Adding database persistence or caching tables for `.plan.json` manifests (reads directly from GitHub via `ref`).
  - Rendering raw markdown plans or editing `.plan.json` files directly from the browser.

## 3. Acceptance Criteria

1. **Manifest Retrieval (Happy Path):**
   - **Given** an authenticated request `GET /api/plans/manifest?owner=acme&repo=app&planPath=docs/plans/feat.md&ref=feat-branch` where `docs/plans/feat.plan.json` exists on `feat-branch` and matches the Zod schema (`plan_id`, `slug`, `requirement`, `tasks[]` with `id`, `title`, `type`, `description`, `depends_on`, `owned_paths`, `skills`, `acceptance_criteria`),
   - **Then** the route returns HTTP `200` with `{ "manifest": { ... }, "available": true }`.
2. **Manifest Not Yet Available (404):**
   - **Given** a valid request to `GET /api/plans/manifest` where the companion `.plan.json` file returns `404` from GitHub,
   - **Then** the route returns HTTP `200` with `{ "manifest": null, "available": false }` (never treating a missing `.plan.json` as a `500` server error).
3. **Manifest Input & Schema Validation:**
   - **Given** missing/invalid query parameters (e.g., `planPath` containing `..`, leading `/`, or invalid `owner`/`repo` characters) or a malformed `.plan.json` payload on GitHub,
   - **Then** `GET /api/plans/manifest` returns HTTP `400` (invalid input) or `422` (invalid upstream manifest structure) with a safe `{ "error": string }` payload and zero secret/stack-trace leakage.
4. **Plan & Code PR Actions:**
   - **Given** a valid `POST /api/plans/actions` payload:
     - `action: "revise"` with non-empty `feedback`: posts `/revise <feedback>` to the PR's GitHub issue comments endpoint and returns HTTP `200` `{ "ok": true, "action": "revise" }`.
     - `action: "fix"` with non-empty `feedback`: posts `/fix <feedback>` to the PR's GitHub issue comments endpoint and returns HTTP `200` `{ "ok": true, "action": "fix" }`.
     - `action: "approve-merge"`: triggers GitHub PR merge on `prNumber` and returns HTTP `200` `{ "ok": true, "action": "approve-merge", "merged": true }`.
   - **Given** `"revise"` or `"fix"` with missing/whitespace-only `feedback`, or an invalid `prNumber` (`<= 0` or non-integer),
   - **Then** the route returns HTTP `400` without calling GitHub.
5. **Fail-Closed Auth & Upstream Timeout Handling:**
   - **Given** an unauthenticated request or a GitHub upstream call exceeding the timeout (e.g., 10 seconds via `AbortController`),
   - **Then** the API returns `401` (unauthenticated) or `504` (timeout) with a sanitized message; no `GITHUB_TOKEN` value or raw upstream trace appears in the response body.
6. **UI Component States & Rendering:**
   - **Given** `<PlanTaskPanel />` rendered in a browser across mobile (`375px`) and desktop (`1280px`) viewports:
     - Displays an accessible loading state (`aria-busy="true"`) while fetching `/api/plans/manifest`.
     - Displays a clear empty state when `available: false` ("No `.plan.json` task manifest found for this plan yet.").
     - Displays an error banner (`role="alert"`) with a Retry button if fetching fails.
     - Renders each task with `id`, `title`, color-coded `type` badge (`ui`, `api`, `db`, `engine`, `infra`, `general`), `description`, `depends_on` chips, `owned_paths`, and keyboard-operable collapsible `acceptance_criteria` (`aria-expanded`).
     - Renders the inline action bar supporting `/revise`, `Approve & Merge Plan`, and `/fix` with disabled pending states, validation for empty feedback, and live status feedback (`role="status"` / `role="alert"`).

## 4. Proposed Implementation Steps

### Protected Paths (Do Not Modify)
- `.github/workflows/**`
- `.agent-factory.yml`
- `src/proxy.ts`
- `src/db/schema.ts`

### Step 1 (`task-api`): Implement `GET /api/plans/manifest` (`src/app/api/plans/manifest/route.ts`)
1. **Auth & Token Guard:**
   - Verify active session/auth via the existing server-side auth mechanism (failing closed with `401` if absent).
   - Read server-side `GITHUB_TOKEN` (failing closed with `500` `{ error: "GitHub integration is not configured." }` without exposing env var details if missing).
2. **Zod Input Validation:**
   - Parse `request.nextUrl.searchParams` for `owner`, `repo`, `planPath`, and `ref`:
     - `owner` and `repo`: strict regex `^[A-Za-z0-9_.-]+$`, length `1..100`.
     - `ref`: non-empty string `1..255`, rejecting whitespace, control chars, or `..`.
     - `planPath`: non-empty string `1..500`, rejecting `..`, leading `/`, backslashes `\`, and query/hash fragments. Normalize trailing `.md` to `.plan.json` (and reject if the normalized path does not end with `.plan.json`).
3. **GitHub Fetch with `AbortController`:**
   - Encode path segments safely (`encodeURIComponent` per segment) and request `GET https://api.github.com/repos/${owner}/${repo}/contents/${encodedPath}?ref=${encodeURIComponent(ref)}` with `Accept: application/vnd.github.raw+json` (or decode base64 JSON content if standard JSON is returned) and `Authorization: Bearer ${token}`.
   - Enforce a 10s `AbortController` timeout cleared in a `finally` block (`clearTimeout`).
   - On HTTP `404` from GitHub, return `NextResponse.json({ manifest: null, available: false }, { status: 200 })`.
   - On `AbortError`, return `504`; on GitHub `401`/`403`/`429`, return a sanitized `502`/`429` error without echoing tokens or upstream headers.
4. **Manifest Zod Validation:**
   - Validate the parsed JSON against `PlanManifestSchema`:
     - `plan_id`: `z.string().min(1)`
     - `slug`: `z.string().min(1)`
     - `requirement`: `z.string()`
     - `tasks`: `z.array(PlanTaskSchema)` where each task has:
       - `id`: `z.string().min(1)`
       - `title`: `z.string().min(1)`
       - `type`: `z.enum(["ui", "api", "db", "engine", "infra", "general"])`
       - `description`: `z.string()`
       - `depends_on`: `z.array(z.string())`
       - `owned_paths`: `z.array(z.string())`
       - `skills`: `z.array(z.string())`
       - `acceptance_criteria`: `z.array(z.string())`
   - Return HTTP `200` `{ manifest, available: true }` on success, or `422` `{ error: "Invalid .plan.json manifest format." }` if Zod validation or JSON parsing fails.

### Step 2 (`task-api`): Implement `POST /api/plans/actions` (`src/app/api/plans/actions/route.ts`)
1. **Auth & Input Validation:**
   - Enforce the same fail-closed server-side auth check and `GITHUB_TOKEN` guard.
   - Parse request JSON safely (`try/catch` returning `400` on malformed JSON) and validate with Zod:
     - `owner`, `repo`: `^[A-Za-z0-9_.-]+$`
     - `prNumber`: `z.number().int().positive()`
     - `action`: `z.enum(["revise", "fix", "approve-merge"])`
     - `feedback`: `z.string().max(4000).optional()`
   - Enforce `.superRefine`: if `action === "revise"` or `action === "fix"`, `feedback?.trim()` must be non-empty; otherwise return `400`.
2. **GitHub API Dispatch with `AbortController`:**
   - Wrap GitHub fetch in a 10s `AbortController` cleaned up in `finally`.
   - For `"revise"` / `"fix"`:
     - `POST https://api.github.com/repos/${owner}/${repo}/issues/${prNumber}/comments` with body `{ body: `/${action} ${feedback.trim()}` }`.
     - Return `200` `{ ok: true, action }`.
   - For `"approve-merge"`:
     - `PUT https://api.github.com/repos/${owner}/${repo}/pulls/${prNumber}/merge` with `{ merge_method: "squash" }` (or default repository merge method if omitted; squash/merge cleanly handles single-PR merges—using `{}` lets GitHub apply the repo's default allowed merge method, avoiding 405 errors when a specific method is disabled).
     - Handle GitHub `404` -> `404` ("Pull request not found"), `405`/`409`/`422` -> `409` ("Pull request cannot be merged in its current state—check branch protection, conflicts, or draft status."), and `AbortError` -> `504`.
     - Return `200` `{ ok: true, action: "approve-merge", merged: true }`.

### Step 3 (`task-ui`): Implement `PlanTaskPanel` (`src/components/plan-task-panel.tsx`)
1. **Component Props & Local Types (Self-Contained):**
   - Export TypeScript interfaces (`PlanTask`, `PlanManifest`, `PlanTaskType`, `PlanActionType`, `PlanTaskPanelProps`) matching the API contract in Steps 1–2:
     - `owner: string`
     - `repo: string`
     - `planPath: string`
     - `gitRef: string` (branch/ref for manifest fetch)
     - `planPrNumber?: number | null`
     - `planPrState?: "draft" | "open" | "merged" | "closed"`
     - `codePrNumber?: number | null`
     - `codePrState?: "open" | "merged" | "closed"`
     - `onActionSuccess?: (action: PlanActionType) => void`
2. **Data Fetching & Lifecycle:**
   - Client leaf component (`"use client"`).
   - Fetch `/api/plans/manifest?owner=...&repo=...&planPath=...&ref=...` using `URLSearchParams` and `AbortController` in `useEffect` (aborting on unmount or prop change; ignore `AbortError`).
   - Support manual `Retry` callback when an error occurs.
3. **UI Structure, States & Styling (Tailwind v4):**
   - **Loading State:** Accessible skeleton/loading container with `aria-busy="true"` and descriptive `sr-only` text.
   - **Empty State (`available === false`):** Clean muted card explaining no `.plan.json` manifest is available for the branch yet, while still permitting `/revise` or `Approve & Merge Plan` if a `planPrNumber` is open/draft.
   - **Error State:** `role="alert"` banner with sanitized message and keyboard-focusable `Retry` button.
   - **Manifest Header & Task List:**
     - Display `manifest.plan_id`, `manifest.slug`, task count summary, and `manifest.requirement`.
     - Render ordered task cards (responsive grid/stack `grid-cols-1 gap-3`) showing:
       - Monospace `task.id` + `task.title`
       - Color-coded `task.type` badge with high-contrast Tailwind v4 semantic tokens (`ui`, `api`, `db`, `engine`, `infra`, `general`)
       - `task.description`
       - `depends_on` chips (or `"None (Wave 1)"` indicator when empty)
       - `owned_paths` rendered as wrap-safe monospace badges (`break-all`)
       - `skills` tags when non-empty
       - Collapsible `acceptance_criteria` controlled by a `<button type="button" aria-expanded={...} aria-controls={...}>` (or native `<details>`/`<summary>`) with clear item count.
   - **Inline Action Bar:**
     - **Plan PR Controls** (shown when `planPrNumber` is provided and `planPrState` is `"draft"` or `"open"`):
       - Accessible `<label>` + `<textarea>`/`<input>` for `/revise` feedback, `Request Revision (/revise)` submit button (disabled when feedback is empty or an action is in flight).
       - `Approve & Merge Plan` button calling `POST /api/plans/actions` with `action: "approve-merge"` (with inline confirmation toggle or double-click guard to prevent accidental merges).
     - **Code PR Controls** (shown when `codePrNumber` is provided and `codePrState === "open"`):
       - Accessible `<label>` + `<textarea>`/`<input>` for `/fix` feedback, `Request Fix (/fix)` submit button.
     - Disable all action buttons while a `POST` is in flight, show spinner/pending label on the active button, and render outcome feedback in an `aria-live="polite"` status banner (`role="status"` on success, `role="alert"` on error), invoking `onActionSuccess?.(action)` on success.

## 5. Verification, Risks & Rollback

- **Verification:**
  - TypeScript & Next.js build verification:
    ```bash
    npx tsc --noEmit && npm run lint && npm run build
    ```
  - Unit/route validation tests (if test runner is configured in `package.json`, e.g., `npm test`):
    - Verify `GET /api/plans/manifest` Zod validation (rejects `../` traversal, returns `{ manifest: null, available: false }` on 404, returns `422` on malformed JSON, aborts on timeout).
    - Verify `POST /api/plans/actions` Zod validation (rejects empty feedback for `revise`/`fix`, formats `/revise ...` and `/fix ...` comments, handles merge `409`/`422` cleanly).
    - Verify `PlanTaskPanel` renders loading, empty, error, task list, collapsible acceptance criteria, and action bar states with keyboard accessibility.
- **Risks & Mitigations:**
  - **Path Traversal / SSRF via GitHub Params:** Mitigated by strict Zod regexes on `owner`/`repo`/`ref`, rejecting `..`, backslashes, and leading `/` in `planPath`, and constructing URLs against `https://api.github.com` with `encodeURIComponent`.
  - **Accidental Plan Merge / Double Submission:** Mitigated by disabling buttons while `inFlight` and requiring an explicit two-step confirmation or clear confirm state on `Approve & Merge Plan`.
  - **Upstream GitHub Rate Limits or Hangs:** Mitigated by 10s `AbortController` timeouts cleaned up in `finally` and sanitized error mapping (never leaking `GITHUB_TOKEN`).
  - **Merge Strategy Mismatch on GitHub Repo:** Sending `{}` (no hardcoded `merge_method`) to `PUT /pulls/{prNumber}/merge` lets GitHub use the repository's configured default merge method instead of failing with `405` if squash/rebase is restricted.
- **Rollback:**
  - All changes are strictly additive (`src/app/api/plans/**` and `src/components/plan-task-panel.tsx`) with zero database schema or workflow changes. Reverting the PR or removing the new route files and component restores prior production behavior immediately with zero downtime.

```json plan-manifest
{
  "tasks": [
    {
      "id": "task-api",
      "title": "Add Plan Manifest and Action API Routes",
      "type": "api",
      "description": "Implement GET /api/plans/manifest (fetching and Zod-validating companion .plan.json files from GitHub with clean 404 handling) and POST /api/plans/actions (triggering /revise comments, /fix comments, or PR merge on GitHub) with fail-closed auth, AbortController timeouts, and sanitized error responses.",
      "depends_on": [],
      "owned_paths": ["src/app/api/plans/**"],
      "skills": [],
      "acceptance_criteria": [
        "GET /api/plans/manifest validates owner, repo, planPath, and ref with Zod and rejects path traversal.",
        "GET /api/plans/manifest returns HTTP 200 { manifest, available: true } on valid .plan.json and { manifest: null, available: false } on GitHub 404.",
        "POST /api/plans/actions validates owner, repo, prNumber, action (revise | fix | approve-merge), and required non-empty feedback for revise/fix.",
        "All GitHub API calls enforce an explicit AbortController timeout cleaned up in finally and never expose GITHUB_TOKEN or stack traces."
      ]
    },
    {
      "id": "task-ui",
      "title": "Build PlanTaskPanel Component",
      "type": "ui",
      "description": "Create the responsive, accessible client component src/components/plan-task-panel.tsx to fetch and render .plan.json tasks (id, title, color-coded type badge, depends_on chips, owned_paths, collapsible acceptance_criteria) and an inline action bar for /revise, Approve & Merge Plan, and /fix with loading, empty, and error states.",
      "depends_on": [],
      "owned_paths": ["src/components/plan-task-panel.tsx"],
      "skills": ["frontend-ui"],
      "acceptance_criteria": [
        "Renders loading (aria-busy), empty (when available is false), error (role=alert with Retry), and populated task list states.",
        "Displays each task's id, title, color-coded type badge (ui, api, db, engine, infra, general), depends_on chips, owned_paths, and keyboard-accessible collapsible acceptance_criteria.",
        "Provides inline controls for /revise feedback, Approve & Merge Plan, and /fix feedback with empty-feedback validation, pending disabled states, and accessible status announcements.",
        "Responsive across mobile and desktop viewports using Tailwind v4 design tokens without touching protected files."
      ]
    }
  ]
}
```
