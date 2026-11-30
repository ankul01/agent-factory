---
plan_id: 20261129-200403-create-local-deploy-mode
status: draft
created_at: 2026-11-29T20:04:03Z
model: openai/gpt-oss-120b
route_name: groq-oss
workflow_run_url: https://github.com/ankul01/agent-factory/actions/runs/46304357611
requirement: "# Feature: Support `deploy_mode: local` (Skip Cloud Deployment for Local-First Repos)\n\n## Objective\nEnable `agent-factory` to build, review, test, and merge code for repositories that run exclusively on a local machine (no Render or cloud deployment). In `local` mode, the pipeline must skip all Render deployment and live-URL smoke-test steps, avoid generating cloud deployment configs, and transition tasks to a clean terminal state so the dashboard never stalls waiting for a cloud deploy.\n\n## Functional Requirements\n\n### 1. Project / Repository Configuration & Schema\n- Add a `deploy_mode` field to the repository/project configuration (and Drizzle/Neon Postgres schema if repo settings are persisted in DB) supporting values:\n  - `cloud` (default \u2014 preserves 100% backward compatibility with existing Render-deployed repos)\n  - `local` (skips cloud deployment and live-URL smoke tests)\n- Include a safe database migration that defaults all existing records to `cloud`.\n\n### 2. Reusable GitHub Actions Workflows (`workflow_call`)\n- Add an optional `deploy_mode` string input (`default: 'cloud'`) to the reusable CI/CD workflow(s) using `on: workflow_call` inputs.\n- Gate the Render deployment job and live-URL smoke-test job with `if: inputs.deploy_mode != 'local'`.\n- **Important dependency guard:** Ensure any downstream status-reporting or completion job that uses `needs:` on the deploy/smoke-test job still executes when those jobs are skipped (e.g., check `!failure() && !cancelled()` so a skipped deploy does not silently skip the completion callback).\n- Keep all CI quality gates active in `local` mode: linting, unit tests, automated PR review, and `/fix` loops.\n\n### 3. Webhook & Dashboard State Machine\n- Update `/api/webhooks/github` (and the control-plane status logic) so that when a repo is configured with `deploy_mode: local`:\n  - Passing CI + PR merge (or PR ready-for-test) transitions the task directly to a terminal state: `READY_FOR_LOCAL` (instead of waiting indefinitely for a Render deploy or smoke-test webhook).\n  - Never mark a `local` task as failed or stale due to a missing deployment URL.\n- Update the Next.js dashboard UI to display a `Local` badge and a copyable one-liner for testing (e.g., `git fetch && git checkout <branch>` for open PRs, or `git pull origin main` after merge).\n\n### 4. Planner & Coder Agent Prompt Context\n- Pass `deploy_mode` into the Python factory-engine planner and coder prompts.\n- When `deploy_mode == 'local'`, instruct agents:\n  - Do NOT generate `render.yaml`, Render health-check boilerplate, or cloud deployment scripts.\n  - Ensure all automated tests run cleanly offline/mocked in GitHub Actions (`ubuntu-latest`) without requiring live cloud URLs or local hardware.\n\n## Out of Scope (Not Required for Tier 1)\n- Self-hosted GitHub Actions runners on macOS.\n- Automated local server restarts or pushing builds to the local machine.\n- Changes to existing `cloud` / Render deployment flows.\n\n## Acceptance Criteria\n1. **Backward Compatibility:** Existing `cloud` repos continue triggering Render deploys and smoke tests with zero behavior changes.\n2. **Local Mode Workflow:** A repo with `deploy_mode: local` executes planning, coding, PR review, and mocked CI checks, cleanly skips Render deploy + cloud smoke tests, and succeeds without workflow errors.\n3. **Dashboard Sync:** Merging a PR on a `local` repo transitions the task to `READY_FOR_LOCAL` on the dashboard without hanging in a \"Deploying\" state.\n4. **Tests:** Unit tests cover webhook state transitions for both `cloud` and `local` modes, plus prompt-builder tests verifying cloud deployment instructions are omitted in `local` mode."
---

