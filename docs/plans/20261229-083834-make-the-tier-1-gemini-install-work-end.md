---
plan_id: 20261229-083834-make-the-tier-1-gemini-install-work-end
status: draft
created_at: 2026-12-29T08:38:34Z
revised_at: 2026-12-29T17:18:59Z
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
- HTTP routes are built from the configured model in `stage_routing.py`. `stage_orchestrator.py` applies `model_override` to an HTTP route only when `entry.model` is `None`. Tier 1 installs always set `stages.plan.model`, so a non-empty planner `model` input is ignored on the HTTP path. Cursor planner paths prefer `PLAN_MODEL` over `model_override`. HTTP planner and revise paths do not receive `PLAN_MODEL`.
- `CHANGELOG.md` currently documents only `[1.0.0]`. `RELEASE_TAG` is `"v1.1.0"`. Guide text still says to publish `v1.1.0` first.
- Both `qa-test.yml` callers (`.github/workflows/qa-test.yml` and `release/tier1/qa-test.yml`) resolve the PR from `workflow_run.head_sha` via `commits/{sha}/pulls` and skip when no open PR matches. A review dispatched on the trusted base ref makes `head_sha` the base commit, so QA would skip.
- `reusable-trigger-coder.yml`, `reusable-code-fix.yml`, and their callers do not grant `actions: write`, so a CLI coder dispatch of `pr-review.yml` would fail with 403.
- `github.head_ref` is empty on `workflow_dispatch`. Dispatched review must not rely on `github.event.pull_request` or `github.head_ref` for checkout, fork checks, or the `plan/` skip.
- `open_feature_pr` returns only `html_url`. `code_fix` `task_context` has `pr_url` but no `pr_number`.
- `qa_test.py` dispatches `code-fix.yml` without `trigger_source=auto`, so QA auto-fixes would not count toward the retry cap.
- Review that dispatches `code-fix.yml` and then finishes would let QA start on the old commit while the fix is still running.
- The QA `resolve` job in `.github/workflows/qa-test.yml`, `release/tier1/qa-test.yml`, and the bootstrap qa-test template currently grants only `contents: read` and `pull-requests: read`. Listing a review run's artifacts requires `actions: read`, and private target repos reject unauthenticated artifact reads.
- Caller `pr-review.yml` currently skips `plan/` with `github.head_ref`. That field is empty on `workflow_dispatch`, and the caller cannot read the reusable workflow's resolved head ref.

## 1. Clarifying Questions and Assumptions

### Clarifying Questions

- For non-Gemini installs, should the installer add `--coder gemini_cli|cursor`, or keep `gemini_cli` primary and add `cursor` as fallback so the existing `GEMINI_API_KEY or CURSOR_API_KEY` hint is true? *(Recommended default: keep `gemini_cli` as the written primary for every `--provider`, add `fallback: [{provider: cursor}]` on both `code` and `fix`, and add optional `--coder cursor` that writes `cursor` primary with `gemini_cli` fallback. Do not fail install when neither coder key is present; print a Stage 8 line that coding will not work until one of those two secrets is set.)*
- When install cannot detect a test command and `--test-command` is omitted, should QA stay `PENDING` (never `PASSED`) and tell the operator how to set `test_command`? *(Recommended default: yes. Warn at install, leave `test_command` unset, keep QA `PENDING`, and put the exact `.agent-factory.yml` snippet in the QA comment and Tier 1 guide. Never write a no-op such as `true` or `echo ok`.)*
- What tag should the installer pin after this patch? *(Recommended default: `v1.1.1`. Set `RELEASE_TAG`, `FACTORY_WORKFLOW_REF`, `GET /install` default `ref`, filled callers, and docs to `v1.1.1`. Do not create the GitHub Release or move tags in this PR.)*
- May the review job add `actions: write` so it can `workflow_dispatch` `code-fix.yml` and `pr-review.yml` without gaining `contents: write`? *(Recommended default: yes. Review and QA stay `contents: read`. Review adds `actions: write` only for those dispatches. Auto-fix still skips protected-path and secret findings.)*

### Assumptions

