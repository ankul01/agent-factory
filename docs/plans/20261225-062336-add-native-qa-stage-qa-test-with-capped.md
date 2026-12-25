---
plan_id: 20261225-062336-add-native-qa-stage-qa-test-with-capped
status: draft
created_at: 2026-12-25T06:23:36Z
revised_at: 2026-12-25T06:34:00Z
---

> **Human Review Required:** This plan is a draft. Review the scope, acceptance criteria, and implementation steps, then approve or request another `/revise` before coding starts.

# Add native QA stage (`qa-test`) with capped auto-fix

Add a native QA stage that runs after `pr-review.yml` records `APPROVED`, verifies acceptance criteria and configured tests, enforces secret and security hygiene, dispatches the caller fix workflow at most twice on failure, and applies `ready-for-human-review` only when both Code Review and QA pass. Humans still merge. This PR does not auto-merge and does not add headless browser E2E.

Human review explicitly approved the protected-path edits listed in the fenced block below. Implementation must not skip those approved edits. The proxy change is limited to adding `/api/webhooks/qa-complete` to `PUBLIC_EXACT_PATHS`, with fail-closed constant-time Bearer auth via `ORCHESTRATOR_CALLBACK_SECRET`.

```
Approved protected-path edits for the implementation PR:
.github/workflows/reusable-qa-test.yml
.github/workflows/qa-test.yml
.github/workflows/code-fix.yml
src/db/schema.ts
src/proxy.ts
.agent-factory.yml
```

## 1. Clarifying Questions and Assumptions

### Clarifying Questions

- None

### Assumptions

- **`qa.max_fix_attempts` (resolved, 2026-12-25T06:28:59Z).** `qa.max_fix_attempts` (default `2`) is the maximum number of caller fix-workflow dispatches, not the total number of QA runs. `attempt` is the 1-based QA run number stored in `<!-- agent-factory:qa attempt=N verdict=... -->`. On `FAILED`, if the number of fix-workflow dispatches already made for this QA loop is less than `qa.max_fix_attempts`, dispatch the caller fix workflow. On `FAILED` after `qa.max_fix_attempts` dispatches have already occurred, set `ESCALATED`. With the default that is: QA run 1 `FAILED` → dispatch fix attempt 1 of 2; QA run 2 `FAILED` → dispatch fix attempt 2 of 2; QA run 3 `FAILED` → verdict `ESCALATED`, apply `qa-escalated`, stop auto-retrying, and tag the repository owner and PR author.
- **QA webhook secret (resolved).** Authenticate `POST /api/webhooks/qa-complete` with a constant-time `Authorization: Bearer` comparison against `ORCHESTRATOR_CALLBACK_SECRET` via `safeEqual`, matching `/api/callbacks/workflow`. Return JSON `404` `{ error: "Requirement not found" }` when the requirement or coding task cannot be matched. The engine treats a JSON 404 as a skip, matching `post_workflow_callback`.
- **Review auto-fix (resolved).** Keep the existing reusable PR review inline `factory-engine fix-pr --trigger-source auto` unchanged. QA auto-fix is a separate loop with its own comment marker and `qa.max_fix_attempts` cap. Review auto-fix still uses `factory-autofix-attempt` and `max_autofix_retries`.
- **Requirement status (resolved).** `qa.enabled: false` skips the QA job with a notice and does not apply `ready-for-human-review` from QA. QA `FAILED` / `ESCALATED` leave `requirements.status` at `IN_REVIEW` via `nextRequirementStatus` / `transitionRequirementStatus`. Persist outcome only on `qa_runs`. Do not add a new requirement status.
- **Protected paths (resolved).** Human review explicitly approved the fenced protected-path list above. Implementation must not skip those edits. The proxy change adds `/api/webhooks/qa-complete` to `PUBLIC_EXACT_PATHS` with fail-closed constant-time Bearer auth via `ORCHESTRATOR_CALLBACK_SECRET`.
- Control-plane tests use the existing runner `npm test`. `package.json` has no Vitest dependency. New route, installer, dashboard-helper, and status tests live beside the existing lib tests.
- Engine tests stay offline: `pytest`, `respx`, `tmp_path`, mocked `GitHubClient` / `LLMClient` / subprocess. No live GitHub, LLM, or shell network.
- The schema module currently has no `drizzle/` SQL folder. The schema change is strictly additive (`qaRuns` table + unique index). Operators apply it with `npm run db:push` against Neon, matching current live sync. `npm run db:generate` may emit SQL under `drizzle/` if that command succeeds in the implementation environment; generated SQL must be `CREATE TABLE` / `CREATE UNIQUE INDEX` only.
- `GitHubClient` today exposes `get_pull_request`, `get_pr_diff`, `create_pull_request`, `comment_on_pr`, `list_pr_comments`, and `run_gh`. Label add/remove and `gh workflow run` are new methods or `run_gh` wrappers added in this change.
- Create packaged prompt file `engine/factory_engine/prompts/qa.md`, loaded from the factory checkout (`factory_dir` includes the engine tree via sparse-checkout). Optional override remains `load_prompts(factory_dir, archetype, "qa")` reading a factory prompts file named `qa.md` when present.
- `run_configured_llm_stage` currently accepts `StageKind = Literal["plan", "review"]`. QA reuses the reviewer timeout and profile path: extend `resolve_llm_stage` / `StageKind` so `stage="qa"` falls back to `stages.review` when `stages.qa` is omitted, and uses `profile_label="qa"` only after `DEFAULT_PROFILES_CONFIG.profiles` gains a `"qa"` entry that copies the reviewer routes. If adding a profile is riskier, QA may call `resolve_llm_stage(config, "review")` when `stages.qa` is omitted and `profile="reviewer"` on the legacy `LLMClient.generate` path.
- QA command execution uses `subprocess.run` with an explicit timeout (default 600 seconds), `cwd=target_dir`, and argv from `qa.command` or `test_command`. Empty command → `testStatus=PENDING`, never `PASSED`. Non-zero exit → `FAILED`. Timeout → `FAILED`.
- Untrusted GitHub contexts in workflow `run:` steps are bound through `env:` and double-quoted. `workflow_dispatch` inputs on the caller fix workflow are quoted strings.
- Dashboard rendering uses `StatusBadge`, plain React text, `?? "—"` for missing QA rows, and `rel="noopener noreferrer"` on comment and run URLs. No `dangerouslySetInnerHTML`.
- Root factory config does not need a `stages.qa` block. Omitted `stages.qa` falls back to the reviewer route. Optional `qa.*` keys may be added later by operators.
- Existing exports stay intact: `FactoryConfig`, `StagesConfig`, `load_config`, `resolve_llm_stage`, `StageProfileLabel`, `generateInstallScript`, `getTier1Templates`, `getTier1ReleaseTemplates`, `verifyGitHubWebhookSignature`, `safeEqual`, `nextRequirementStatus`, `classifyWorkflowStage`, `getRequirementDetail`.

