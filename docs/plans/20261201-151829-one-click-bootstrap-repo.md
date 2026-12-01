---
plan_id: 20261201-151829-one-click-bootstrap-repo
status: draft
created_at: 2026-12-01T15:18:29Z
revised_at: "2026-12-01T15:47:29Z"
model: openai/gpt-oss-120b
route_name: groq-oss
workflow_run_url: https://github.com/ankul01/agent-factory/actions/runs/46677465423
requirement: "Title: Add One-Click \"Bootstrap Repo\" Feature for Greenfield Target Repositories

Goal:
Enable `agent-factory` to initialize a brand-new (empty or unconfigured) GitHub repository directly from the dashboard by committing `.agent-factory.yml` and thin `.github/workflows/` caller files to `main` via the GitHub REST API—eliminating manual local cloning and file copying.

Constraints:
- Do NOT modify protected paths (`src/db/schema.ts`, `src/proxy.ts`, `.github/workflows/**`, `.agent-factory.yml`).
- Use the existing server-side GitHub token (`GITHUB_TOKEN`) and existing GitHub helper utilities where available.

Deliverables:
1. Bootstrap Template Generator (`src/lib/bootstrap-templates.ts`):
   - Support at least two stack presets:
     - `python-local`: Python 3.11+ / `uv` / `pytest` / `ruff`, `deploy_mode: local` (no cloud deploy workflow).
     - `generic-local`: Minimal `.agent-factory.yml` with `deploy_mode: local`.
   - Generate the exact file contents for:
     - `.agent-factory.yml` (with `deploy_mode`, lint/test commands, and standard protected paths).
     - `.github/workflows/planner.yml` (thin caller to `ankul01/agent-factory/.github/workflows/reusable-planner.yml@main`).
     - `.github/workflows/trigger-coder.yml` (thin caller to `ankul01/agent-factory/.github/workflows/reusable-trigger-coder.yml@main`).
     - `.github/workflows/pr-review.yml` (thin caller to `ankul01/agent-factory/.github/workflows/reusable-pr-review.yml@main`).
     - `.github/workflows/ci.yml` (for `python-local`: uses `astral-sh/setup-uv` to run `uv run ruff check .` and `uv run pytest -q`).

2. Bootstrap API Endpoint (`src/app/api/projects/[id]/bootstrap/route.ts`):
   - `POST /api/projects/[id]/bootstrap` accepting `{ preset?: \"python-local\" | \"generic-local\", overwrite?: boolean }`.
   - Looks up the project's GitHub `owner/repo` from Neon Postgres.
   - Uses GitHub Contents API (`GET` then `PUT /repos/{owner}/{repo}/contents/{path}`) sequentially so it works cleanly even on a 100% empty repository with no `main` branch yet (the first `PUT` creates `main` automatically).
   - **Idempotent:** Skips any file that already exists unless `overwrite: true` is passed. When `overwrite: true` and the file exists, include the returned `sha` in the `PUT` payload as required by GitHub.
   - Returns `{ status: \"ok\", created: string[], skipped: string[], failed: {path:string,error:string}[], branch: \"main\" }` or clear 4xx/5xx error messages (including a helpful hint if GitHub returns `403`/`404` due to missing `workflows: write` token permission).

3. Dashboard UI (`Bootstrap Repo` Button):
   - Add a **Bootstrap Repo** control on the Project Detail page (`app/projects/[id]/page.tsx`).
   - The control opens a modal with a preset selector (default `python-local`) and an “Overwrite existing files” checkbox.
   - Show loading state while running, and display a clear summary of created vs. skipped files (or actionable error text on failure).

4. Unit Tests:
   - Add tests covering template generation and the `/api/projects/[id]/bootstrap` route with mocked GitHub API calls:
     - Empty repo (all files created).
     - Partially configured repo (existing files skipped, missing files created).
     - GitHub API `403` permission error handled gracefully.
   - Ensure coverage for the new modules is ≥ 90 %.

Acceptance Criteria:
- Existing build, lint, and test suites pass with 0 errors.
- No database schema changes required.
---

