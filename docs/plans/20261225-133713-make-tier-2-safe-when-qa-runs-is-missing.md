---
plan_id: 20261225-133713-make-tier-2-safe-when-qa-runs-is-missing
status: draft
created_at: 2026-12-25T13:37:13Z
revised_at: "2026-12-25T14:05:04Z"
requirement: "Make Tier 2 safe when qa_runs is missing: degrade dashboard reads on Postgres 42P01, document db:push, complete .env.example, rate-limit login, unify workflow refs, and close remaining Tier 1 guide gaps."
---

> **Human Review Required:** This plan is a draft. Review the Markdown, then merge only when you approve this exact version for implementation. Reply with `/revise` to change a recommended default below.

# Make Tier 2 safe when `qa_runs` is missing

Sequence: **4 of 4**. Sequence #3 has landed on `main` (`RELEASE_TAG` / `install.sh` pin `v1.1.0`). Implement only after that merge.

Current behavior, verified on this tree:

- `qaRuns` is defined in the Drizzle schema module (`qa_runs`, unique index `qa_runs_task_gh_run_idx`). There is no SQL migrations folder. Operators apply schema with `npm run db:push`.
- These reads query `qaRuns` with no `42P01` handling: `src/app/(console)/page.tsx` (lines 81–88), `getRequirementDetail` in `src/db/index.ts` (lines 69–76), and `GET` in `src/app/api/requirements/route.ts` (lines 106–113). `src/app/(console)/requirements/[id]/page.tsx` and `GET /api/requirements/[id]` call `getRequirementDetail`. `src/app/api/requirements/[id]/sync/route.ts` also calls `getRequirementDetail`.
- `handleQaCompletePost` in `src/lib/qa-complete.ts` inserts into `qaRuns`. `src/app/api/webhooks/qa-complete/route.ts` catches thrown errors and returns `{ error: "Webhook handler failed" }` with HTTP 500.
- `.env.example` omits `GITHUB_TOKEN` (read by `src/lib/bootstrap-github.ts`) and the optional provider keys `XAI_API_KEY`, `OPENROUTER_API_KEY`, and `OPENAI_COMPATIBLE_API_KEY`.
- `verifyAdminCredentials` in `src/lib/auth.ts` compares `ADMIN_USERNAME` / `ADMIN_PASSWORD` with `safeEqual`. `POST /api/auth/login` has no rate limit.
- Installer pin is `@v1.1.0`. `FACTORY_WORKFLOW_REF` in `src/lib/bootstrap-templates.ts` is still `"v1"`. README and `docs/guides/tier1-github-only.md` still show hand-pasted `@v1` samples. `README.md` line 17 contains an unescaped `|` inside the Tier 1 table cell (`install.sh | sh`).
- Remaining #87 guide gaps: `GEMINI_API_KEY` labelled “Recommended”; `PLAN_PROVIDER` undocumented; the zero-key secret-slot flag and `REPLACE_ME_*` preflight failure unexplained; coder template comments still mention `CUSTOM_CODER_CMD` and a “~15 minute” budget. On this tree, `reusable-trigger-coder.yml` uses `timeout-minutes: 5` and `reusable-code-fix.yml` uses `timeout-minutes: 10`. Those reusable jobs map `CURSOR_API_KEY` and `GEMINI_API_KEY` only.
- `npm test` runs `tsx --test` over control-plane lib tests and layout component tests. `src/lib/bootstrap-templates.test.ts` lines 280–291 still require the 15-minute coder-comment contract (`CUSTOM_CODER_CMD`, `CODER_FALLBACK_TIMEOUT_SEC`, `GEMINI_CLI_TIMEOUT_SEC`, `"15"`, `"600"`). `src/lib/bootstrap-templates.test.ts` lines 201 and 205 match `@v1` without a boundary, so those assertions still succeed on `@v1.1.0`. `src/lib/install.test.ts` line 480 uses `/@v1/`, which also matches `@v1.1.0`. `getRequirementDetail` and `GET /api/requirements` call live `getDb()`. `requireAdminSession` reads the session cookie through Next.js request cookies. There is no login-route test.

