---
plan_id: 20261204-100135-os-02-coder-fallback-template-sync
status: draft
created_at: 2026-12-04T10:01:35Z
---

> **Human Review Required:** This plan is a draft. Review the scope, acceptance criteria, and implementation steps, then approve or request another `/revise` before coding starts.

# Plan: Coder fallback template sync & Gemini CLI timeout precedence

Slug: `os-02-coder-fallback-template-sync` · Single Wave-1 task (`depends_on: []`)

## 1. Clarifying Questions and Assumptions

### Clarifying Questions
- **The end-to-end fix needs protected reusable workflows, so should those changes go in a separate follow-up PR?** The bootstrapped caller templates already pass `secrets: inherit`, and that already satisfies the "forward `GEMINI_API_KEY` … (or use `secrets: inherit`)" deliverable. The remaining blockers are in protected files:
  - `.github/workflows/reusable-trigger-coder.yml` and `reusable-code-fix.yml` declare only `CURSOR_API_KEY` and `ORCHESTRATOR_CALLBACK_SECRET` under `workflow_call.secrets`.
  - Their engine step `env:` maps only `CURSOR_API_KEY`. It never maps `GEMINI_API_KEY` or `GEMINI_CLI_TIMEOUT_SEC`.
  - They set `timeout-minutes: 5` and `timeout-minutes: 10`.

  This PR may not touch `.github/workflows/**`, so the Gemini CLI fallback will **still** run without `GEMINI_API_KEY` on GitHub runners after this PR merges. *(Recommended default: keep this PR within the stated constraints, and file a separate human-reviewed follow-up PR against `reusable-trigger-coder.yml` and `reusable-code-fix.yml`. That PR would add an optional `GEMINI_API_KEY` secret, map `GEMINI_API_KEY` plus `GEMINI_CLI_TIMEOUT_SEC: ${{ vars.GEMINI_CLI_TIMEOUT_SEC }}` into the engine step `env:`, and raise `timeout-minutes` to `15`.)*
