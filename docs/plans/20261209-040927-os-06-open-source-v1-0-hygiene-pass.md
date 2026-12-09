---
plan_id: 20261209-040927-os-06-open-source-v1-0-hygiene-pass
status: draft
created_at: 2026-12-09T04:09:27Z
revised_at: "2026-12-09T04:30:49Z"
---

# Draft Plan: 20261209-040927-os-06-open-source-v1-0-hygiene-pass

> **Human Review Required:** Merging this Pull Request to the default branch marks this exact file and commit SHA as approved for implementation.

Slug: `os-06-open-source-v1-0-hygiene-pass` · Single Wave-1 task (`depends_on: []`)

Remove silent seeding of `ankul01/task-manager`, show an empty-project onboarding card on `/` and `/backlog`, and add the root OSS files (`LICENSE`, `.env.example` update, `CONTRIBUTING.md`, rewritten `README.md`) for a public v1.0 quickstart. `docs/guides/repo-primitives.md` documents the OS-05 primitives catalog. No schema, proxy, workflow, or root `.agent-factory.yml` edits.

The four clarifying questions are resolved. The decisions are recorded under Assumptions.

## 1. Clarifying Questions and Assumptions

### Clarifying Questions
- None

### Assumptions
- **Decision (human, 2026-12-09): empty-projects card.** Render `EmptyProjectsOnboarding` on `/` and `/backlog` when `projects.length === 0`. Fields are `name`, `repoOwner`, and `repoName` only. Trim each field before `POST /api/projects`. The submit button label is `Add / Bootstrap Project`. On `201`, `router.push` to `/projects/${project.id}`. Wrap `fetch` in `try` / `catch` / `finally` so a thrown request re-enables submit and renders an inline text error. On zero projects, disable **+ New Requirement** and hide backlog quick-add so they cannot submit a missing `projectId`. When at least one project exists, hide the card and leave both pages as they are.
- **Decision (human, 2026-12-09): no password hash.** Do not change `src/lib/auth.ts` or `src/lib/auth.test.ts`. Do not add an `ADMIN_PASSWORD_HASH` key. Document `ADMIN_USERNAME` (example `admin`), `ADMIN_PASSWORD`, and `SESSION_SECRET` in `.env.example` and in the Vercel Deploy button `env` list. Login keeps comparing `ADMIN_USERNAME` and `ADMIN_PASSWORD`.
- **Decision (human, 2026-12-09): keep factory identity and fixtures.** Keep `FACTORY_REF` in `src/lib/bootstrap-templates.ts` (`ankul01/agent-factory/.github/workflows`), the README Vercel clone URL (`https://github.com/ankul01/agent-factory`), unit-test fixtures (`*.test.ts`, `engine/tests/**`), and `docs/plans/**` intact. Scrub runtime copies of `ankul01/task-manager`, the seeded display name `Task Manager`, and `agent-factory-weld.vercel.app` outside tests. Replace the `.env.example` username `ankul` with `admin`.
- **Decision (human, 2026-12-09): README, LICENSE, and the OS-05 primitives guide.** `LICENSE` copyright line is `Copyright (c) 2026 Agent Factory contributors`. `README.md` puts the quickstart first, then a generic operator appendix that uses `https://your-factory.vercel.app` and does not mention `ankul01/task-manager`. The guides link list is `docs/guides/tier1-github-only.md`, `docs/guides/coder-providers-and-fallback.md`, `docs/guides/repo-primitives.md`, `SECURITY.md`, and `CONTRIBUTING.md`. OS-05 (`PR #65`, plan `20261209-033043-os-05-repo-primitives-classification`) merges before this task is coded. `docs/guides/repo-primitives.md` concisely documents that catalog: `.agent-factory/primitives.yaml`, `docs/decisions/NNNN-*.md` with `active` and `superseded` ADRs, `factory-engine check-primitives`, fail-closed validation, and the `<= 4000` character prompt block injected into planner, revise, coder, and review. Mentioning `check-primitives` is required. This task does not implement the engine command.
- **Decision (human, 2026-12-09): secret-scanner-safe placeholders.** `engine/factory_engine/security/secret_scan.py` flags added lines matching a Postgres URL with userinfo and a host, and suppresses that match in `.env.example` only when the **same line** contains `example`, `placeholder`, `changeme`, `REDACTED`, or `test_key` (case-insensitive). Every Postgres URL line in `.env.example` keeps one of those markers on that line. `README.md` contains no `postgres://` or `postgresql://` literal. A marker in the README does not suppress the finding.
- `.env.example` already exists. Edit it in place. Keep every current key: `DATABASE_URL`, `DIRECT_DATABASE_URL`, `GITHUB_PAT`, `ADMIN_USERNAME`, `ADMIN_PASSWORD`, `SESSION_SECRET`, `GITHUB_WEBHOOK_SECRET`, `ORCHESTRATOR_CALLBACK_SECRET`, `FACTORY_WEBHOOK_SECRET`. `DIRECT_DATABASE_URL` is what `drizzle.config.ts` and `src/db/seed.ts` read, and `FACTORY_WEBHOOK_SECRET` is what `src/app/api/webhooks/deploy/route.ts` reads.
- Add only commented optional keys whose names already appear in engine or security docs: `GEMINI_API_KEY`, `GROQ_API_KEY`, `NVIDIA_API_KEY`, `OPENAI_API_KEY`, `CURSOR_API_KEY`, `RENDER_DEPLOY_HOOK_URL`, `FACTORY_CALLBACK_URL`, `ORCHESTRATOR_URL`. Non-URL values stay empty or obvious placeholders (`replace-with-64-char-hex-secret`). Never commit `.env` or `.env.local`. `.gitignore` already ignores `.env` and `.env*.local`.
- `npm test` is `tsx --test src/lib/*.test.ts`. No current test asserts the Task Manager insert. Do not edit `src/lib/*.test.ts` or `engine/tests/**`. Fixture strings such as `ankul01/task-manager` and `https://agent-factory-weld.vercel.app` inside those tests stay.
- `engine/factory_engine/**` has no `ankul01`, `task-manager`, or `agent-factory-weld` matches. Do not edit the engine unless a fresh `rg` during implementation finds a runtime string this plan told you to replace. Do not add `check-primitives` or `primitives.py` in this PR; OS-05 owns that code.
- `src/app/analytics/page.tsx` does not insert a project. Do not change it.
- New UI copy is plain React text. No `dangerouslySetInnerHTML`. Use the same Tailwind classes already on the dashboard cards and sky buttons. The onboarding card is a client leaf, `"use client"`, because it submits a form.
- The same-origin `fetch` to `POST /api/projects` follows the existing dashboard `fetch` style. Do not add a new outbound integration or a new timeout wrapper. The new `try` / `catch` / `finally` is local error handling around that `fetch`, not a new HTTP client.
- `package.json` stays `private: true` at version `0.1.1`. Do not add dependencies.
- Root `.agent-factory.yml` `stages:` stays the file on disk. README snippets are documentation only.
- Stage snippet shape matches keys already used in root `.agent-factory.yml` and `docs/guides/coder-providers-and-fallback.md`: `provider`, `model`, `fallback`, with providers `gemini`, `groq`, `gemini_cli`, and `cursor`. The Groq model string in the free-tier example is `openai/gpt-oss-120b` (already in root `.agent-factory.yml`). Cursor Pro model strings are the ones named in the requirement: `claude-opus-5-5` and `composer-2.5`.