## 1. Clarifying Questions and Assumptions

### Clarifying Questions

- None

### Assumptions

- **Workflow ref policy (resolved, 2026-12-25T14:05:04Z).** Pin every operator-facing caller in README, the Tier 1 guide, bootstrap templates, and default `GET /install` to `@v1.1.0`, matching `RELEASE_TAG` and `install.sh`. Keep `GET /install?ref=` able to override. Do not publish `v1.1.0` or move `v1` in this PR. Document that bootstrap/install against `@v1.1.0` requires that GitHub Release to exist.
- **Login hardening (resolved, 2026-12-25T14:05:04Z).** Add in-memory login rate limiting and document that `ADMIN_PASSWORD` is stored in env as plaintext, so operators must use a long random password. Do not add `ADMIN_PASSWORD_HASH` in this PR.
- **Login rate-limit policy (resolved, 2026-12-25T14:05:04Z).** Use a **fixed** 15-minute window that starts at the first failed attempt for that client key. After 5 failures, return HTTP 429 `{ error: "Too many login attempts" }` without checking credentials. Successful login clears that key. Key is the first `x-forwarded-for` hop, else `x-real-ip`, else `"unknown"`. Cap the in-memory map at 1000 keys: drop expired windows first, then evict the oldest window-start key if still full. Do not use a sliding window or LRU-on-read.
- **Missing `qa_runs` UI (resolved, 2026-12-25T14:05:04Z).** No new banner. Treat QA rows as empty so existing `qaStatusDisplay(null)` renders `—`. Log one server warning that `npm run db:push` is required.
- `npm test` already executes every control-plane lib test file. Create `src/lib/qa-runs-query.test.ts`, `src/lib/login-rate-limit.test.ts`, `src/lib/docs-tier2-safety.test.ts`, `src/lib/login-route.test.ts`, `src/lib/requirements-route.test.ts`, and `src/lib/requirements-route-deps.ts`. Keep the existing `package.json` `test` script unchanged. Route tests import `GET`/`POST` from the App Router modules. Dashboard pages stay thin callers of `loadQaRunsForCodingTaskIds` and `getRequirementDetail`; helper tests plus the requirements-route tests cover those contracts.
- Postgres undefined-table is SQLSTATE `42P01`. The helper inspects `error.code`, nested `error.cause`, and Neon/Drizzle wrappers. Other DB errors still throw.
- Existing exports stay intact: `getDb`, `getRequirementDetail`, `handleQaCompletePost`, `setQaCompleteGetDbForTests`, `verifyAdminCredentials`, `safeEqual`, `getBootstrapTemplates`, `getTier1Templates`, `getTier1ReleaseTemplates`, `generateInstallScript`, `RELEASE_TAG`. `loadQaRunsForCodingTaskIds` takes an optional `db` argument that defaults to `getDb()`, so helper tests pass a mock db and never open Neon. Add `setRequirementDetailGetDbForTests` so `getRequirementDetail` can run offline with a mock db, matching the QA webhook test hook. Create `src/lib/requirements-route-deps.ts` so requirements-route tests install session, db, and `resolveDeployMode` overrides, matching `src/lib/plan-manifest-route-deps.ts`.
- `qaStatusDisplay(null)` already returns `verdict`/`attemptLabel`/`security` of `—`. Empty `qaRuns` arrays are enough for the UI.
- `pinWorkflowRef` currently treats `ref === "v1"` as a no-op and replaces the `@v1` suffix. After the pin bump it must replace the exact current template ref (`v1.1.0`) and must not treat `v1` as a prefix of `v1.1.0`.
- `npx tsx scripts/render-tier1-release.ts` remains the writer of `install.sh` and `release/tier1/*`. Template comment or pin changes require regenerating those assets.
- `engine/tests/test_tier1_github_only.py` `test_tier1_guide_content` required phrases stay in the guide (`GEMINI_API_KEY`, `GROQ_API_KEY`, `gemini_cli`, `CURSOR_API_KEY`, `GROQ alone` or `GROQ_API_KEY alone`, callback unset names, and the other listed snippets). When pytest cwd is the engine project directory, pass that guide test module by its path relative to the engine project directory.
- ADR-0004 still holds: the zero-key secret-slot flag does not fail install. Workflows fail later in preflight when the secret is empty or starts with `REPLACE_ME_`.
- Rate limiting is process-local. Vercel Hobby isolates do not share memory, so the limiter resets across serverless instances. Document that limit in README Tier 2. Do not add Redis or another paid store.
- `NODE_ENV` is read by `src/lib/auth.ts` and `src/app/api/auth/logout/route.ts` for the session cookie `secure` flag. It is platform-provided. `.env.example` documents it with a comment and does not list it as a Vercel secret to set.
- Do not modify factory workflow files, the Drizzle schema module, the auth proxy, or the root factory config.