## 2. Scope and Non-Goals

- **In Scope:**
  - Create engine stage `engine/factory_engine/stages/qa_test.py` and CLI `factory-engine qa-test`.
  - Config: optional `stages.qa`, `qa.enabled` (default `true`), `qa.max_fix_attempts` (default `2`, counting caller fix-workflow dispatches), `qa.command` (optional; default `test_command`).
  - `StageProfileLabel` includes `"qa"`. Reviewer fallback when `stages.qa` is omitted.
  - Principal QA prompt, deterministic secret/security scan, structured PR comment + machine marker, labels `ready-for-human-review` / `qa-failed` / `qa-escalated`.
  - Auto-dispatch of the caller fix workflow with failing tests, repro steps, and security findings, capped by `qa.max_fix_attempts` dispatches.
  - Create reusable and caller QA workflows (approved protected-path fence). Auto trigger after approved review, plus manual `/qa`.
  - Least-privilege permissions; org-safe collaborator checks for `/qa`.
  - Additive `workflow_dispatch` on the caller fix workflow so QA can dispatch it without breaking `/fix`.
  - Tier 1 installer, create `release/tier1/qa-test.yml`, `install.sh`, `SHA256SUMS`, docs (`docs/guides/tier1-github-only.md`, `README.md`) describing the 6-stage flow.
  - Additive `qaRuns` table, create `POST /api/webhooks/qa-complete`, dashboard QA verdict / attempt / security / escalation.
  - Pytest + `node:test` coverage listed in Acceptance Criteria.
