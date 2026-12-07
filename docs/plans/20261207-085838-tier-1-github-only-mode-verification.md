---
plan_id: 20261207-085838-tier-1-github-only-mode-verification
status: draft
created_at: 2026-12-07T08:58:38Z
---

# Draft Plan: 20261207-085838-tier-1-github-only-mode-verification

Slug: `tier-1-github-only-mode-verification` · Single Wave-1 task (`depends_on: []`)

> **Human Review Required:** Merging this Pull Request to the default branch marks this exact file and commit SHA as approved for implementation.

Make the Python engine finish plan, revise, trigger-coder, review, and code-fix when no control plane is configured. Unset or blank callback env vars must skip HTTP at INFO, existing CLI commands must accept blank requirement and run ids, and a short guide must show the GitHub-only path. Implement the recommended defaults below unless this file is revised before merge.

## 1. Clarifying Questions and Assumptions

### Clarifying Questions
- When a callback URL is configured (`FACTORY_CALLBACK_URL`, or `ORCHESTRATOR_URL` when the former is blank) but `ORCHESTRATOR_CALLBACK_SECRET` is blank, should the engine keep today's silent skip or fail the stage? *(Recommended default: keep the skip — return `None`, log INFO, do not call `httpx`, do not print the existing `Warning: callback failed` line, and return exit code 0. POST only when the resolved URL and the secret are both non-blank.)*
- Should this change teach the coder router to dispatch code and `/fix` with only `GROQ_API_KEY`, or should the guide describe the coder chain that already exists? *(Recommended default: do not change coder routing, `FactoryConfig` defaults, or root `.agent-factory.yml`. The guide states that `GEMINI_API_KEY` plus the built-in Actions token completes plan, code, review, and fix, because a missing `CURSOR_API_KEY` skips `cursor` and `gemini_cli` uses `GEMINI_API_KEY`. `GROQ_API_KEY` is an alternative for the planner/reviewer HTTP waterfall only.)*