# Draft Plan: 20261129-200403-create-local-deploy-mode

> **Human Review Required:** Merging this Pull Request to the default branch marks this exact file and commit SHA as approved for implementation.

## 1. Clarifying Questions and Assumptions  

### Clarifying Questions  
- None  

### Assumptions  
1. Repository/project configuration is stored in a JSON/YAML file **and** persisted in a Drizzle‑Neon table named `repositories` (or similar) with a TypeScript type `RepositoryConfig`.  
2. The CI/CD pipeline is driven by a reusable workflow located at `.github/workflows/ci.yml` (or a similarly named file) that is invoked via `workflow_call`.  
3. The status‑reporting/completion job is named `status_report` and uses `needs: [render_deploy, smoke_test]`.  
4. The dashboard UI reads the `deploy_mode` field from the same API that serves repository details (`/api/repositories/[id]`).  
5. The Python engine reads the repo config via a helper `get_repo_config(repo_id)` that returns a Pydantic model.  
6. The state machine enum `TaskState` currently includes `DEPLOYING`, `SMOKE_TESTING`, `READY`, etc., and we can safely add a new value `READY_FOR_LOCAL`.  

---

## 2. Scope and Non‑Goals  

### In Scope  
- Add `deploy_mode` (`'cloud' | 'local'`) to the repository configuration schema (TS type, Pydantic model, and Drizzle table).  
- Provide an additive DB migration that adds the column with a default of `'cloud'` and back‑fills existing rows.  
- Extend the reusable GitHub Actions workflow(s) with an optional `deploy_mode` input (default `cloud`).  
- Guard Render deployment and smoke‑test jobs with `if: inputs.deploy_mode != 'local'`.  
- Adjust downstream status/completion jobs to run even when the gated jobs are skipped.  
- Update `/api/webhooks/github` (and any shared status‑logic) to transition to `READY_FOR_LOCAL` when `deploy_mode === 'local'`.  
- Add a “Local” badge and a copy‑able one‑liner to the Next.js dashboard UI.  
- Pass `deploy_mode` through the Python engine’s planner & coder prompt builders, and modify the prompt templates to omit cloud‑specific instructions when `local`.  
- Add unit tests for the webhook state transition and for the prompt builder logic covering both modes.  

### Non‑Goals  
- Implement actual local‑machine deployment mechanisms (e.g., SSH, Docker).  
- Provide self‑hosted macOS runners or any changes to the existing Render deployment flow.  
- Modify any existing cloud‑only jobs beyond the simple gating logic.  
- Refactor the entire dashboard state machine—only the new terminal state is added.  

---

## 3. Acceptance Criteria  

1. **Backward Compatibility** – After the change, a repository **without** a `deploy_mode` field (or with `'cloud'`) continues to trigger Render deployment and smoke‑test jobs exactly as before; no new failures appear in CI.  

2. **Local Mode Workflow** – For a repo whose persisted config contains `deploy_mode: 'local'`:  
   - The CI workflow runs lint, unit tests, PR‑review, and any `/fix` loops.  
   - Render deployment and live‑URL smoke‑test jobs are **skipped** (visible as “skipped” in the GitHub Actions UI).  
   - The workflow finishes with a **successful** overall status (green check).  

3. **Dashboard Sync** – When a PR on a `local` repo is merged, the dashboard instantly shows the task in state `READY_FOR_LOCAL` (no “Deploying” spinner). The repository card displays a **Local** badge and a copy‑able command line snippet (`git fetch && git checkout <branch>` or `git pull origin main`).  

4. **Unit Test Coverage** –  
   - `tests/webhooks/github.test.ts` asserts that a webhook payload for a `local` repo results in `READY_FOR_LOCAL`.  
   - `tests/engine/prompt_builder.test.py` confirms that when `deploy_mode='local'` the generated prompt does **not** contain the strings `render.yaml`, `Render`, or any cloud‑deployment instructions.  