- **Non-Goals:**
  - Auto-merging PRs. Humans always merge.
  - Headless browser E2E inside GitHub Actions in v1.
  - Changing review verdict strings (`APPROVED` / `CHANGES_REQUESTED`) or `review_runs` columns.
  - Adding a new `requirements.status` value.
  - Rewriting `/fix` or `/revise` owner gates except the new `/qa` caller and the additive `workflow_dispatch` path on the caller fix workflow.
  - Paid SaaS, unbounded LLM loops, or live secret values in logs/comments.

## 3. Acceptance Criteria

1. **Given** a feature PR whose latest automated review comment verdict is `APPROVED`, **when** the QA caller workflow runs with `qa.enabled` true (default), **then** `factory-engine qa-test` executes the configured QA command (or `test_command`), scans the diff, posts a QA report, and writes `<!-- agent-factory:qa attempt=N verdict=... -->`.
2. **Given** QA finds 0 P0, 0 P1, `security_status == PASS`, tests not `FAILED`, diff not truncated, and the latest review verdict is `APPROVED`, **when** the stage finishes, **then** verdict is `PASSED`, label `ready-for-human-review` is applied, and labels `qa-failed` / `qa-escalated` are removed if present.
3. **Given** QA `FAILED` on QA run 1 with `qa.max_fix_attempts=2` and zero prior fix-workflow dispatches, **when** the stage finishes, **then** verdict stays `FAILED`, label `qa-failed` is applied, `ready-for-human-review` is absent, and the caller fix workflow is dispatched with failing tests, repro steps, and security findings (fix attempt 1 of 2). **Given** QA `FAILED` again on QA run 2 with `qa.max_fix_attempts=2` and one prior fix-workflow dispatch, **when** the stage finishes, **then** verdict stays `FAILED`, label `qa-failed` remains, `ready-for-human-review` is absent, and the caller fix workflow is dispatched again (fix attempt 2 of 2).
4. **Given** a third QA `FAILED` on QA run 3 with `qa.max_fix_attempts=2` after two fix-workflow dispatches, **when** the stage finishes, **then** verdict is `ESCALATED`, label `qa-escalated` is applied, no further fix-workflow dispatch occurs, and the comment tags the repository owner and PR author.
5. **Given** a diff or changed file containing a hardcoded secret pattern already detected by `scan_added_diff_lines`, or `NEXT_PUBLIC_*` assignment of a secret-like value, **when** QA runs, **then** `security_status=FLAGGED`, at least one `[P0]` is recorded, the verdict cannot be `PASSED`, and neither logs nor the PR comment contain the raw secret (masked prefix or `[REDACTED:<pattern_name>]` only). The stage never reads process env secret values for the scan.
6. **Given** factory config with `stages.review` set and `stages.qa` omitted, **when** config is loaded and QA resolves its LLM route, **then** the reviewer provider and model chain is used and existing review routing tests still pass.
7. **Given** `qa.enabled: false`, **when** `qa-test` runs, **then** the stage exits 0 without posting a passing verdict, without applying `ready-for-human-review`, and without dispatching the caller fix workflow.
8. **Given** skipped tests or an empty QA/`test_command`, **when** QA evaluates the run, **then** `testStatus` is `PENDING` and the verdict is not `PASSED`.
9. **Given** a truncated diff (`MAX_DIFF_CHARS` / 100000, same constant as `pr_review.py`), **when** the LLM would otherwise pass QA, **then** the verdict is not `PASSED`.
10. **Given** `POST /api/webhooks/qa-complete` with a valid Bearer `ORCHESTRATOR_CALLBACK_SECRET` and a payload that matches an existing coding task, **when** the same `codingTaskId`+`ghRunId` is delivered twice, **then** both responses are 200 and `qa_runs` has one row (`onConflictDoUpdate` on `qa_runs_task_gh_run_idx`). Missing requirement or task returns JSON 404. A bad or missing secret returns 401. Invalid JSON or body returns 400. Unconfigured secret returns 500.
11. **Given** a requirement detail page or requirements table with a latest `qaRuns` row, **when** the UI renders, **then** it shows QA verdict, attempt N of max (for example 1 of 2), security badge `PASS` or `FLAGGED`, and escalation when verdict is `ESCALATED`. Legacy rows with no QA data render `—`.
12. **Given** `npx tsx scripts/render-tier1-release.ts`, **when** `npm test` runs, **then** committed `install.sh` matches `generateInstallScript()`, create `release/tier1/qa-test.yml` is present, `SHA256SUMS` includes `qa-test.yml`, and installer asset lists include `qa-test.yml`.
13. **Given** a `/qa` comment from a Bot, or from a user whose `author_association` is not `OWNER`, `MEMBER`, or `COLLABORATOR`, **when** the QA caller workflow evaluates the event, **then** the job is skipped. A collaborator `/qa` on a non-plan open PR starts QA. Auto trigger runs only when the completed PR review workflow conclusion is success **and** the latest review comment parses as `APPROVED`.
14. **Given** QA caller and reusable workflow_run events, **when** `classifyWorkflowStage` runs, **then** those filenames return `ignored` and cannot move `requirements.status` backward.
15. **Verification commands** in section 5 pass.