## 2. Scope and Non-Goals

- **In Scope:**
  - Catch Postgres `42P01` on `qa_runs` reads in the dashboard page, `getRequirementDetail`, and `GET /api/requirements`; treat QA rows as empty; log one warning that `npm run db:push` is required.
  - Keep `POST /api/webhooks/qa-complete` on HTTP 500 when `qa_runs` is missing, with JSON error `qa_runs table missing; run npm run db:push`.
  - Document the post-merge / post-upgrade `npm run db:push` requirement for `qa_runs` in README Tier 2 setup.
  - Make `.env.example` list every env var read by the control plane, marked required vs optional, add the missing optional provider keys, and document `NODE_ENV` as platform-provided.
  - Add basic login rate limiting; document plaintext `ADMIN_PASSWORD`, recommend a strong password, and document that the limiter is process-local on Vercel Hobby.
  - Unify workflow ref docs/templates on `@v1.1.0`; escape the README table pipe; close the remaining #87 guide gaps, including correcting bootstrap coder comments and regenerating `release/tier1` if those templates change.
  - Unit tests executed by `npm test` for missing-table degradation, webhook 500 message, login route rate limit, requirements-route empty-QA contracts, `.env.example` / README table / ref consistency, rewritten bootstrap coder-comment assertions, and `@v1.1.0` pin assertions that reject bare `@v1`.

- **Non-Goals:**
  - Running `npm run db:push` against production from the PR.
  - Editing `src/db/schema.ts`, `src/proxy.ts`, `.github/workflows/**`, or `engine/` runtime code.
  - Publishing GitHub Releases or moving `v1` / `v1.1.0`.
  - Adding `ADMIN_PASSWORD_HASH`, multi-user auth, or a shared rate-limit store.
  - Mapping missing QA data to `PASSED`.
  - Changing webhook HMAC or callback-secret verification order.
  - Expanding `npm test` beyond `src/lib/*.test.ts` and `src/components/layout/*.test.ts`.

## 3. Acceptance Criteria

