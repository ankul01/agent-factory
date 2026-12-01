---
plan_id: 20261201-151829-one-click-bootstrap-repo
status: draft
created_at: 2026-12-01T15:18:29Z
model: openai/gpt-oss-120b
route_name: groq-oss
workflow_run_url: https://github.com/ankul01/agent-factory/actions/runs/46677465423
requirement: "Title: Add One-Click \"Bootstrap Repo\" Feature for Greenfield Target Repositories\n\nGoal:\nEnable `agent-factory` to initialize a brand-new (empty or unconfigured) GitHub repository directly from the dashboard by committing `.agent-factory.yml` and thin `.github/workflows/` caller files to `main` via the GitHub REST API\u2014eliminating manual local cloning and file copying.\n\nConstraints:\n- Do NOT modify protected paths (`src/db/schema.ts`, `src/proxy.ts`, `.github/workflows/**`, `.agent-factory.yml`).\n- Use the existing server-side GitHub token (`GITHUB_TOKEN`) and existing GitHub helper utilities where available.\n\nDeliverables:\n1. Bootstrap Template Generator (`src/lib/bootstrap-templates.ts`):\n   - Support at least two stack presets:\n     - `python-local`: Python 3.11+ / `uv` / `pytest` / `ruff`, `deploy_mode: local` (no cloud deploy workflow).\n     - `generic-local`: Minimal `.agent-factory.yml` with `deploy_mode: local`.\n   - Generate the exact file contents for:\n     - `.agent-factory.yml` (with `deploy_mode`, lint/test commands, and standard protected paths).\n     - `.github/workflows/planner.yml` (thin caller to `ankul01/agent-factory/.github/workflows/reusable-planner.yml@main`).\n     - `.github/workflows/trigger-coder.yml` (thin caller to `ankul01/agent-factory/.github/workflows/reusable-trigger-coder.yml@main`).\n     - `.github/workflows/pr-review.yml` (thin caller to `ankul01/agent-factory/.github/workflows/reusable-pr-review.yml@main`).\n     - `.github/workflows/ci.yml` (for `python-local`: uses `astral-sh/setup-uv` to run `uv run ruff check .` and `uv run pytest -q`).\n\n2. Bootstrap API Endpoint (`src/app/api/projects/[id]/bootstrap/route.ts`):\n   - `POST /api/projects/[id]/bootstrap` accepting `{ preset?: \"python-local\" | \"generic-local\", overwrite?: boolean }`.\n   - Looks up the project's GitHub `owner/repo` from Neon Postgres.\n   - Uses GitHub Contents API (`GET` then `PUT /repos/{owner}/{repo}/contents/{path}`) sequentially so it works cleanly even on a 100% empty repository with no `main` branch yet (the first `PUT` creates `main` automatically).\n   - **Idempotent:** Skips any file that already exists unless `overwrite: true` is passed.\n   - Returns `{ status: \"ok\", created: string[], skipped: string[], branch: \"main\" }` or clear 4xx/5xx error messages (including a helpful hint if GitHub returns `403`/`404` due to missing `workflows: write` token permission).\n\n3. Dashboard UI (`Bootstrap Repo` Button):\n   - Add a **Bootstrap Repo** control (with preset selector: `python-local` / `generic-local`) to the project card or project detail page.\n   - Show loading state while running, and display a clear summary of created vs. skipped files (or actionable error text on failure).\n\n4. Unit Tests:\n   - Add tests covering template generation and the `/api/projects/[id]/bootstrap` route with mocked GitHub API calls:\n     - Empty repo (all files created).\n     - Partially configured repo (existing files skipped, missing files created).\n     - GitHub API `403` permission error handled gracefully.\n\nAcceptance Criteria:\n- Existing build, lint, and test suites pass with 0 errors.\n- No database schema changes required."
---

# Draft Plan: 20261201-151829-one-click-bootstrap-repo

> **Human Review Required:** Merging this Pull Request to the default branch marks this exact file and commit SHA as approved for implementation.

## 1. Clarifying Questions and Assumptions  