5. **Lint / Type Safety** – All new/modified TypeScript files pass `npx tsc --noEmit` with **no** `any` types, and `npm run lint` reports zero errors. Python files pass `ruff` linting and type‑checking (`pyright` or `mypy`).  

6. **Database Migration Safety** – Running `npm run db:migrate` on a fresh clone of the production DB adds the column with default `'cloud'` and does **not** alter any existing data.  

---

## 4. Proposed Implementation Steps  

| Step | Target Path / Module | Action | Invariants / Guardrails |
|------|----------------------|--------|--------------------------|
| 1 | `src/types/repo.ts` (or similar) | Add `deploy_mode?: 'cloud' | 'local'` to the `RepositoryConfig` interface; default to `'cloud'` in the parsing helper. | No `any`; exhaustive union. |
| 2 | `engine/models/repo.py` | Extend the Pydantic model `RepoConfig` with `deploy_mode: Literal['cloud', 'local'] = 'cloud'`. | Validation error on unknown values. |
| 3 | `drizzle/schema.ts` (or wherever the `repositories` table is defined) | Add a new column `deploy_mode` of type `text` with `.default('cloud')`. | Column is nullable = false; additive only. |
| 4 | `drizzle/migrations/xxxx_add_deploy_mode.ts` | Create an additive migration: `alterTable('repositories').addColumn('deploy_mode', text('deploy_mode').default('cloud').notNull())`. | Migration is **additive only**; does not drop/rename. |
| 5 | `.github/workflows/ci.yml` (reusable workflow) | Add `inputs:` block entry `deploy_mode: {type: string, default: 'cloud'}`. | No breaking change to callers because default remains `cloud`. |
| 6 | Same workflow file | Wrap the Render deployment job (`render_deploy`) and the smoke‑test job (`smoke_test`) with `if: ${{ inputs.deploy_mode != 'local' }}`. | Jobs still appear in the UI as “skipped” not “cancelled”. |
| 7 | Same workflow file | Adjust any downstream job that has `needs: [render_deploy, smoke_test]` to add a condition: `if: ${{ !cancelled() && !failure() }}` (or `if: ${{ always() }}` plus explicit success handling) so it runs even when the gated jobs are skipped. | Ensure status_report still posts a success payload. |
| 8 | `src/app/api/webhooks/github/route.ts` (or equivalent) | After CI success detection, read `repo.deploy_mode`. If `'local'`, set task state to `READY_FOR_LOCAL` instead of waiting for `DEPLOYING` → `SMOKE_TESTING`. | Guard against null – fallback to `'cloud'`. |
| 9 | `src/app/dashboard/components/RepoBadge.tsx` (or similar) | Render a Tailwind badge with text “Local” when `repo.deploy_mode === 'local'`. Add a copy‑to‑clipboard button showing the appropriate command (`git fetch && git checkout ${{branch}}` or `git pull origin main`). | Component remains server‑side unless interactivity needed – use `use client` only for clipboard. |
|10| `engine/planner/prompt_builder.py` (or similar) | Extend the function `build_context(repo_config)` to include `deploy_mode`. Update Jinja/templating files that generate prompts: add a conditional block `{% if deploy_mode == 'local' %} ... omit render instructions ... {% else %} ... include render instructions ... {% endif %}`. | Ensure template rendering never raises `UndefinedError`. |
|11| `engine/prompts/coder.md` (or whichever prompt file) | Add a section comment explaining that when `deploy_mode` is `local` the agent must *not* generate any Render‑specific files. | No hard‑coded strings elsewhere. |
|12| `tests/webhooks/github.test.ts` | Add test case that mocks a repo config with `deploy_mode: 'local'` and asserts the webhook response updates task state to `READY_FOR_LOCAL`. | Use existing test utilities; keep CI fast. |
|13| `tests/engine/prompt_builder.test.py` | Add test that builds a prompt with `deploy_mode='local'` and asserts absence of `render.yaml` and presence of a comment like “Local‑only repository”. | Run with `pytest -q`. |
|14| `package.json` / `engine/pyproject.toml` | Add a script alias `npm run db:migrate` (if not present) that runs the drizzle migration CLI. | Ensure CI runs migration before tests. |
|15| Documentation (`README.md` or docs) | Add a section “Local‑First Repositories” describing the new `deploy_mode` field and its effects. | Keep docs versioned with code. |
|16| **Protected Paths Note** – Do **not** modify any files under `.github/workflows/**` that are *not* the reusable CI workflow, nor any existing auth middleware (`src/middleware/auth.ts`). If future changes are needed there, they must be coordinated with security owners. |