## 2. Scope and Non-Goals

- **In Scope:**
  1. Stop silent inserts of `{ name: "Task Manager", repoOwner: "ankul01", repoName: "task-manager" }` in `src/app/page.tsx`, `src/app/backlog/page.tsx`, `src/app/api/projects/route.ts` `GET`, and `src/db/seed.ts`.
  2. Empty-state card on `/` and `/backlog` when the `projects` query returns zero rows, with the submit control labeled **Add / Bootstrap Project**, trimmed fields, `try` / `catch` / `finally` around `fetch`, posting to the existing `POST /api/projects`.
  3. Root `LICENSE` (MIT), in-place `.env.example` (scanner-safe Postgres placeholders), new `CONTRIBUTING.md`, rewritten `README.md` (no Postgres URL literals; link `docs/guides/coder-providers-and-fallback.md`), and a concise `docs/guides/repo-primitives.md` for the OS-05 catalog.
  4. A `rg` audit of `src/`, `engine/factory_engine/`, and `docs/guides/` so remaining personal target defaults are either removed or explicitly left only in the allowed exceptions (test fixtures, `FACTORY_REF`, historical `docs/plans/**`).
- **Non-Goals:**
  - No edits to `.github/workflows/**`, `src/proxy.ts`, `src/db/schema.ts`, or root `.agent-factory.yml`.
  - No Drizzle migration, no new column, no `DELETE` of existing `projects` rows, and no change to `PUBLIC_EXACT_PATHS`.
  - No change to `verifyAdminCredentials`, session cookies, webhook HMAC, or callback auth. No `ADMIN_PASSWORD_HASH`.
  - No rewrite of `src/lib/bootstrap-templates.ts`, `src/lib/*.test.ts`, `engine/tests/**`, or `docs/plans/**`.
  - No new npm or Python dependency, no paid service, and no change to `engine/factory_engine/**` when the audit finds nothing to replace. Do not implement `factory-engine check-primitives`, `validate_primitives`, or `.agent-factory/primitives.yaml` here. OS-05 lands those before coding starts; this PR only documents them.
  - Do not remove the protected-workflow default `https://agent-factory-weld.vercel.app/api/webhooks/deploy` in `.github/workflows/reusable-deploy-render.yml` in this PR. That path is protected. Record it as a residual in Risks.

## 3. Acceptance Criteria