## 4. Proposed Implementation Steps

| Step | Files | Work |
|---|---|---|
| 1 | `engine/factory_engine/config.py`, `engine/factory_engine/stage_routing.py`, `engine/tests/test_config.py`, `engine/tests/test_stage_routing.py` | Add optional `StagesConfig.qa: StageRouteConfig \| None`. Treat `"qa"` as an LLM stage key alongside `"plan"` and `"review"`. Add `QaConfig` (`enabled: bool = True`, `max_fix_attempts: int = 2`, `command: str \| None = None`) on `FactoryConfig` as nested `qa`. `max_fix_attempts` is the maximum number of caller fix-workflow dispatches. `_normalize_empty_stages` must also consider `stages.qa`. `resolve_llm_stage` accepts `"qa"`: use `stages.qa` when set, else `stages.review`. Extend `StageProfileLabel` to `Literal["planner", "reviewer", "qa"]`. `_default_model_for_provider` for `"qa"` uses the reviewer profile routes when `"qa"` is absent from `DEFAULT_PROFILES_CONFIG`. Keep `extra="ignore"` and language-agnostic defaults. |
| 2 | `engine/factory_engine/llm/models.py`, `engine/factory_engine/llm/stage_orchestrator.py`, `engine/factory_engine/preflight_llm_secrets.py`, `engine/factory_engine/cli.py`, `.github/actions/preflight-llm-secrets/action.yml` | Add profile `"qa"` cloned from reviewer timeouts, or map QA onto the reviewer profile. Extend `StageKind` / preflight so `--stage qa` checks the resolved QA/review chain. CLI subcommand `qa-test` with `--pr-number`, `--pr-body`, `--run-url`, `--model-override`, `--dry-run`, `--gh-run-id`, `--requirement-id`, common `--target-dir` / `--factory-dir`. |
| 3 | Create `engine/factory_engine/prompts/qa.md`; edit `engine/factory_engine/prompts/loader.py` only if a packaged-file helper is required; edit `engine/factory_engine/prompts/__init__.py` | Principal QA prompt: compare diff + test output to Acceptance Criteria from sibling `.plan.json` or plan markdown referenced in the PR body (`extract_plan_reference` pattern from `pr_review.py`) or the PR description. Require structured verdict `PASSED` \| `FAILED`, `security_status`, P0/P1 with repro steps. |
| 4 | `engine/factory_engine/github/api.py` | Add bounded helpers: `add_labels`, `remove_label`, `ensure_label` optional, `dispatch_workflow(workflow_file, inputs)`. Keep existing methods. Pagination rules unchanged. |
| 5 | Create `engine/factory_engine/security/qa_scan.py`; reuse `scan_added_diff_lines` / `redact_secret_patterns` / `format_secret_findings_block` | Mandatory deterministic scan of the unified diff and added lines: existing secret patterns; `NEXT_PUBLIC_` keys assigned secret-like values; public webhook handlers missing `timingSafeEqual` / `verifyGitHubWebhookSignature` / `safeEqual`; `eval(`, `exec(`, `os.system`, `subprocess` with `shell=True` on interpolated input; SQL string interpolation. Findings are P0. Never print raw matches. Inspect both `a/` and `b/` rename paths via existing diff header regex. |
| 6 | Create `engine/factory_engine/stages/qa_test.py`; edit `engine/factory_engine/github/callback.py` (additive helper only) | Implement `run_qa_test(...)`. Load trusted config from base ref when possible (same fail-closed fetch pattern as review). Read prior QA attempt from paginated `list_pr_comments`. Count prior caller fix-workflow dispatches for this QA loop from those comments (or an equivalent persisted dispatch counter). Run QA command with timeout. Fail closed on skip/truncate/LLM failure (`PENDING`/`FAILED`, never `PASSED`). Post structured comment. Apply/remove labels. Dispatch the caller fix workflow only when `FAILED` and prior dispatch count `< qa.max_fix_attempts`. With default `2`: QA run 1 fail dispatches fix 1 of 2; QA run 2 fail dispatches fix 2 of 2; QA run 3 fail sets `ESCALATED` and does not dispatch. On escalate, comment `@owner` `@pr_author`. POST QA result to `{ORCHESTRATOR_URL}/api/webhooks/qa-complete` when URL+secret exist; skip on unset URL/secret; treat JSON 404 as skip. All writes stay under `target_dir`. `factory_dir` is read-only. |
| 7 | Create `engine/tests/test_qa_test.py` | Offline tests listed in section 5. |
| 8 | Create reusable and caller QA workflows from the approved protected-path fence | Thin YAML. Dual checkout `target` + sparse `factory` (`engine`, `skills`, factory prompts, `.github/actions/preflight-llm-secrets`). `uv run --project ../factory/engine` with `working-directory: target`. `astral-sh/setup-uv` `cache-dependency-glob: "factory/engine/pyproject.toml"`. Permissions: `contents: read`, `pull-requests: write`, `issues: write`, `actions: write`. Optional `workflow_call` secrets matching review LLM secrets plus `ORCHESTRATOR_CALLBACK_SECRET`. Skip plan heads, drafts, fork PRs for LLM. Caller auto trigger: `workflow_run` of the PR review caller `completed`. Manual: `issue_comment` `/qa` with Bot skip and `author_association` in `OWNER`/`MEMBER`/`COLLABORATOR` (do not require `github.actor == github.repository_owner`). Bind `github.event.*` through `env:`. |
| 9 | Edit the caller fix workflow and `src/lib/bootstrap-templates.ts` (`CODE_FIX_YML`) | Add optional `workflow_dispatch` inputs `pr_number`, `comment_body`, `cursor_model` without removing the `/fix` `issue_comment` path. Job `if` must allow dispatch events. Quote numeric `pr_number` as string. Implementation must not skip the approved caller fix-workflow edit. |
| 10 | `src/lib/bootstrap-templates.ts`, `src/lib/generate-install-script.ts`, `scripts/render-tier1-release.ts`, `src/lib/install-origin.ts` (only if asset helper needs the new filename — current helper already allows `qa-test.yml`) | Add `qa-test.yml` to `TIER1_TEMPLATE_PATHS`, `getTier1Templates`, `getTier1ReleaseTemplates`, installer download/verify/fill/write lists, and `SUM_FILENAMES`. Update `getTier1Templates` key-count assertion from 6 to 7. Run `npx tsx scripts/render-tier1-release.ts`. Also add `qa-test.yml` to `getBootstrapTemplates` so dashboard bootstrap stays aligned. Create `release/tier1/qa-test.yml`. |
| 11 | Edit the schema module and `src/db/index.ts` | Add `qaRuns` / `qa_runs`: `id` uuid PK, `codingTaskId` → `codingTasks.id` cascade, `ghRunId` text notNull, `ghRunUrl` text, `attempt` integer notNull default 1, `testStatus` text notNull default `PENDING`, `securityStatus` text notNull default `PENDING`, `verdict` text notNull default `PENDING`, `p0Count`/`p1Count` integer notNull default 0, `commentUrl`, `modelUsed`, `createdAt`/`updatedAt`. Unique index `qa_runs_task_gh_run_idx` on `(codingTaskId, ghRunId)`. Export `QaRunRow`. Load `qaRuns` in `getRequirementDetail`. Do not alter existing tables. Implementation must not skip the approved schema edit. |
| 12 | Edit the proxy module; create `src/app/api/webhooks/qa-complete/route.ts`; create `src/lib/qa-complete.ts` | Add `/api/webhooks/qa-complete` to `PUBLIC_EXACT_PATHS`. Verify Bearer secret with `safeEqual` **before** JSON parse. Zod-validate payload (`repoOwner`, `repoName`, `slug`, optional `requirementId`, `prNumber`, `ghRunId`, `ghRunUrl`, `attempt`, `testStatus`, `securityStatus`, `verdict`, `p0Count`, `p1Count`, `commentUrl`, `modelUsed`). Match requirement like the callback route. Upsert coding task by `(requirementId, featureSlug)` then `qaRuns` on `qa_runs_task_gh_run_idx`. Do not write `requirements.status` except through `nextRequirementStatus` keeping `IN_REVIEW`. Graceful JSON 404. Sanitize errors. Implementation must not skip the approved proxy edit. |
| 13 | `src/lib/status.ts`, `src/lib/status.test.ts` | Explicitly classify QA caller and reusable workflow filenames as `ignored` **before** the `filename.includes("review")` fallback. |
| 14 | `src/app/(console)/requirements/[id]/page.tsx`, `src/components/console/requirement-workspace.tsx`, `src/components/RequirementsTable.tsx`, `src/app/(console)/page.tsx`, `src/app/api/requirements/route.ts`, `src/components/StatusBadge.tsx`; create `src/lib/qa-status.ts` | Surface latest QA verdict, attempt counter, security badge, escalation. Add badge styles for `FLAGGED`, `ESCALATED`, `PASS`. Helper formats attempt of max with default max 2 when max is unknown. |
| 15 | Create `src/lib/qa-complete-route.test.ts`; create `src/lib/qa-status.test.ts`; edit `src/lib/install.test.ts`, `src/lib/bootstrap-templates.test.ts`, `src/lib/proxy.test.ts`, `src/lib/tier1-docs-parity.test.ts` | `node:test` coverage for webhook auth/404/upsert, UI helper rendering contracts, installer/checksum parity, public path allowlist. |
| 16 | `docs/guides/tier1-github-only.md`, `README.md` | Document 6-stage flow: plan, revise, code, review, **QA**, fix. Add the QA caller template. Note `/qa` collaborator trigger and that humans merge. |

