---
plan_id: 20261129-040838-add-a-plan-task-action-panel
status: draft
created_at: 2026-11-29T04:08:38Z
model: gemini-4-hydrogen
route_name: gemini-hydrogen
workflow_run_url: https://github.com/ankul01/agent-factory/actions/runs/46177457304
requirement: "Add a Plan Task & Action Panel to the agent-factory dashboard so users can inspect the atomic tasks from a plan's `.plan.json` manifest and trigger plan/code actions directly from the UI without leaving the dashboard.\n\nScope & Deliverables:\n1. API Route (`src/app/api/plans/manifest/route.ts`):\n   - `GET /api/plans/manifest?owner=<owner>&repo=<repo>&planPath=<path>&ref=<branch>`: Fetches the companion `.plan.json` file for a plan from GitHub using the existing server-side GitHub token, validates the response with Zod (matching `plan_id`, `slug`, `requirement`, and `tasks[]` with `id`, `title`, `type`, `description`, `depends_on`, `owned_paths`, `skills`, `acceptance_criteria`), and returns `{ manifest, available: true }` (or `{ manifest: null, available: false }` cleanly on 404).\n   - `POST /api/plans/actions/route.ts` (or `POST` handler in the same route group): Accepts `{ owner, repo, prNumber, action: \"revise\" | \"fix\" | \"approve-merge\", feedback?: string }`, validates with Zod, and triggers the corresponding GitHub PR action (posting `/revise <feedback>`, posting `/fix <feedback>`, or merging the approved Plan PR via GitHub API) with explicit `AbortController` timeouts and user-safe error responses.\n\n2. UI Component (`src/components/plan-task-panel.tsx`):\n   - Renders the parsed `.plan.json` task list for a requirement, showing each task's `id`, `title`, color-coded `type` badge (`ui`, `api`, `db`, `engine`, `infra`, `general`), `depends_on` chips, `owned_paths`, and collapsible `acceptance_criteria`.\n   - Includes an inline action bar allowing the user to submit `/revise` feedback on a draft Plan PR, approve & merge the Plan PR to trigger coding agents, or submit `/fix` feedback on an open Code PR\u2014with explicit loading, empty (no `.plan.json` yet), and error states.\n   - Mobile-first responsive layout using existing Tailwind v4 design tokens and full keyboard/ARIA accessibility.\n\nHard Constraints:\n- Do NOT modify `.github/workflows/**`, `.agent-factory.yml`, `src/proxy.ts`, or `src/db/schema.ts`.\n- Decompose the plan into 2 independent Wave-1 tasks in the `json plan-manifest` block (`task-api` owning `src/app/api/plans/**` and `task-ui` owning `src/components/plan-task-panel.tsx`) so both can run in parallel cleanly."
---

# Draft Plan: 20261129-040838-add-a-plan-task-action-panel

> **Human Review Required:** Merging this Pull Request to the default branch marks this exact file and commit SHA as approved for implementation.

## 1. Clarifying Questions and Assumptions

### Clarifying Questions
- None

### Assumptions
- **Server-side GitHub credentials:** A server-side GitHub token (e.g., `process.env.GITHUB_TOKEN`) with `contents:read`, `issues:write`, and `pull_requests:write` permissions on target repositories is already configured in the runtime environment.
- **Dashboard authentication:** Existing dashboard API routes verify user authentication at the request boundary (while `src/proxy.ts` handles route-level protection); the new `/api/plans/**` routes will enforce fail-closed authentication before calling GitHub APIs without modifying `src/proxy.ts`.
- **Companion manifest naming:** A plan markdown path ending in `.md` (for example, `docs/plans/foo.md`) maps deterministically to `docs/plans/foo.plan.json` (and a path already ending in `.plan.json` is used directly).
- **Dashboard page integration:** Mounting `<PlanTaskPanel />` into an existing dashboard page/drawer is handled separately from these two Wave-1 component and API deliverables so that `task-api` (`src/app/api/plans/`) and `task-ui` (`src/components/plan-task-panel.tsx`) remain strictly parallel with disjoint file ownership.
- **Parallel type independence:** Because `task-api` and `task-ui` execute in parallel in Wave 1, `src/components/plan-task-panel.tsx` will define its local TypeScript interfaces for the manifest and action payloads rather than importing from `src/app/api/plans/**`.