1. **Given** an authenticated admin and zero rows in `projects`, **when** `/` renders, **then** the page does not call `insert` on `projects`, the HTML contains a button whose accessible name is `Add / Bootstrap Project`, and the HTML does not contain `ankul01/task-manager` or `Task Manager`.
2. **Given** the same empty database, **when** `/backlog` renders, **then** it also does not insert a project, shows the same **Add / Bootstrap Project** control, and does not render the quick-add form.
3. **Given** the empty card, **when** the admin submits `name`, `repoOwner`, and `repoName` that pass `createProjectSchema`, **then** the browser trims those three strings, `POST`s `/api/projects` with the trimmed values, and, on `201` with body `{ project }`, navigates to `/projects/{project.id}`. **Given** `409`, **then** the card shows the existing error string `Project repository already exists` and does not navigate. **Given** `401`, **then** the client sends the browser to `/login`. **Given** `400`, **then** the card shows the server `error` string and stays on the page. **Given** `fetch` or `response.json()` throws, **then** the card shows the inline text `Could not add project (network)`, does not navigate, and the submit button is enabled again.
4. **Given** one or more existing projects, **when** `/` or `/backlog` renders, **then** the onboarding card is absent, **+ New Requirement** and backlog quick-add behave as they do today, and requirement queries are unchanged (`status != BACKLOG` limit 50 on `/`; `status == BACKLOG` limit 200 on `/backlog`).
5. **Given** no session, **when** `/` or `/backlog` is requested, **then** the response is a redirect to `/login` and no project row is inserted. **Given** `GET /api/projects` without a session, **then** the status is `401` and body `{ error: "Unauthorized" }`, with no insert. **Given** a session and zero projects, **when** `GET /api/projects` runs, **then** the status is `200` and the body is `{ projects: [] }`.
6. **Given** `POST /api/projects` with a valid new owner/repo, **then** the status stays `201` and the body stays `{ project }`. **Given** a duplicate `(repoOwner, repoName)`, **then** the status stays `409`. **Given** invalid JSON, **then** `400` and `{ error: "Invalid JSON payload" }`. **Given** a Zod failure, **then** `400` and `{ error: "Invalid project payload", details }` from `parsed.error.flatten()`.
7. **Given** `DIRECT_DATABASE_URL` and `DATABASE_URL` are both unset, **when** `npm run db:seed` runs, **then** the process exits non-zero and the error message is exactly `DIRECT_DATABASE_URL or DATABASE_URL is required to run seed.` **Given** either URL is set, **when** `npm run db:seed` runs, **then** it exits `0`, inserts nothing, and does not print the URL or any other secret.
8. `LICENSE` exists at the repo root, is the standard MIT license, and its copyright line is `Copyright (c) 2026 Agent Factory contributors`.
9. `.env.example` still lists the nine keys in Assumptions, with `ADMIN_USERNAME` example `admin`, no key named `ADMIN_PASSWORD_HASH`, and no real tokens. Commented optional provider keys are the names in Assumptions. Each line that contains a `postgres://` or `postgresql://` URL also contains `placeholder` or `example` on that same line (the password segment is `placeholder`; the existing hosts that already contain `example` stay). `README.md` contains a Deploy with Vercel button whose `env` query lists those nine names and does not contain a secret value, contains no `postgres://` or `postgresql://` literal, and contains two `stages:` fenced examples: a free-tier block using `gemini`, `groq`, and `gemini_cli`, and a Cursor Pro block using `claude-opus-5-5` and `composer-2.5`.
10. `README.md` links to `docs/guides/tier1-github-only.md`, `docs/guides/coder-providers-and-fallback.md`, `docs/guides/repo-primitives.md`, `SECURITY.md`, and `CONTRIBUTING.md`. `docs/guides/repo-primitives.md` exists and documents `.agent-factory/primitives.yaml`, `docs/decisions/NNNN-*.md`, ADR `status` values `active` and `superseded`, `factory-engine check-primitives`, fail-closed validation before planner / revise / coder / review model calls, and a prompt block capped at `<= 4000` characters. `CONTRIBUTING.md` names `npm install`, `uv`, `npm run lint`, `npx tsc --noEmit`, `npm run build`, `npm test`, and `cd engine && uv run ruff check . && uv run pytest -v`, and lists protected paths `.github/workflows/**`, `src/proxy.ts`, `src/db/schema.ts`, and root `.agent-factory.yml`.
11. `rg -n "ankul01/task-manager|agent-factory-weld" src engine/factory_engine -g '!*.test.ts'` prints no matches. `rg -n "ankul01" src -g '!*.test.ts'` matches only `FACTORY_REF` in `src/lib/bootstrap-templates.ts`. `rg -n "ankul01/task-manager|agent-factory-weld" docs/guides` prints no matches.
12. `npm run lint && npx tsc --noEmit && npm run build && npm test` and `cd engine && uv run ruff check . && uv run pytest -v` exit `0`. `git diff --name-only` against `main` does not include `.github/workflows/**`, `src/db/schema.ts`, `src/proxy.ts`, or root `.agent-factory.yml`.

## 4. Proposed Implementation Steps

Protected paths that must not be modified: `.github/workflows/**`, `src/db/schema.ts`, `src/proxy.ts`, and root `.agent-factory.yml`. Do not add columns, do not change `PUBLIC_EXACT_PATHS`, and do not add a `workflow_call` input.

### Preserved Invariants
- `DashboardPage` and `BacklogPage` keep `export const dynamic = "force-dynamic"`, call `requireAdminSession()`, and `redirect("/login")` when the session is null, before any database read.
- Dashboard requirement query stays: `ne(requirements.status, "BACKLOG")`, `orderBy(desc(requirements.createdAt))`, `limit(50)`, then the same plan/task/deployment/review assembly and `resolveDeployMode` call. Backlog query stays: `eq(requirements.status, "BACKLOG")`, `limit(200)`, `compareBacklogRows`, `parseBacklogPriority`.
- `GET /api/projects` keeps `401` `{ error: "Unauthorized" }` and `200` `{ projects: rows }` ordered by `asc(projects.id)`. `POST` keeps `createProjectSchema`, `400` invalid JSON, `400` Zod flatten details, `409` `{ error: "Project repository already exists" }`, `201` `{ project }`, and `onConflictDoNothing` on `[projects.repoOwner, projects.repoName]` (unique index `projects_owner_repo_idx`). Defaults for omitted `defaultBranch` and `plannerWorkflow` stay `"main"` and `"planner.yml"`.
- `verifyAdminCredentials`, `requireAdminSession`, `SESSION_COOKIE_NAME`, and `src/proxy.ts` stay untouched. Login still uses `ADMIN_USERNAME` and `ADMIN_PASSWORD`.
- `package.json` script `"db:seed": "tsx src/db/seed.ts"` stays. The missing-URL error string stays exact.
- `DashboardClient` and `BacklogClient` keep their current props (`initialProjects`, `initialRequirements` / `initialItems`). `ProjectOption` stays `{ id, name, repoOwner, repoName, deployMode? }`. `BootstrapRepoButton` stays on `/projects/[id]` only.
- `FACTORY_REF` stays `ankul01/agent-factory/.github/workflows`. Test files stay byte-stable.
- No write to `requirements.status`. This change does not call `nextRequirementStatus`.

