---
plan_id: 20261201-171611-upgrade-the-one-click-bootstrap-repo
status: draft
created_at: 2026-12-01T17:16:11Z
model: openai/gpt-oss-120b
route_name: groq-oss
workflow_run_url: https://github.com/ankul01/agent-factory/actions/runs/46701094934
requirement: "Title: Single Atomic Commit & UX State Machine for \"Bootstrap Repo\"\n\nGoal:\nUpgrade the One-Click \"Bootstrap Repo\" feature so that:\n1. Bootstrapping a target repository commits all generated/updated files in **one single atomic commit** on `main` (instead of creating one commit per file via repeated `PUT /contents/{path}` calls).\n2. The Bootstrap modal and Project Detail page follow a clean **UX state machine** (hiding form inputs and showing a primary **Done** button on success, amber/retry states on failure, and a **Bootstrapped** status indicator on the project page).\n\nConstraints:\n- Do NOT modify protected paths (`src/db/schema.ts`, `src/proxy.ts`, `.github/workflows/**`, `.agent-factory.yml`).\n- Keep `POST /api/projects/[id]/bootstrap` backward-compatible: `{ status: \"ok\", created: string[], skipped: string[], failed: Array<{ path: string; error: string }>, branch: \"main\", commitSha?: string }`.\n- No database schema changes.\n\nDeliverables:\n1. GitHub Git Data API Client Methods (`src/lib/bootstrap-github.ts` & `src/lib/bootstrap-repo.ts`):\n   - Extend `GitHubClient` (keeping it mockable for unit tests) with:\n     - `getRef(owner, repo, ref)` (`GET /repos/{owner}/{repo}/git/ref/heads/{branch}`)\n     - `getCommit(owner, repo, sha)` (`GET /repos/{owner}/{repo}/git/commits/{sha}`)\n     - `getTree(owner, repo, treeSha)` (`GET /repos/{owner}/{repo}/git/trees/{sha}?recursive=1`)\n     - `createTree(owner, repo, body)` (`POST /repos/{owner}/{repo}/git/trees`)\n     - `createCommit(owner, repo, body)` (`POST /repos/{owner}/{repo}/git/commits`)\n     - `updateRef(owner, repo, ref, body)` (`PATCH /repos/{owner}/{repo}/git/refs/heads/{branch}`)\n     - Keep `putContent` only for seeding a 100% empty repository.\n\n2. Single-Commit Bootstrap Logic (`src/lib/bootstrap-repo.ts` & `src/app/api/projects/[id]/bootstrap/route.ts`):\n   - **Case A \u2014 Non-empty repo (`main` exists):**\n     1. Fetch `headCommitSha` via `getRef(\"main\")`, then `baseTreeSha` via `getCommit(headCommitSha)`.\n     2. Fetch existing file paths in one call via `getTree(baseTreeSha)` (recursive).\n     3. Partition template paths into `toWrite` vs `skipped` (skip existing paths unless `overwrite: true`).\n     4. If `toWrite` is empty, return `{ status: \"ok\", created: [], skipped, failed: [], branch: \"main\" }` with **zero write calls**.\n     5. Create one tree (`createTree` with `base_tree: baseTreeSha` and inline `content`, `mode: \"100644\"`, `type: \"blob\"` for all `toWrite` files).\n     6. Create one commit (`createCommit` with `parents: [headCommitSha]`, `tree: newTreeSha`, `message: \"chore: bootstrap Agent Factory workflows and config\"`).\n     7. Advance `refs/heads/main` (`updateRef` with `{ sha: newCommitSha }`) and return `commitSha: newCommitSha`.\n   - **Case B \u2014 100% empty repo (`getRef` returns `409` \"Git Repository is empty\" or `404`):**\n     1. Seed the Git object store with a single `PUT /contents/.agent-factory.yml` call (non-workflow file so no premature CI triggers).\n     2. Create one tree (`createTree` without `base_tree`) containing **all** template files.\n     3. Create a single root commit (`createCommit` with `parents: []`, `tree: newTreeSha`, `message: \"chore: bootstrap Agent Factory workflows and config\"`).\n     4. Point `refs/heads/main` to `newCommitSha` via `updateRef` with `{ sha: newCommitSha, force: true }` so `main` ends with **exactly 1 commit** containing all files. (If `force: true` returns `422` due to branch protection, fall back gracefully to creating a normal child commit on top of the seed commit.)\n   - **Error handling:**\n     - Preserve HTTP `401` on invalid/expired tokens (do not remap `401` to `403`).\n     - On any `403` during `updateRef`/`createCommit` when `toWrite` includes `.github/workflows/` paths (including Fine-Grained PAT `\"Resource not accessible by personal access token\"`), abort with HTTP `403` and the `workflows: write` permission hint.\n     - Wrap `bootstrapRepositoryFiles(...)` in `try/catch` inside `route.ts` so missing env vars or fetch timeouts return clean JSON `{ status: \"error\", message }` instead of an unhandled `500`.\n\n3. Bootstrap Modal UX State Machine (`src/components/BootstrapRepoButton.tsx`):\n   - Model explicit UI states: `idle` | `submitting` | `success` | `error`.\n   - **`idle`:** Show stack preset selector (`python-local` default) and `Overwrite existing files` checkbox, with **Cancel** and **Bootstrap** buttons.\n   - **`submitting`:** Disable controls, show spinner and `Bootstrapping\u2026`.\n   - **`success` (response `ok` and `failed.length === 0`):**\n     - Hide the preset dropdown and overwrite checkbox so it is clear the action is finished.\n     - Keep the green completion summary visible (listing **Created** and **Skipped** files, plus short `commitSha` if a commit was created).\n     - Replace footer buttons with a primary **Done** button (closes the modal) and a secondary **Run again** button (resets to `idle` in case the user wants to re-run with `Overwrite existing files`).\n     - Trigger `router.refresh()` after a successful bootstrap so the Project Detail page updates its bootstrapped state.\n   - **`error` or partial failure (`failed.length > 0`):**\n     - Keep the form visible so the user can adjust options and retry.\n     - Style partial failures (`failed.length > 0`) as an amber warning banner (`\"Bootstrap completed with failures\"`), not green success.\n     - Safely serialize `err.details` (`typeof err.details === \"string\" ? err.details : JSON.stringify(err.details)`) so object validation errors never crash React rendering.\n     - Relabel the primary submit button to **Retry**.\n\n4. Project Detail Page Status Indicator (`src/app/projects/[id]/page.tsx`):\n   - Check whether `.agent-factory.yml` already exists on the project's default branch (handle errors/empty repos gracefully without breaking page load).\n   - If already bootstrapped, show a subtle **Bootstrapped** badge in the Actions section and pass `isBootstrapped={true}` to `BootstrapRepoButton` so the trigger button reads **Re-sync templates** instead of **Bootstrap Repo**.\n\n5. Unit Tests (`src/lib/bootstrap-repo.test.ts`):\n   - Non-empty repo with missing files: `createTree`, `createCommit`, and `updateRef` each called **exactly once**; `commitSha` returned.\n   - Partially bootstrapped repo (`overwrite: false`): existing paths skipped; only missing paths written in one commit.\n   - All files already exist (`overwrite: false`): zero write calls (`createTree`/`createCommit`/`updateRef` not called).\n   - `overwrite: true`: all template files committed in one commit.\n   - 100% empty repo (`409` on `getRef`): seed `putContent`, root `createCommit` (`parents: []`), and single `updateRef` (`force: true`).\n   - Permission errors: `403` on workflow commit returns `403` with `workflows: write` hint (even when message is `\"Resource not accessible by personal access token\"`); `401` preserves HTTP `401`.\n\nAcceptance Criteria:\n- `npm run lint`, `npx tsc --noEmit`, `npm run build`, and `npm test` all pass with 0 errors.\n- Bootstrapping a repository produces **1 commit** instead of N commits.\n- After a successful bootstrap, the modal hides the form and presents **Done** (plus secondary **Run again**), and the Project Detail page reflects the **Bootstrapped** state."
---