## 2. Scope and Non-Goals
- **In Scope:**
  - `GET /api/plans/manifest` route handler (`src/app/api/plans/manifest/route.ts`) to fetch, decode, and Zod-validate `.plan.json` files from GitHub, returning `{ manifest, available: true }` or `{ manifest: null, available: false }` on 404.
  - `POST /api/plans/actions` route handler (`src/app/api/plans/actions/route.ts`) to validate and execute PR comment commands (`/revise <feedback>`, `/fix <feedback>`) and Plan PR merges (`approve-merge`) against the GitHub REST API with `AbortController` timeouts.
  - Client component `PlanTaskPanel` (`src/components/plan-task-panel.tsx`) rendering the manifest metadata, task cards (`id`, `title`, color-coded `type` badge, `description`, `depends_on` chips, `owned_paths`, `skills`, collapsible `acceptance_criteria`), inline `/revise`, `approve-merge`, and `/fix` action controls, plus loading, empty, and error states.
- **Non-Goals:**
  - Modifying `.github/workflows/**`, `.agent-factory.yml`, `src/proxy.ts`, or `src/db/schema.ts`.
  - Modifying Python `engine/` stages or `.plan.json` generation logic.
  - Adding database tables, migrations, or webhook handlers.
  - Wiring `<PlanTaskPanel />` into existing dashboard page routes (outside the disjoint `owned_paths` of the two Wave-1 tasks).

## 3. Acceptance Criteria
1. **Valid Manifest Fetch:** Given an authenticated request to `GET /api/plans/manifest?owner=<owner>&repo=<repo>&planPath=<path>&ref=<branch>` where the companion `.plan.json` exists on `<branch>` and matches the Zod schema (`plan_id`, `slug`, `requirement`, and `tasks[]` containing `id`, `title`, `type`, `description`, `depends_on`, `owned_paths`, `skills`, `acceptance_criteria`), the endpoint returns HTTP `200` with `{ manifest, available: true }`.
2. **Missing Manifest (404):** Given valid query parameters where GitHub returns `404` for the `.plan.json` file, `GET /api/plans/manifest` returns HTTP `200` with `{ manifest: null, available: false }`.
3. **Invalid Query or Malformed Manifest:** Given missing/invalid query parameters (including path traversal like `..` in `planPath` or invalid `owner`/`repo` slugs), `GET /api/plans/manifest` returns HTTP `400`. Given a `.plan.json` whose contents fail JSON parsing or Zod validation, it returns HTTP `422` with a user-safe error payload and no raw token or stack trace.
4. **Revise and Fix PR Actions:** Given an authenticated `POST /api/plans/actions` with `{ owner, repo, prNumber, action: "revise" | "fix", feedback }` and non-empty `feedback`, the endpoint posts `/revise <feedback>` or `/fix <feedback>` as an issue comment on PR `#prNumber` via GitHub API and returns HTTP `200` with action confirmation. Missing/whitespace-only `feedback` for `"revise"` or `"fix"` returns HTTP `400`.
5. **Approve & Merge Plan PR Action:** Given an authenticated `POST /api/plans/actions` with `{ owner, repo, prNumber, action: "approve-merge" }`, the endpoint calls GitHub's PR merge API (`PUT /repos/{owner}/{repo}/pulls/{prNumber}/merge`) and returns HTTP `200` on merge success, or HTTP `409` with a user-safe conflict/blocked message if GitHub returns `405` or `409`.
6. **Fail-Closed Auth & Timeouts:** Unauthenticated requests to either `/api/plans/manifest` or `/api/plans/actions` are rejected with HTTP `401`. Outbound GitHub `fetch` calls abort after a bounded timeout (e.g., `10s`) via `AbortController` cleaned up in `finally`, returning HTTP `504` on timeout.
7. **Task Panel Rendering & States:** `PlanTaskPanel` renders loading (`aria-busy="true"`), empty (`available === false` or absent `planPath`/`refName`), and error (`role="alert"` with retry) states, and when `manifest` is present, displays every task's `id`, `title`, color-coded `type` badge (`ui`, `api`, `db`, `engine`, `infra`, `general`), `depends_on` chips, `owned_paths`, and keyboard-accessible collapsible `acceptance_criteria`.
8. **Inline Action Bar UX & Accessibility:** `PlanTaskPanel` enables submitting `/revise` feedback and triggering `approve-merge` when a Plan PR is active, and submitting `/fix` feedback when an open Code PR is active, disabling controls while in-flight, displaying accessible status/error messages, and remaining usable on mobile (`375px`) and desktop viewports via keyboard navigation.