### Clarifying Questions
- **Where should the “Bootstrap Repo” control live?** *(Recommended default: add the button with its preset selector to the existing Project Detail page (`app/projects/[id]/page.tsx`) under the “Actions” section.)*  
- **What should be the default preset when the user opens the bootstrap modal?** *(Recommended default: pre‑select `python-local` because it is the richer starter.)*  
- **If the GitHub token lacks the `workflows: write` permission, should we surface the raw GitHub error or wrap it in a friendlier message?** *(Recommended default: return a 403 with a message “Your GitHub token does not have the `workflows: write` permission. Please update the token scopes in the project settings.”)*  
- **Should the API automatically abort after the first failed file write, or continue attempting the rest and report per‑file errors?** *(Recommended default: continue through all files, collecting successes and failures; failures are reported in the `failed` array with the GitHub error message for each path.)*  

### Assumptions
- The repo owner/repo for a project is stored in the `projects` table and can be read with the existing Drizzle query helper (`db.select().from(projects).where(eq(projects.id, id))`). No schema change is required.  
- There is already a thin GitHub helper (`src/lib/github.ts`) exposing `githubRequest<T>(method, url, options?)` that automatically injects `GITHUB_TOKEN` and handles JSON response parsing.  
- Existing UI uses **Tailwind v4** and a component library that provides a modal (`<Modal>`), a select (`<Select>`), and a spinner (`<Spinner>`).  
- Zod is the validation library for request bodies; a shared `apiHandler` wrapper exists for error handling and auth checks.  
- The project’s authentication middleware already guarantees that `req.auth.userId` is the ID of the calling user and that they have “owner” rights on the project.  
- All server‑side code lives under `src/app/api/...` and is a **Server Action** (no need for an extra API route file).  
- Tests use **Vitest** for TS and **msw** (Mock Service Worker) for HTTP mocking; the repo already has a test setup that can be extended.  

---

## 2. Scope and Non‑Goals  

**In Scope**
1. **Bootstrap template generator** (`src/lib/bootstrap-templates.ts`) – pure functions that return a map of file‑path → string content for the two presets.  
2. **Bootstrap API endpoint** (`src/app/api/projects/[id]/bootstrap/route.ts`) – validates input, fetches repo info, performs idempotent GitHub Contents API writes, returns per‑file status.  
3. **Dashboard UI** – button, modal with preset selector, loading state, and result summary.  
4. **Unit tests** – covering template generation and the bootstrap route with mocked GitHub calls for the three scenarios described.  

**Non‑Goals**
- Adding additional presets beyond `python-local` and `generic-local`.  
- Updating the GitHub token management UI or persisting any new token scopes.  
- Supporting branch selection other than `main`.  
- Implementing a full‑blown retry/back‑off strategy for GitHub rate‑limit errors.  
- Modifying any protected paths (`src/db/schema.ts`, `src/proxy.ts`, `.github/workflows/**`, `.agent-factory.yml`).  

---

## 3. Acceptance Criteria  

1. **Template Generation**  
   - `getBootstrapTemplates('python-local')` returns a map containing exactly five entries (`.agent-factory.yml`, three workflow callers, and `ci.yml`) with the expected YAML strings.  
   - `getBootstrapTemplates('generic-local')` returns a map with two entries (`.agent-factory.yml` and the three workflow callers, **no** `ci.yml`).  

2. **API Endpoint**  
   - **200 OK** with JSON `{status:"ok",created:[".agent-factory.yml",...],skipped:[".github/workflows/ci.yml"],branch:"main",failed:[]}` when called on an empty repo.  
   - **200 OK** with appropriate `created`/`skipped` arrays when some files already exist and `overwrite` is omitted.  
   - **200 OK** with all files listed under `created` when `overwrite:true` is supplied even if they existed before.  
   - **403** with the friendly message when GitHub returns a permissions error.  
   - **404** when the project ID does not exist or the linked GitHub repo cannot be found.  
   - The endpoint is **idempotent**: repeated calls without `overwrite` never re‑create the same file.  