### Assumptions
- Callback HTTP stays inside `post_workflow_callback` in `engine/factory_engine/github/callback.py`. `_resolve_callback_url` already strips `FACTORY_CALLBACK_URL` and, when that is blank, derives `ORCHESTRATOR_URL` plus `/api/callbacks/workflow` unless the orchestrator value already ends with that path. That derivation stays. A non-blank explicit `callback_url` argument still wins over the environment.
- Skip logging uses the stdlib logger `logging.getLogger(__name__)` already used elsewhere in `engine/`. No new package. Exact INFO lines, with no URL, secret, or `Authorization` header: `workflow callback skipped: FACTORY_CALLBACK_URL and ORCHESTRATOR_URL are unset` when the resolved URL is empty, and `workflow callback skipped: ORCHESTRATOR_CALLBACK_SECRET is unset` when the URL is non-empty and the token is empty. Level is INFO, not WARNING.
- Argparse command names stay `plan`, `revise`, `trigger-coder`, `review`, and `fix-pr` (`factory_engine.cli:main`). The requirement names `plan-revise`, `pr-review`, and `code-fix` are the stage modules and the caller workflow filenames, not argv. Renaming commands would break `reusable-planner.yml`, `reusable-planner-revise.yml`, `reusable-trigger-coder.yml`, `reusable-pr-review.yml`, and `reusable-code-fix.yml`, which this PR must not edit.
- Blank id normalization matches today's `args.requirement_id or os.environ.get("REQUIREMENT_ID")`: a non-blank CLI value wins; a blank CLI value falls through to the env var; if both are blank after `strip()`, pass `None`. `--gh-run-id` uses `GITHUB_RUN_ID` the same way. Do not pass `""` into `requirementId` or `ghRunId`.
- `run_pr_review` does not take `requirement_id` today. Add `requirement_id: str | None = None` as a keyword with a default, immediately after `gh_run_id`, and put `requirementId` on the review `CallbackPayload` only when it is non-blank. `CallbackPayload.model_dump(exclude_none=True)` already omits `None`. Existing keyword call sites stay valid.
- Stage success tests run with `dry_run=False`. Success callbacks in `planner.py`, `planner_revise.py`, `pr_review.py`, `trigger_coder.py`, and `code_fix.py` are inside the non-dry-run path. `dry_run=True` would not prove the skip.
- `deploy_mode` remains `Literal["cloud", "local"]` with default `"cloud"` on `FactoryConfig`. Tests write `deploy_mode` only into a `tmp_path` target `.agent-factory.yml`.
- Reusable workflows already pass `FACTORY_CALLBACK_URL` and `ORCHESTRATOR_URL` from vars and `ORCHESTRATOR_CALLBACK_SECRET` from secrets, all `required: false`. Unset GitHub vars arrive as blank strings. Python must treat those blanks as unset. No workflow edit.
- `GitHubClient` reads `GH_TOKEN` then `GITHUB_TOKEN`. `reusable-planner.yml` sets `GH_TOKEN: ${{ github.token }}`. The guide tells Actions users not to create a personal token secret.
- Default LLM waterfall in `engine/factory_engine/llm/models.py` skips a route whose `api_key_env` is unset (`[SKIP] {route.name}: {route.api_key_env} not configured`). Order includes `GEMINI_API_KEY` routes before `GROQ_API_KEY` (`groq-oss`). Default coder order remains `cursor` then `gemini_cli`, as documented in `docs/guides/coder-providers-and-fallback.md`.
- Tests stay offline with `respx` and `monkeypatch`. `respx.mock(assert_all_called=True)` is the strict router (unmocked httpx calls already fail under respx's default `assert_all_mocked`). Do not register a callback route on the skip tests, or `assert_all_called` fails for the wrong reason.
- No new env var names, no `CallbackPayload` fields, no status literals, and no edits to `engine/factory_engine/github/__init__.py` exports (`CallbackPayload`, `post_workflow_callback`).

## 2. Scope and Non-Goals

- **In Scope:**
  1. Audit `post_workflow_callback` and the five `_send_*_callback` helpers (`_send_plan_callback`, `_send_revise_callback`, `_send_coding_callback`, `_send_review_callback`, `_send_fix_callback`). Blank `FACTORY_CALLBACK_URL` and `ORCHESTRATOR_URL` skip HTTP at INFO, with no warning, no retry, and no non-zero exit.
  2. Optional `--requirement-id` and `--gh-run-id` on `plan`, `revise`, `trigger-coder`, `review`, and `fix-pr`. Blank values do not fail argparse or `main`.
  3. Offline proof that `run_plan`, `run_revise`, `run_trigger_coder`, `run_pr_review`, and `run_code_fix` succeed for `deploy_mode: local` and `deploy_mode: cloud` with the three callback env vars unset or blank, and that zero callback HTTP requests are made.
  4. One configured-callback regression so Tier-2 still POSTs when URL and secret are both set, including `ORCHESTRATOR_URL` alone.
  5. `docs/guides/tier1-github-only.md` with the 5-minute GitHub Actions setup, the real command and comment names, and the secret split above.
- **Non-Goals:**
  - No edits to `.github/workflows/**`, `src/db/schema.ts`, `src/proxy.ts`, or root `.agent-factory.yml`.
  - No Next.js routes, Drizzle migration, dashboard copy, or `PUBLIC_EXACT_PATHS` change.
  - No rename of CLI subcommands and no new `factory-engine` command.
  - No change to coder-provider order, LLM route order, `deploy_mode` defaults, protected paths, or prompt text.
  - No new retry loop, timeout, or callback payload field.
  - No live call to GitHub, Gemini, Groq, NVIDIA, OpenAI, or Cursor.
  - Do not require Vercel, Neon, `RENDER_DEPLOY_HOOK_URL`, `FACTORY_WEBHOOK_SECRET`, or a running `/api/callbacks/workflow` for Tier-1.

## 3. Acceptance Criteria

1. **Given** `FACTORY_CALLBACK_URL`, `ORCHESTRATOR_URL`, and `ORCHESTRATOR_CALLBACK_SECRET` are unset, **when** `post_workflow_callback` runs with no explicit URL, **then** it returns `None`, performs no `httpx` call (including when an `http_client` is passed), logs exactly one INFO line `workflow callback skipped: FACTORY_CALLBACK_URL and ORCHESTRATOR_URL are unset`, logs no WARNING, and does not include a secret or `Authorization` value.
2. **Given** those three variables are set to `""` or whitespace, **when** `post_workflow_callback` runs, **then** the outcome is the same as criterion 1.
3. **Given** `FACTORY_CALLBACK_URL` is a non-blank `https` URL and `ORCHESTRATOR_CALLBACK_SECRET` is non-blank, **when** `post_workflow_callback` runs, **then** it POSTs once to that URL with `Authorization: Bearer <secret>`, `Content-Type: application/json`, `timeout` of `httpx.Timeout(15.0)` unless the caller passed `timeout_sec`, and a body from `model_dump(exclude_none=True)`. `raise_for_status()` still applies. The skip INFO line is absent.
4. **Given** `FACTORY_CALLBACK_URL` is unset and `ORCHESTRATOR_URL` is `https://orch.example/base/` (trailing slash) with a non-blank secret, **when** `post_workflow_callback` runs, **then** it POSTs to `https://orch.example/base/api/callbacks/workflow`. **Given** `ORCHESTRATOR_URL` already ends with `/api/callbacks/workflow`, **then** it POSTs to that URL unchanged. **Given** an explicit non-blank `callback_url` while both env URLs are unset, **then** it POSTs to the explicit URL.
5. **Given** a resolved URL is non-blank and the secret is blank, **when** `post_workflow_callback` runs, **then** it returns `None`, does not call `httpx`, and logs INFO `workflow callback skipped: ORCHESTRATOR_CALLBACK_SECRET is unset` (recommended default).
6. **Given** the three callback variables are unset, a `tmp_path` target whose `.agent-factory.yml` is `deploy_mode: local` or `deploy_mode: cloud`, mocked `GitHubClient` / coder collaborators, and respx routes only for the LLM or coder HTTP that the success path actually calls, **when** `run_plan`, `run_revise`, `run_trigger_coder`, `run_pr_review`, and `run_code_fix` each run with `dry_run=False` and a repo string containing `/`, **then** each call returns a successful result, `post_workflow_callback` was entered at least once and returned `None`, respx recorded no request whose path is `/api/callbacks/workflow`, caplog has no `Warning: callback failed`, and the process is not failed by the skip.
7. **Given** `build_parser().parse_args` for `plan`, `revise`, `trigger-coder`, `review`, and `fix-pr` with `--requirement-id ""` and `--gh-run-id ""`, **when** the parser runs, **then** it does not raise `SystemExit`. **Given** `main` with those blank flags and the stage functions monkeypatched, **when** the required non-id inputs are present (`--requirement` for `plan`; `--pr-number` and `--head-ref` for `revise` and `fix-pr`; `--pr-number` for `review`; `trigger-coder` has no further required flag), **then** `main` returns `0` and the stage is called with `requirement_id is None` and `gh_run_id is None`.
8. **Given** CLI `--requirement-id "  "` and `REQUIREMENT_ID=req-env`, **when** `main` runs `plan`, **then** the stage receives `requirement_id="req-env"`. **Given** `--requirement-id req-cli` and `REQUIREMENT_ID=req-env`, **then** the stage receives `req-cli`. The same precedence holds for `--gh-run-id` over `GITHUB_RUN_ID` on all five commands.
9. **Given** `review` is invoked with `--requirement-id req-1` and a configured callback URL plus secret, **when** `run_pr_review` posts, **then** the JSON includes `requirementId` `req-1`. **Given** `requirement_id` is omitted, **then** the review JSON still has no `requirementId` key, and existing `engine/tests/test_pr_review.py` callback equality assertions stay valid.
10. `docs/guides/tier1-github-only.md` exists and states all of the following: one repository secret is enough for the planner/reviewer waterfall (`GEMINI_API_KEY` or `GROQ_API_KEY`); `GEMINI_API_KEY` is the key that also covers default code and fix via `gemini_cli` after `cursor` is skipped; `GROQ_API_KEY` alone does not dispatch the default coder; `GH_TOKEN` is the built-in `github.token` already wired by the reusable workflows, not a secret the user must create; do not set `FACTORY_CALLBACK_URL`, `ORCHESTRATOR_URL`, or `ORCHESTRATOR_CALLBACK_SECRET`; trigger `workflow_dispatch` on `.github/workflows/planner.yml` with input `requirement`; `/revise` is a pull-request comment whose body starts with `/revise`, from the repository owner, not a Bot; merging a pull request whose head ref starts with `plan/` starts `trigger-coder.yml`; `pr-review.yml` runs on non-draft pull requests whose head does not start with `plan/`; `/fix` is a pull-request comment whose body starts with `/fix`, from the repository owner, not a Bot, and it does not run on `plan/` heads. The guide does not tell the reader to deploy Vercel, provision Neon, or change workflow YAML.
11. `cd engine && uv run ruff check . && uv run pytest -v` passes with zero errors. `git diff --name-only origin/main -- .github/workflows src/db/schema.ts src/proxy.ts .agent-factory.yml` prints nothing.

## 4. Proposed Implementation Steps

Protected paths that must not be modified: `.github/workflows/**`, `src/db/schema.ts`, `src/proxy.ts`, root `.agent-factory.yml`. Do not add routes to `PUBLIC_EXACT_PATHS`. Do not log `ORCHESTRATOR_CALLBACK_SECRET`, `GH_TOKEN`, `GITHUB_TOKEN`, or provider API keys.

### Preserved Invariants
- `post_workflow_callback` still returns `dict | None`. Configured calls still POST JSON with bearer auth, `httpx.Timeout`, and `raise_for_status()`. `CallbackPayload` field names and `StageName = Literal["plan", "coding", "review", "deploy"]` stay as they are. Stage strings on the wire stay `plan` (plan and revise), `coding` (trigger-coder and code-fix), and `review`.
- `_send_plan_callback`, `_send_revise_callback`, `_send_coding_callback`, and `_send_fix_callback` still swallow `post_workflow_callback` exceptions with their existing `print` warning. That warning remains only for raised errors, never for a `None` return. `_send_review_callback` keeps the same `except` print. A down control plane must not flip the stage result to a non-zero CLI exit.
- `if "/" not in repo` (or `gh.repo`) still returns before building a payload.
- CLI `parser.error` stays for a blank plan requirement, a blank revise/review/fix-pr `--pr-number` / `PR_NUMBER`, and a blank revise/fix-pr `--head-ref` / `HEAD_REF`.
- `FactoryConfig.deploy_mode` default `"cloud"`, archetype default `"general"`, and protected-path default `.github/workflows/**` stay. Prompt branches that mention `deploy_mode: local` stay.
- `engine/factory_engine/github/__init__.py` keeps exporting `CallbackPayload` and `post_workflow_callback`.

### Negative / Out-of-Order Cases
- Whitespace-only URL and secret: same as unset. No HTTP, no warning, INFO skip line, return `None`.
- Secret set and both URLs blank: URL skip, no HTTP. The secret is not logged.
- URL set and secret blank: secret skip, no HTTP, no `Warning: callback failed`.
- `ORCHESTRATOR_URL` only, with secret: still POSTs to the derived callback path. Do not treat "one of the two URL vars is unset" as a skip.
- Explicit `callback_url=""` falls through to env. Explicit non-blank `callback_url` posts even when env URLs are unset.
- Passed `http_client` whose `.post` would raise: not called on the skip path.
- Repo string without `/`: helper returns before `post_workflow_callback`. The stage can still succeed. The Tier-1 stage tests must use a `owner/name` repo so the skip path is actually entered.
- Configured callback that raises (`raise_for_status`, timeout, connection error): existing warning print, stage result still returned, CLI still `0` on an otherwise successful stage. Do not add retries.
- Repeated `_send_*_callback` calls in one stage (failure plus success) each skip independently. There is no retry loop to fail.
- Blank `--requirement-id` does not erase a non-blank `REQUIREMENT_ID`. The same for `--gh-run-id` and `GITHUB_RUN_ID`.
- `review` without `requirement_id`: payload omits `requirementId`. Unknown CLI command is still an argparse error.
- `dry_run=True` behavior is unchanged and is not the proof for criterion 6.
- `FACTORY_TELEMETRY_URL` is unrelated. Stage tests call `run_*` directly so `_publish_stage_telemetry` does not run. If a test calls `main`, `monkeypatch.delenv("FACTORY_TELEMETRY_URL", raising=False)` and do not assert on telemetry HTTP.

### Traceability

| Requirement | Implementation step | Test |
|---|---|---|
| 1. Skip callback HTTP at INFO when URL env is unset or blank; no warning, no retry, no non-zero exit | Step 1 | Criteria 1, 2, 5, 6 |
| 1. CLI accepts optional/empty `--requirement-id` and `--gh-run-id` on the five stages | Step 2 | Criteria 7, 8, 9 |
| 1. `deploy_mode: local` and GitHub-only `deploy_mode: cloud` complete plan, revise, code, review, and fix via the engine entrypoints | Step 3 | Criterion 6 |
| 2. `engine/tests/test_tier1_github_only.py` offline, strict respx | Step 3 | Criteria 1–9 |
| 3. `docs/guides/tier1-github-only.md` secrets and commands | Step 4 | Criterion 10 |
| Constraint: do not modify workflows, schema, proxy, root config | Steps 1–4 | Criterion 11 |
| Constraint: Tier-2 POST preserved when `FACTORY_CALLBACK_URL` is configured | Step 1 | Criteria 3, 4 |

| Step | File | Action |
|---|---|---|
| 1 | `engine/factory_engine/github/callback.py` | **Edit in place.** Keep `CallbackPayload`, `StageName`, `_resolve_callback_url`, and `post_workflow_callback`'s signature (`payload`, `callback_url=None`, `secret=None`, `timeout_sec=15.0`, `http_client=None`). After resolving `url` and `token`, if `url` is empty, log the URL-unset INFO line and return `None` before any client is constructed. If `token` is empty, log the secret-unset INFO line and return `None`. Do not call `http_client.post` and do not enter `httpx.Client` on either skip. Leave the POST branch, headers, `exclude_none` body, timeout, and `raise_for_status` as they are. Add `import logging` and a module logger. Do not log `token`, headers, or the URL. |
| 2 | `engine/factory_engine/cli.py` | **Edit in place.** Keep `build_parser`, `main`, and the five command names. Add `--gh-run-id` (`default=None`) on `plan`, `revise`, `trigger-coder`, `review`, and `fix-pr`. Add `--requirement-id` (`default=None`) on `review` and `fix-pr` only; the other three already have it. Add a private helper that strips CLI and env text and returns `None` when blank, with CLI winning when non-blank. Use it for every `requirement_id=` and `gh_run_id=` passed into `run_plan`, `run_revise`, `run_trigger_coder`, `run_pr_review`, and `run_code_fix`. Pass `requirement_id` into `run_pr_review`. Do not mark the new flags required. Do not change `parser.error` conditions. |
| 2b | `engine/factory_engine/stages/pr_review.py` | **Edit in place.** Add `requirement_id: str | None = None` after `gh_run_id` on `run_pr_review`. Thread it into `_send_review_callback` and set `requirementId=requirement_id or None` on the existing `CallbackPayload`. Do not change verdict, `needs_fix`, `testStatus`, or the `status` expression (`FAILED` only when `test_status == "FAILED"`, otherwise `IN_REVIEW`). Other stage files: read the five `_send_*` helpers. They already call `post_workflow_callback` inside `try/except` and ignore `None`. Do not add a warning when the return is `None`. Do not edit them unless the audit finds a direct `httpx` callback that bypasses `post_workflow_callback` (none exists today). |
| 3 | `engine/tests/test_tier1_github_only.py` | **New file.** 100% offline. Mirror the success-path fixtures in `engine/tests/test_planner.py`, `test_planner_revise.py`, `test_trigger_coder.py`, `test_pr_review.py`, and `test_code_fix.py` (tmp git repo, mocked `GitHubClient`, respx for the provider call that path already makes). Parametrize `deploy_mode` over `local` and `cloud` by writing that single line into the target `.agent-factory.yml`. `monkeypatch.delenv` the three callback names and also run the same assertion with them set to `"  "`. Spy `post_workflow_callback` so a stage that never calls it does not pass. Use `respx.mock(assert_all_called=True)` and assert no call URL path is `/api/callbacks/workflow`. Separate tests for criteria 1–5 on `post_workflow_callback` itself (unset, blank, configured URL, `ORCHESTRATOR_URL` with and without the suffix, explicit `callback_url`, blank secret, mock `http_client` not used). CLI tests call `build_parser().parse_args` and `main` with `run_*` monkeypatched; do not hit the network. Guide test reads `docs/guides/tier1-github-only.md` and asserts the strings in criterion 10, and asserts the file does not tell the reader to deploy Vercel or provision Neon. |
| 4 | `docs/guides/tier1-github-only.md` | **New file.** Title it as a Tier-1 GitHub-only setup. Sections, in order: what this mode is (Actions plus one free LLM key; no Vercel, no Neon, no dashboard); secrets table; do-not-set list (`FACTORY_CALLBACK_URL`, `ORCHESTRATOR_URL`, `ORCHESTRATOR_CALLBACK_SECRET`); `workflow_dispatch` on `.github/workflows/planner.yml` (Actions tab, input `requirement`, optional `slug`, leave `requirement_id` empty); `/revise` on the plan PR; merge the `plan/<plan_id>` PR to start coding; review on the feature PR; `/fix` on that feature PR. Name the CLI only as the local equivalents `factory-engine plan`, `revise`, `trigger-coder`, `review`, and `fix-pr`. State the coder-key caveat from the second clarifying question. No live keys, no workflow patches, no `dangerouslySetInnerHTML` (this is Markdown). |

Existing exports that must remain importable: `post_workflow_callback`, `CallbackPayload`, `build_parser`, `main`, `run_plan`, `run_revise`, `run_trigger_coder`, `run_pr_review`, `run_code_fix`, `PlanResult`, `ReviseResult`, `PRReviewResult`, `CodeFixResult`.

## 5. Verification, Risks & Rollback

**Verification:**

```bash
cd engine && uv run ruff check . && uv run pytest -v
cd .. && git diff --name-only origin/main -- .github/workflows src/db/schema.ts src/proxy.ts .agent-factory.yml
```

The diff command must print nothing. `pytest` must include `tests/test_tier1_github_only.py` and the existing callback tests (`test_planner.py`, `test_planner_revise.py`, `test_trigger_coder.py`, `test_pr_review.py`, `test_code_fix.py`) with zero failures. Do not run `npm run lint`, `npx tsc --noEmit`, or `npm run build` unless a later revision touches `src/` or `package.json`. This change does not.

**Risks & Mitigations:**
- **Tier-2 regression (backward compatibility).** Treating any missing URL variable as a skip would drop callbacks for installs that set only `ORCHESTRATOR_URL`. Mitigation: skip only when the resolved URL is empty, and keep the current suffix append. Criterion 4 locks both shapes. A second test posts when `FACTORY_CALLBACK_URL` and the secret are set.
- **Auth / secret leakage.** An INFO line that interpolates `token`, the bearer header, or the callback URL can land in Actions logs. Mitigation: the two log strings are fixed literals. The skip returns before headers are built. Tests assert the secret value is absent from caplog.
- **False failure on a missing control plane.** A warning print or a re-raise on `None` would fail the "no warnings / exit 0" bar and scare GitHub-only users. Mitigation: `None` is not an exception; the existing `except` stays for real HTTP failures only. CLI `main` still returns `0` after a successful `run_*`.
- **Blank ids written as empty strings.** Sending `requirementId: ""` or `ghRunId: ""` is a behavior change for the callback JSON and can trip a control-plane `NOT NULL` consumer if a URL is configured later in the same process. Mitigation: normalize blanks to `None` and keep `exclude_none=True`.
- **CLI rename (external contract).** Adding `plan-revise` / `pr-review` / `code-fix` as the only names would stop the reusable workflows, which this PR cannot update. Mitigation: flags are added to the existing subcommands; the guide uses those names.
- **Strict respx false red/green.** Registering a callback route and then expecting zero calls fails `assert_all_called`. A stage that never calls `post_workflow_callback` would pass a "no HTTP" assertion. Mitigation: do not register the callback route; spy the function and require at least one `None` return; `assert_all_mocked` rejects a surprise POST.
- **Timeouts.** The POST path keeps `httpx.Timeout(timeout_sec)` with default `15.0`. The skip path performs no I/O and adds no retry. Do not wrap the skip in a loop.
- **Authorization scope.** No change to `src/proxy.ts`. The engine does not gain a new inbound listener. Outbound bearer auth is unchanged for Tier-2.
- **Schema.** No Drizzle change. Rollback cannot strand a column.
- **Guide inaccuracy.** Saying `GROQ_API_KEY` alone runs code and fix would contradict `cursor` → `gemini_cli`. The guide states that split, and a file-content test locks the secret names and the "do not set" list.
- **Workspace isolation.** New tests write only under `tmp_path`. `callback.py` does not write files. The guide is under `docs/guides/`, which is not a target-repo mutation from a stage.

**Rollback:** Revert the commit. The next Actions run sparse-checkouts `engine/` from `main` and returns to today's silent `None` without the INFO line. Configured callbacks keep working because the POST branch is unchanged. No migration, no Vercel env, and no workflow input is added, so a revert cannot break a caller pinned to the current `workflow_call` contract. The guide file disappears with the revert; leaving it in place would also be harmless.

```json plan-manifest
{
  "plan_id": "20261207-085838-tier-1-github-only-mode-verification",
  "slug": "tier-1-github-only-mode-verification",
  "requirement": "Guarantee the Python engine runs in Tier-1 GitHub-only mode with no Vercel, Neon, or dashboard callback env vars. Skip callback HTTP at INFO when FACTORY_CALLBACK_URL and ORCHESTRATOR_URL are unset or blank, accept empty --requirement-id and --gh-run-id on the existing CLI commands, prove all five stages offline for deploy_mode local and cloud, and add docs/guides/tier1-github-only.md.",
  "tasks": [
    {
      "id": "task-tier1-github-only",
      "title": "Tier-1 GitHub-only callback skip, CLI ids, offline tests, and setup guide",
      "type": "engine",
      "description": "In post_workflow_callback, return None before any httpx call when the resolved URL is blank or the secret is blank, logging one fixed INFO line and never the secret. Preserve POST, bearer auth, httpx.Timeout, and raise_for_status when both are set, including ORCHESTRATOR_URL-only derivation. Add optional --gh-run-id to plan, revise, trigger-coder, review, and fix-pr, and --requirement-id to review and fix-pr; normalize blanks to None with CLI winning over REQUIREMENT_ID and GITHUB_RUN_ID. Thread requirement_id into run_pr_review only when non-blank. Do not rename CLI commands. Add engine/tests/test_tier1_github_only.py exercising run_plan, run_revise, run_trigger_coder, run_pr_review, and run_code_fix offline for deploy_mode local and cloud with callback env unset, using a strict respx router and a spy that proves the callback helper returned None. Add docs/guides/tier1-github-only.md. Do not modify .github/workflows/**, src/db/schema.ts, src/proxy.ts, or root .agent-factory.yml.",
      "depends_on": [],
      "owned_paths": [
        "engine/factory_engine/github/callback.py",
        "engine/factory_engine/cli.py",
        "engine/factory_engine/stages/pr_review.py",
        "engine/factory_engine/stages/planner.py",
        "engine/factory_engine/stages/planner_revise.py",
        "engine/factory_engine/stages/trigger_coder.py",
        "engine/factory_engine/stages/code_fix.py",
        "engine/tests/test_tier1_github_only.py",
        "docs/guides/tier1-github-only.md"
      ],
      "skills": ["fullstack-next"],
      "acceptance_criteria": [
        "Unset or blank FACTORY_CALLBACK_URL and ORCHESTRATOR_URL skip callback HTTP with a single INFO line, no warning, no retry, and no non-zero exit",
        "A configured FACTORY_CALLBACK_URL or ORCHESTRATOR_URL plus ORCHESTRATOR_CALLBACK_SECRET still POSTs once with bearer auth; a blank secret does not POST",
        "plan, revise, trigger-coder, review, and fix-pr accept empty --requirement-id and --gh-run-id; blanks become None and do not override a non-blank env var",
        "run_plan, run_revise, run_trigger_coder, run_pr_review, and run_code_fix succeed offline for deploy_mode local and cloud with zero /api/callbacks/workflow requests",
        "docs/guides/tier1-github-only.md documents GEMINI_API_KEY or GROQ_API_KEY, the built-in GH_TOKEN, workflow_dispatch on planner.yml, /revise, plan/ merge, and /fix, and says not to set callback env vars",
        "No changes to .github/workflows/**, src/db/schema.ts, src/proxy.ts, or root .agent-factory.yml",
        "cd engine && uv run ruff check . && uv run pytest -v passes with zero errors"
      ]
    }
  ]
}
```