## 4. Proposed Implementation Steps

### Protected Paths (Do Not Modify)
- `.github/workflows/**`
- `.agent-factory.yml`
- `src/proxy.ts`
- `src/db/schema.ts`

### Stream A — API Routes (`src/app/api/plans/**`)
1. **Implement `GET /api/plans/manifest` (`src/app/api/plans/manifest/route.ts`):**
   - Enforce fail-closed server-side authentication matching existing dashboard API conventions before performing any upstream requests; return `401` if unauthenticated and `500` (without secret leakage) if server GitHub credentials are missing.
   - Validate query parameters (`owner`, `repo`, `planPath`, `ref`) with Zod:
     - `owner` and `repo`: strict GitHub identifier pattern (`/^[A-Za-z0-9._-]+$/`).
     - `ref`: non-empty string without control characters, `?`, `#`, or `..`.
     - `planPath`: normalized relative path rejecting leading `/`, `\\`, and `..` traversal segments; derive companion path by replacing trailing `.md` with `.plan.json` (or keeping `.plan.json` if already present, else appending `.plan.json`).
   - Define the Zod manifest schema:
     - `plan_id`: `z.string().min(1)`
     - `slug`: `z.string().min(1)`
     - `requirement`: `z.string().min(1)`
     - `tasks`: `z.array(...)` where each item validates `id` (`string`), `title` (`string`), `type` (`z.enum(["ui", "api", "db", "engine", "infra", "general"])`), `description` (`string`), `depends_on` (`z.array(z.string())`), `owned_paths` (`z.array(z.string())`), `skills` (`z.array(z.string())`), and `acceptance_criteria` (`z.array(z.string())`).
   - Fetch from GitHub Contents API (`GET https://api.github.com/repos/{owner}/{repo}/contents/{encodedPath}?ref={encodedRef}`) with `Accept: application/vnd.github.raw+json`, `Authorization: Bearer <token>`, `X-GitHub-Api-Version: 2022-11-28`, `cache: "no-store"`, and a `10_000ms` `AbortController` timeout cleared in `finally`.
   - Map `404` from GitHub to HTTP `200` `{ manifest: null, available: false }`; parse JSON and validate with the manifest Zod schema, returning `{ manifest, available: true }` on success, `422` on malformed manifest content, `504` on `AbortError`, and `502` on upstream GitHub errors with user-safe messages.