- `_BOT_NAME` / `_BOT_EMAIL` stay the planner literals. `git_ops.commit_and_push` sets local repo config on `work_dir` immediately before `git commit`. Existing `commit_and_push`, `run_git`, `prepare_branch`, `open_feature_pr`, `scrub_cli_secrets`, and `SECRET_ENV_KEYS` exports remain. `open_feature_pr` may additionally return the created PR number; existing callers that only need `html_url` keep working.
- PR #109 GH_TOKEN fallback is already on `main` and is out of scope except that new tests may rely on `GitHubClient(repo=repo).token`.
- `GitHubClient.dispatch_workflow(workflow_file, inputs, ref)` already exists and is the dispatch primitive used by QA for `code-fix.yml` and by CLI coders for `pr-review.yml`.
- `StageRouteConfig.fallback` already accepts `{provider: cursor}` entries; `resolve_coder_routes` already walks that chain. `DEFAULT_ORDER` remains `["cursor", "gemini_cli"]` for configs that omit `stages.code`.
- ADR-0004 still holds: missing API keys never fail install.
- `npx tsx scripts/render-tier1-release.ts` remains the only writer of committed `install.sh`, `release/tier1/*`, and `SHA256SUMS`. `SUM_FILENAMES` stays the current eight names.
- Engine tests stay offline. The required real-git tests may invoke local `git` against `tmp_path`; they must mock Gemini/custom CLI subprocesses, GitHub HTTP, and `npx`. Isolate identity with `GIT_CONFIG_GLOBAL=/dev/null`, `GIT_CONFIG_NOSYSTEM=1`, and no `user.name` / `user.email`.
- Pin `@google/gemini-cli` to exact `0.74.1` (current npm `version` at plan time). `_resolve_cli_cmd` becomes `["npx", "--yes", "@google/gemini-cli@0.74.1"]` when `gemini` is not on PATH. If `gemini` is on PATH, keep using that binary.
- Trigger-coder job budget becomes 15 minutes. `CODER_CLI_TIMEOUT_SEC_TRIGGER` becomes `720` so the CLI timeout stays below the job budget with checkout/setup margin. `CODER_CLI_TIMEOUT_SEC_FIX` stays `540` under the existing 10-minute code-fix job unless a later change raises that job.
- Dogfood callers in this repo (`.github/workflows/planner.yml`, `pr-review.yml`, `trigger-coder.yml`, `qa-test.yml`, `code-fix.yml`) may keep `uses: ...@main`. Generated installer/bootstrap callers must pass `factory_ref` equal to the release pin. Dogfood `qa-test.yml` still updates PR resolution so dispatched reviews are not skipped.
- Untrusted workflow values stay in step `env:` and quoted `"$VAR"` expansions. No new inline Python in YAML.
- Review dispatch stays on the trusted base ref (`ref=<base>`). QA must not depend on `workflow_run.head_sha` equaling the PR head for dispatched runs.
- Caller `pr-review.yml` (dogfood, `release/tier1`, and bootstrap) sets this exact `run-name` for both `pull_request` and `workflow_dispatch` runs: `PR Tests and AI Code Review PR #<n>`, where `<n>` is `github.event.pull_request.number` on `pull_request` and `inputs.pr_number` on `workflow_dispatch`. The workflow `name:` stays `PR Tests and AI Code Review` so existing `workflow_run` filters keep matching.
- QA `resolve` parses `github.event.workflow_run.display_title` with the strict anchored pattern `^PR Tests and AI Code Review PR #([0-9]+)$`. A match yields the PR number. QA falls back to the existing `workflow_run.head_sha` → `commits/{sha}/pulls` lookup only when `display_title` does not match that pattern. After a PR number is resolved, QA validates that the PR is open and belongs to the same repository. Closed, missing, or cross-repo PRs are skipped. After that validation, QA skips when the resolved PR head ref starts with `plan/`.
- Feature-mode PR number comes from the create-PR API `number` (returned by `open_feature_pr`) or, if needed, from parsing `/pull/<n>` on `html_url`. Fix-mode PR number comes from parsing `/pull/<n>` on `task_context["pr_url"]`. An unresolved number fails the coder step.
- A failed `pr-review.yml` dispatch is logged and fails the coder step so the PR is not left unreviewed.
- CLI coder jobs and their callers (`reusable-trigger-coder.yml`, `reusable-code-fix.yml`, dogfood callers, `release/tier1` callers, and bootstrap templates) gain `actions: write` so they can dispatch `pr-review.yml`. Review and QA stay `contents: read`.
- Dispatched review checks out the resolved PR head SHA. Every fork check compares the resolved head repository. The reusable workflow `plan/` skip uses the resolved head ref.
- Caller `pr-review.yml` cannot read the reusable workflow's resolved head ref. The caller keeps its `plan/` skip for `pull_request` runs using `github.event.pull_request.head.ref` (or `github.head_ref` on that event). On `workflow_dispatch`, the caller does not attempt a `plan/` skip from empty `github.head_ref` or from reusable outputs; the reusable workflow applies the `plan/` skip on the resolved head ref.
- The QA `resolve` job in `.github/workflows/qa-test.yml`, `release/tier1/qa-test.yml`, and the bootstrap qa-test template adds `actions: read` and keeps `contents: read` and `pull-requests: read`. Artifact listing uses the job token. Listing paginates with a bounded `max_pages`. If artifact lookup fails, the resolve job logs the error and fails; it does not silently run QA and does not silently skip QA.
- Model precedence for every planner and revise provider is: non-empty workflow `model` input, then non-empty `PLAN_MODEL`, then configured `stages.plan.model`. The override applies only to the primary route. Fallback providers keep their own models. HTTP planner and revise paths receive `PLAN_MODEL`.
- `qa_test.py` passes `trigger_source=auto` when it dispatches `code-fix.yml`.
- When a review run dispatches auto-fix, that run publishes an `autofix-dispatched` artifact. QA `resolve` lists that review run's artifacts. If the artifact is present, QA skips that review run. The later fix push starts a new review; QA runs only after a review that did not dispatch auto-fix.

## 2. Scope and Non-Goals