# Draft Plan: 20261201-171611-upgrade-the-one-click-bootstrap-repo

> **Human Review Required:** Merging this Pull Request to the default branch marks this exact file and commit SHA as approved for implementation.

## 1. Clarifying Questions and Assumptions  

### Clarifying Questions
- **Default preset selector value** – Should the modal pre‑select the “python‑local” stack preset, or should it default to the first preset in the list? *(Recommended default: “python‑local” preset pre‑selected.)*  
- **Fallback when `force: true` on `updateRef` is rejected** – If the forced update fails because the branch is protected, should we create a normal child commit on top of the seed commit (resulting in **two** commits) and then return the new child commit SHA? *(Recommended default: create a child commit on top of the seed commit and return that SHA.)*  
- **Partial‑failure UI** – When `failed.length > 0` (amber state), should the modal still show the **Done** button (allowing the user to close) or only **Retry**? *(Recommended default: hide the primary **Done** button; only **Retry** (primary) and **Cancel** (secondary) are shown.)*  
- **Badge placement & styling on Project Detail page** – Should the “Bootstrapped” badge appear next to the “Actions” heading, and use Tailwind’s `bg-emerald-100 text-emerald-800` style? *(Recommended default: place badge inline with the “Actions” heading using `bg-emerald-100 text-emerald-800 px-2 py-0.5 rounded`.)*  