> **Human Review Required:** Merging this Pull Request to the default branch marks this exact file and commit SHA as approved for implementation.

## 1. Clarifying Questions and Assumptions  

### Clarifying Questions
- None

### Assumptions
- The repository already contains a thin GitHub helper at `src/lib/github.ts` exposing `githubRequest<T>(method, url, options?)` that injects `GITHUB_TOKEN` and parses JSON responses.
- Project‑to‑repo mapping is stored in the `projects` table and can be read via the existing Drizzle query helper (`db.select().from(projects).where(eq(projects.id, id))`). No schema migration is required.
- UI primitives (`<Modal>`, `<Select>`, `<Spinner>`) exist in the component library; otherwise plain Tailwind markup will be used.
- Zod is the validation library for request bodies; a shared `apiHandler` wrapper exists for auth and error handling.
- Authentication middleware guarantees `req.auth.userId` is the caller and that they own the project.
- All server‑side code lives under `src/app/api/...` as standard Next.js Route Handlers (not Server Actions).
- Tests are written with Vitest and msw (Mock Service Worker) for HTTP mocking; the repo already has a test harness that can be extended.
- The generated workflow caller files must be fully valid GitHub Actions YAML (including `name`, `on`, `permissions`, `jobs.<id>.uses`, required `with:` inputs, and `secrets: inherit`), not just one‑line stubs.
- The friendly 403 message will include both a human‑readable instruction and the raw GitHub error in a `details` field for debugging.

## 2. Scope and Non‑Goals  

**In Scope**
1. **Bootstrap template generator** (`src/lib/bootstrap-templates.ts`) – pure functions returning a deterministic map of file‑path → string content for the two presets, with fully‑formed workflow caller YAML.
2. **Bootstrap API endpoint** (`src/app/api/projects/[id]/bootstrap/route.ts`) – input validation, repo lookup, idempotent GitHub Contents API writes (including `sha` handling on overwrite), error handling per the clarified policy, and JSON response with `created`, `skipped`, `failed`.
3. **Dashboard UI** – button on Project Detail page, modal with preset selector (default `python-local`) and overwrite toggle, loading spinner, result summary or error banner.
4. **Unit tests** – template generation and API route covering empty repo, partially populated repo, and 403 permission error scenarios.

**Non‑Goals**
- Adding additional presets beyond `python-local` and `generic-local`.
- Modifying GitHub token management UI or persisting new token scopes.
- Supporting branch selection other than `main`.
- Implementing retry/back‑off for GitHub rate‑limit errors.
- Editing any protected paths (`src/db/schema.ts`, `src/proxy.ts`, `.github/workflows/**`, `.agent-factory.yml`).

## 3. Acceptance Criteria  

1. **Template Generation**  
   - `getBootstrapTemplates('python-local')` returns a map containing **5** entries: `.agent-factory.yml`, `.github/workflows/planner.yml`, `.github/workflows/trigger-coder.yml`, `.github/workflows/pr-review.yml`, and `.github/workflows/ci.yml`. Each YAML string matches the upstream reusable workflow signature (proper `name`, `on`, `permissions`, `jobs.<id>.uses`, required `with:` inputs, and `secrets: inherit`).  
   - `getBootstrapTemplates('generic-local')` returns a map containing **4** entries: `.agent-factory.yml` and the three workflow caller files (no `ci.yml`).  

2. **API Endpoint**  
   - **200 OK** with JSON `{status:"ok",created:[".agent-factory.yml",...],skipped:[],failed:[],branch:"main"}` when called on an empty repo.  
   - **200 OK** with appropriate `created`/`skipped` arrays when some files already exist and `overwrite` is omitted.  
   - **200 OK** with all files listed under `created` when `overwrite:true` is supplied, even if they existed before (the request includes the prior `sha`).  
   - **403** with body `{status:"error",message:"Your GitHub token does not have the `workflows: write` permission. Please update the token scopes in the project settings.",details:"<raw GitHub error message>"}` when GitHub returns a permission error.  
   - **404** when the project ID does not exist or the linked GitHub repo cannot be found.  
   - **Idempotency**: repeated calls without `overwrite` never re‑create the same file; `overwrite:true` always forces an update using the latest `sha`.  
   - For per‑file failures (e.g., a 422 on a single `PUT`), the endpoint continues processing remaining files and returns a `failed` array containing `{path, error}` objects.  