- **In Scope:**
  1. Bot git identity in `commit_and_push` for `gemini_cli` and `custom_cli`, feature and fix modes, with a real git repo that has no global identity.
  2. `workflow_dispatch` review path so CLI-opened PRs and CLI fix pushes run `pr-review.yml` on the trusted base ref; Cursor-created PRs are not reviewed twice; fork, `plan/`, and trusted-base config stay intact; dispatched review checks out the resolved PR head SHA; caller `plan/` skip stays on `pull_request` runs; reusable `plan/` skip uses the resolved head ref on dispatched runs; QA identifies the reviewed PR by parsing `github.event.workflow_run.display_title` against the exact run-name `PR Tests and AI Code Review PR #<n>`, validates the PR is open and in the same repository, and still hands off through `workflow_run` of `PR Tests and AI Code Review`.
  3. Installer `--test-command` plus detection from `package.json` `scripts.test`, `pyproject.toml`, and `pom.xml`; no fake-pass default; install warning plus QA comment and Tier 1 guide instructions when none exists.
  4. Review auto-fix dispatches `code-fix.yml` instead of in-process `fix-pr`; retry cap kept for review and QA auto-fixes; auto-fix stays off for protected-path and secret findings; dispatch failures appear in logs; QA skips a review run that dispatched auto-fix; QA `resolve` gains `actions: read` so it can list that artifact; artifact lookup failure fails the resolve job.
  5. CLI coder subprocess secret isolation; `persist-credentials: false` on target checkouts in `reusable-trigger-coder.yml` and `reusable-code-fix.yml`; explicit engine fetch/push auth; `actions: write` on coder jobs and callers so review dispatch is allowed.
  6. Pin `@google/gemini-cli@0.74.1`; raise trigger-coder job to 15 minutes; CLI timeout `720`; update 5-minute docs and template comments.
  7. Non-Gemini coder fallback / `--coder`; clear “coding will not work” message when neither `GEMINI_API_KEY` nor `CURSOR_API_KEY` is available at install.
  8. Surface per-attempt LLM HTTP status or timeout type in raised errors and logs, secrets redacted; stop swallowing `LLMError` in `stage_orchestrator.py`.
  9. Generated callers pass `factory_ref` equal to the pinned release.
  10. Planner model override applies to the HTTP route actually called and to Cursor paths, with the same precedence for every provider: non-empty workflow `model` input, then non-empty `PLAN_MODEL`, then configured `stages.plan.model`. Override applies only to the primary route.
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
  - Dispatching review on the PR head ref. Review dispatch stays on the trusted base ref.
  - Granting `actions: write` to the QA `resolve` job. That job needs `actions: read` only.

## 3. Acceptance Criteria