**Protected-path notes**

- Workflow tree: explicitly approved; keep reusable workflows thin; no inline Python business logic. Implementation must not skip the approved workflow edits.
- Schema module: explicitly approved; additive table only. Implementation must not skip the approved schema edit.
- Root factory config: explicitly approved; optional; fallback must work if unchanged. Implementation must not skip this approval.
- Proxy module: explicitly approved for adding `/api/webhooks/qa-complete` to `PUBLIC_EXACT_PATHS` with fail-closed constant-time Bearer auth via `ORCHESTRATOR_CALLBACK_SECRET`. Implementation must not skip the approved proxy edit.
- Do not edit `src/lib/crypto.ts` except to reuse `safeEqual`.

**Preserved invariants**

- Review callback stage remains `"review"` with verdicts `PENDING` \| `APPROVED` \| `CHANGES_REQUESTED`.
- `requirements.status` writes stay on `nextRequirementStatus` / `transitionRequirementStatus`. `IN_REVIEW` does not regress. `DEPLOYED` / `READY_FOR_LOCAL` stay terminal. `BACKLOG` still ignores `FAILED`.
- Existing webhook routes keep HMAC-on-raw-body. New QA route uses Bearer + `safeEqual`.
- `/api/callbacks/workflow` request and response shapes stay unchanged.
- Review auto-fix markers `<!-- factory-autofix-attempt: N -->` stay unchanged.
- Installer still pins `RELEASE_TAG` (`v1.0.1` today) and never takes API keys on argv.
- Engine file writes remain under `--target-dir`.