3. **Dashboard UI**  
   - The “Bootstrap Repo” button appears on the Project Detail page.  
   - Clicking opens a modal with a preset dropdown (default `python-local`).  
   - While the request is in flight, a spinner disables the UI controls.  
   - After completion, the modal displays a bullet list of **Created** and **Skipped** files, or an error banner with the exact message from the API.  

4. **Tests**  
   - All new test files run with the existing test command (`npm test`) and pass.  
   - Mocked GitHub responses simulate: (a) a completely empty repo, (b) a repo where `.agent-factory.yml` already exists, (c) a 403 permission error.  
   - Coverage for the new modules is ≥ 90 %.  

5. **Build & Lint**  
   - `npx tsc --noEmit && npm run lint && npm run build` succeeds with zero errors.  

---

## 4. Proposed Implementation Steps  

| Step | Target file / module | Action / Invariant |
|------|----------------------|--------------------|
| 1 | `src/lib/bootstrap-templates.ts` | Create a new exported `type Preset = "python-local" | "generic-local"` and function `export function getBootstrapTemplates(preset: Preset): Record<string,string>` that returns a literal map of file paths → content. Use template literals; keep the workflow caller files minimal (one‑line `uses:` statement). |
| 2 | `src/app/api/projects/[id]/bootstrap/route.ts` | - Add Zod schema: `{ preset: z.enum(["python-local","generic-local"]).optional().default("python-local"), overwrite: z.boolean().optional().default(false) }`  <br> - Use the shared `apiHandler` wrapper to enforce auth and catch errors. <br> - Retrieve `owner` and `repo` via existing Drizzle query. <br> - Loop over `Object.entries(getBootstrapTemplates(preset))` in deterministic order. <br> - For each path: **GET** `/contents/{path}?ref=main` → if 404 or `overwrite` true, **PUT** with `{message:"Add via Agent Factory bootstrap", content: base64(fileContent), branch:"main"}`; otherwise skip. <br> - Collect `created`, `skipped`, and any `failed` (store `{path, errorMessage}`) arrays. <br> - Return JSON as defined. <br> - Guard against missing `main` branch by treating the first `GET` 404 as “branch not existing” and still performing the first `PUT`. |
| 3 | `src/app/projects/[id]/page.tsx` (or appropriate component) | - Import a new **client‑side** component `BootstrapRepoButton`. <br> - `BootstrapRepoButton` renders a button that opens a `<Modal>`. <br> - Modal contains a `<Select>` for preset (default `python-local`) and a checkbox “Overwrite existing files”. <br> - On submit, call `fetch('/api/projects/${id}/bootstrap', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({preset, overwrite})})`. <br> - Show `<Spinner>` while pending. <br> - Render result list (`created` / `skipped`) or error banner. |
| 4 | `src/components/BootstrapRepoButton.tsx` | Implement the client component with Tailwind styling, `useState` for modal open, selected preset, overwrite flag, loading, result/error. Mark file with `"use client"`. |
| 5 | Tests – Template generation | File: `src/lib/__tests__/bootstrap-templates.test.ts`. Verify map size, key names, and that placeholder strings (e.g., `deploy_mode: local`) appear. |
| 6 | Tests – API route | File: `src/app/api/projects/[id]/bootstrap/__tests__/route.test.ts`. Use **msw** to mock GitHub endpoints (`GET /repos/:owner/:repo/contents/:path`, `PUT ...`). Simulate: (a) 404 for all files → expect all `created`; (b) 200 for `.agent-factory.yml` → expect it in `skipped`; (c) 403 on first PUT → expect 403 response with friendly message. |
| 7 | Export updates | Add `export * from './bootstrap-templates'` in `src/lib/index.ts` if such barrel exists. |
| 8 | Lint / typecheck | Run `npm run lint` and `npx tsc --noEmit`. Fix any uncovered `any` or missing imports. |
| 9 | Documentation (optional) | Add a brief comment block to the new files describing purpose and usage. |
| **Protected paths note** | Do **not** edit any files under `.github/workflows/**`, `src/db/schema.ts`, `src/proxy.ts`, or the root `.agent-factory.yml`. |

---

## 5. Verification, Risks & Rollback  