1. **Git identity.** Given a real `tmp_path` git repo with no `user.name`/`user.email` and isolated global/system config, when `commit_and_push` runs, then the commit succeeds and `git log -1 --format='%an <%ae>'` is `github-actions[bot] <41898282+github-actions[bot]@users.noreply.github.com>`. The same identity is used by `gemini_cli` and `custom_cli` in feature and fix modes.
2. **CLI trigger-coder integration.** Given a real local git repo, mocked Gemini CLI that writes a file, and `factory-engine` invoked through `cli.main(["trigger-coder", ...])`, then a feature branch is committed and pushed to the local remote without requiring a pre-set git identity.
3. **Review dispatch.** Given a CLI coder that opens a feature PR or pushes a fix with `GITHUB_TOKEN`, when dispatch runs, then `pr-review.yml` is `workflow_dispatch`ed on the trusted base ref with the PR number. Feature mode obtains that number from the create-PR response `number` or from `/pull/<n>` on `html_url`. Fix mode obtains it by parsing `/pull/<n>` on `task_context["pr_url"]`. `reusable-pr-review.yml` resolves PR number, body, head ref, head SHA, head repository, and base ref when `github.event.pull_request` is absent. Dispatched runs check out the resolved PR head SHA. Every fork check compares the resolved head repository. The reusable workflow `plan/` skip uses the resolved head ref because `github.head_ref` is empty on `workflow_dispatch`. Caller `pr-review.yml` keeps its `plan/` skip for `pull_request` runs and does not read reusable-workflow outputs. Trusted-base `.agent-factory.yml` fetch still uses the resolved base ref. Successful review still completes the workflow named `PR Tests and AI Code Review` so `qa-test.yml` `workflow_run` fires. If the review dispatch fails, the coder logs the error and fails the step.
4. **No double review.** Given a Cursor-created feature PR, when `pull_request` already starts review, then the Cursor coder path does not also dispatch `pr-review.yml`. Concurrency cancels a superseded in-flight review for the same PR.
5. **Test command.** Given `--test-command 'npm test'`, filled `.agent-factory.yml` contains that command. Given no flag, detection order is `package.json` `scripts.test`, then `pyproject.toml`, then `pom.xml`. Given none, install warns, does not write a no-op command, and QA comment plus Tier 1 guide state exactly: add `test_command: "<command>"` to `.agent-factory.yml`. Empty command never maps to `PASSED`.
6. **Review auto-fix.** Given `needs_fix=true` and no protected-path or secret finding, review dispatch calls `code-fix.yml` with `trigger_source=auto` and does not run `factory-engine fix-pr` in the review job. Review permissions remain `contents: read` and `pull-requests: write`, plus `actions: write`. Retry cap `max_autofix_retries` (default 2) still applies. Protected-path or secret findings keep `needs_fix=false`. A failed dispatch is visible in job logs and is not swallowed by `continue-on-error`. After a successful auto-fix dispatch, the review run publishes an `autofix-dispatched` artifact.
7. **Secret isolation.** Given a Gemini CLI or custom CLI dispatch, the child env contains the provider key it needs and does not contain `GH_TOKEN`, `GITHUB_TOKEN`, `ORCHESTRATOR_CALLBACK_SECRET`, or unrelated provider keys. Target checkouts in trigger-coder and code-fix set `persist-credentials: false`. Fetch and push pass the engine token explicitly.
8. **CLI pin and budget.** `_resolve_cli_cmd` uses `@google/gemini-cli@0.74.1` for the npx fallback. `reusable-trigger-coder.yml` has `timeout-minutes: 15`. `CODER_CLI_TIMEOUT_SEC_TRIGGER == 720`. Template comments and the Tier 1 guide no longer say the trigger-coder budget is 5 minutes.
9. **Non-Gemini coding.** Default fill writes `gemini_cli` plus `cursor` fallback for `code` and `fix`. `--coder cursor` writes `cursor` primary. If neither coder secret is present in the install environment, Stage 8 states that coding will not work until `GEMINI_API_KEY` or `CURSOR_API_KEY` is set. Install still exits 0.
10. **Visible LLM errors.** When configured stage routes fail, the raised `LLMError` and log include each attempt’s route plus HTTP status or timeout type. Secrets in snippets are redacted. `stage_orchestrator.py` does not replace the underlying `LLMError` with a bare “all routes failed” string that drops attempt detail. Planner fallback `LLMError("All configured stages.plan routes failed")` is used only when no staged outcome exists and no prior `LLMError` was raised.
11. **Engine pin.** Filled installer and bootstrap callers include `factory_ref: v1.1.1` (or the accepted pin) on every reusable `uses:` job. Engine checkout no longer silently uses default `main` for those callers.
12. **Model override.** Given `stages.plan.model` set and a non-empty workflow `model` input, the primary HTTP route and the Cursor planner/revise path use the input model. Empty workflow input with non-empty `PLAN_MODEL` uses `PLAN_MODEL` on both HTTP and Cursor planner/revise paths. Empty workflow input and empty `PLAN_MODEL` leave the configured `stages.plan.model`. Fallback routes keep their own configured models. Docs describe that order.
13. **Stage 8 workflow check.** Stage 8 succeeds when `.github/workflows/planner.yml` exists even if `gh workflow list` prints only the display name `Plan a requirement`.
14. **Docs and pin.** `CHANGELOG.md` has `v1.0.1`, `v1.1.0`, and `v1.1.1` sections. Operator docs no longer say to publish `v1.1.0` first. Trigger-coder workflow `name:` is not “Trigger Cursor Coding Agent…”. `RELEASE_TAG` is `v1.1.1`. Regenerating release assets leaves no diff and `SHA256SUMS` matches.
15. **Gates.** `cd engine && uv run ruff check . && uv run pytest -v` passes. `npm test`, `npx tsc --noEmit`, `npm run lint`, and `npm run build` pass. Workflow YAML parses.
16. **Post-release operator gate (not this PR).** After `v1.1.1` is published, a fresh repo using only `GEMINI_API_KEY` can go plan → code → review → QA without manual intervention. This PR must not publish that release.
17. **QA handoff after dispatched review.** Given a successful `pr-review.yml` run, caller `run-name` is exactly `PR Tests and AI Code Review PR #<n>` for both `pull_request` and `workflow_dispatch`. Given a dispatched run on the base ref, `workflow_run.head_sha` is the base commit. `.github/workflows/qa-test.yml`, `release/tier1/qa-test.yml`, and the bootstrap qa-test template parse `github.event.workflow_run.display_title` with the strict anchored pattern `^PR Tests and AI Code Review PR #([0-9]+)$`, confirm the PR is open and in the same repository, skip when the resolved PR head ref starts with `plan/`, and start QA for that PR. A closed PR, missing PR, or PR from another repository is skipped. QA falls back to `workflow_run.head_sha` and `commits/{sha}/pulls` only when `display_title` does not match that anchored pattern.
18. **Coder dispatch permission.** `reusable-trigger-coder.yml`, `reusable-code-fix.yml`, their dogfood callers, `release/tier1` callers, and bootstrap templates grant `actions: write` in addition to the existing coder permissions. Review and QA remain `contents: read`. A CLI coder with those permissions can dispatch `pr-review.yml`.
19. **QA auto-fix retry cap and race.** When `qa_test.py` dispatches `code-fix.yml`, it passes `trigger_source=auto`, so the attempt counts toward `max_autofix_retries`. The QA `resolve` job in `.github/workflows/qa-test.yml`, `release/tier1/qa-test.yml`, and the bootstrap qa-test template grants `actions: read` and keeps `contents: read` and `pull-requests: read`. Resolve lists the triggering review run's artifacts with the job token. When that listing finds `autofix-dispatched`, QA skips. If artifact lookup fails, resolve logs the error and fails the job; it does not start QA and does not skip as if the artifact were absent. The subsequent fix push starts a new review; QA runs only after a review that did not dispatch auto-fix.

## 4. Proposed Implementation Steps

Protected paths: this requirement explicitly allows `.github/workflows/**`, installer/templates, and release assets. Do **not** edit `src/proxy.ts`, `src/db/schema.ts`, or root `.agent-factory.yml`. Keep review/QA `contents: read`. Bind untrusted inputs through `env:`.