**Negative / out-of-order cases**

- Review `CHANGES_REQUESTED` or `PENDING`: auto QA workflow does not start. Manual `/qa` may still run; it must not apply `ready-for-human-review` unless the latest review comment is `APPROVED`.
- Duplicate `qa-complete` deliveries upsert the same `(codingTaskId, ghRunId)` row.
- Stale QA webhook with an older `ghRunId` inserts a new row; UI reads the latest `createdAt`. Status stays monotonic.
- Unknown requirement → 404 JSON; engine continues (Tier 1 has no orchestrator).
- `401` bad secret; `400` invalid payload; `500` missing `ORCHESTRATOR_CALLBACK_SECRET`.
- LLM timeout / empty content → not `PASSED`.
- `qa.command` timeout or non-zero exit → `testStatus=FAILED`, verdict `FAILED` while dispatch count is below `qa.max_fix_attempts`, else `ESCALATED`.
- Comment pagination uses existing `list_pr_comments` (`max_pages=20`, `params is not None` termination).
- Idempotent re-run of the same GitHub Actions `ghRunId` updates the same `qa_runs` row.

## 5. Verification, Risks & Rollback

- **Verification:**

```bash
# Control plane
npx tsc --noEmit
npm run lint
npm run build
npm test

# After template edits
npx tsx scripts/render-tier1-release.ts
npm test

# Python engine
cd engine && uv run ruff check . && uv run pytest -v

# Workflows
python3 -c 'import glob, yaml; [yaml.safe_load(open(f)) for f in glob.glob(".github/workflows/*.yml")]'
```

  Pytest cases that must exist in the new QA engine test module (and config/routing tests):

  - pass + `ready-for-human-review` label
  - retry path at QA run 1 `FAILED` dispatches the caller fix workflow (fix attempt 1 of 2)
  - retry path at QA run 2 `FAILED` dispatches the caller fix workflow again (fix attempt 2 of 2)
  - escalation after 2 fix dispatches: QA run 3 `FAILED` with default max sets `ESCALATED` and does not dispatch
  - security flag P0 + secret non-access/redaction
  - backward-compatible config fallback when `stages.qa` is omitted
  - `qa.enabled` false is a no-op pass-through
  - skipped/empty test command cannot yield `PASSED`
  - truncated diff cannot yield `PASSED`

  `node:test` cases:

  - `POST /api/webhooks/qa-complete` 200 upsert, duplicate delivery, 401, 400, 404, 500
  - QA status helper / dashboard props: verdict, 1 of 2, `FLAGGED`, `ESCALATED`, missing row `—`
  - installer rendering and `SHA256SUMS` include `qa-test.yml`
  - `isPublicPath("/api/webhooks/qa-complete") === true`
  - `classifyWorkflowStage` returns `ignored` for the QA caller workflow