2. **Implement `POST /api/plans/actions` (`src/app/api/plans/actions/route.ts`):**
   - Enforce the same fail-closed authentication check at handler entry.
   - Parse and validate the JSON request body with Zod (`owner`, `repo`, `prNumber` as positive integer, `action` as `"revise" | "fix" | "approve-merge"`, optional `feedback` string). Add `.superRefine()` requiring trimmed `feedback` (`min(1)`, `max(4000)`) when `action` is `"revise"` or `"fix"`.
   - Execute the requested GitHub operation using `fetch` with a `10_000ms` `AbortController` timeout cleared in `finally` and `cache: "no-store"`:
     - `"revise"` / `"fix"`: `POST https://api.github.com/repos/{owner}/{repo}/issues/{prNumber}/comments` with JSON body `{ body: `/${action} ${trimmedFeedback}` }`.
     - `"approve-merge"`: `PUT https://api.github.com/repos/{owner}/{repo}/pulls/{prNumber}/merge` without hardcoding a disallowed merge method (allowing repository defaults), returning `409` with a clear message if GitHub responds with `405` or `409` (e.g., PR is draft, has conflicts, or required checks have not passed).
   - Return structured JSON (`{ ok: true, action, prNumber, commentUrl? | merged?: boolean }`) on `2xx` or sanitized error JSON (`{ error: string }`) on failure without exposing tokens or stack traces.

### Stream B — Dashboard UI Component (`src/components/plan-task-panel.tsx`)
3. **Define Component Types & Prop Contract (`src/components/plan-task-panel.tsx`):**
   - Add `"use client"` directive at the top of `src/components/plan-task-panel.tsx`.
   - Define local TypeScript interfaces (zero `any`) for `PlanTaskType`, `PlanTask`, `PlanManifest`, `PlanActionType`, and `PlanTaskPanelProps` (`owner`, `repo`, `planPath?`, `refName?`, `planPrNumber?`, `planPrState?`, `codePrNumber?`, `codePrState?`, and optional `onActionComplete?` callback).

4. **Implement Manifest Fetching & State Handling:**
   - Fetch `/api/plans/manifest` with query parameters when `owner`, `repo`, `planPath`, and `refName` are provided, cancelling stale requests on prop changes/unmount via `AbortController`.
   - Render explicit, accessible views for:
     - **Loading:** skeleton/progress indicator with `role="status"` and `aria-busy="true"`.
     - **Empty:** clear informational state when `available === false` or `planPath`/`refName` is not yet present ("No `.plan.json` task manifest is available for this plan yet.").
     - **Error:** `role="alert"` banner with error message and a keyboard-focusable Retry button.
     - **Loaded:** header displaying `slug`, `plan_id`, `requirement`, and task count badge, followed by the responsive task list.

5. **Render Task Cards & Collapsible Acceptance Criteria:**
   - Render each task with:
     - Monospace `id` label and `title`.
     - Color-coded `type` badge covering all 6 valid types (`ui`, `api`, `db`, `engine`, `infra`, `general`) using Tailwind v4 design tokens with accessible foreground/background contrast.
     - `description` paragraph.
     - `depends_on` chips (or subtle "No dependencies" indicator when empty) and optional `skills` chips.
     - `owned_paths` rendered as wrappable monospace path chips (`break-all` / `truncate` safe for narrow mobile viewports).
     - Collapsible `acceptance_criteria` section per task using a button with `aria-expanded`, `aria-controls`, and keyboard focus styling (`focus-visible:outline-none focus-visible:ring-2`).

6. **Implement Inline Action Bar (`revise`, `approve-merge`, `fix`):**
   - Render Plan PR controls when `planPrNumber` is present and active (`draft` or `open`):
     - Accessible `<label>` + `<textarea>`/`<input>` for `/revise` feedback and a Submit button calling `POST /api/plans/actions` with `action: "revise"`.
     - "Approve & Merge Plan" button calling `POST /api/plans/actions` with `action: "approve-merge"` (with clear confirmation state or explicit disabled state while submitting).
   - Render Code PR controls when `codePrNumber` is present and `open`:
     - Accessible `<label>` + input for `/fix` feedback and a Submit button calling `POST /api/plans/actions` with `action: "fix"`.
   - Manage in-flight `submittingAction` state to disable buttons/inputs during submission, show inline success (`role="status"`) or error (`role="alert"`) messages, clear feedback input on success, and invoke `onActionComplete?.(action)`.

## 5. Verification, Risks & Rollback