### Negative / Out-of-Order Cases
- Refreshing `/` or `/backlog` on an empty `projects` table never inserts. A second refresh still shows the card.
- `GET /api/projects` is not a seed. Calling it twice on an empty table returns `{ projects: [] }` both times.
- Unauthenticated page requests redirect to `/login` and do not touch `projects`. Unauthenticated `GET` and `POST` return `401` and do not insert.
- Duplicate submit: disable the button while the request is in flight. A second concurrent `POST` for the same owner/repo returns `409` and the card stays put. `finally` re-enables the button after that `409`.
- Invalid JSON and Zod failures stay `400`. The client shows `error` and does not navigate. `finally` re-enables the button.
- A network failure or a thrown `response.json()` shows `Could not add project (network)`, does not navigate, and re-enables the button. The button must not stay disabled after the promise settles.
- Leading and trailing spaces on `name`, `repoOwner`, and `repoName` are removed before the JSON body is built. The server receives the trimmed strings.
- `npm run db:seed` with a URL set does not insert and does not print the URL. With both URLs unset, it still fails with the existing message.
- Databases that already contain a `Task Manager` / `ankul01/task-manager` row are not updated or deleted. The card stays hidden because `projects` is non-empty.
- `+ New Requirement` stays disabled at zero projects so the modal cannot open with the fallback `projectId` of `1` from `useState(defaultProjectId ?? projects[0]?.id ?? 1)`.
- Backlog quick-add is not rendered at zero projects, so it cannot `POST` a backlog item without a project.
- Unknown extra `POST` fields are rejected by the existing Zod object (Zod default strip/strict behavior is unchanged: do not add `.strict()`).
- Personal host `agent-factory-weld.vercel.app` inside `src/lib/status.test.ts` is a fixture and stays. The same host inside `.github/workflows/reusable-deploy-render.yml` stays because that directory is protected.
- A Postgres URL written into `README.md` is a secret-scanner finding even when the password text is `placeholder`. Keep every such URL inside `.env.example`, on a line that also contains `placeholder` or `example`.

### Traceability

| Deliverable / constraint | Implementation step | Unit / check |
|---|---|---|
| 1. Remove seed on `/` and `/backlog`; empty card; trim; network `finally` | Steps 1–3 | AC 1, 2, 3, 4, 5 |
| 1. Remove seed from `GET /api/projects` and `src/db/seed.ts` | Steps 4–5 | AC 5, 6, 7 |
| 1. Audit `src/`, `engine/`, `docs/` for personal target defaults | Step 6 | AC 11 |
| 2. `LICENSE`, `.env.example` (scanner-safe URL lines), `CONTRIBUTING.md` | Steps 7–9 | AC 8, 9, 10 |
| 3. README quickstart, tiers, Vercel button, `stages:` snippets, guide links | Steps 10–11 | AC 9, 10 |
| 4. Existing tests still pass; no fixture edits required | Steps 6, 12 | AC 11, 12 |
| Do not modify workflows, schema, proxy, or root `.agent-factory.yml` | All steps | AC 12 |
| Never commit `.env` or real credentials | Steps 7–10 | AC 7, 9 |

### Step 1 — Stop seeding in `src/app/page.tsx`

Delete the `if (projectRows.length === 0)` block that `insert`s `name: "Task Manager"`, `repoOwner: "ankul01"`, `repoName: "task-manager"`, and the second `select` that reloads `projectRows`. Change `let projectRows` to `const projectRows`. Leave the rest of `DashboardPage` intact, including `requireAdminSession`, the requirement query, and the `DashboardClient` props.

An empty select is a valid input: `initialProjects` is `[]`, and `initialRequirements` follows the existing query (cascade on `projects.id` means a fresh database has no requirement rows either).

### Step 2 — Stop seeding in `src/app/backlog/page.tsx`

Delete the same `if (projectRows.length === 0)` insert and the reload `select`. Use `const projectRows`. Keep `BacklogClient` props and the backlog query.

### Step 3 — Add `src/components/EmptyProjectsOnboarding.tsx` and mount it

Create this client component. It is new. Do not add it to a server page directly if that would force the pages to become client components; render it from `DashboardClient` and `BacklogClient`.

Behavior when mounted:

- Card title text: `No projects yet`.
- Body text tells the admin this factory does not insert a repository, and that the next step after create is **Bootstrap Repo** on the project page.
- Visible fields: `name`, `repoOwner`, `repoName`. Do not send `defaultBranch` or `plannerWorkflow`; `POST` already defaults those to `"main"` and `"planner.yml"`.
- The submit button label is exactly `Add / Bootstrap Project`.
- Before `JSON.stringify`, set each of `name`, `repoOwner`, and `repoName` to its `trim()` result. Send those trimmed strings only.
- `POST /api/projects` with `Content-Type: application/json` and `{ name, repoOwner, repoName }`, inside `try` / `catch` / `finally`.
- `try`: `201` reads `{ project }` and `router.push(`/projects/${project.id}`)`. `401` calls `router.push("/login")`. `409` shows `Project repository already exists`. Other non-OK responses show the JSON `error` string when it is a string, otherwise `Could not add project ({status})`.
- `catch`: a thrown `fetch` or a thrown `response.json()` sets the inline text `Could not add project (network)` and does not navigate.
- `finally`: clear the in-flight flag so the submit button is enabled again after success, a non-OK status, or a throw. Disable the submit button only while the request is running.
- Render errors as text nodes.

In `src/components/DashboardClient.tsx`:

- When `projects.length === 0`, render `EmptyProjectsOnboarding` above the KPI grid.
- When `projects.length === 0`, set `disabled` on the **+ New Requirement** button.
- When `projects.length > 0`, do not render the card and do not disable **+ New Requirement**.
- Keep logout, refresh, backlog, analytics, project filter, KPI math, `RequirementsTable`, and `NewRequirementModal` props. `defaultProjectId` may stay `projects[0]?.id ?? null`.

In `src/components/BacklogClient.tsx`:

- When `projects.length === 0`, render `EmptyProjectsOnboarding` and do not render the quick-add `<form>`.
- Keep the queue empty copy `No backlog items yet.` for the list section.
- When `projects.length > 0`, do not render the card, and keep quick-add, trigger-next, and the project filter as they are.

`src/app/analytics/page.tsx` and `AnalyticsClient` stay unchanged.

### Step 4 — Stop seeding in `GET` of `src/app/api/projects/route.ts`

Delete the `if (rows.length === 0)` insert and the second `select`. `const rows = await db.select()...` is the whole success path. Keep `requireAdminSession`, the `401` body, `POST`, `createProjectSchema`, conflict target, and status codes listed under Preserved Invariants. Do not add this route to `PUBLIC_EXACT_PATHS`.

### Step 5 — Make `src/db/seed.ts` a non-inserting guard

Keep `dotenv.config({ path: ".env.local" })` and `dotenv.config({ path: ".env" })`. Keep the URL check and the exact throw message `DIRECT_DATABASE_URL or DATABASE_URL is required to run seed.`

Remove the `insert` into `schema.projects` and the log line `Seeded default project ankul01/task-manager (if not already present).` On success, print one line that no default project was seeded and that the admin adds one from the dashboard. Do not print `url`.

Remove imports that become unused (`neon`, `drizzle`, `schema`) so `npm run lint` and `npx tsc --noEmit` stay clean. Do not open a database connection only to insert nothing.

### Step 6 — Audit strings; edit a file only when a disallowed runtime match exists

Run:

```bash
rg -n "ankul01/task-manager|agent-factory-weld|Task Manager" src engine docs -g '!*.test.ts' -g '!docs/plans/**'
rg -n "ankul01" src engine/factory_engine -g '!*.test.ts'
```

Expected after Steps 1–5:

- No `ankul01/task-manager`, `Task Manager`, or `agent-factory-weld` under `src/` outside `*.test.ts`.
- No matches under `engine/factory_engine/`.
- The only `ankul01` hit under `src/` outside tests is `FACTORY_REF` in `src/lib/bootstrap-templates.ts`. Leave that line as it is.
- `docs/guides/tier1-github-only.md` and `docs/guides/coder-providers-and-fallback.md` have none of those target-repo strings. Do not rewrite them.
- Do not edit `docs/plans/**`, `engine/tests/**`, or `src/lib/*.test.ts`.

If the audit finds another runtime match in `src/` or `engine/factory_engine/` (not `FACTORY_REF`, not a test), replace the personal target repo with `your-org/your-repo` and a personal `*.vercel.app` host that is a deployment default with `https://your-factory.vercel.app`. Do not replace the hostname suffix check in `src/lib/webhook.ts` (`host.endsWith(".vercel.app")`); that is provider detection, not a personal URL.

### Step 7 — Add root `LICENSE`

Create `LICENSE` with the standard MIT license text and this copyright line only:

`Copyright (c) 2026 Agent Factory contributors`

No personal name, no email.

### Step 8 — Edit `.env.example` in place

Keep the nine existing keys and their placeholder style. Set the `ADMIN_USERNAME` example to `admin`. Leave `ADMIN_PASSWORD` empty. Add one comment above the admin block stating that login compares `ADMIN_USERNAME` and `ADMIN_PASSWORD` and that there is no `ADMIN_PASSWORD_HASH` in this version.

On the existing `DATABASE_URL` line and the existing `DIRECT_DATABASE_URL` line, replace the userinfo password `password` with `placeholder`. Keep the current hosts so each of those lines still contains `example`. The password token `placeholder` is itself a suppression marker. Do not introduce a database host that drops `example`, `placeholder`, `changeme`, `REDACTED`, and `test_key` from that line. Do not copy either URL into `README.md`.

Append a commented optional block, each value empty, for: `GEMINI_API_KEY`, `GROQ_API_KEY`, `NVIDIA_API_KEY`, `OPENAI_API_KEY`, `CURSOR_API_KEY`, `RENDER_DEPLOY_HOOK_URL`, `FACTORY_CALLBACK_URL`, `ORCHESTRATOR_URL`. Note that Tier 1 leaves `FACTORY_CALLBACK_URL`, `ORCHESTRATOR_URL`, and `ORCHESTRATOR_CALLBACK_SECRET` unset. Note that values must not use a `NEXT_PUBLIC_` prefix.