- **Risks & Mitigations:**
  - **Auth:** New public route. Mitigation: add to `PUBLIC_EXACT_PATHS` only with Bearer `safeEqual` before parse; never log the secret.
  - **Authorization:** `/qa` must not be owner-only (org repos). Mitigation: `author_association` allowlist; skip Bots.
  - **Schema:** Additive `qa_runs` only. Mitigation: no drops/renames; unique index for idempotent upserts; `ghRunId` NOT NULL.
  - **Backward compatibility:** Omitted `stages.qa` / `qa` block. Mitigation: defaults + reviewer fallback; installer checksum regeneration.
  - **External timeouts:** QA command, GitHub API (`timeout_sec=30` on `GitHubClient`), LLM routes, callback `httpx.Timeout(15)`. Mitigation: explicit timeouts; bounded retries only on transient LLM errors already implemented in adapters.
  - **Secret leakage:** Scan must redact. Mitigation: reuse `redact_secret_patterns`; tests assert raw fixture secrets never appear in comments/logs.
  - **Double fix loops:** Review auto-fix plus QA dispatch. Mitigation: separate markers and caps; document both loops.
  - **Caller fix-workflow dispatch:** Caller today is `issue_comment` only. Mitigation: additive `workflow_dispatch`.
  - **workflow_run classification:** QA caller workflow must stay `ignored` so failures cannot mark requirements `FAILED` through the GitHub webhook path.
  - **Free tier:** One QA job per trigger, `timeout-minutes` bounded (recommend 15), at most two caller fix-workflow dispatches plus a third QA run before escalate, no browser E2E.

- **Rollback:**
  - Revert the PR. Existing review/fix callers keep working because `stages.qa` is optional.
  - Leave the additive `qa_runs` table in place (nullable/new table; unused after revert).
  - Remove the QA caller workflow from target repos if a bad reusable workflow shipped; pin callers back to the previous factory ref.
  - No requirement-status migration to unwind.

## Traceability

| Requirement item | Implementation steps | Tests |
|---|---|---|
| 1 Engine stage, CLI, config, prompt, security scan, verdict and auto-fix loop | 1–7 | Pytest pass, retry 1, retry 2, escalate after 2 fixes, security, fallback; skipped and truncated fail-closed |
| 2 Workflows, collaborator checks, least privilege, installer, docs | 8–10, 16 | Workflow YAML parse; installer checksums; docs mention `qa-test.yml` |
| 3 `qaRuns`, webhook, dashboard | 11–14 | Route tests; UI helper tests; proxy public path |
| 4 Tests and explicit non-goals | 7, 15; non-goals in §2 | Full verification block; no merge API calls in QA stage |