1. **Given** a mock db passed into `loadQaRunsForCodingTaskIds` whose `qaRuns` select throws `{ code: "42P01" }` (or the same code on `cause`) and at least one coding task id, **when** the shared QA loader runs in the new QA loader tests created in Step 9, **then** it returns `[]`, logs one warning containing `qa_runs` and `npm run db:push`, and a second missing-table failure in the same process does not log a second warning. The helper test does not call live `getDb()` and does not require `DATABASE_URL`.
2. **Given** the same missing-table error and a mock db installed through `setRequirementDetailGetDbForTests`, **when** `getRequirementDetail` loads a requirement that has coding tasks, **then** it returns the requirement with `qaRuns: []` and still returns plan, coding, review, and deployment rows. The test resets the hook in `finally` and does not call live `getDb()`.
3. **Given** a mock db whose `qaRuns` select throws `42P01` and at least one coding task, **when** `GET /api/requirements` and `GET /api/requirements/[id]` run in the new requirements-route tests created in Step 9 (executed by `npm test`), **then** both return HTTP 200 with no QA run rows (`latestQaRun` null / `qaRuns` empty). Unauthenticated `GET /api/requirements` and unauthenticated `GET /api/requirements/[id]` still return 401. `/` and `/requirements/[id]` use the same loader and `getRequirementDetail`, so they inherit that empty-QA contract; those helpers are covered by criteria 1–2.
4. **Given** a non-`42P01` database error on the `qaRuns` select, **when** the loader runs with a mock db, **then** the error is rethrown.
5. **Given** `POST /api/webhooks/qa-complete` with a valid `ORCHESTRATOR_CALLBACK_SECRET` and a payload that matches a coding task, **when** the `qaRuns` insert throws `42P01`, **then** the response is HTTP 500 and JSON `{ error: "qa_runs table missing; run npm run db:push" }`. Existing 401 / 400 / 404 / unconfigured-secret 500 contracts stay unchanged. The handler does not write `requirements.status` on that failure.
6. **Given** README Tier 2 setup, **when** Step 3 is read, **then** it tells operators to re-run `npm run db:push` after deploying a revision that includes `qa_runs`, using `DIRECT_DATABASE_URL`. README Tier 2 also states that the in-memory login rate limiter is process-local and resets across serverless instances on Vercel Hobby.
7. **Given** `.env.example`, **when** compared with `process.env` reads under the control plane plus `drizzle.config.ts`, **then** every runtime name is listed and marked required or optional: required `DATABASE_URL`, `DIRECT_DATABASE_URL`, `GITHUB_PAT`, `ADMIN_USERNAME`, `ADMIN_PASSWORD`, `SESSION_SECRET`, `GITHUB_WEBHOOK_SECRET`, `ORCHESTRATOR_CALLBACK_SECRET`, `FACTORY_WEBHOOK_SECRET`; optional `GITHUB_TOKEN`, `GEMINI_API_KEY`, `GROQ_API_KEY`, `NVIDIA_API_KEY`, `OPENAI_API_KEY`, `CURSOR_API_KEY`, `XAI_API_KEY`, `OPENROUTER_API_KEY`, `OPENAI_COMPATIBLE_API_KEY`, `RENDER_DEPLOY_HOOK_URL`, `FACTORY_CALLBACK_URL`, `ORCHESTRATOR_URL`. A comment states `NODE_ENV` is platform-provided, is read for the session cookie `secure` flag, and is not a Vercel secret to set. Comments state `ADMIN_PASSWORD` is plaintext in env and must be long and random. No `NEXT_PUBLIC_` secret names.
8. **Given** five failed `POST /api/auth/login` attempts from the same client key inside a fixed 15-minute window, **when** a sixth attempt arrives in the new login-route tests created in Step 9 (executed by `npm test`), **then** the status is 429, the body is `{ error: "Too many login attempts" }`, and credentials are not checked (a correct password on that sixth attempt still returns 429). A successful login before the cap still returns 200 and sets `af_session`. Invalid JSON still returns 400. Wrong credentials still return 401 until the cap. Rate-limit responses do not include the password or `ADMIN_PASSWORD`. README Tier 2 notes that the limiter is process-local on Vercel Hobby.
9. **Given** the chosen `@v1.1.0` pin policy, **when** README, `docs/guides/tier1-github-only.md`, `getBootstrapTemplates()`, default `getTier1Templates()`, and `GET /install?format=json` with no `ref` are inspected, **then** caller `uses:` lines match `/@v1\.1\.0(?:\s|$)/` and do not match `/@v1(?:\s|$)/`. Assertions must not use bare `/@v1/` or `/@v1$/` as the success check for the new pin. `RELEASE_TAG` stays `"v1.1.0"`. `GET /install?ref=v2` matches `/@v2(?:\s|$)/` and does not match `/@v2\.1\.0/`.
10. **Given** `README.md` line 17, **when** the Tier table is parsed as Markdown, **then** the row has three columns and the install example uses an escaped pipe (`\|`).
11. **Given** the Tier 1 guide and bootstrap coder callers, **when** read, **then** `GEMINI_API_KEY` is not labelled only “Recommended”; `PLAN_PROVIDER` is documented as an optional Actions variable used when `stages.plan` is omitted (workflow default `auto`); the zero-key secret-slot flag is documented as writing `REPLACE_ME_*`, which fails `preflight-secrets` until replaced (`gh secret set`); coder comments no longer claim a ~15 minute budget or that `CUSTOM_CODER_CMD` / `CODER_FALLBACK_TIMEOUT_SEC` / `GEMINI_CLI_TIMEOUT_SEC` are injected by the current reusable coder jobs. `src/lib/bootstrap-templates.test.ts` is rewritten so `test("coder and fix templates document 15-minute budget and timeout overrides")` (lines 280–291) is replaced by a test that asserts the new 5-minute trigger-coder and 10-minute code-fix comment contract and no longer requires those three names or `"600"`. Guide samples match `src/lib/bootstrap-templates.ts`. Required `test_tier1_guide_content` phrases remain.
12. **Given** `npm test`, `npx tsc --noEmit`, `npm run lint`, and `npm run build`, **when** run after the change, **then** all four commands exit 0. If guide text changed, pytest of `engine/tests/test_tier1_github_only.py` also exits 0 when invoked from the engine project directory using that module’s path relative to the engine project directory.
13. **Given** the implementation diff, **when** inspected, **then** Do not edit the Drizzle schema module, the auth proxy, or factory workflow files, and do not run `db:push` against production, publish a release, or move a tag.