Do not put a live token, webhook secret, or database password in the file.

### Step 9 — Add `CONTRIBUTING.md`

Create `CONTRIBUTING.md` with these sections, in this order:

1. Local setup: `npm install` at the repo root; Python 3.12+ and `uv` for `engine/` (`engine/pyproject.toml` requires `>=3.12`); `cp .env.example .env.local`; fill secrets locally; `npm run db:push`. State that `npm run db:seed` does not insert a project.
2. Dev server: `npm run dev`.
3. Verification, as a copy-paste block: `npm run lint`, `npx tsc --noEmit`, `npm run build`, `npm test`, and `cd engine && uv run ruff check . && uv run pytest -v`.
4. Pull requests: one change set, no secrets, no `.env`, schema changes must stay additive, public webhooks stay on constant-time HMAC of the raw body. Point at `SECURITY.md` and `AGENTS.md` instead of pasting their full text.
5. Protected paths: `.github/workflows/**`, `src/proxy.ts`, `src/db/schema.ts`, and root `.agent-factory.yml`. Say target-repo settings belong in that repo's `.agent-factory.yml`, not in factory defaults.

### Step 10 — Rewrite `README.md`

Replace the current README body. Keep the H1 `Agent Factory`. Do not keep the instruction to seed `ankul01/task-manager` or to import only `ankul01/agent-factory` as if it were a personal target app. Do not include a `postgres://` or `postgresql://` URL anywhere in this file, including fenced examples. Tell the reader to copy database connection strings from the Neon dashboard into Vercel environment variables, and point at `.env.example` for the placeholder shape. Structure:

1. Two or three sentences: single-admin control plane (Next.js 16, Drizzle, Neon, Tailwind v4) plus a Python `factory-engine` that plans, codes, reviews, and fixes through GitHub Actions. State the pipeline order: Plan, Human Approve, Code, AI Review, Auto-Fix, Deploy.
2. A `mermaid` flowchart with those six nodes in that order. Do not use an image that has to be committed.
3. A two-column comparison:
   - **Tier 1 — GitHub-only, $0.** About five minutes. Needs GitHub Actions and one of `GEMINI_API_KEY` or `GROQ_API_KEY` for plan/review, plus `GEMINI_API_KEY` or `CURSOR_API_KEY` for code/fix, matching `docs/guides/tier1-github-only.md`. No Vercel project and no `DATABASE_URL`. Link that guide for the dispatch / `/revise` / merge / review / `/fix` sequence. Do not duplicate the whole guide.
   - **Tier 2 — Control plane, $0.** Vercel Hobby, Neon free tier, GitHub Actions. Link the same secrets as `.env.example`.
4. Tier 2 steps: click the Deploy with Vercel button; set the nine env names in Vercel with no `NEXT_PUBLIC_` prefix; `npm run db:push` against Neon; open the site, sign in with `ADMIN_USERNAME` / `ADMIN_PASSWORD`, and use **Add / Bootstrap Project**. Do not tell the reader to run a seed that inserts a row. Do not paste a database URL.
5. The Vercel button uses `https://vercel.com/button` and a `https://vercel.com/new/clone` link. `repository-url` is `https://github.com/ankul01/agent-factory`. The `env` parameter is exactly `DATABASE_URL,DIRECT_DATABASE_URL,GITHUB_PAT,ADMIN_USERNAME,ADMIN_PASSWORD,SESSION_SECRET,GITHUB_WEBHOOK_SECRET,ORCHESTRATOR_CALLBACK_SECRET,FACTORY_WEBHOOK_SECRET`. Add `envDescription` and `envLink` pointing at the blob URL for `.env.example` on `main`. The link contains names only.
6. Two fenced `yaml` examples, introduced as examples for a target repo's `.agent-factory.yml`, not as a patch to this repo's file.
   - `$0` free tier: `plan` and `review` use `provider: gemini` with a `fallback` entry `provider: groq` and `model: openai/gpt-oss-120b`. `code` and `fix` use `provider: gemini_cli`.
   - Cursor Pro: `plan` and `review` use `provider: cursor` and `model: claude-opus-5-5`. `code` and `fix` use `provider: cursor` and `model: composer-2.5`.
7. A link list, in this order: `docs/guides/tier1-github-only.md`, `docs/guides/coder-providers-and-fallback.md`, `docs/guides/repo-primitives.md`, `SECURITY.md`, `CONTRIBUTING.md`.
8. A short appendix, still generic:
   - Webhook payload URL `https://your-factory.vercel.app/api/webhooks/github`, content type `application/json`, secret from `GITHUB_WEBHOOK_SECRET`, events `pull_request`, `workflow_run`, `issue_comment`, `release`.
   - `deploy_mode: local` still moves a merged requirement to `READY_FOR_LOCAL` instead of `DEPLOYING`, shows a **Local** badge, and skips Render / `render.yaml` prompt text. Default remains `cloud`.
   - Failed requirements: `GET /api/requirements/{id}/diagnostics` and `POST /api/requirements/{id}/retry` still require `requireAdminSession`. Retry returns the requirement to `PLANNING`. Do not invent new routes.

### Step 11 — Add `docs/guides/repo-primitives.md`