### Assumptions
- The codebase already uses **Zod** for request validation; we will add new schemas there.
- All fetch calls to the GitHub API are made with an `Authorization: Bearer <token>` header taken from the incoming request’s `Authorization` header; no secret is logged.
- `AbortController` with a 15 s timeout is used for every external HTTP call (GitHub API, LLM calls, etc.).
- Tailwind v4 tokens are available; UI components use existing design system classes (e.g., `btn-primary`, `btn-secondary`, `spinner`).
- The project already has a mockable `GitHubClient` interface used in other tests; we will extend it without breaking existing mocks.
- The repository may have a protected `main` branch; `updateRef` with `force:true` will be attempted first, then fallback as described.
- The modal is rendered inside an existing `<Modal>` component that already handles `open`/`onClose` props.

---

## 2. Scope and Non‑Goals  

**In Scope**
1. Add the seven new GitHub Data API client methods in `src/lib/bootstrap-github.ts`.
2. Implement the single‑commit bootstrap workflow (Case A & Case B) in `src/lib/bootstrap-repo.ts`.
3. Update the API route `src/app/api/projects/[id]/bootstrap/route.ts` to use the new logic and preserve backward‑compatible JSON shape.
4. Build the UI state machine in `src/components/BootstrapRepoButton.tsx` (idle → submitting → success → error/partial‑failure).
5. Show a “Bootstrapped” badge and adjust the button label on the Project Detail page (`src/app/projects/[id]/page.tsx`).
6. Write unit tests covering all listed scenarios in `src/lib/bootstrap-repo.test.ts`.
7. Add or extend any required Zod validation schemas, Tailwind classes, and utility types.

**Non‑Goals**
- Modifying any protected paths (`src/db/schema.ts`, `src/proxy.ts`, `.github/workflows/**`, `.agent-factory.yml`).
- Introducing new database tables or migrations.
- Changing authentication mechanisms outside of the bootstrap route.
- Implementing pagination or rate‑limit back‑off beyond the 15 s `AbortController` timeout.
- Adding CI/CD workflow files; the bootstrap feature only creates them in the target repo.

---

## 3. Acceptance Criteria  

1. **API Contract** – `POST /api/projects/[id]/bootstrap` returns JSON exactly matching  
   ```ts
   {
     status: "ok" | "error",
     created: string[],
     skipped: string[],
     failed: { path: string; error: string }[],
     branch: "main",
     commitSha?: string,
     message?: string   // only when status === "error"
   }
   ```
   and preserves existing fields (`status`, `created`, `skipped`, `failed`, `branch`, optional `commitSha`).