| Step | Files | Change | Traces to |
| --- | --- | --- | --- |
| 1 | `engine/factory_engine/coders/git_ops.py` | In `commit_and_push`, before `git commit`, run `git config user.name` / `user.email` with planner `_BOT_NAME` / `_BOT_EMAIL` (import or duplicate the two literals; do not change planner commit behavior). Pass `github_token` into fetch calls in `prepare_branch` so credential-less checkouts can fetch. Keep `run_git` extraheader auth. Change `open_feature_pr` so callers can obtain the created PR `number` from the API response while still exposing `html_url`. | Req 1, 2, 5 |
| 2 | `engine/factory_engine/coders/gemini_cli.py`, `custom_cli.py` | Build a sanitized subprocess env: keep `PATH`, `HOME`, `LANG`, `LC_ALL`, `TMPDIR`, `USER`; Gemini gets `GEMINI_API_KEY` and `GEMINI_CLI_TRUST_WORKSPACE=true`; custom CLI gets `CUSTOM_CODER_CMD` and keys named by optional `CUSTOM_CODER_ENV_KEYS` (comma-separated allowlist). Strip `GH_TOKEN`, `GITHUB_TOKEN`, `ORCHESTRATOR_CALLBACK_SECRET`, and other provider keys. Pin npx fallback to `@google/gemini-cli@0.74.1`. After successful feature PR open or fix push, if provider is `gemini_cli` or `custom_cli`, resolve the PR number, then call `GitHubClient.dispatch_workflow("pr-review.yml", inputs={"pr_number": "<n>"}, ref=<base>)`. Feature mode: use the create-PR `number`, else parse `/pull/<n>` from `html_url`. Fix mode: parse `/pull/<n>` from `task_context["pr_url"]`. If the number cannot be resolved, log and fail the coder step. If dispatch fails, log the error and fail the coder step. Cursor path must not dispatch. | Req 2, 5, 6 |
| 3 | `engine/factory_engine/stages/trigger_coder.py`, `code_fix.py` | Set `CODER_CLI_TIMEOUT_SEC_TRIGGER = 720`. Keep passing `cli_timeout_sec` / `gemini_cli_timeout_sec`. After CLI success, rely on coder dispatch of review (step 2). Preserve GH_TOKEN fallback from PR #109. Surface unresolved PR number and failed review dispatch as coder-step failure. | Req 2, 6 |
| 4 | `engine/factory_engine/stage_routing.py`, `llm/stage_orchestrator.py`, `llm/client.py`, `cli.py`, `stages/planner.py`, `planner_revise.py`, `pr_review.py`, `qa_test.py` | Compute planner/revise model with one precedence for every provider: non-empty workflow `model` input (`model_override`), then non-empty `PLAN_MODEL`, then configured `stages.plan.model`. Pass `PLAN_MODEL` from the CLI into HTTP and Cursor planner and revise paths. Apply the chosen override only to the primary route that is actually called, including HTTP routes whose `entry.model` is already set in `stage_routing.py`. Fallback routes keep their own models. When HTTP routes fail, include `llm._last_attempts` error types and redacted `LLMError` text in the final raise. Do not `except LLMError: continue` without recording the underlying message. Log the same redacted attempt summary. | Req 8, 10 |
| 5 | `engine/factory_engine/stages/qa_test.py` | When the resolved QA command is empty, keep `test_status="PENDING"` (never `PASSED`) and include in the PR comment: `Set test_command in .agent-factory.yml, for example test_command: "npm test".` When dispatching `code-fix.yml`, pass `trigger_source=auto`. | Req 3, 4 |
| 6 | `.github/workflows/reusable-pr-review.yml` | Add optional `workflow_call` inputs `pr_number`, `pr_body`, `head_ref`, `base_ref` (strings, default `""`). First job step resolves metadata with `gh pr view` when `github.event.pull_request` is missing, binding values through `env:`. Resolved outputs include PR number, body, head ref, head SHA, head repository, and base ref. Target checkout uses the resolved PR head SHA on dispatched runs. Keep trusted-base fetch using resolved `BASE_REF`. Replace every `github.event.pull_request.*` and `github.head_ref` guard with resolved outputs: fork checks compare the resolved head repository; `plan/` skip uses the resolved head ref, including on `workflow_dispatch`. Replace in-process auto-fix with `gh workflow run code-fix.yml` passing `pr_number`, `comment_body` from summary file, `trigger_source=auto`. After a successful auto-fix dispatch, upload artifact `autofix-dispatched`. Add `actions: write`. Remove `continue-on-error` on that dispatch step; print failure. Keep `contents: read`. | Req 2, 4 |
| 7 | `.github/workflows/reusable-trigger-coder.yml`, `reusable-code-fix.yml` | Target checkout: `persist-credentials: false` and `token: ${{ github.token }}`. Raise trigger-coder `timeout-minutes` to `15`. Install Node 22 when needed for `npx`. After checkout, engine fetch/push uses `GH_TOKEN`. Keep `contents: write` on these coder jobs and add `actions: write` so the engine can dispatch `pr-review.yml`. Add Node setup only if the CLI coder path needs `npx`. | Req 2, 5, 6 |
| 8 | `.github/workflows/reusable-code-fix.yml`, caller `code-fix.yml` (factory dogfood + templates) | Add optional input `trigger_source` default `manual`. Pass it to `factory-engine fix-pr --trigger-source "$TRIGGER_SOURCE"`. `/fix` comments stay `manual`. Review/QA auto dispatch uses `auto` so the retry cap applies. | Req 4 |
| 9 | `.github/workflows/pr-review.yml`, `.github/workflows/qa-test.yml`, `.github/workflows/trigger-coder.yml`, `.github/workflows/code-fix.yml`, plus matching `src/lib/bootstrap-templates.ts` callers | Add `workflow_dispatch` with required `pr_number` on `pr-review.yml`. Keep `pull_request` trigger and `contents: read`. Set `run-name` to exactly `PR Tests and AI Code Review PR #<n>`, using `github.event.pull_request.number` on `pull_request` and `inputs.pr_number` on `workflow_dispatch`. Keep workflow `name:` `PR Tests and AI Code Review`. Keep the caller `plan/` skip for `pull_request` runs using `github.event.pull_request.head.ref`. Do not make the caller `plan/` skip depend on reusable-workflow outputs or on empty `github.head_ref` during `workflow_dispatch`; dispatched `plan/` heads are skipped by the reusable workflow on the resolved head ref. Add `actions: write` on the review caller job that dispatches `code-fix.yml`. Add concurrency group `pr-review-${{ github.event.pull_request.number \|\| inputs.pr_number }}`. Pass `factory_ref: <pin>` and resolved inputs into the reusable workflow. Update the QA `resolve` job: bind `github.event.workflow_run.display_title` through `env:`; parse it with `^PR Tests and AI Code Review PR #([0-9]+)$`; fall back to the `head_sha` lookup only when that pattern does not match; validate the PR is open and in the same repository; skip when the resolved PR head ref starts with `plan/`. Add `actions: read` to `resolve` and keep `contents: read` and `pull-requests: read`. List the triggering review run's artifacts with bounded pagination. If that listing fails, log the error and fail the resolve job. Skip QA when the listing finds `autofix-dispatched`. Add `actions: write` to trigger-coder and code-fix callers. Rename trigger-coder display `name:` to `Trigger Coding Agent on Approved Plan`. Update 5-minute comments to 15 minutes. Pass `factory_ref` on every generated reusable caller. | Req 2, 4, 6, 9, 12 |
| 10 | `src/lib/generate-install-script.ts`, `src/lib/install-origin.ts`, `src/app/install/route.ts` | Add `--test-command` and `--coder`. Detect test command in the cloned target: `package.json` `scripts.test`, else `pyproject.toml` (pytest), else `pom.xml` (`mvn -B test`). Fill `test_command` into `.agent-factory.yml` via a new `__AF_TEST_COMMAND__` token or post-fill append. Default code/fix block includes cursor fallback. Stage 8: `gh api repos/$REPO_FULL/actions/workflows --jq '.workflows[].path'` (or `gh workflow list --json path`) and match `.github/workflows/planner.yml`. If neither `GEMINI_API_KEY` nor `CURSOR_API_KEY` is in the environment, print that coding will not work. Bump pin to `v1.1.1`. Keep ADR-0004 non-failing key behavior. Filled callers include `actions: write` on coder jobs, the exact review `run-name`, QA `display_title` parsing, and `actions: read` on the QA `resolve` job. | Req 2, 3, 7, 11, 12 |
| 11 | `src/lib/bootstrap-templates.ts` | Same caller/template updates as step 9, including exact review `run-name`, QA `display_title` parse with the anchored pattern, `head_sha` fallback only on non-match, same-repo open-PR validation, resolved-PR `plan/` skip, `actions: read` on QA `resolve` with fail-closed artifact lookup, autofix skip, coder `actions: write`, caller `plan/` skip limited to `pull_request` runs, and reusable `plan/` skip on the resolved head ref for dispatched runs. `tier1AgentFactoryYaml` writes cursor fallback. `getTier1ReleaseTemplates` emits fill tokens including test command. `FACTORY_WORKFLOW_REF = "v1.1.1"`. `getBootstrapTemplates` callers also pass `factory_ref: v1.1.1`. | Req 2, 3, 4, 7, 9, 12 |
| 12 | `docs/guides/tier1-github-only.md`, `README.md`, `CHANGELOG.md`, `docs/guides/coder-providers-and-fallback.md` | Document test_command setup, coder keys, model precedence (`model` input, then `PLAN_MODEL`, then `stages.plan.model`), 15-minute trigger-coder budget, `factory_ref` pin, dispatched-review QA handoff via the exact `run-name`, QA `resolve` `actions: read`, and `v1.1.1`. Remove “Publish GitHub Release v1.1.0 … before promoting”. Add CHANGELOG sections for 1.0.1, 1.1.0, and 1.1.1. Update embedded YAML samples. | Req 3, 6, 10, 12 |
| 13 | Tests | Engine: `test_git_ops.py` real-repo identity and PR number return; `test_local_adapters.py` / coder tests for env isolation, pin, review dispatch on base ref, PR number from `html_url` and `pr_url`, and failed dispatch failing the coder; `test_trigger_coder.py` timeout 720 and `cli.main` real-git path; `test_llm_client.py` / new orchestrator and `stage_routing` tests for attempt errors and primary-only model override on HTTP routes with `PLAN_MODEL`; planner tests for model precedence; `test_qa_test.py` missing-command comment and `trigger_source=auto`; `test_tier1_github_only.py` guide phrases. TS: `install.test.ts`, `install-legacy.test.ts`, `bootstrap-templates.test.ts` (15 minutes, `factory_ref`, renamed workflow, `v1.1.1`, coder `actions: write`, exact `run-name` `PR Tests and AI Code Review PR #<n>`, QA parse of `display_title` with `^PR Tests and AI Code Review PR #([0-9]+)$`, `head_sha` fallback only on non-match, QA `resolve` `actions: read` with `contents: read` kept, fail-closed artifact lookup, autofix skip, caller `plan/` skip on `pull_request` only), `docs-tier2-safety.test.ts`, `tier1-docs-parity.test.ts`. Workflow assertions: dispatched review checks out resolved head SHA; fork checks use resolved head repository; reusable `plan/` skip uses resolved head ref; caller `plan/` skip does not read reusable outputs. | All reqs + AC |
| 14 | `scripts/render-tier1-release.ts` (run, do not change unless SUM list must grow) | Run `npx tsx scripts/render-tier1-release.ts`. Commit regenerated `install.sh`, `release/tier1/*` (including `qa-test.yml`, `trigger-coder.yml`, `code-fix.yml`, `pr-review.yml`), `SHA256SUMS`. | AC 14, 17, 18, 19 |