3. **Dashboard UI**  
   - The “Bootstrap Repo” button appears on the Project Detail page (`app/projects/[id]/page.tsx`).  
   - Clicking the button opens a modal with a preset dropdown (default `python-local`) and an “Overwrite existing files” checkbox.  
   - While the request is pending, UI controls are disabled and a spinner is shown.  
   - After completion, the modal displays bullet lists of **Created**, **Skipped**, and **Failed** files, or an error banner with the friendly 403/404 message.  

4. **Tests**  
   - All new test files run with `npm test` and pass.  
   - msw mocks GitHub endpoints to simulate: (a) completely empty repo, (b) repo with some pre‑existing files, (c) a 403 permission error.  
   - Coverage for the new modules (`bootstrap-templates.ts`, bootstrap route, UI component) is ≥ 90 %.  

5. **Build & Lint**  
   - `npx tsc --noEmit && npm run lint && npm run build` completes with zero errors.  

## 4. Proposed Implementation Steps  

| Step | Target file / module | Action / Invariant |
|------|----------------------|--------------------|
| 1 | `src/lib/bootstrap-templates.ts` | Create exported `type Preset = "python-local" | "generic-local"` and `export function getBootstrapTemplates(preset: Preset): Record<string,string>`. Use template literals to produce **fully‑valid** workflow caller YAML: include `name`, `on: workflow_call`, `permissions: contents: write, workflows: write`, `jobs.bootstrap.uses: ankul01/agent-factory/.github/workflows/reusable-*.yml@main`, appropriate `with:` inputs (e.g., `projectId: ${{ inputs.projectId }}`), and `secrets: inherit`. |
| 2 | `src/app/api/projects/[id]/bootstrap/route.ts` | - Add Zod schema: `{ preset: z.enum(["python-local","generic-local"]).default("python-local"), overwrite: z.boolean().default(false) }`. <br> - Wrap handler with existing `apiHandler` for auth & error mapping. <br> - Fetch `owner`/`repo` via existing Drizzle query. <br> - Retrieve template map via `getBootstrapTemplates(preset)`. <br> - Iterate over entries **in lexical order**. For each `path`: <br>   • Perform `GET /repos/{owner}/{repo}/contents/{path}?ref=main`. <br>   • Treat **404** **or** **409** (`"Git Repository is empty"`) as “file missing”. <br>   • If file exists and `overwrite` is `false` → push path to `skipped`. <br>   • If file exists and `overwrite` is `true` → capture `sha` from GET response and include it in the subsequent `PUT`. <br>   • Perform `PUT /repos/{owner}/{repo}/contents/{path}` with payload `{message:"Add via Agent Factory bootstrap", content: base64(content), branch:"main", sha?}`. <br>   • On success → push to `created`; on error (except 401/403/404 which cause early abort) → push `{path,error}` to `failed` and continue. <br> - If the **first** GET returns 404/409 indicating the repository has no `main` branch, still proceed with the first `PUT` (GitHub will create `main`). <br> - On any **auth‑level** error (401, 403, 404 for repo) abort immediately with appropriate HTTP status and friendly message (403 includes raw GitHub error in `details`). <br> - Return JSON `{status:"ok",created,skipped,failed,branch:"main"}`. |
| 3 | `src/components/BootstrapRepoButton.tsx` | Implement a client component (`"use client"`). Render a button that toggles a Tailwind‑styled modal. Inside the modal: a `<Select>` for preset (default `python-local`), a checkbox for `Overwrite existing files`, and Submit/Cancel buttons. Hook up `fetch` to the bootstrap endpoint, handle loading state, and display results (lists of created/skipped/failed or error banner). |
| 4 | `src/app/projects/[id]/page.tsx` | Import and embed `<BootstrapRepoButton projectId={params.id} />` within the existing “Actions” section of the Project Detail page. Ensure the component only renders for users with owner rights (reuse existing auth checks). |
| 5 | Tests – Template generation | File: `src/lib/__tests__/bootstrap-templates.test.ts`. Verify map size (5 vs 4), key names, and that each generated YAML contains required fields (`name:`, `on: workflow_call`, `permissions:`, `jobs:` with `uses:` pointing at the correct reusable workflow). |
| 6 | Tests – API route | File: `src/app/api/projects/[id]/bootstrap/__tests__/route.test.ts`. Use msw to mock GitHub `GET` and `PUT` endpoints. Scenarios: <br>   a) Empty repo → all GETs 404, expect all paths in `created`. <br>   b) Partially populated repo → GET returns 200 for some files, expect those in `skipped` unless `overwrite:true`. <br>   c) 403 permission error on first request → expect 403 response with friendly message and `details`. <br>   d) Per‑file 422 error when overwriting → ensure `failed` contains the problematic path and processing continues. |
| 7 | Barrel export | If a barrel file `src/lib/index.ts` exists, add `export * from './bootstrap-templates'`. |
| 8 | Lint / TypeScript | Run `npm run lint` and `npx tsc --noEmit`. Resolve any `any` usage, ensure all imports are typed, and verify no new ESLint violations. |
| 9 | Build verification | Run `npm run build` to confirm the new route and component compile without errors. |
| 10 | Documentation (optional) | Add JSDoc comments to `bootstrap-templates.ts` and the API handler describing purpose, inputs, and error semantics. |