OS-05 (`PR #65`) merges before this file is written. Write the guide against that contract. If `factory-engine check-primitives` is not on the branch when coding starts, stop and do not invent a different catalog. Do not add `engine/factory_engine/primitives.py`, `engine/factory_engine/cli.py` changes, `.agent-factory/primitives.yaml`, or `docs/decisions/**` in this PR.

Create a concise operator page. Do not paste this repo's seven-domain YAML or the ADR bodies from the OS-05 plan. Do not mention `ankul01/task-manager` or `agent-factory-weld`. Do not include a Postgres URL. Cover these points, in this order:

1. Optional target-repo file `.agent-factory/primitives.yaml`, loaded from the target checkout (`--target-dir`), not from the factory checkout. A missing file is success: an empty prompt block and no warning.
2. Domain fields in prose: `id`, `name`, `description`, `paths` (relative globs; reject absolute paths, a leading `~`, and `..`), optional `invariants`, and optional `adrs` that point at repo-relative Markdown files.
3. ADRs live as immediate `docs/decisions/NNNN-*.md` children (`NNNN` is four digits). Frontmatter `status` is exactly `active` or `superseded`. A duplicate four-digit prefix fails validation even when `primitives.yaml` is absent. The prompt block includes each linked `active` ADR once and omits `superseded` ADRs. Included bullets are those under the headings `Decision`, `Constraints`, and `Do Not`.
4. CLI: `factory-engine check-primitives --target-dir <repo>` (Python 3.12, `uv`, script `factory-engine` in `engine/pyproject.toml`). Success, including a missing file, prints `[factory-engine] check-primitives ok` and exits `0`. `PrimitivesValidationError` prints `[factory-engine] check-primitives failed: ...` to stderr and exits `1`. The command does not call an LLM. This PR does not add a workflow step that runs it.
5. Fail closed: an invalid catalog or a duplicate `NNNN-` prefix raises before any LLM call or coder dispatch on `plan`, `revise`, `trigger-coder`, and `review`. A review that already found a secret posts that deterministic finding and does not require a valid catalog.
6. The rendered block starts with `### Repository Primitives and ADR Constraints` when it is non-empty, is injected into planner, revise, coder, and review prompts, and is always `<= 4000` characters. When the text is cut, it ends with `...[primitives context truncated]...`. An empty selection omits the section.
7. One sentence that this page documents the OS-05 contract and does not by itself change engine behavior. Link `SECURITY.md` and `CONTRIBUTING.md`.

### Step 12 — Verify

Run the commands in Section 5. Confirm AC 11 with the `rg` commands in Step 6. Do not add a new test file: the seed lived in server components and `GET`, and `npm test` does not load them. Existing `src/lib/*.test.ts` and `engine/tests/**` must stay untouched and green.

Confirm the secret-scanner constraints without calling a live model:

- `rg -n "postgres(ql)?://" README.md` prints no matches.
- Every `.env.example` line that matches `postgres(ql)?://` also matches `example`, `placeholder`, `changeme`, `REDACTED`, or `test_key` on that same line, and the userinfo password on those lines is `placeholder`.
- `README.md` contains the five links in Step 10 item 7.
- `docs/guides/repo-primitives.md` contains `check-primitives`, `active`, `superseded`, `.agent-factory/primitives.yaml`, and `4000`.

For the UI, with an admin session and an empty `projects` table (local Neon or a temporary database — do not point at production), open `/` and `/backlog`, confirm the card, confirm the network log shows no project insert before submit, submit a fake `your-org/your-repo` only against that disposable database, and confirm navigation to `/projects/{id}`. Confirm a value with surrounding spaces is trimmed in the request payload. Confirm a failed `fetch` (offline, or a blocked request) re-enables the button and shows `Could not add project (network)`. Then confirm a database that already has a project does not show the card. There is no Playwright script in `package.json`; this pass is the browser check.

## 5. Verification, Risks & Rollback

- **Verification:**
  - `npm run lint && npx tsc --noEmit && npm run build && npm test`
  - `cd engine && uv run ruff check . && uv run pytest -v`
  - `rg -n "ankul01/task-manager|agent-factory-weld" src engine/factory_engine -g '!*.test.ts'`
  - `rg -n "ankul01" src -g '!*.test.ts'`
  - `rg -n "ankul01/task-manager|agent-factory-weld" docs/guides`
  - `rg -n "postgres(ql)?://" README.md` prints no matches
  - `git diff --name-only origin/main...HEAD` must not list `.github/workflows/`, `src/db/schema.ts`, `src/proxy.ts`, or `.agent-factory.yml`
  - Browser pass on `/` and `/backlog` for the empty and non-empty project cases, the trimmed payload, and the network-error button re-enable described in Step 12