**Preserved invariants**

- Review/QA remain `contents: read`. Coder jobs keep `contents: write` because they push, and gain `actions: write` only to dispatch `pr-review.yml`. QA `resolve` gains `actions: read` only to list review-run artifacts.
- Fork PRs skip LLM review/QA secrets. `plan/` heads skip code review and QA. `/revise`, `/fix`, `/qa` still require non-Bot `OWNER`/`MEMBER`/`COLLABORATOR`.
- Protected-path and secret findings still set `needs_fix=false`. Truncated diffs and skipped scans still cannot become `APPROVED`/`PASSED`.
- QA `workflow_run` still keys off workflow name `PR Tests and AI Code Review` and `conclusion == success`.
- Review dispatch stays on the trusted base ref.
- Install still succeeds without API keys. `--ref` / `--allow-unpinned` stay deprecated and ignored.
- Existing `workflow_call` input/secret names stay; new inputs are optional with safe defaults.
- Requirement status machine, webhook HMAC, and schema are untouched.

**Negative / out-of-order cases**

- Missing git identity must not fail CLI commits.
- `GITHUB_TOKEN` PR create/push does not start `pull_request` review; dispatch must. Duplicate dispatch vs Cursor `pull_request` must not double-review.
- Dispatch of review for a fork PR still skips LLM review after metadata resolve, using the resolved head repository.
- Unknown/missing `pr_number` on dispatch fails closed with a log line; it does not review the wrong PR.
- Unresolved PR number or failed review dispatch fails the coder step.
- QA skips a dispatched review when the parsed PR is closed, missing, or not in the same repository.
- QA skips when the resolved PR head ref starts with `plan/`, including after a dispatched review whose `workflow_run.head_branch` is the base ref.
- A `display_title` that does not match `^PR Tests and AI Code Review PR #([0-9]+)$` falls back to the `head_sha` lookup. A partial or unanchored title must not be treated as a PR number.
- QA skips a review run that published `autofix-dispatched`, even if `workflow_run` succeeded.
- Artifact listing 403/404 or a truncated paginated listing fails the QA `resolve` job after logging; it does not start QA and does not skip as a missing artifact.
- Auto-fix dispatch 403/404 is logged; retry cap still counts only successful auto attempts already recorded by `code_fix.py` markers. QA auto-fix dispatches use `trigger_source=auto`.
- CLI timeout (`TimeoutExpired`) surfaces as coder fallback, not a hung 15-minute job.
- LLM `401`/`403` remain fatal; `429`/`5xx`/timeouts retry within existing bounds; raised error lists `HTTP401` / `TimeoutError`.
- Stage 8 `gh` API failure logs a note and does not fail install.
- Empty test command stays `PENDING`.
- Idempotent re-run of review on the same SHA is allowed; concurrency cancels the older in-flight run.
- Fallback LLM routes ignore the planner `model` / `PLAN_MODEL` override and keep their configured models.
- On `workflow_dispatch`, caller `pr-review.yml` does not skip or select a PR from empty `github.head_ref`. The reusable workflow applies the `plan/` skip after resolving the head ref.