All steps are atomic and can be merged in a single PR. The migration step (4) is additive and safe to run on production without downtime.

---

## 5. Verification, Risks & Rollback  

### Verification  
```bash
# 1. TypeScript compile & lint
npm ci
npx tsc --noEmit
npm run lint

# 2. Build the Next.js app (ensures dashboard compiles)
npm run build

# 3. Run DB migration locally against a copy of prod data
npm run db:migrate

# 4. Unit / integration tests
npm test               # runs jest for TS
cd engine && uv run ruff check .
cd engine && uv run pytest -q

# 5. GitHub Actions dry‑run (using act or a fork)
act -j ci --workflow .github/workflows/ci.yml -e .github/event-payloads/push.json
# Verify that when `inputs.deploy_mode` is set to `local` the render_deploy and smoke_test jobs are marked “skipped” and the final status_report job runs.
```

### Risks & Mitigations  

| Risk | Impact | Mitigation |
|------|--------|------------|
| **DB migration breaks production** (e.g., column already exists, default not applied) | Deploy failure, service downtime | Write migration as additive only; test on a snapshot of prod DB; include a pre‑deployment `SELECT column_name FROM information_schema.columns` guard that aborts if column exists. |
| **Existing CI callers forget to pass `deploy_mode`** (they rely on default) | No change in behavior – acceptable because default is `'cloud'`. | Explicitly document default; CI callers remain unchanged. |
| **Skipped deploy/smoke jobs cause downstream `needs:` jobs to be cancelled** | Dashboard never receives completion callback → task hangs. | Add `if: ${{ always() }}` (or the `!failure() && !cancelled()` guard) on downstream jobs (Step 7). |
| **Prompt templates still include Render instructions** | Agents generate unnecessary files, causing CI failures. | Add unit test (Step 13) that asserts absence; run tests in CI. |
| **Dashboard UI shows badge incorrectly** (e.g., `undefined`) | Confusing UX. | Ensure component defaults to empty string when `deploy_mode` missing; TS type includes fallback `'cloud'`. |
| **Security – exposing `deploy_mode` in public API** | Information leakage not critical, but keep consistent with existing config exposure. | The field is already part of repo config returned to authenticated dashboard users; no new secret data. |
| **Rollback complexity** | Need to revert DB schema and workflow changes. | Keep migration file reversible (`down` method drops column); keep a separate PR that only removes the column and workflow modifications if needed. |

### Rollback Strategy  

1. **Code Rollback** – Revert the PR (GitHub “Revert” button). All source changes are isolated in a single PR, so a revert restores previous TS/Python files and workflow YAML.  
2. **Database** – The migration file includes a `down` operation (`alterTable('repositories').dropColumn('deploy_mode')`). Running `npm run db:migrate:down` (or the equivalent Drizzle CLI) will drop the column, restoring the original schema. Since the column is additive and nullable‑defaulted, dropping it does not affect existing data.  
3. **Dashboard & Prompt** – Reverting the code automatically removes the badge and the conditional prompt logic.  
4. **Verification After Rollback** – Re‑run the full test suite and a smoke CI run on a branch to ensure no residual “skipped” jobs or state‑machine errors remain.  

Because the migration is additive and the CI gating only *skips* jobs (does not delete them), the rollback can be performed without requiring a separate maintenance window.  

---  

*End of technical specification.*
