---
plan_id: 20261229-083834-make-the-tier-1-gemini-install-work-end
status: draft
created_at: 2026-12-29T08:38:34Z
requirement: "Make a v1.1.0 Tier 1 Gemini install complete plan, code, review, and QA without manual intervention."
---

> **Human Review Required:** This plan is a draft. Review the Markdown, then merge only when you approve this exact version for implementation. Reply with `/revise` to change a recommended default below.

# Make the Tier 1 Gemini install work end to end

This plan is grounded in the current tree plus `origin/main` at `07568dd` (PR #109 merged: `run_trigger_coder` now resolves `gh_token` via `(github_client or GitHubClient(repo=repo)).token`). Implementation must start from latest `main` so that fallback stays intact and is not re-implemented here.

Verified current failures this change must close:

- `commit_and_push` in `engine/factory_engine/coders/git_ops.py` runs `git commit` with no `user.name` / `user.email`. Planner already sets `_BOT_NAME = "github-actions[bot]"` and `_BOT_EMAIL = "41898282+github-actions[bot]@users.noreply.github.com"`.
- Feature PRs opened with `GITHUB_TOKEN` do not fire `pull_request` workflows. Caller `pr-review.yml` is `pull_request`-only.
- `reusable-pr-review.yml` auto-fix runs `factory-engine fix-pr` with only `CURSOR_API_KEY` while the job has `contents: read`.
- CLI subprocesses copy `os.environ`. Target checkouts in `reusable-trigger-coder.yml` and `reusable-code-fix.yml` persist credentials.
- `gemini_cli.py` falls back to unpinned `npx --yes @google/gemini-cli`. Trigger-coder job budget is `timeout-minutes: 5` and `CODER_CLI_TIMEOUT_SEC_TRIGGER = 240`.
- Installer always writes `gemini_cli` code/fix stages. Non-Gemini installs print `GEMINI_API_KEY or CURSOR_API_KEY`, but Cursor is not in the written chain. Stage 8 searches `gh workflow list` text for `planner.yml`.
- `stage_orchestrator.py` raises `LLMError(f"All configured stage routes failed for stages.{stage}")` after swallowing per-attempt `LLMError`. Planner then raises `LLMError("All configured stages.plan routes failed")`.
- Caller templates pin `uses: ...@v1.1.0` but omit `factory_ref`, so reusable workflows check out engine `main`.
- `run_configured_llm_stage` uses `model = entry.model or model_override`, so a configured `stages.plan.model` ignores a non-empty planner `model` input. Cursor planner paths prefer `PLAN_MODEL` over `model_override`.
- `CHANGELOG.md` currently documents only `[1.0.0]`. `RELEASE_TAG` is `"v1.1.0"`. Guide text still says to publish `v1.1.0` first.

## 1. Clarifying Questions and Assumptions

### Clarifying Questions

- For non-Gemini installs, should the installer add `--coder gemini_cli|cursor`, or keep `gemini_cli` primary and add `cursor` as fallback so the existing `GEMINI_API_KEY or CURSOR_API_KEY` hint is true? *(Recommended default: keep `gemini_cli` as the written primary for every `--provider`, add `fallback: [{provider: cursor}]` on both `code` and `fix`, and add optional `--coder cursor` that writes `cursor` primary with `gemini_cli` fallback. Do not fail install when neither coder key is present; print a Stage 8 line that coding will not work until one of those two secrets is set.)*
- When install cannot detect a test command and `--test-command` is omitted, should QA stay `PENDING` (never `PASSED`) and tell the operator how to set `test_command`? *(Recommended default: yes. Warn at install, leave `test_command` unset, keep QA `PENDING`, and put the exact `.agent-factory.yml` snippet in the QA comment and Tier 1 guide. Never write a no-op such as `true` or `echo ok`.)*
- What tag should the installer pin after this patch? *(Recommended default: `v1.1.1`. Set `RELEASE_TAG`, `FACTORY_WORKFLOW_REF`, `GET /install` default `ref`, filled callers, and docs to `v1.1.1`. Do not create the GitHub Release or move tags in this PR.)*
- May the review job add `actions: write` so it can `workflow_dispatch` `code-fix.yml` and `pr-review.yml` without gaining `contents: write`? *(Recommended default: yes. Review and QA stay `contents: read`. Review adds `actions: write` only for those dispatches. Auto-fix still skips protected-path and secret findings.)*

### Assumptions

- `_BOT_NAME` / `_BOT_EMAIL` stay the planner literals. `git_ops.commit_and_push` sets local repo config on `work_dir` immediately before `git commit`. Existing `commit_and_push`, `run_git`, `prepare_branch`, `open_feature_pr`, `scrub_cli_secrets`, and `SECRET_ENV_KEYS` exports remain.
- PR #109 GH_TOKEN fallback is already on `main` and is out of scope except that new tests may rely on `GitHubClient(repo=repo).token`.
- `GitHubClient.dispatch_workflow(workflow_file, inputs, ref)` already exists and is the dispatch primitive used by QA for `code-fix.yml`.
- `StageRouteConfig.fallback` already accepts `{provider: cursor}` entries; `resolve_coder_routes` already walks that chain. `DEFAULT_ORDER` remains `["cursor", "gemini_cli"]` for configs that omit `stages.code`.
- ADR-0004 still holds: missing API keys never fail install.
- `npx tsx scripts/render-tier1-release.ts` remains the only writer of committed `install.sh`, `release/tier1/*`, and `SHA256SUMS`. `SUM_FILENAMES` stays the current eight names.
- Engine tests stay offline. The required real-git tests may invoke local `git` against `tmp_path`; they must mock Gemini/custom CLI subprocesses, GitHub HTTP, and `npx`. Isolate identity with `GIT_CONFIG_GLOBAL=/dev/null`, `GIT_CONFIG_NOSYSTEM=1`, and no `user.name` / `user.email`.
- Pin `@google/gemini-cli` to exact `0.74.1` (current npm `version` at plan time). `_resolve_cli_cmd` becomes `["npx", "--yes", "@google/gemini-cli@0.74.1"]` when `gemini` is not on PATH. If `gemini` is on PATH, keep using that binary.
- Trigger-coder job budget becomes 15 minutes. `CODER_CLI_TIMEOUT_SEC_TRIGGER` becomes `720` so the CLI timeout stays below the job budget with checkout/setup margin. `CODER_CLI_TIMEOUT_SEC_FIX` stays `540` under the existing 10-minute code-fix job unless a later change raises that job.
- Dogfood callers in this repo (`.github/workflows/planner.yml`, `pr-review.yml`, `trigger-coder.yml`, `qa-test.yml`, `code-fix.yml`) may keep `uses: ...@main`. Generated installer/bootstrap callers must pass `factory_ref` equal to the release pin.
- Untrusted workflow values stay in step `env:` and quoted `"$VAR"` expansions. No new inline Python in YAML.

## 2. Scope and Non-Goals

- **In Scope:**
  1. Bot git identity in `commit_and_push` for `gemini_cli` and `custom_cli`, feature and fix modes, with a real git repo that has no global identity.
  2. `workflow_dispatch` review path so CLI-opened PRs and CLI fix pushes run `pr-review.yml`; Cursor-created PRs are not reviewed twice; fork, `plan/`, trusted-base config, and `qa-test.yml` `workflow_run` handoff stay intact.
  3. Installer `--test-command` plus detection from `package.json` `scripts.test`, `pyproject.toml`, and `pom.xml`; no fake-pass default; install warning plus QA comment and Tier 1 guide instructions when none exists.
  4. Review auto-fix dispatches `code-fix.yml` instead of in-process `fix-pr`; retry cap kept; auto-fix stays off for protected-path and secret findings; dispatch failures appear in logs.
  5. CLI coder subprocess secret isolation; `persist-credentials: false` on target checkouts in `reusable-trigger-coder.yml` and `reusable-code-fix.yml`; explicit engine fetch/push auth.
  6. Pin `@google/gemini-cli@0.74.1`; raise trigger-coder job to 15 minutes; CLI timeout `720`; update 5-minute docs and template comments.
  7. Non-Gemini coder fallback / `--coder`; clear “coding will not work” message when neither `GEMINI_API_KEY` nor `CURSOR_API_KEY` is available at install.
  8. Surface per-attempt LLM HTTP status or timeout type in raised errors and logs, secrets redacted; stop swallowing `LLMError` in `stage_orchestrator.py`.
  9. Generated callers pass `factory_ref` equal to the pinned release.
  10. Non-empty planner `model` input overrides configured plan model; `PLAN_MODEL` uses the same documented precedence.
  11. Stage 8 checks workflow path, not `gh workflow list` display names.
  12. `CHANGELOG.md` entries for `v1.0.1`, `v1.1.0`, and `v1.1.1`; remove stale “publish v1.1.0 first” notes; rename misleading “Trigger Cursor Coding Agent” display name; bump installer pin to `v1.1.1`.
  - Regression test per item, plus one `cli.py` `trigger-coder` test against a real local git repo.
  - Requirement-allowed edits to `.github/workflows/**`, `src/lib/bootstrap-templates.ts`, installer sources, `release/tier1/**` via the render script, engine, and docs.

- **Non-Goals:**
  - Re-implementing PR #109 GH_TOKEN fallback.
  - Publishing a GitHub Release, creating tags, or moving `v1` / `v1.1.0`.
  - Editing `src/proxy.ts`, `src/db/schema.ts`, or root `.agent-factory.yml`.
  - Granting `contents: write` to review or QA jobs.
  - Weakening fork, `plan/`, owner/association, or protected-path guards.
  - Live Gemini/Cursor/GitHub network calls in unit tests.
  - Changing Drizzle schema, webhook HMAC, or dashboard state-machine behavior.
  - Raising the code-fix job above 10 minutes unless required to keep `CODER_CLI_TIMEOUT_SEC_FIX` below the job budget.

## 3. Acceptance Criteria

1. **Git identity.** Given a real `tmp_path` git repo with no `user.name`/`user.email` and isolated global/system config, when `commit_and_push` runs, then the commit succeeds and `git log -1 --format='%an <%ae>'` is `github-actions[bot] <41898282+github-actions[bot]@users.noreply.github.com>`. The same identity is used by `gemini_cli` and `custom_cli` in feature and fix modes.
2. **CLI trigger-coder integration.** Given a real local git repo, mocked Gemini CLI that writes a file, and `factory-engine` invoked through `cli.main(["trigger-coder", ...])`, then a feature branch is committed and pushed to the local remote without requiring a pre-set git identity.
3. **Review dispatch.** Given a CLI coder that opens a feature PR or pushes a fix with `GITHUB_TOKEN`, when dispatch runs, then `pr-review.yml` is `workflow_dispatch`ed with the PR number. `reusable-pr-review.yml` resolves PR number, body, head ref, and base ref when `github.event.pull_request` is absent. Fork PRs skip LLM review. `plan/` heads skip. Trusted-base `.agent-factory.yml` fetch still uses the resolved base ref. Successful review still completes the workflow named `PR Tests and AI Code Review` so `qa-test.yml` `workflow_run` fires.
4. **No double review.** Given a Cursor-created feature PR, when `pull_request` already starts review, then the Cursor coder path does not also dispatch `pr-review.yml`. Concurrency cancels a superseded in-flight review for the same PR.
5. **Test command.** Given `--test-command 'npm test'`, filled `.agent-factory.yml` contains that command. Given no flag, detection order is `package.json` `scripts.test`, then `pyproject.toml`, then `pom.xml`. Given none, install warns, does not write a no-op command, and QA comment plus Tier 1 guide state exactly: add `test_command: "<command>"` to `.agent-factory.yml`. Empty command never maps to `PASSED`.
6. **Review auto-fix.** Given `needs_fix=true` and no protected-path or secret finding, review dispatch calls `code-fix.yml` with `trigger_source=auto` and does not run `factory-engine fix-pr` in the review job. Review permissions remain `contents: read` and `pull-requests: write`, plus `actions: write`. Retry cap `max_autofix_retries` (default 2) still applies. Protected-path or secret findings keep `needs_fix=false`. A failed dispatch is visible in job logs and is not swallowed by `continue-on-error`.
7. **Secret isolation.** Given a Gemini CLI or custom CLI dispatch, the child env contains the provider key it needs and does not contain `GH_TOKEN`, `GITHUB_TOKEN`, `ORCHESTRATOR_CALLBACK_SECRET`, or unrelated provider keys. Target checkouts in trigger-coder and code-fix set `persist-credentials: false`. Fetch and push pass the engine token explicitly.
8. **CLI pin and budget.** `_resolve_cli_cmd` uses `@google/gemini-cli@0.74.1` for the npx fallback. `reusable-trigger-coder.yml` has `timeout-minutes: 15`. `CODER_CLI_TIMEOUT_SEC_TRIGGER == 720`. Template comments and the Tier 1 guide no longer say the trigger-coder budget is 5 minutes.
9. **Non-Gemini coding.** Default fill writes `gemini_cli` plus `cursor` fallback for `code` and `fix`. `--coder cursor` writes `cursor` primary. If neither coder secret is present in the install environment, Stage 8 states that coding will not work until `GEMINI_API_KEY` or `CURSOR_API_KEY` is set. Install still exits 0.
10. **Visible LLM errors.** When configured stage routes fail, the raised `LLMError` and log include each attempt’s route plus HTTP status or timeout type. Secrets in snippets are redacted. `stage_orchestrator.py` does not replace the underlying `LLMError` with a bare “all routes failed” string that drops attempt detail. Planner fallback `LLMError("All configured stages.plan routes failed")` is used only when no staged outcome exists and no prior `LLMError` was raised.
11. **Engine pin.** Filled installer and bootstrap callers include `factory_ref: v1.1.1` (or the accepted pin) on every reusable `uses:` job. Engine checkout no longer silently uses default `main` for those callers.
12. **Model override.** Given `stages.plan.model` set and a non-empty `MODEL_OVERRIDE` / planner `model` input, the planner uses the input model. Empty input leaves the configured model. Non-empty `PLAN_MODEL` overrides the configured model and loses to a non-empty workflow `model` input. Docs describe that order.
13. **Stage 8 workflow check.** Stage 8 succeeds when `.github/workflows/planner.yml` exists even if `gh workflow list` prints only the display name `Plan a requirement`.
14. **Docs and pin.** `CHANGELOG.md` has `v1.0.1`, `v1.1.0`, and `v1.1.1` sections. Operator docs no longer say to publish `v1.1.0` first. Trigger-coder workflow `name:` is not “Trigger Cursor Coding Agent…”. `RELEASE_TAG` is `v1.1.1`. Regenerating release assets leaves no diff and `SHA256SUMS` matches.
15. **Gates.** `cd engine && uv run ruff check . && uv run pytest -v` passes. `npm test`, `npx tsc --noEmit`, `npm run lint`, and `npm run build` pass. Workflow YAML parses.
16. **Post-release operator gate (not this PR).** After `v1.1.1` is published, a fresh repo using only `GEMINI_API_KEY` can go plan → code → review → QA without manual intervention. This PR must not publish that release.

## 4. Proposed Implementation Steps

Protected paths: this requirement explicitly allows `.github/workflows/**`, installer/templates, and release assets. Do **not** edit `src/proxy.ts`, `src/db/schema.ts`, or root `.agent-factory.yml`. Keep review/QA `contents: read`. Bind untrusted inputs through `env:`.

| Step | Files | Change | Traces to |
| --- | --- | --- | --- |
| 1 | `engine/factory_engine/coders/git_ops.py` | In `commit_and_push`, before `git commit`, run `git config user.name` / `user.email` with planner `_BOT_NAME` / `_BOT_EMAIL` (import or duplicate the two literals; do not change planner commit behavior). Pass `github_token` into fetch calls in `prepare_branch` so credential-less checkouts can fetch. Keep `run_git` extraheader auth. | Req 1, 5 |
| 2 | `engine/factory_engine/coders/gemini_cli.py`, `custom_cli.py` | Build a sanitized subprocess env: keep `PATH`, `HOME`, `LANG`, `LC_ALL`, `TMPDIR`, `USER`; Gemini gets `GEMINI_API_KEY` and `GEMINI_CLI_TRUST_WORKSPACE=true`; custom CLI gets `CUSTOM_CODER_CMD` and keys named by optional `CUSTOM_CODER_ENV_KEYS` (comma-separated allowlist). Strip `GH_TOKEN`, `GITHUB_TOKEN`, `ORCHESTRATOR_CALLBACK_SECRET`, and other provider keys. Pin npx fallback to `@google/gemini-cli@0.74.1`. After successful feature PR open or fix push, if provider is `gemini_cli` or `custom_cli`, call `GitHubClient.dispatch_workflow("pr-review.yml", inputs={"pr_number": "<n>"}, ref=<base>)`. Resolve PR number from `create_pull_request` response or `task_context["pr_number"]` in fix mode. Cursor path must not dispatch. | Req 2, 5, 6 |
| 3 | `engine/factory_engine/stages/trigger_coder.py`, `code_fix.py` | Set `CODER_CLI_TIMEOUT_SEC_TRIGGER = 720`. Keep passing `cli_timeout_sec` / `gemini_cli_timeout_sec`. After CLI success, rely on coder dispatch of review (step 2). Preserve GH_TOKEN fallback from PR #109. | Req 6 |
| 4 | `engine/factory_engine/llm/stage_orchestrator.py`, `llm/client.py`, `stages/planner.py`, `planner_revise.py`, `pr_review.py`, `qa_test.py` | Change route model selection to `model_override or entry.model`. When HTTP routes fail, include `llm._last_attempts` error types and redacted `LLMError` text in the final raise. Do not `except LLMError: continue` without recording the underlying message. Cursor planner/revise model order: non-empty `model_override`, then non-empty `PLAN_MODEL`, then configured `stages.plan.model`. Log the same redacted attempt summary. | Req 8, 10 |
| 5 | `engine/factory_engine/stages/qa_test.py` | When the resolved QA command is empty, keep `test_status="PENDING"` (never `PASSED`) and include in the PR comment: `Set test_command in .agent-factory.yml, for example test_command: "npm test".` | Req 3 |
| 6 | `.github/workflows/reusable-pr-review.yml` | Add optional `workflow_call` inputs `pr_number`, `pr_body`, `head_ref`, `base_ref` (strings, default `""`). First job step resolves metadata with `gh pr view` when `github.event.pull_request` is missing, binding values through `env:`. Checkout PR head. Keep trusted-base fetch using resolved `BASE_REF`. Replace `github.event.pull_request.*` guards with resolved outputs. Keep fork skip. Replace in-process auto-fix with `gh workflow run code-fix.yml` passing `pr_number`, `comment_body` from summary file, `trigger_source=auto`. Add `actions: write`. Remove `continue-on-error` on that dispatch step; print failure. Keep `contents: read`. | Req 2, 4 |
| 7 | `.github/workflows/reusable-trigger-coder.yml`, `reusable-code-fix.yml` | Target checkout: `persist-credentials: false` and `token: ${{ github.token }}`. Raise trigger-coder `timeout-minutes` to `15`. Install Node 22 when needed for `npx`. After checkout, engine fetch/push uses `GH_TOKEN`. Keep `contents: write` on these coder jobs. Add Node setup only if the CLI coder path needs `npx`. | Req 5, 6 |
| 8 | `.github/workflows/reusable-code-fix.yml`, caller `code-fix.yml` (factory dogfood + templates) | Add optional input `trigger_source` default `manual`. Pass it to `factory-engine fix-pr --trigger-source "$TRIGGER_SOURCE"`. `/fix` comments stay `manual`. Review/QA auto dispatch uses `auto` so the retry cap applies. | Req 4 |
| 9 | `.github/workflows/pr-review.yml` plus `src/lib/bootstrap-templates.ts` `prReviewYml` | Add `workflow_dispatch` with required `pr_number`. Keep `pull_request` trigger, `plan/` skip, `contents: read`. Add `actions: write` on the caller job that dispatches. Add concurrency group `pr-review-${{ github.event.pull_request.number \|\| inputs.pr_number }}`. Pass `factory_ref: <pin>` and resolved inputs into the reusable workflow. Rename trigger-coder display `name:` to `Trigger Coding Agent on Approved Plan`. Update 5-minute comments to 15 minutes. Pass `factory_ref` on every generated reusable caller. | Req 2, 6, 9, 12 |
| 10 | `src/lib/generate-install-script.ts`, `src/lib/install-origin.ts`, `src/app/install/route.ts` | Add `--test-command` and `--coder`. Detect test command in the cloned target: `package.json` `scripts.test`, else `pyproject.toml` (pytest), else `pom.xml` (`mvn -B test`). Fill `test_command` into `.agent-factory.yml` via a new `__AF_TEST_COMMAND__` token or post-fill append. Default code/fix block includes cursor fallback. Stage 8: `gh api repos/$REPO_FULL/actions/workflows --jq '.workflows[].path'` (or `gh workflow list --json path`) and match `.github/workflows/planner.yml`. If neither `GEMINI_API_KEY` nor `CURSOR_API_KEY` is in the environment, print that coding will not work. Bump pin to `v1.1.1`. Keep ADR-0004 non-failing key behavior. | Req 3, 7, 11, 12 |
| 11 | `src/lib/bootstrap-templates.ts` | Same caller/template updates as step 9. `tier1AgentFactoryYaml` writes cursor fallback. `getTier1ReleaseTemplates` emits fill tokens including test command. `FACTORY_WORKFLOW_REF = "v1.1.1"`. `getBootstrapTemplates` callers also pass `factory_ref: v1.1.1`. | Req 3, 7, 9, 12 |
| 12 | `docs/guides/tier1-github-only.md`, `README.md`, `CHANGELOG.md`, `docs/guides/coder-providers-and-fallback.md` | Document test_command setup, coder keys, `PLAN_MODEL` / `model` precedence, 15-minute trigger-coder budget, `factory_ref` pin, and `v1.1.1`. Remove “Publish GitHub Release v1.1.0 … before promoting”. Add CHANGELOG sections for 1.0.1, 1.1.0, and 1.1.1. Update embedded YAML samples. | Req 3, 6, 10, 12 |
| 13 | Tests | Engine: `test_git_ops.py` real-repo identity; `test_local_adapters.py` / coder tests for env isolation, pin, review dispatch; `test_trigger_coder.py` timeout 720 and `cli.main` real-git path; `test_llm_client.py` / new orchestrator test for attempt errors; planner tests for model precedence; `test_qa_test.py` missing-command comment; `test_tier1_github_only.py` guide phrases. TS: `install.test.ts`, `install-legacy.test.ts`, `bootstrap-templates.test.ts` (15 minutes, `factory_ref`, renamed workflow, `v1.1.1`), `docs-tier2-safety.test.ts`, `tier1-docs-parity.test.ts`. | All reqs + AC |
| 14 | `scripts/render-tier1-release.ts` (run, do not change unless SUM list must grow) | Run `npx tsx scripts/render-tier1-release.ts`. Commit regenerated `install.sh`, `release/tier1/*`, `SHA256SUMS`. | AC 14 |

**Preserved invariants**

- Review/QA remain `contents: read`. Coder jobs keep `contents: write` because they push.
- Fork PRs skip LLM review/QA secrets. `plan/` heads skip code review and QA. `/revise`, `/fix`, `/qa` still require non-Bot `OWNER`/`MEMBER`/`COLLABORATOR`.
- Protected-path and secret findings still set `needs_fix=false`. Truncated diffs and skipped scans still cannot become `APPROVED`/`PASSED`.
- QA `workflow_run` still keys off workflow name `PR Tests and AI Code Review` and `conclusion == success`.
- Install still succeeds without API keys. `--ref` / `--allow-unpinned` stay deprecated and ignored.
- Existing `workflow_call` input/secret names stay; new inputs are optional with safe defaults.
- Requirement status machine, webhook HMAC, and schema are untouched.

**Negative / out-of-order cases**

- Missing git identity must not fail CLI commits.
- `GITHUB_TOKEN` PR create/push does not start `pull_request` review; dispatch must. Duplicate dispatch vs Cursor `pull_request` must not double-review.
- Dispatch of review for a fork PR still skips LLM review after metadata resolve.
- Unknown/missing `pr_number` on dispatch fails closed with a log line; it does not review the wrong PR.
- Auto-fix dispatch 403/404 is logged; retry cap still counts only successful auto attempts already recorded by `code_fix.py` markers.
- CLI timeout (`TimeoutExpired`) surfaces as coder fallback, not a hung 15-minute job.
- LLM `401`/`403` remain fatal; `429`/`5xx`/timeouts retry within existing bounds; raised error lists `HTTP401` / `TimeoutError`.
- Stage 8 `gh` API failure logs a note and does not fail install.
- Empty test command stays `PENDING`.
- Idempotent re-run of review on the same SHA is allowed; concurrency cancels the older in-flight run.

## 5. Verification, Risks & Rollback

- **Verification:**
  - `cd engine && uv run ruff check . && uv run pytest -v`
  - `npx tsc --noEmit && npm run lint && npm test && npm run build`
  - `python3 -c 'import glob, yaml; [yaml.safe_load(open(f)) for f in glob.glob(".github/workflows/*.yml")]'`
  - `npx tsx scripts/render-tier1-release.ts` then `git diff --exit-code -- install.sh release/tier1`
  - Confirm `SHA256SUMS` matches on-disk assets.
  - Confirm `src/proxy.ts`, `src/db/schema.ts`, and root `.agent-factory.yml` are unchanged.

- **Risks & Mitigations:**
  - **Auth / GITHUB_TOKEN event suppression:** CLI PRs never start `pull_request` review. Mitigation: dispatch `pr-review.yml` only from CLI providers; keep Cursor on `pull_request`.
  - **Authorization:** Review gains `actions: write` to dispatch workflows. Mitigation: still no `contents: write`; dispatch only `pr-review.yml` / `code-fix.yml`; keep owner/association guards on comment triggers.
  - **Secret leakage:** CLI children currently inherit tokens. Mitigation: allowlist env; redact logs; `persist-credentials: false`.
  - **Timeouts:** 15-minute job vs 720s CLI vs `npx` install. Mitigation: pin CLI version; keep CLI timeout below job budget; Node setup is bounded by the job timeout.
  - **Backward compatibility:** Existing callers omit `factory_ref` and `workflow_dispatch`. Mitigation: reusable defaults stay `factory_ref: main` and empty PR inputs so old callers keep working; new generated callers pass the pin and dispatch inputs.
  - **Retry-cap regression:** `code-fix.yml` dispatch currently forces `--trigger-source manual`. Mitigation: add `trigger_source` input defaulting to `manual` for `/fix`, `auto` for review/QA.
  - **Release pin before publish:** Installer `v1.1.1` 404s until a maintainer publishes. Mitigation: this PR does not publish; docs say the release must exist before promoting the installer. Same fail-closed missing-asset behavior as today.
  - **Schema/migration:** none.

- **Rollback:** Revert the merge commit on `main`. No database migration. Target repos already installed at `v1.1.0` keep working until they reinstall. Do not move tags as part of rollback.

## Traceability

| Requirement / constraint | Steps | Tests / AC |
| --- | --- | --- |
| 1 Git author | 1, 13 | AC 1, 2 |
| 2 Review triggering | 2, 6, 9, 13 | AC 3, 4 |
| 3 Default test command | 5, 10, 11, 12, 13 | AC 5 |
| 4 Review auto-fix | 6, 8, 13 | AC 6 |
| 5 Secret isolation | 1, 2, 7, 13 | AC 7 |
| 6 CLI version and time budget | 2, 3, 7, 9, 12, 13 | AC 8 |
| 7 Non-Gemini installs | 10, 11, 12, 13 | AC 9 |
| 8 Visible LLM errors | 4, 13 | AC 10 |
| 9 Engine pinning | 9, 11, 13 | AC 11 |
| 10 Model override | 4, 12, 13 | AC 12 |
| 11 Installer workflow check | 10, 13 | AC 13 |
| 12 Docs / pin / changelog | 10, 11, 12, 14 | AC 14 |
| Guardrails: workflow edits allowed; keep guards; no contents:write on review/QA; no proxy/schema/root config; no release/tags; regenerate assets | 6–14 | AC 6, 15, 16 |
| AC: regression per item; cli.py real git; ruff/pytest/npm/tsc/lint/build; SHA256SUMS | 13, 14 | AC 1–15 |

```json plan-manifest
{
  "tasks": [
    {
      "id": "task-tier1-gemini-e2e",
      "title": "Make Tier 1 Gemini install complete code, review, and QA",
      "type": "general",
      "description": "Fix CLI git identity, dispatch review after GITHUB_TOKEN PRs, detect test commands, dispatch code-fix from review, isolate CLI secrets, pin gemini-cli, raise trigger-coder budget, add cursor fallback, surface LLM errors, pass factory_ref, honor planner model override, fix Stage 8 workflow path check, and update docs/changelog/pin to v1.1.1.",
      "depends_on": [],
      "owned_paths": [
        "engine/",
        ".github/workflows/",
        "src/lib/",
        "src/app/install/",
        "docs/",
        "README.md",
        "CHANGELOG.md",
        "install.sh",
        "release/tier1/"
      ],
      "skills": ["fullstack-next"],
      "acceptance_criteria": [
        "CLI commits succeed with bot identity on a repo with no global git identity.",
        "GITHUB_TOKEN feature PRs dispatch pr-review.yml; Cursor PRs are not reviewed twice.",
        "Installer detects or accepts a real test command and never writes a fake pass.",
        "Review auto-fix dispatches code-fix.yml with contents: read and a retry cap.",
        "CLI subprocesses do not inherit GH_TOKEN or unrelated secrets.",
        "factory_ref matches the installer pin and planner model input overrides config.",
        "engine ruff/pytest and npm test/tsc/lint/build pass; regenerated SHA256SUMS matches."
      ]
    }
  ]
}
```