## 4. Proposed Implementation Steps

| Step | Files | Change | Notes / invariants |
| --- | --- | --- | --- |
| 1 | Create `src/lib/qa-runs-query.ts` | Export `QA_RUNS_TABLE_MISSING_MESSAGE = "qa_runs table missing; run npm run db:push"`, `isUndefinedTableError(err: unknown): boolean` (true only for SQLSTATE `42P01` on the error or nested cause), `warnQaRunsTableMissingOnce(): void` (one `console.warn` naming `qa_runs` and `npm run db:push`), and `loadQaRunsForCodingTaskIds(taskIds, db = getDb()): Promise<QaRunRow[]>` that returns `[]` when `taskIds` is empty, otherwise selects from `qaRuns` with `inArray(qaRuns.codingTaskId, taskIds)` ordered by `desc(qaRuns.createdAt)`, and on `42P01` warns once and returns `[]`. Rethrow every other error. Tests pass a mock `db` as the second argument. | Do not catch missing-table errors for `review_runs` or other tables. Do not invent QA rows. Helper tests never require live `getDb()` or `DATABASE_URL`. |
| 2 | `src/db/index.ts` | Keep `getDb` unchanged. Add `setRequirementDetailGetDbForTests(fn: (() => AppDb) \| null)`. `getRequirementDetail` uses that hook when set, otherwise `getDb()`. Replace the inline `schema.qaRuns` select with `loadQaRunsForCodingTaskIds(taskIds, db)`. Keep the returned shape `{ ..., qaRuns: qaRows, ... }`. | Covers `/requirements/[id]`, `GET /api/requirements/[id]`, and sync. Other missing tables still throw. Tests reset the hook in `finally`. |
| 3 | `src/app/(console)/page.tsx`, `src/app/api/requirements/route.ts`, `src/app/api/requirements/[id]/route.ts`, Create `src/lib/requirements-route-deps.ts` | Replace the inline `qaRuns` selects with `loadQaRunsForCodingTaskIds(taskIds, db)`. Create test resolvers for admin session, `getDb`, and `resolveDeployMode`, defaulting to the live helpers. List and detail `GET` handlers use those resolvers. Keep auth, limits, `latestQaRun`, POST create, and 401/404/409/502 contracts. | Dashboard still requires `requireAdminSession`. Empty QA maps to `latestQaRun: null`. Route tests stay offline: no live Neon, cookies, or GitHub. |
| 4 | `src/lib/qa-complete.ts`, `src/app/api/webhooks/qa-complete/route.ts` | Around the `qaRuns` insert/`onConflictDoUpdate`, catch `42P01` and return `NextResponse.json({ error: QA_RUNS_TABLE_MISSING_MESSAGE }, { status: 500 })`. Update the route `catch` so a thrown `42P01` uses the same body instead of `"Webhook handler failed"`. Keep the callback-secret check before JSON parse. Keep `nextRequirementStatus(..., "IN_REVIEW")` only after a successful upsert. | **Preserved invariants:** 401 bad secret, 400 invalid JSON/body, 404 unknown task, 500 unconfigured `ORCHESTRATOR_CALLBACK_SECRET`, idempotent upsert on `qa_runs_task_gh_run_idx`. **Negative cases:** duplicate `ghRunId` still 200 when the table exists; missing table must not return 200 or write status. |
| 5 | Create `src/lib/login-rate-limit.ts`, `src/app/api/auth/login/route.ts` | In-memory limiter with a **fixed** 15-minute window from the first failure (later failures do not extend the window), 5 failures / client key, max 1000 keys. On insert when full, drop expired windows first, then evict the oldest window-start key. Call the limiter after JSON/Zod validation and before `verifyAdminCredentials`. Record failure on 401; clear key on success. Keep Zod, cookie, and `SESSION_SECRET` 500 behavior. Export a test reset helper. | Do not add `/api/auth/login` changes to the auth proxy. Do not log passwords. Constant-time `safeEqual` stays. Sliding windows and LRU-on-read are out of policy. |
| 6 | `src/lib/auth.ts` (comment only if needed), `.env.example`, `README.md` | Document plaintext `ADMIN_PASSWORD`, strong-password guidance, and that the in-memory login rate limiter is process-local and resets across Vercel Hobby isolates. Complete the required/optional env inventory, including `GITHUB_TOKEN`, the extra provider keys, and a `NODE_ENV` comment that it is platform-provided for the cookie `secure` flag and is not a Vercel secret to set. README Tier 2 Step 3: re-run `npm run db:push` after this schema lands. Escape the line 17 pipe. Align remaining `@v1` adopter pins to `@v1.1.0`. | Do not put real secrets in `.env.example`. Criterion 7 and this step use the same `NODE_ENV` comment contract. |
| 7 | `src/lib/bootstrap-templates.ts`, `src/app/install/route.ts`, `docs/guides/tier1-github-only.md` | Set `FACTORY_WORKFLOW_REF` to `"v1.1.0"`. Fix `pinWorkflowRef` to replace that exact ref, including when the requested ref is `v1`. Default `getTier1Templates` ref and `templateQuerySchema` `ref` default to `"v1.1.0"`. Correct `CODER_WORKFLOW_HEADER`: reusable coder jobs currently receive `CURSOR_API_KEY` and `GEMINI_API_KEY`; job budgets are 5 minutes (`reusable-trigger-coder.yml`) and 10 minutes (`reusable-code-fix.yml`); do not claim those jobs inject `CUSTOM_CODER_CMD` or timeout override vars. Update guide samples, `GEMINI_API_KEY` requiredness, `PLAN_PROVIDER`, and zero-key secret-slot/preflight text. Keep XAI/OpenRouter keys already present in planner headers. | Do not edit factory workflow files. `getTier1ReleaseTemplates` still emits `__AF_WORKFLOW_REF__`. |
| 8 | `install.sh`, `release/tier1/*` | Run `npx tsx scripts/render-tier1-release.ts` after template changes so on-disk assets and `SHA256SUMS` match. | Installer `PINNED_REF` stays `v1.1.0`. Do not upload release assets. |
| 9 | Create `src/lib/qa-runs-query.test.ts`, `src/lib/login-rate-limit.test.ts`, `src/lib/docs-tier2-safety.test.ts`, `src/lib/login-route.test.ts`, and `src/lib/requirements-route.test.ts`; update `src/lib/qa-complete-route.test.ts`, `src/lib/auth.test.ts`, `src/lib/bootstrap-templates.test.ts`, `src/lib/install.test.ts` | Cover criteria 1–11 under the existing `npm test` globs. Helper tests pass a mock db into `loadQaRunsForCodingTaskIds`. `getRequirementDetail` tests use `setRequirementDetailGetDbForTests`. Requirements-route tests install session/db/`resolveDeployMode` overrides and cover `GET /api/requirements` and `GET /api/requirements/[id]` empty-QA 200s plus unauthenticated 401. Login-route tests cover 400 / 401 / 200+`af_session` / sixth-attempt 429 without a credential check. Rewrite `src/lib/bootstrap-templates.test.ts` lines 280–291 so the coder-comment test asserts the 5-minute trigger-coder and 10-minute code-fix contract and no longer requires `CUSTOM_CODER_CMD`, `CODER_FALLBACK_TIMEOUT_SEC`, `GEMINI_CLI_TIMEOUT_SEC`, or `"600"`. Replace bootstrap pin assertions that currently use `@v1` without a boundary (`src/lib/bootstrap-templates.test.ts` lines 201, 205, 218 and `src/lib/install.test.ts` line 480) with `/@v1\.1\.0(?:\s|$)/` plus `/@v1(?:\s|$)/` rejection. `getTier1Templates({ ref: "v2" })` must match `/@v2(?:\s|$)/` and must not match `/@v2\.1\.0/`. Docs test asserts `.env.example` names including the `NODE_ENV` comment, README three-column line 17, the process-local limiter note, and `@v1.1.0` consistency. | `src/lib/tier1-docs-parity.test.ts` provider-table assertions stay valid. Do not change the `package.json` `test` script. |