## 5. Verification, Risks & Rollback

- **Verification:**
  - `cd engine && uv run ruff check . && uv run pytest -v`
  - `npx tsc --noEmit && npm run lint && npm test && npm run build`
  - `python3 -c 'import glob, yaml; [yaml.safe_load(open(f)) for f in glob.glob(".github/workflows/*.yml")]'`
  - `npx tsx scripts/render-tier1-release.ts` then `git diff --exit-code -- install.sh release/tier1`
  - Confirm `SHA256SUMS` matches on-disk assets.
  - Confirm `src/proxy.ts`, `src/db/schema.ts`, and root `.agent-factory.yml` are unchanged.
  - Confirm review and QA jobs still declare `contents: read`.
  - Confirm QA `resolve` jobs declare `actions: read`, `contents: read`, and `pull-requests: read`.
  - Confirm coder jobs and callers declare `actions: write`.
  - Confirm caller `pr-review.yml` `run-name` is exactly `PR Tests and AI Code Review PR #<n>`.

- **Risks & Mitigations:**
  - **Auth / GITHUB_TOKEN event suppression:** CLI PRs never start `pull_request` review. Mitigation: dispatch `pr-review.yml` on the trusted base ref only from CLI providers; keep Cursor on `pull_request`; fail the coder step if dispatch fails.
  - **Permissions:** Review gains `actions: write` to dispatch `code-fix.yml`. Coder jobs and callers gain `actions: write` to dispatch `pr-review.yml`. QA `resolve` gains `actions: read` to list review-run artifacts. Mitigation: review and QA still have no `contents: write`; QA `resolve` does not gain `actions: write`; coder dispatch is limited to `pr-review.yml`; keep owner/association guards on comment triggers.
  - **Secret leakage:** CLI children currently inherit tokens. Mitigation: allowlist env; redact logs; `persist-credentials: false`.
  - **QA looks up the wrong commit:** A base-ref dispatch makes `workflow_run.head_sha` the base commit. Mitigation: parse `display_title` with the anchored pattern for `PR Tests and AI Code Review PR #<n>`; validate the PR is open and in the same repository; keep the SHA lookup only when `display_title` does not match.
  - **QA races auto-fix:** Review can finish while `code-fix.yml` is still running. Mitigation: publish `autofix-dispatched`; list that artifact from QA `resolve` with `actions: read`; skip QA for that review run; fail the resolve job if listing fails; the fix push starts a new review and QA.
  - **Dispatched guards see empty event fields:** `github.head_ref` and `github.event.pull_request` are empty on `workflow_dispatch`. Mitigation: resolve head SHA, head ref, and head repository with `gh pr view` and use those outputs for checkout, fork skip, and reusable `plan/` skip. Keep the caller `plan/` skip on `pull_request` runs only.
  - **Timeouts:** 15-minute job vs 720s CLI vs `npx` install. Mitigation: pin CLI version; keep CLI timeout below job budget; Node setup is bounded by the job timeout.
  - **Backward compatibility:** Existing callers omit `factory_ref` and `workflow_dispatch`. Mitigation: reusable defaults stay `factory_ref: main` and empty PR inputs so old callers keep working; new generated callers pass the pin and dispatch inputs. QA still falls back to `head_sha` when `display_title` does not match the new run-name pattern.
  - **Retry-cap regression:** `code-fix.yml` dispatch currently forces `--trigger-source manual`. Mitigation: add `trigger_source` input defaulting to `manual` for `/fix`, `auto` for review/QA.
  - **Release pin before publish:** Installer `v1.1.1` 404s until a maintainer publishes. Mitigation: this PR does not publish; docs say the release must exist before promoting the installer. Same fail-closed missing-asset behavior as today.
  - **Schema/migration:** none.