### Verification
Run the mandatory control-plane checks before opening the PR:
```bash
npx tsc --noEmit && npm run lint && npm run build
```
If a test suite (e.g., Vitest/Jest) is configured in `package.json`, also add and run unit tests covering the Zod schemas, `404` -> `available: false` mapping, `revise`/`fix`/`approve-merge` error mapping, and `PlanTaskPanel` rendering states.

### Risks & Mitigations
- **Unauthorized PR mutations or path traversal:** Mitigated by fail-closed authentication checks on both `/api/plans/manifest` and `/api/plans/actions`, strict regex/segment validation on `owner`, `repo`, `ref`, and `planPath`, and Zod validation on all inputs.
- **GitHub API hangs or merge rejections:** Mitigated by `10s` `AbortController` timeouts cleaned up in `finally`, plus explicit handling of GitHub `405`/`409` merge failures into `409 Conflict` responses with user-safe guidance.
- **Schema drift between `engine/` `.plan.json` and dashboard UI:** Mitigated by validating the fetched JSON against the exact `.plan.json` contract (`plan_id`, `slug`, `requirement`, `tasks[]` fields) and returning a clean `422` error instead of crashing the UI on unexpected fields.
- **Parallel Wave-1 build coupling:** Mitigated by keeping `src/app/api/plans/` and `src/components/plan-task-panel.tsx` self-contained with zero cross-imports between the two tasks.

### Rollback
- Because no database migrations, `src/db/schema.ts` edits, `src/proxy.ts` edits, or workflow changes are included, rollback is a zero-downtime revert of the PR (or removal of `src/app/api/plans/**` and `src/components/plan-task-panel.tsx`) and standard redeployment.

```json plan-manifest
{
  "tasks": [
    {
      "id": "task-api",
      "title": "Add plan manifest GET and plan action POST API routes",
      "type": "api",
      "description": "Implement src/app/api/plans/manifest/route.ts to fetch and Zod-validate companion .plan.json files from GitHub (returning { manifest: null, available: false } on 404) and src/app/api/plans/actions/route.ts to trigger /revise, /fix, and approve-merge GitHub PR actions with fail-closed auth and AbortController timeouts.",
      "depends_on": [],
      "owned_paths": ["src/app/api/plans/"],
      "skills": ["fullstack-next"],
      "acceptance_criteria": [
        "GET /api/plans/manifest validates owner, repo, planPath, and ref with Zod, rejects path traversal, and returns HTTP 200 { manifest, available: true } for valid manifests or { manifest: null, available: false } on GitHub 404.",
        "POST /api/plans/actions validates { owner, repo, prNumber, action, feedback } with Zod, requires non-empty feedback for revise/fix, posts PR comments or merges the Plan PR via GitHub REST API, and maps 405/409 merge rejections cleanly.",
        "Both routes enforce fail-closed authentication, apply bounded AbortController timeouts cleaned up in finally, and never leak tokens or raw stack traces."
      ]
    },
    {
      "id": "task-ui",
      "title": "Build responsive PlanTaskPanel client component",
      "type": "ui",
      "description": "Implement src/components/plan-task-panel.tsx as an accessible, mobile-first client component displaying parsed .plan.json tasks (id, title, color-coded type badge, depends_on chips, owned_paths, skills, collapsible acceptance_criteria) and an inline action bar for /revise, approve-merge, and /fix with loading, empty, and error states.",
      "depends_on": [],
      "owned_paths": ["src/components/plan-task-panel.tsx"],
      "skills": ["fullstack-next"],
      "acceptance_criteria": [
        "Renders explicit loading, empty (no .plan.json available), error (with retry), and populated task list states with strict TypeScript types and zero any.",
        "Displays each task's id, title, color-coded type badge (ui, api, db, engine, infra, general), depends_on chips, owned_paths, and keyboard-accessible collapsible acceptance_criteria.",
        "Provides inline /revise, approve-merge, and /fix controls with disabled in-flight state, accessible status/alert feedback, and responsive Tailwind v4 layout."
      ]
    }
  ]
}
```