Do not modify factory workflow files, the Drizzle schema module, the auth proxy, or the root factory config.

## 5. Verification, Risks & Rollback

- **Verification:**
  - `npm test`
  - `npx tsc --noEmit`
  - `npm run lint`
  - `npm run build`
  - If the Tier 1 guide changed: `cd engine && uv run ruff check . && uv run pytest tests/test_tier1_github_only.py -q`
  - After template edits: `npx tsx scripts/render-tier1-release.ts` leaves no diff in `install.sh` or `release/tier1/SHA256SUMS`
  - Manual/read-path check: with `qa_runs` absent, `/`, `/requirements/[id]`, `GET /api/requirements`, and `GET /api/requirements/[id]` render without 500 and show no QA data

- **Risks & Mitigations:**
  - **Login and access control:** Login stays fail-closed. Rate limit runs after body validation and returns 429 without revealing whether the password was correct. Do not add dashboard APIs to `PUBLIC_EXACT_PATHS`. Do not log `ADMIN_PASSWORD`, session tokens, or webhook secrets.
  - **Schema / migration:** No schema edit. Degradation is a bridge until operators run `npm run db:push`. Document that requirement. Do not auto-create tables from request handlers.
  - **Backward compatibility:** Existing QA UI already treats missing rows as `—`. Response shapes for `GET /api/requirements` and `GET /api/requirements/[id]` stay the same with empty QA. Webhook success path stays 200. Bootstrap pin change means new Tier 2 bootstrap PRs call `@v1.1.0`; that tag must exist before those callers succeed.
  - **External timeout / free tier:** No new outbound calls. Rate-limit map is bounded. GitHub fetch timeouts in existing helpers stay unchanged.
  - **Error swallowing:** Only `42P01` on `qa_runs` is degraded. Connection failures and other SQLSTATEs still surface.
  - **Serverless rate limit:** Per-isolate memory can reset. Document it; still better than unlimited attempts on a public login route.
  - **Pin rewrite bug:** `pinWorkflowRef` must not replace a `v1` prefix inside `v1.1.0`. Test assertions must reject bare `@v1`.
  - **Offline route tests:** Requirements `GET` handlers call `cookies()` and `getDb()` today. Test resolvers keep `npm test` offline.