**Protected paths note:** No modifications will be made to `.github/workflows/**`, `src/db/schema.ts`, `src/proxy.ts`, or the root `.agent-factory.yml`.

## 5. Verification, Risks & Rollback  

### Verification  

```bash
# Type‑check & lint
npm run lint
npx tsc --noEmit

# Build the Next.js app
npm run build

# Run full test suite (including new tests)
npm test

# Manual smoke test (optional)
npm run dev   # navigate to a project detail page and use the Bootstrap Repo button
```

All commands must exit with status 0 and the test suite must report **0 failures**.

### Risks & Mitigations  

| Risk | Impact | Mitigation |
|------|--------|------------|
| Missing `workflows: write` permission | Bootstrap fails for all workflow files, confusing user. | Detect GitHub 403 containing “workflows” and return the friendly 403 payload with raw error in `details`. |
| Overwrite misuse (accidental data loss) | User‑provided custom workflow files could be overwritten. | Require explicit `overwrite:true` to trigger an update; otherwise files are skipped. |
| Concurrent bootstrap attempts | Two users could trigger overlapping `PUT`s, leading to 409 conflicts. | Treat 409 on `PUT` as “already exists” and add the path to `skipped`. |
| Repo without a `main` branch | First `PUT` may create a new `main` branch, leaving default branch unchanged. | Specification mandates `main`; creation is acceptable. |
| Unexpected repo‑wide errors (rate limiting) | API could return 429, causing partial bootstrap. | Return per‑file `failed` entries; overall request still returns 200 with details. |
| UI layout breakage on small screens | New button/modal could overflow. | Use Tailwind responsive utilities (`flex`, `gap-2`, `sm:`) and test on mobile viewports. |
| Incorrect assumption about existing helpers | If `src/lib/github.ts` or `apiHandler` differ, implementation may need adjustment. | Prior to coding, verify actual helper signatures and adapt imports accordingly. |
| Test flakiness due to real network calls | CI could hit rate limits. | All GitHub interactions are mocked with msw; no real network calls. |

### Rollback Strategy  

1. **Revert the PR** – changes are confined to newly added files (`bootstrap-templates.ts`, route handler, UI component, tests). Reverting restores the previous state without side effects.  
2. **Feature flag (optional)** – if a more cautious rollout is desired, wrap the button rendering in `process.env.NEXT_PUBLIC_ENABLE_BOOTSTRAP === 'true'`. Default to `false` in production until verification passes.  
3. No database migrations were introduced, so no data rollback is required.