### Verification  
```bash
# Full repo type‑check & lint
npm run lint
npx tsc --noEmit

# Build the Next.js app
npm run build

# Run unit tests (including new ones)
npm test

# Optional: spin up a dev server to manually smoke‑test UI
npm run dev
```
All commands must exit with code 0 and the test suite must report **0 failures**.

### Risks & Mitigations  

| Risk | Impact | Mitigation |
|------|--------|------------|
| **GitHub token missing `workflows: write`** | Bootstrap fails for all workflow files, confusing user. | Detect 403 with `message.includes('workflows')` and return the friendly error defined in Q3. |
| **Overwrite flag misuse** | Accidentally clobbers user‑customised files. | Require explicit `overwrite:true` to replace existing content; otherwise skip. |
| **Race condition if two users bootstrap the same repo concurrently** | Duplicate PUT calls may cause 409 conflicts. | The GitHub API’s `PUT` with same `sha` will return 409; catch and treat as “skipped” (already present). |
| **Large repo path length / forbidden characters** | API could error on invalid path strings. | Templates use static, validated paths; no user input influences file names. |
| **Unexpected repo default branch (not `main`)** | First PUT may create a new `main` branch, leaving original default untouched. | Current requirement forces `main`; if repo lacks `main`, the first PUT creates it – acceptable per spec. |
| **Missing project‑to‑repo mapping** | 404 error path; could expose internal DB details. | Return generic 404 `"Project not found or not linked to a GitHub repository."` |
| **Test flakiness due to real network** | CI could hit GitHub rate limits. | All tests mock GitHub via **msw**; never hit real network. |
| **Breaking UI layout** | New button might overflow on small screens. | Use Tailwind responsive utilities (`flex`, `gap-2`, `sm:`) and test on mobile viewports. |

### Rollback Strategy  
1. **Revert PR** – the change is isolated to newly added files; reverting restores the previous codebase without side effects.  
2. **Feature flag (optional)** – if a flag is desired, wrap the UI button in a `process.env.NEXT_PUBLIC_ENABLE_BOOTSTRAP === 'true'` guard; default to `false` in production until verification.  
3. **No database migration**, so no data migration rollback needed.  

---

## Optional Multi‑Task DAG Manifest  

```json plan-manifest
{
  "tasks": [
    {
      "id": "task-api",
      "title": "Bootstrap Template Generator & API Endpoint",
      "type": "api",
      "description": "Create bootstrap‑templates module, add POST /api/projects/[id]/bootstrap route with idempotent GitHub writes.",
      "depends_on": [],
      "owned_paths": ["src/lib/bootstrap-templates.ts", "src/app/api/projects/[id]/bootstrap/"],
      "skills": ["fullstack-next"],
      "acceptance_criteria": [
        "GET/PUT calls to GitHub are performed in order and respect overwrite flag.",
        "Response matches spec and includes created/skipped arrays."
      ]
    },
    {
      "id": "task-ui",
      "title": "Dashboard Bootstrap UI",
      "type": "ui",
      "description": "Add Bootstrap Repo button, modal, preset selector, and result display to project detail page.",
      "depends_on": ["task-api"],
      "owned_paths": ["src/components/BootstrapRepoButton.tsx", "src/app/projects/[id]/page.tsx"],
      "skills": ["frontend-ui"],
      "acceptance_criteria": [
        "Button appears on Project Detail page and triggers modal.",
        "Loading spinner and result summary behave as described."
      ]
    },
    {
      "id": "task-tests",
      "title": "Unit Tests for Bootstrap Feature",
      "type": "general",
      "description": "Add Vitest/MSW tests for template generation and API endpoint covering all scenarios.",
      "depends_on": ["task-api", "task-ui"],
      "owned_paths": [
        "src/lib/__tests__/bootstrap-templates.test.ts",
        "src/app/api/projects/[id]/bootstrap/__tests__/route.test.ts"
      ],
      "skills": ["fullstack-next"],
      "acceptance_criteria": [
        "All new tests pass and overall coverage ≥ 90 % for the new modules."
      ]
    }
  ]
}
```