- **Rollback:** Revert the PR. No production migration is applied by this change. If operators already ran `db:push`, leaving `qa_runs` in place is safe. Redeploy the previous Vercel build to restore prior login and read behavior. Do not drop `qa_runs` as part of rollback.

### Traceability

| Requirement | Implementation steps | Tests / criteria |
| --- | --- | --- |
| 1. Missing-table degradation + webhook 500 message | 1–4 | Criteria 1–5 |
| 2. README `db:push` for `qa_runs` | 6 | Criterion 6 |
| 3. `.env.example` inventory including `NODE_ENV` comment | 6 | Criterion 7 |
| 4. `ADMIN_PASSWORD` rate limit + process-local docs | 5–6 | Criteria 6–8 |
| 5. Ref policy, README pipe, #87 gaps, bootstrap test rewrite | 6–9 | Criteria 9–11 |
| 6. Tests for missing-table degradation and route contracts | 9 | Criteria 1–5, 8, 12 |

```json plan-manifest
{
  "tasks": [
    {
      "id": "task-tier2-qa-runs-missing-safety",
      "title": "Make Tier 2 safe when qa_runs is missing",
      "type": "general",
      "description": "Degrade qa_runs reads on Postgres 42P01, return a clear webhook 500 when the table is missing, document db:push and env vars, rate-limit login, unify @v1.1.0 docs/templates, escape the README table pipe, and close remaining Tier 1 guide gaps. Do not edit schema, proxy, workflows, run production db:push, or move tags.",
      "depends_on": [],
      "owned_paths": [
        "src/lib/qa-runs-query.ts",
        "src/lib/qa-runs-query.test.ts",
        "src/lib/login-rate-limit.ts",
        "src/lib/login-rate-limit.test.ts",
        "src/lib/docs-tier2-safety.test.ts",
        "src/lib/login-route.test.ts",
        "src/lib/requirements-route.test.ts",
        "src/lib/requirements-route-deps.ts",
        "src/app/api/requirements/[id]/route.ts",
        "src/lib/qa-complete.ts",
        "src/lib/qa-complete-route.test.ts",
        "src/lib/auth.ts",
        "src/lib/auth.test.ts",
        "src/lib/bootstrap-templates.ts",
        "src/lib/bootstrap-templates.test.ts",
        "src/lib/install.test.ts",
        "src/db/index.ts",
        "src/app/(console)/page.tsx",
        "src/app/api/requirements/route.ts",
        "src/app/api/auth/login/route.ts",
        "src/app/api/webhooks/qa-complete/route.ts",
        "src/app/install/route.ts",
        ".env.example",
        "README.md",
        "docs/guides/tier1-github-only.md",
        "install.sh",
        "release/tier1/"
      ],
      "skills": ["fullstack-next"],
      "acceptance_criteria": [
        "Missing qa_runs (42P01) makes dashboard, requirement detail, GET /api/requirements, and GET /api/requirements/[id] return empty QA data without HTTP 500.",
        "POST /api/webhooks/qa-complete returns 500 with error qa_runs table missing; run npm run db:push when the table is absent.",
        "README Tier 2 documents re-running npm run db:push for qa_runs, states the login limiter is process-local on Vercel Hobby, and line 17 Markdown table has three columns.",
        ".env.example lists every control-plane env var as required or optional, including GITHUB_TOKEN, NODE_ENV comment, and XAI/OPENROUTER/OPENAI_COMPATIBLE keys.",
        "POST /api/auth/login returns 429 after 5 failed attempts in a fixed 15-minute window; plaintext ADMIN_PASSWORD and process-local limiter limits are documented.",
        "README, Tier 1 guide, bootstrap templates, and default GET /install pin @v1.1.0; remaining #87 guide gaps are closed; bootstrap-templates.test.ts coder-comment assertions match the 5-minute / 10-minute contract.",
        "npm test, npx tsc --noEmit, npm run lint, and npm run build pass. Schema, proxy, workflows, production db:push, and tags are untouched."
      ]
    }
  ]
}
```