2. **Single‑Commit Guarantee** –  
   - For a non‑empty repo, exactly **one** `POST /git/trees`, **one** `POST /git/commits`, and **one** `PATCH /git/refs/heads/main` are issued (or none if nothing to write).  
   - For a completely empty repo, exactly **one** `PUT /contents/.agent-factory.yml`, **one** `POST /git/trees`, **one** `POST /git/commits`, and **one** `PATCH /git/refs/heads/main` (force) are issued.  

3. **UI State Machine** –  
   - **idle**: preset dropdown, overwrite checkbox, **Cancel** & **Bootstrap** buttons visible.  
   - **submitting**: all controls disabled, spinner with “Bootstrapping…”.  
   - **success** (no failures): form inputs hidden, green summary showing `created` & `skipped`, short `commitSha` (first 7 chars), **Done** (primary) and **Run again** (secondary) buttons displayed, modal closes on **Done**, and `router.refresh()` is called.  
   - **error** or **partial‑failure** (`failed.length > 0`): form stays visible, amber banner “Bootstrap completed with failures”, **Retry** (primary) and **Cancel** (secondary) buttons shown, error details safely serialized.

4. **Project Detail Indicator** – The page shows a “Bootstrapped” badge when `.agent-factory.yml` exists on the default branch, and the bootstrap button label switches to **Re‑sync templates**.

5. **Error Handling** –  
   - `401` from GitHub propagates as HTTP 401 from the route.  
   - `403` occurring while writing any file under `.github/workflows/` returns HTTP 403 with JSON `{ status: "error", message: "Missing permission: workflows: write" }`.  
   - Any unexpected exception returns HTTP 200 with `status: "error"` and a human‑readable `message`.

6. **Tests** – All unit tests pass, covering the six scenarios listed in the requirement, and verify exact call counts via mocked `GitHubClient`.

7. **CI** – `npm run lint`, `npx tsc --noEmit`, `npm run build`, and `npm test` all succeed with zero errors.

---

## 4. Proposed Implementation Steps  

| Step | File(s) | Action | Notes / Invariants |
|------|---------|--------|--------------------|
| 1 | `src/lib/bootstrap-github.ts` | Create/extend `GitHubClient` interface with the seven new methods. Each method returns `Promise<GitHubResponse<T>>` where `T` matches the GitHub API schema. Use `fetch` with `AbortController(15000)` and proper `Accept: application/vnd.github+json`. | Keep existing `putContent` unchanged. Add Zod schemas for responses (`GitRefSchema`, `GitCommitSchema`, `GitTreeSchema`). |
| 2 | `src/lib/bootstrap-repo.ts` | Export `bootstrapRepositoryFiles(params)` that receives `{owner, repo, token, preset, overwrite}` and returns the response shape. Implement Case A & Case B logic exactly as described, using the new client methods. | - Partition files via `new Set(existingPaths)`. <br> - Build `treeItems` array: `{ path, mode: "100644", type: "blob", content: fileContent }`. <br> - Throw a custom `BootstrapError` with `{type: "workflow-permission", message}` for the 403 case. |
| 3 | `src/app/api/projects/[id]/bootstrap/route.ts` | Replace current per‑file loop with a single call to `bootstrapRepositoryFiles`. Add a top‑level `try/catch` that maps `BootstrapError` and generic errors to the JSON error shape. Preserve `401` pass‑through. | Ensure request body is validated with Zod (`preset`, `overwrite?: boolean`). |
| 4 | `src/components/BootstrapRepoButton.tsx` | Implement a `useState` hook for `uiState: "idle" | "submitting" | "success" | "error"` and another for the response payload. Render UI according to the state machine. Add `router.refresh()` on success. Use `fetch` to POST to the bootstrap route; handle HTTP status codes and JSON parsing. | - Default preset = “python‑local”. <br> - Overwrite checkbox default = `false`. <br> - Buttons: `btn-primary`, `btn-secondary`. <br> - Amber banner: `bg-amber-100 text-amber-800`. |
| 5 | `src/app/projects/[id]/page.tsx` | Add a `useEffect` (or server‑side `await`) that calls `GET /api/projects/[id]/bootstrap/status` (or reuse existing repo‑info endpoint) to detect presence of `.agent-factory.yml`. Pass `isBootstrapped` prop to `BootstrapRepoButton`. Render badge `<span className="bg-emerald-100 text-emerald-800 px-2 py-0.5 rounded">Bootstrapped</span>` next to the “Actions” heading. | Ensure missing‑repo errors are caught and result in `isBootstrapped=false`. |
| 6 | `src/lib/bootstrap-repo.test.ts` | Write Jest tests with a fully mocked `GitHubClient`. Verify call counts for each scenario, the shape of the returned object, and proper handling of 401/403. Use `jest.spyOn` or manual mock objects. | Use `expect(mockClient.createTree).toHaveBeenCalledTimes(1)` etc. |
| 7 | `src/lib/bootstrap-repo.test.ts` (additional) | Add tests for the fallback when `force:true` updateRef returns 422 → child commit path. | |
| 8 | Lint / TypeScript | Run `npm run lint` and `npx tsc --noEmit`. Fix any uncovered `any` or type mismatches. | |
| 9 | Documentation | Update inline JSDoc for the new client methods and the bootstrap function, describing error types. | No changes to protected files. |
| 10 | PR Checklist | Ensure `package.json` scripts for tests are unchanged; update `README` section if present. | |