- **Rollback:** Revert the merge commit on `main`. No database migration. Target repos already installed at `v1.1.0` keep working until they reinstall. Do not move tags as part of rollback.

## Traceability

| Requirement / constraint | Steps | Tests / AC |
| --- | --- | --- |
| 1 Git author | 1, 13 | AC 1, 2 |
| 2 Review triggering | 1, 2, 3, 6, 7, 9, 10, 11, 13, 14 | AC 3, 4, 17, 18 |
| 3 Default test command | 5, 10, 11, 12, 13 | AC 5 |
| 4 Review auto-fix | 5, 6, 8, 9, 11, 13, 14 | AC 6, 19 |
| 5 Secret isolation | 1, 2, 7, 13 | AC 7 |
| 6 CLI version and time budget | 2, 3, 7, 9, 12, 13 | AC 8 |
| 7 Non-Gemini installs | 10, 11, 12, 13 | AC 9 |
| 8 Visible LLM errors | 4, 13 | AC 10 |
| 9 Engine pinning | 9, 11, 13 | AC 11 |
| 10 Model override | 4, 12, 13 | AC 12 |
| 11 Installer workflow check | 10, 13 | AC 13 |
| 12 Docs / pin / changelog | 10, 11, 12, 14 | AC 14 |
| Guardrails: workflow edits allowed; keep guards; no contents:write on review/QA; no proxy/schema/root config; no release/tags; regenerate assets | 6–14 | AC 6, 15, 16, 18, 19 |
| AC: regression per item; cli.py real git; ruff/pytest/npm/tsc/lint/build; SHA256SUMS | 13, 14 | AC 1–15, 17–19 |

```json plan-manifest
{
  "tasks": [
    {
      "id": "task-tier1-gemini-e2e",
      "title": "Make Tier 1 Gemini install complete code, review, and QA",
      "type": "general",
      "description": "Fix CLI git identity, dispatch review after GITHUB_TOKEN PRs on the trusted base ref, set pr-review run-name to PR Tests and AI Code Review PR #<n>, resolve QA from workflow_run.display_title with an anchored pattern, grant QA resolve actions:read and fail closed on artifact lookup errors, keep caller plan/ skip on pull_request and reusable plan/ skip on resolved head ref for dispatch, grant coder actions:write, detect test commands, dispatch code-fix from review and QA with trigger_source=auto, skip QA after autofix dispatch, isolate CLI secrets, pin gemini-cli, raise trigger-coder budget, add cursor fallback, surface LLM errors, pass factory_ref, apply planner model override to the primary HTTP and Cursor routes, fix Stage 8 workflow path check, and update docs/changelog/pin to v1.1.1.",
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
        "GITHUB_TOKEN feature PRs dispatch pr-review.yml on the base ref; Cursor PRs are not reviewed twice; failed dispatch fails the coder; caller plan/ skip stays on pull_request runs and reusable plan/ skip uses the resolved head ref on dispatch.",
        "QA parses workflow_run.display_title with ^PR Tests and AI Code Review PR #([0-9]+)$ and falls back to head_sha only when that pattern does not match; the PR must be open and in the same repository.",
        "Installer detects or accepts a real test command and never writes a fake pass.",
        "Review auto-fix dispatches code-fix.yml with contents: read and a retry cap; QA resolve has actions: read, fails closed if artifact lookup fails, skips that review run, and passes trigger_source=auto.",
        "CLI subprocesses do not inherit GH_TOKEN or unrelated secrets; coder jobs grant actions: write.",
        "factory_ref matches the installer pin; primary-route model override uses workflow model, then PLAN_MODEL, then stages.plan.model.",
        "engine ruff/pytest and npm test/tsc/lint/build pass; regenerated SHA256SUMS matches."
      ]
    }
  ]
}
```