```json plan-manifest
{
  "plan_id": "20261225-062336-add-native-qa-stage-qa-test-with-capped",
  "slug": "add-native-qa-stage-qa-test-with-capped",
  "requirement": "Add a native QA stage (qa-test) to Agent Factory (Tier 1 and Tier 2) that runs automatically after pr-review.yml approves a PR. It verifies acceptance criteria, runs configured tests/smoke checks, enforces security and secret hygiene, automatically triggers code-fix.yml up to a maximum of 2 fix attempts on failure, and only marks a PR ready-for-human-review once both Code Review and QA pass.",
  "tasks": [
    {
      "id": "task-native-qa-stage",
      "title": "Add native qa-test stage, workflows, installer, and Tier 2 QA runs",
      "type": "general",
      "description": "Implement factory-engine qa-test with reviewer config fallback, security scanning, capped caller fix-workflow dispatch, reusable and caller workflows, Tier 1 installer/docs, additive qa_runs schema, authenticated POST /api/webhooks/qa-complete, and dashboard QA status. Do not auto-merge. Do not add browser E2E.",
      "depends_on": [],
      "owned_paths": [
        "engine/factory_engine/stages/qa_test.py",
        "engine/factory_engine/security/qa_scan.py",
        "engine/factory_engine/prompts/qa.md",
        "engine/factory_engine/config.py",
        "engine/factory_engine/stage_routing.py",
        "engine/factory_engine/cli.py",
        "engine/factory_engine/github/api.py",
        "engine/factory_engine/github/callback.py",
        "engine/factory_engine/llm/models.py",
        "engine/factory_engine/llm/stage_orchestrator.py",
        "engine/factory_engine/preflight_llm_secrets.py",
        "engine/tests/test_qa_test.py",
        "engine/tests/test_config.py",
        "engine/tests/test_stage_routing.py",
        ".github/actions/preflight-llm-secrets/action.yml",
        "src/db/index.ts",
        "src/app/api/webhooks/qa-complete/route.ts",
        "src/lib/qa-complete.ts",
        "src/lib/qa-status.ts",
        "src/lib/status.ts",
        "src/lib/generate-install-script.ts",
        "src/lib/bootstrap-templates.ts",
        "scripts/render-tier1-release.ts",
        "install.sh",
        "release/tier1/SHA256SUMS",
        "release/tier1/qa-test.yml",
        "src/app/(console)/requirements/[id]/page.tsx",
        "src/app/(console)/page.tsx",
        "src/app/api/requirements/route.ts",
        "src/components/console/requirement-workspace.tsx",
        "src/components/RequirementsTable.tsx",
        "src/components/StatusBadge.tsx",
        "src/lib/qa-complete-route.test.ts",
        "src/lib/qa-status.test.ts",
        "src/lib/install.test.ts",
        "src/lib/bootstrap-templates.test.ts",
        "src/lib/proxy.test.ts",
        "src/lib/status.test.ts",
        "src/lib/tier1-docs-parity.test.ts",
        "docs/guides/tier1-github-only.md",
        "README.md"
      ],
      "skills": ["fullstack-next"],
      "acceptance_criteria": [
        "QA PASSED applies ready-for-human-review only when review is APPROVED and security_status is PASS with 0 P0/P1.",
        "QA FAILED on run 1 dispatches the caller fix workflow (fix 1 of 2); QA FAILED on run 2 dispatches it again (fix 2 of 2); QA FAILED on run 3 with default max escalates and stops retries.",
        "Secret findings are P0, redacted, and never read live secret env values.",
        "Omitted stages.qa falls back to the reviewer route.",
        "POST /api/webhooks/qa-complete upserts qa_runs idempotently and returns 401/400/404/500 as specified.",
        "Tier 1 installer and SHA256SUMS include qa-test.yml.",
        "cd engine && uv run ruff check . && uv run pytest -v && npx tsc --noEmit && npm run lint && npm run build && npm test pass."
      ]
    }
  ]
}
```