- **How should the "15-minute job timeout" deliverable be handled in the caller templates?** GitHub rejects `timeout-minutes` on a job that calls a reusable workflow via `uses:`. Only `name`, `uses`, `with`, `secrets`, `strategy`, `needs`, `if`, `permissions` and `concurrency` are allowed there. *(Recommended default: add a leading YAML comment block to the bootstrapped `trigger-coder.yml` and `code-fix.yml` templates. It documents the 15-minute job budget, the `GEMINI_CLI_TIMEOUT_SEC` repository variable (≤ `600`), and the required repo secrets. Do **not** emit an invalid `timeout-minutes` key on the `uses:` job.)*
- **Should an explicit `GEMINI_CLI_TIMEOUT_SEC` be capped?** *(Recommended default: no cap. Honor any positive integer exactly, as the requirement says, and log the resolved value and its source (`env` / `stage` / `default`) at INFO. Operators are responsible for keeping it below the job's `timeout-minutes`.)*
- **What should happen when `GEMINI_CLI_TIMEOUT_SEC` is set but invalid (`"abc"`, `"0"`, `"-5"`)?** *(Recommended default: treat it as unset. Keep the existing single INFO log line, then fall through to the stage default (`240` / `540`), and use the `600` module default only when there is no stage default. It does **not** jump straight to `600`, which would overrun the current 5-minute trigger-coder job.)*

### Assumptions
- **Path correction:** The requirement names `src/lib/github/bootstrap-templates.ts` and its `.test.ts`, but the existing files are `src/lib/bootstrap-templates.ts` and `src/lib/bootstrap-templates.test.ts`. `npm test` runs `tsx --test src/lib/*.test.ts`, which is not recursive. All edits target the existing paths, and no `src/lib/github/` directory is created.
- The current template constants in `src/lib/bootstrap-templates.ts` stay as they are: `PLANNER_YML`, `PLANNER_REVISE_YML`, `CODE_FIX_YML`, `TRIGGER_CODER_YML`, `prReviewYml`, `CI_YML`, `ciMainYml` and `agentFactoryYaml`. The exported `getBootstrapTemplates(preset)` and `BootstrapPreset` keep their signatures, and the file-count assertions stay unchanged (python-local: 10, generic-local: 7).
- `secrets: inherit` is the forwarding mechanism. Explicit `secrets: { GEMINI_API_KEY: … }` maps are **not** used, because:
  - `inherit` cannot be combined with explicit secret maps.
  - An explicit map would fail against reusable workflows that don't declare `GEMINI_API_KEY`.
  - `inherit` already forwards `CURSOR_API_KEY`, `GEMINI_API_KEY` and `ORCHESTRATOR_CALLBACK_SECRET`.
- `reusable-planner.yml` and `reusable-planner-revise.yml` already declare `GEMINI_API_KEY`, `NVIDIA_API_KEY`, `GROQ_API_KEY`, `OPENAI_API_KEY` and `CURSOR_API_KEY`, and map them into `env:`. With `secrets: inherit`, the planner templates therefore already forward `CURSOR_API_KEY`. This PR locks that in with tests.
- The precedence change lives in `engine/factory_engine/coders/gemini_cli.py` (`_resolve_dispatch_timeout`). `trigger_coder.py` and `code_fix.py` keep passing `gemini_cli_timeout_sec` in `task_context`, extracted into named module constants with the same values (`240`, `540`), so existing callers and tests don't change.
- `_get_timeout()` keeps its current public behavior: env value, or `600.0` when unset, invalid or non-positive. The four existing `test_get_timeout_*` tests stay unchanged.
- Engine tests stay offline and use `monkeypatch.setenv` / `delenv`, `unittest.mock.patch` on `shutil.which` and `subprocess.run`, and the existing `default_task_context` fixture in `engine/tests/conftest.py`.

## 2. Scope and Non-Goals

**In Scope:**
- `engine/factory_engine/coders/gemini_cli.py`: change the timeout precedence to explicit valid `GEMINI_CLI_TIMEOUT_SEC` env, then `task_context["gemini_cli_timeout_sec"]` (stage default), then `_DEFAULT_TIMEOUT_SEC` (`600`). Log the resolved value with its source.
- `engine/factory_engine/stages/trigger_coder.py` and `engine/factory_engine/stages/code_fix.py`: replace the literals `240` / `540` with named module constants, and document that `GEMINI_CLI_TIMEOUT_SEC` overrides them.
- `src/lib/bootstrap-templates.ts`: add documentation comment headers to the `TRIGGER_CODER_YML`, `CODE_FIX_YML`, `PLANNER_YML` and `PLANNER_REVISE_YML` templates. The headers list the required repo secrets (`CURSOR_API_KEY`, `GEMINI_API_KEY`) forwarded via `secrets: inherit`, plus the 15-minute budget and `GEMINI_CLI_TIMEOUT_SEC` guidance for the coder and fix templates. `secrets: inherit` stays on every reusable-calling job.
- Tests:
  - `engine/tests/test_coder_router.py`: timeout precedence.
  - `engine/tests/test_trigger_coder.py`: the stage default is still passed.
  - `engine/tests/test_code_fix.py`: the stage default is still passed.
  - `src/lib/bootstrap-templates.test.ts`: secret forwarding and timeout docs per template.

**Non-Goals:**
- Any edit to `.github/workflows/**`, including `reusable-trigger-coder.yml` and `reusable-code-fix.yml` (secret declarations, env mapping, `timeout-minutes`, `contents: write`). That belongs in the follow-up PR from Clarifying Question 1.
- `src/db/schema.ts`, `src/proxy.ts`, root `.agent-factory.yml`, and any webhook, callback or status-machine code.
- Adding `timeout-minutes` keys to `uses:` caller jobs, which would be invalid YAML for GitHub Actions.
- Changing Cursor `timeout_sec` (HTTP launch timeout, default `60.0`), `CoderRouter` ordering, or fallback semantics.
- New `.agent-factory.yml` config keys for the Gemini timeout.

## 3. Acceptance Criteria

1. **Env overrides the trigger-coder stage default.** Given `GEMINI_CLI_TIMEOUT_SEC=600` and `task_context["gemini_cli_timeout_sec"]=240`, when `GeminiCliCoder.dispatch` runs, `subprocess.run` for the CLI receives `timeout=600.0`.
2. **Env overrides the code-fix stage default.** Given `GEMINI_CLI_TIMEOUT_SEC=600` and `task_context["gemini_cli_timeout_sec"]=540`, `_resolve_dispatch_timeout(...)` returns `600.0`.
3. **Unset env uses the stage default.** Given `GEMINI_CLI_TIMEOUT_SEC` is unset, `_resolve_dispatch_timeout({"gemini_cli_timeout_sec": 240})` returns `240.0`, and with `540` it returns `540.0`.
4. **Invalid env is treated as unset.** Given `GEMINI_CLI_TIMEOUT_SEC` is `"abc"`, `"0"` or `"-5"`, `_resolve_dispatch_timeout({"gemini_cli_timeout_sec": 240})` returns `240.0`.
5. **No env and no stage default uses `600`.** Given no env and no (or an invalid) `gemini_cli_timeout_sec` in context, `_resolve_dispatch_timeout({})` returns `600.0`. The existing `_get_timeout()` tests (`300`, `600`, invalid, non-positive) pass unchanged.
6. **Stage defaults are still passed.** `run_trigger_coder` passes `gemini_cli_timeout_sec == 240` to the router, so the existing assertion at `test_run_trigger_coder_passes_protected_paths_to_router` still holds. `run_code_fix` passes `gemini_cli_timeout_sec == 540` to the router (new assertion).
7. **Dispatch log contains no secrets.** The dispatch log line includes the timeout value and its source (`env` / `stage` / `default`). With `GEMINI_API_KEY`, `CURSOR_API_KEY` and `GITHUB_TOKEN` set to sentinel values, no captured log record contains any of those sentinels.
8. **Templates forward secrets via `secrets: inherit`.** For both presets, the bootstrapped `trigger-coder.yml`, `code-fix.yml`, `planner.yml` and `planner-revise.yml` each contain `secrets: inherit`. None of them contains an explicit `secrets:` mapping that would block inheritance. Each one names `GEMINI_API_KEY` and `CURSOR_API_KEY` in its header comment.
9. **Coder and fix templates document the timeout budget.** The bootstrapped `trigger-coder.yml` and `code-fix.yml` mention `GEMINI_CLI_TIMEOUT_SEC` and a 15-minute job budget in comments. Neither contains a `timeout-minutes:` key, because it is invalid on `uses:` jobs.
10. **Existing template guarantees hold.** Template file counts and keys are unchanged (python-local: 10, generic-local: 7), and every existing assertion in `src/lib/bootstrap-templates.test.ts` still passes.
11. **Protected paths are untouched.** No changes to `.github/workflows/**`, `src/db/schema.ts`, `src/proxy.ts`, or root `.agent-factory.yml`.
12. **All checks pass.** `cd engine && uv run ruff check . && uv run pytest -v` and `npm run lint && npx tsc --noEmit && npm run build && npm test` pass with zero errors.

## 4. Proposed Implementation Steps

| # | File | Change | Traces to |
|---|---|---|---|
| 1 | `engine/factory_engine/coders/gemini_cli.py` | Add the private helper `_read_env_timeout() -> float \| None`. It returns a positive float parsed from `GEMINI_CLI_TIMEOUT_SEC`, or `None` when the variable is unset, empty, non-integer or non-positive, logging the same INFO messages as today. Refactor `_get_timeout()` to `return _read_env_timeout() or _DEFAULT_TIMEOUT_SEC` so its behavior is identical. | AC 1–5 |
| 2 | `engine/factory_engine/coders/gemini_cli.py` | Rewrite `_resolve_dispatch_timeout(task_context) -> tuple[float, str]`, or keep it returning `float` and add a sibling `_resolve_dispatch_timeout_with_source`. It returns the first match in this order: (a) the `_read_env_timeout()` value with source `"env"`; (b) a valid positive `task_context["gemini_cli_timeout_sec"]` with source `"stage"`; (c) `_DEFAULT_TIMEOUT_SEC` with source `"default"`. Update the module docstring to describe this order. In `dispatch`, extend the existing log line to `gemini_cli dispatch: cli=%s timeout_sec=%.0f source=%s`. Never log env values other than the timeout. | AC 1–5, 7 |
| 3 | `engine/factory_engine/stages/trigger_coder.py` | Add the module constant `GEMINI_CLI_TRIGGER_TIMEOUT_SEC = 240`, with a comment that the stage default fits the reusable 5-minute job and that a valid `GEMINI_CLI_TIMEOUT_SEC` env overrides it. Use it in `_dispatch_coder`'s `task_context` in place of the literal. No other behavior change. | AC 6 |
| 4 | `engine/factory_engine/stages/code_fix.py` | Add `GEMINI_CLI_FIX_TIMEOUT_SEC = 540`, with a comment on the reusable 10-minute job and the env override. Use it in `run_code_fix`'s `task_context`. | AC 6 |
| 5 | `src/lib/bootstrap-templates.ts` | Prepend a `#` comment header to `TRIGGER_CODER_YML` and `CODE_FIX_YML`, placed before `name:`, with three points. **(1)** Required repo secrets `CURSOR_API_KEY` (primary coder) and `GEMINI_API_KEY` ($0 Gemini CLI fallback) are forwarded via `secrets: inherit`. **(2)** The coder and fix jobs are budgeted for up to 15 minutes, enforced by the called reusable workflow, because `timeout-minutes` can't be set on a `uses:` job. **(3)** Set the repository variable `GEMINI_CLI_TIMEOUT_SEC` (≤ `600`) to extend the Gemini CLI subprocess timeout. Prepend a shorter header to `PLANNER_YML` and `PLANNER_REVISE_YML` naming `GEMINI_API_KEY` and `CURSOR_API_KEY` (plus the optional `NVIDIA_API_KEY`, `GROQ_API_KEY`, `OPENAI_API_KEY`) as forwarded via `secrets: inherit`. Keep `${FACTORY_REF}` and `\${{ … }}` escaping intact, change no job/`with:`/`permissions:` blocks, and leave `getBootstrapTemplates` keys untouched. | AC 8–10 |
| 6 | `engine/tests/test_coder_router.py` | Import `_resolve_dispatch_timeout` and add tests. **(a)** `test_dispatch_timeout_env_overrides_trigger_stage_default`: env `600` with ctx `240` gives `600.0` and source `env`. **(b)** `test_dispatch_timeout_env_overrides_fix_stage_default`: env `600` with ctx `540` gives `600.0`. **(c)** `test_dispatch_timeout_stage_default_when_env_unset`: values `240` and `540` pass through. **(d)** `test_dispatch_timeout_invalid_env_falls_back_to_stage`: parametrized over `"abc"`, `"0"`, `"-5"`. **(e)** `test_dispatch_timeout_default_without_env_or_stage`: returns `600.0`. **(f)** `test_gemini_cli_dispatch_passes_env_timeout_to_subprocess`: patch `shutil.which` and `subprocess.run` (capturing the `timeout` kwarg on the CLI call) and `GeminiCliCoder._git`, use the `default_task_context` fixture with `gemini_cli_timeout_sec=240` and env `600`, and assert the CLI call received `timeout=600.0`. **(g)** `test_gemini_cli_dispatch_log_omits_secrets`: set sentinel `GEMINI_API_KEY` and `CURSOR_API_KEY` env values and a sentinel `github_token` in context, then assert no `caplog` record contains them. Keep the existing `test_get_timeout_*` tests as they are. | AC 1–5, 7 |
| 7 | `engine/tests/test_trigger_coder.py` | Keep the existing `seen["gemini_cli_timeout_sec"] == 240` assertion and also assert it equals `GEMINI_CLI_TRIGGER_TIMEOUT_SEC`. Add a test that, with `GEMINI_CLI_TIMEOUT_SEC=600` set via `monkeypatch`, `run_trigger_coder` still passes the stage default `240` in `task_context`, because precedence is resolved inside the provider and not in the stage. | AC 6 |
| 8 | `engine/tests/test_code_fix.py` | In the existing router-stub style (see `test_code_fix_falls_back_to_gemini_on_cursor_400`), capture `task_context` and assert `gemini_cli_timeout_sec == GEMINI_CLI_FIX_TIMEOUT_SEC == 540`. | AC 6 |
| 9 | `src/lib/bootstrap-templates.test.ts` | Add `test("coder, fix, and planner templates forward LLM secrets via inherit", …)`. For both presets and each of the four workflow paths, assert the content includes `secrets: inherit`, includes `GEMINI_API_KEY` and `CURSOR_API_KEY`, and doesn't match `/^\s+secrets:\s*\n\s+\w+:/m` (no explicit secret map). Add `test("coder and fix templates document 15-minute budget and GEMINI_CLI_TIMEOUT_SEC", …)` that asserts `trigger-coder.yml` and `code-fix.yml` include `GEMINI_CLI_TIMEOUT_SEC` and `15` minutes, and don't include `timeout-minutes:`. Keep every existing assertion unchanged. | AC 8–10 |

**Protected paths (must not be modified):** `.github/workflows/**`, `src/db/schema.ts`, `src/proxy.ts`, and root `.agent-factory.yml`. Strings inside `src/lib/bootstrap-templates.ts` that render `.github/workflows/*.yml` for target repos are **not** edits to this repo's protected workflows.

### Preserved Invariants
- `getBootstrapTemplates` returns the same keys, in the same order, with the same `uses:`, `with:`, `permissions:` and `if:` content. Only leading comment lines are added.
- `_get_timeout()` keeps its current outputs for all existing inputs.
- `trigger_coder` and `code_fix` `task_context` keys and values are unchanged (`gemini_cli_timeout_sec`: `240` / `540`). Callback payloads, `CoderRouter` fallback order, Cursor `timeout_sec`, and fail-fast behavior on `401`/`403` are untouched.
- No credential is ever logged: `github_token`, `GIT_CONFIG_*`, `GEMINI_API_KEY`, `CURSOR_API_KEY`, `GITHUB_TOKEN`.

### Negative / Edge Cases
- If the env value is invalid or non-positive, fall back to the stage default, then to `600`.
- If the context value is invalid (for example `"x"` or `None`), fall back to `600` when the env is unset.
- If the env is set but the Gemini CLI is missing, `_resolve_cli_cmd` still raises `RuntimeError("Gemini CLI not available")`. This is unchanged and is raised before any timeout is used.
- If the env is larger than the reusable job's `timeout-minutes`, GitHub kills the job. This is documented in the template header and the Risks section, with no code clamp.
- If a target repo is already bootstrapped, the templates are not re-written. The header comments affect only new bootstraps.

## 5. Verification, Risks & Rollback

**Verification:**

```bash
cd engine && uv run ruff check . && uv run pytest -v
cd .. && npm run lint && npx tsc --noEmit && npm run build && npm test
git diff --name-only origin/main | grep -E '^(\.github/workflows/|src/db/schema\.ts|src/proxy\.ts|\.agent-factory\.yml)$' && exit 1 || true
```

**Risks & Mitigations:**
- **[High] The goal is only partly achievable within the protected-path constraint.**
  - **Risk:** The reusable trigger-coder and code-fix workflows don't map `GEMINI_API_KEY` or `GEMINI_CLI_TIMEOUT_SEC` into the engine step env, and keep `timeout-minutes: 5` / `10`. Until a follow-up PR changes them, the Gemini CLI fallback on GitHub runners has no API key, and an env override can't reach the engine. Their job permission `contents: read` will also block the fallback's `git push`.
  - **Mitigation:** Clarifying Question 1 asks for a separate human-reviewed PR against the protected reusable workflows. Engine precedence and template docs land first, and they're safe because stage defaults still fit the current 5-minute and 10-minute jobs.
- **Timeout overrun:** An operator could set `GEMINI_CLI_TIMEOUT_SEC=600` while `reusable-trigger-coder.yml` still has `timeout-minutes: 5`, and GitHub would kill the job mid-run without a FAILED callback. Mitigations: the template header states the `≤ 600` and 15-minute budget, the resolved value and source are logged, and the env var can't reach the engine until the follow-up PR maps it alongside the 15-minute limit.
- **Secret leakage:** Only the timeout value and source are logged. A sentinel-based test (AC 7) asserts that no credential appears in the logs. No secret is interpolated into templates (only the names `GEMINI_API_KEY` and `CURSOR_API_KEY` in comments).
- **Backward compatibility:** There are no schema, API or callback changes. Existing `workflow_call` inputs and secrets are untouched. Existing tests stay green unchanged.
- **Auth/authz:** There are no route, proxy or permission changes, and `permissions:` blocks in the templates are unchanged.

**Rollback:** Revert the PR commit. The engine is sparse-checked-out from `main` at run time, so a revert restores the stage-default-first precedence on the next workflow run without redeploying target repos. The template change only adds comments, and already-bootstrapped repos are unaffected. Nothing needs a database or Vercel config rollback; the Vercel redeploy happens automatically on revert.