**Protected Paths Note** – Do **not** edit any file under `src/db/schema.ts`, `src/proxy.ts`, `.github/workflows/**`, or `.agent-factory.yml`. All new code lives within `src/lib/`, `src/app/`, and `src/components/`.

---

## 5. Verification, Risks & Rollback  

### Verification
```bash
# Lint & type‑check
npm run lint
npx tsc --noEmit

# Build
npm run build

# Unit tests (including mocked GitHub client)
npm test
```
Additionally, run an integration smoke test against a real test repo (manual) to confirm exactly one commit appears.

### Risks & Mitigations
| Risk | Impact | Mitigation |
|------|--------|------------|
| **Auth token leakage** – accidental logging of the PAT. | Security breach. | Never log `token`; strip it from error objects before console.log. |
| **Branch protection prevents forced update** – fallback may create an extra commit. | UI may show more than one commit (still functional). | Implement fallback as described; expose `commitSha` of the child commit. |
| **Workflow file permission error** – user has a PAT without `workflows: write`. | Bootstrap aborts with unclear message. | Detect `403` on any `.github/workflows/*` path, return explicit hint `Missing permission: workflows: write`. |
| **Large repository tree recursion limit** – `getTree` may hit GitHub pagination. | Incomplete existing‑path list → accidental overwrites. | Use `?recursive=1` (GitHub returns full tree up to 100 k items); for >100 k, abort with clear error (out of scope). |
| **Timeouts on GitHub API** – network slowness. | Bootstrap fails with generic 500. | `AbortController` 15 s; catch timeout and return `status:"error"` with message “GitHub request timed out”. |
| **Incorrect overwrite handling** – skipping when `overwrite:true`. | Unexpected data loss. | Ensure partition logic respects `overwrite` flag; unit tests cover both branches. |
| **UI state not reset after error** – user stuck. | Poor UX. | Reset state to `idle` when user clicks **Run again** or **Retry**. |
| **Breaking existing mocks** – other tests may rely on old `GitHubClient`. | CI failures. | Keep original method signatures; only add new methods. Existing mocks remain functional. |

### Rollback Strategy
1. Revert the PR via GitHub’s “Revert” button – this restores the previous commit history (no schema changes were made).  
2. The revert automatically removes the new files and restores the old bootstrap route, preserving the prior per‑file commit behavior.  
3. Because no database migrations or protected files were altered, the rollback is zero‑downtime and safe for production.  

--- 

*All steps are atomic and testable in a single PR; the plan respects the protected‑path constraint and provides explicit failure handling.*