- **Risks & Mitigations:**
  - **Auth:** The new card is only rendered from pages that already `redirect("/login")` without a session. `POST /api/projects` already calls `requireAdminSession`. Do not mark `/` or `/api/projects` public. The form sends no tokens to the browser beyond the existing session cookie.
  - **Authorization:** Any authenticated admin can create a project, which is the current `POST` rule. This PR does not add roles.
  - **Schema:** No migration. Existing rows stay. Unique index `projects_owner_repo_idx` still backs `onConflictDoNothing` and the `409` response.
  - **Backward compatibility:** `GET /api/projects` loses its insert side effect. Callers that depended on a GET to create `ankul01/task-manager` will now receive `{ projects: [] }` until they `POST`. Response field names are unchanged. `npm run db:seed` no longer creates that row; the missing-URL failure string is unchanged.
  - **Secrets:** `.env.example` and the Vercel button carry names and placeholders only. Database URL lines in `.env.example` keep a same-line scanner marker (`placeholder` in the userinfo and `example` in the host). `README.md` has no Postgres URL, because suppression applies to `.env.example` and test paths only. `seed.ts` must not log the database URL. Do not commit `.env` or `.env.local`.
  - **External timeout:** No new third-party HTTP call. Project create stays a database insert on the existing route. The card's `try` / `catch` / `finally` only handles that same-origin `fetch`. Vercel and Neon limits are unchanged.
  - **Residual personal URL:** `.github/workflows/reusable-deploy-render.yml` still defaults its deploy webhook to `https://agent-factory-weld.vercel.app/api/webhooks/deploy`. This PR must not edit that file. A later workflow PR should replace that default with an empty string or `https://your-factory.vercel.app` without making the input required.
  - **OS-05 ordering:** The primitives guide describes `check-primitives` and the `<= 4000` prompt block that OS-05 adds. Coding this task before that merge would document a command that is not on the branch. Wait for OS-05 (`PR #65`) before implementation. This PR still does not edit `engine/`.
  - **Legal:** The MIT copyright line is `Copyright (c) 2026 Agent Factory contributors`.
  - **UI regression:** Disabling **+ New Requirement** only when `projects.length === 0` avoids posting a requirement at the hard-coded fallback id `1`. With projects present, that button stays enabled. `finally` re-enables **Add / Bootstrap Project** after a network error so a single failed `fetch` cannot stick the form.
- **Rollback:** Revert the commit and redeploy. There is no migration to undo and no row to backfill. Already-created projects remain. After rollback, an empty database would again auto-insert `ankul01/task-manager` on the next `/`, `/backlog`, or `GET /api/projects` visit; that is the previous behavior, not a data delete. Production databases that already have projects do not change under either version.

```json plan-manifest
{
  "plan_id": "20261209-040927-os-06-open-source-v1-0-hygiene-pass",
  "slug": "os-06-open-source-v1-0-hygiene-pass",
  "requirement": "Make ankul01/agent-factory clean, generic, secure, and ready for public open-source v1.0 by removing hardcoded ankul01/task-manager seeding, adding MIT LICENSE, .env.example, and CONTRIBUTING.md, and rewriting README.md into a 10-minute self-hosting quickstart. Single Wave-1 task. Do not modify .github/workflows/**, src/db/schema.ts, src/proxy.ts, or root .agent-factory.yml.",
  "tasks": [
    {
      "id": "task-oss-hygiene",
      "title": "Open-source v1.0 hygiene pass",
      "type": "general",
      "description": "Remove silent ankul01/task-manager seeding from the dashboard, backlog, GET /api/projects, and db:seed. Show an Add / Bootstrap Project empty state that trims name, repoOwner, and repoName, POSTs to the existing projects route inside try/catch/finally, and navigates to /projects/{id} on 201. Add MIT LICENSE, CONTRIBUTING.md, a secrets-free .env.example whose Postgres URL lines include a same-line placeholder marker, and a 10-minute README with Tier 1 vs Tier 2, a Vercel deploy button, and links to tier1-github-only, coder-providers-and-fallback, and repo-primitives. Write docs/guides/repo-primitives.md as a concise guide to the OS-05 catalog: .agent-factory/primitives.yaml, docs/decisions/NNNN-*.md active and superseded ADRs, factory-engine check-primitives, fail-closed validation, and the <= 4000 character prompt block for planner, revise, coder, and review. Do not edit workflows, schema, proxy, root .agent-factory.yml, unit-test fixtures, or the engine.",
      "depends_on": [],
      "owned_paths": [
        "src/app/page.tsx",
        "src/app/backlog/page.tsx",
        "src/app/api/projects/route.ts",
        "src/db/seed.ts",
        "src/components/DashboardClient.tsx",
        "src/components/BacklogClient.tsx",
        "src/components/EmptyProjectsOnboarding.tsx",
        "README.md",
        "LICENSE",
        "CONTRIBUTING.md",
        ".env.example",
        "docs/guides/repo-primitives.md"
      ],
      "skills": ["fullstack-next"],
      "acceptance_criteria": [
        "An empty projects table renders Add / Bootstrap Project on / and /backlog, trims inputs, re-enables submit after a network error, and inserts no ankul01/task-manager row",
        "GET /api/projects on an empty table returns 200 { projects: [] } and POST status codes stay 201, 409, 400, and 401",
        "npm run db:seed inserts nothing and still fails with the existing message when both database URLs are unset",
        "LICENSE, CONTRIBUTING.md, .env.example, and README.md exist at the repo root with the Vercel button and both stages snippets; .env.example has no real secrets and every Postgres URL line includes a placeholder marker",
        "README.md links docs/guides/coder-providers-and-fallback.md and contains no postgres URL; docs/guides/repo-primitives.md documents the OS-05 catalog including factory-engine check-primitives, fail-closed validation, and a <= 4000 character prompt block",
        "rg finds no ankul01/task-manager or agent-factory-weld under src or engine/factory_engine outside *.test.ts, and the only non-test ankul01 hit under src is FACTORY_REF",
        "npm run lint && npx tsc --noEmit && npm run build && npm test and cd engine && uv run ruff check . && uv run pytest -v pass with zero errors"
      ]
    }
  ]
}
```
