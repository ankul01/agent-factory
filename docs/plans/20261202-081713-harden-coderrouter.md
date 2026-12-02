---
plan_id: 20261202-081713-harden-coderrouter
status: draft
created_at: 2026-12-02T08:17:13Z
revised_at: "2026-12-02T08:24:58Z"
model: openai/gpt-oss-120b
route_name: groq-oss
workflow_run_url: https://github.com/ankul01/agent-factory/actions/runs/46839866279
requirement: "Harden the existing pluggable `CoderRouter` and `GeminiCliCoder` implementation (in `engine/factory_engine/coders/`) so it works reliably in live GitHub Actions runners, supports `/fix` PR loops, and runs out of the box for $0 open-source users without a Cursor API key.\n\nIncremental Scope & Deliverables (strictly inside `engine/`):\n1. CI-Safe Gemini CLI Resolution & Configurable Timeout (`engine/factory_engine/coders/gemini_cli.py`):\n   - When resolving the CLI binary at dispatch time: use `gemini` if `shutil.which(\"gemini\")` succeeds; otherwise fall back to `[\"npx\", \"--yes\", \"@google/gemini-cli\"]` if `shutil.which(\"npx\")` succeeds (failing with a clear error only if neither is available).\n   - Increase the default subprocess timeout from `120s` to `600s`, configurable via `GEMINI_CLI_TIMEOUT_SEC` (falling back to `600` if unset or invalid).\n   - Before committing changes in `GeminiCliCoder`, check modified/untracked files against the repository's `protected_paths` (from `.agent-factory.yml` / task context) and abort cleanly without committing or pushing if any protected path was touched.\n   - Support both feature-task mode (create feature branch, commit, push, open PR) and PR-fix mode (checkout existing PR head branch, commit fixes, push to the existing PR branch without opening a new PR).\n\n2. $0 Open-Source Mode & Auth Error Handling (`engine/factory_engine/coders/router.py` & `cursor.py`):\n   - If `CURSOR_API_KEY` is unset or empty, skip `CursorCloudCoder` cleanly in `CoderRouter` and route directly to `GeminiCliCoder` (logging that Cursor was skipped because no API key is configured).\n   - Ensure HTTP `401` and `403` errors from Cursor are treated as non-fallback auth errors (fail fast) rather than silently falling back, while keeping HTTP `400` (concurrency/quota limits), `429`, `5xx`, and timeouts fallback-eligible.\n\n3. Wire `/fix` Stage to `CoderRouter` (`engine/factory_engine/stages/code_fix.py`):\n   - Route `code_fix.py` through `CoderRouter` instead of calling Cursor directly, so `/fix` comments automatically fall back to `GeminiCliCoder` when Cursor hits concurrency limits.\n   - Include the active provider name (and fallback note if applicable, e.g., `Provider: gemini_cli (fallback from cursor)`) in the PR comment and stage logs.\n\n4. Unit Tests (`engine/tests/test_coder_router.py` and `engine/tests/test_code_fix.py`):\n   - Add tests covering:\n     - `shutil.which(\"gemini\") is None` falling back cleanly to `[\"npx\", \"--yes\", \"@google/gemini-cli\"]`.\n     - `GEMINI_CLI_TIMEOUT_SEC` override and `600s` default.\n     - Protected‑path violation aborting before commit/push.\n     - Missing `CURSOR_API_KEY` skipping Cursor and invoking `GeminiCliCoder` directly.\n     - Cursor `401`/`403` failing fast without fallback.\n     - `code_fix.py` falling back to `GeminiCliCoder` in PR‑fix mode (pushing to the existing PR branch) on Cursor HTTP `400`.\n   - Verify `cd engine && uv run ruff check . && uv run pytest -v` passes with zero warnings or errors.\n\nHard Constraints:\n- Do NOT modify `.github/workflows/**`, `.agent-factory.yml`, `src/proxy.ts`, or `src/db/schema.ts`.\n- Keep all changes strictly inside `engine/`.\n- Never log or expose `GEMINI_API_KEY`, `CURSOR_API_KEY`, or `GITHUB_TOKEN` in stdout, exceptions, or PR comments."
---

# Draft Plan: 20261202-081713-harden-coderrouter

> **Human Review Required:** Merging this Pull Request to the default branch marks this exact file and commit SHA as approved for implementation.

## 1. Clarifying Questions and Assumptions  

### Clarifying Questions  
- None

### Assumptions  
- The codebase already defines a **CoderProvider** contract with a method `dispatch(task_context: dict) -> CoderResult`. All coders (`GeminiCliCoder`, `CursorCloudCoder`, etc.) implement this interface.  
- `task_context` is a plain dictionary passed around by the engine. It contains:  
  - `protected_paths`: a list of glob patterns (POSIX style) defining files that must never be modified by a coder. The engine already ships a helper `matches_protected_path(path: str, patterns: List[str]) -> bool` that uses `fnmatch` for glob‑aware matching.  
  - `mode`: either `"feature"` (default) or `"fix"`. In `"fix"` mode an additional key `pr_head_ref` is present with the name of the PR’s head branch.  
- Existing git utilities are available under `engine/factory_engine/git_utils.py` (e.g., `run_git(args: List[str]) -> str`). They will be used directly; no new wrappers are introduced.  
- Logging throughout the engine uses the standard library `logging` module. All new logs are at `INFO` (normal flow) or `WARNING` (protected‑path violation). No secret values are ever interpolated into log messages.  
- The Cursor client raises `httpx.HTTPStatusError` for HTTP errors, exposing the status code via `exc.response.status_code`.  
- The `/fix` stage already builds a PR comment string via `format_pr_comment(body: str) -> str`. We will prepend the provider line to the body **before** calling this helper.  
- Existing exception hierarchy includes `CoderError` (base for coder‑related failures). We will raise `CoderError` when a protected‑path violation occurs, which the engine treats as a non‑fallback, abort‑the‑operation error.  

## 2. Scope and Non‑Goals  

- **In Scope**  
  1. Extend `GeminiCliCoder` to resolve the CLI binary, honor a configurable timeout, enforce protected‑path checks with glob matching, and handle both `"feature"` and `"fix"` modes using the existing `task_context` contract.  
  2. Update `CoderRouter` to:  
     - Skip `CursorCloudCoder` when `CURSOR_API_KEY` is missing.  
     - Treat HTTP 401/403 from Cursor as fatal (re‑raise) while allowing fallback for 400, 429, 5xx, and timeouts.  
     - Record the name of the provider actually used and whether a fallback occurred (`last_used_provider`, `fallback_occurred`).  
  3. Wire the `/fix` stage (`code_fix.py`) to use the router via the `dispatch` contract, and prepend the provider line (`Provider: <name>` or `Provider: <name> (fallback from cursor)`) to the PR comment.  
  4. Consolidate all new unit tests into **two** files (`engine/tests/test_coder_router.py` and `engine/tests/test_code_fix.py`).  
  5. Ensure the full test suite (`ruff` + `pytest`) runs cleanly with zero warnings/errors.  

- **Non‑Goals**  
  - Modifying any CI workflow files, GitHub Action secrets, or repository‑level configuration files.  
  - Adding new provider implementations beyond Gemini CLI and Cursor.  
  - Introducing new public interfaces or helper modules beyond what already exists.  
  - Collecting runtime metrics or exposing additional monitoring hooks.  

## 3. Acceptance Criteria  

1. **CLI Resolution**  
   - When `shutil.which("gemini")` returns `None` and `shutil.which("npx")` returns a valid executable, `GeminiCliCoder` uses the command `["npx", "--yes", "@google/gemini-cli"]`.  
   - If neither binary is available, `GeminiCliCoder.dispatch` raises `RuntimeError` with the message “Gemini CLI not available”.  

2. **Configurable Timeout**  
   - `GEMINI_CLI_TIMEOUT_SEC` set to a numeric string (e.g., `"300"`) results in that timeout being passed to `subprocess.run`.  
   - Unset, empty, or non‑numeric values cause the timeout to default to `600` seconds.  

3. **Protected‑Path Guard**  
   - Using the existing `matches_protected_path` helper, any modified or untracked file matching a pattern in `protected_paths` causes `GeminiCliCoder.dispatch` to raise `CoderError` with a clear message, aborting the commit/push flow.  

4. **Feature vs. Fix Mode**  
   - In `"feature"` mode, after a successful commit the coder creates a new branch, pushes, and triggers the existing PR‑creation helper.  
   - In `"fix"` mode, the coder checks out `task_context["pr_head_ref"]`, commits, pushes, **does not** attempt to open a new PR, and returns the result.  

5. **Cursor API Key Absence**  
   - When `CURSOR_API_KEY` is missing or empty, `CoderRouter.dispatch` logs “Cursor skipped – no API key” and immediately delegates to `GeminiCliCoder`.  

6. **Cursor Auth Errors**  
   - `httpx.HTTPStatusError` with status `401` or `403` propagates unchanged (the router does **not** fall back).  
   - Errors with status `400`, `429`, any `5xx`, or timeouts trigger a fallback to `GeminiCliCoder`, and `CoderRouter` records `fallback_occurred = True`.  

7. **/fix Stage Integration**  
   - The `/fix` stage obtains the provider name from the router (`router.last_used_provider`) and prepends a line `Provider: <name>` (or `Provider: <name> (fallback from cursor)`) to the PR comment body before calling `format_pr_comment`.  
   - The same provider line is emitted to the stage logs at `INFO` level.  

8. **Test Suite**  
   - All new tests reside in `engine/tests/test_coder_router.py` and `engine/tests/test_code_fix.py`.  
   - Running `cd engine && uv run ruff check . && uv run pytest -v` yields **0 warnings/errors** and all tests pass.  

## 4. Proposed Implementation Steps  

1. **`engine/factory_engine/coders/gemini_cli.py`**  
   - Add `_resolve_cli_cmd()` that checks `shutil.which("gemini")` then `shutil.which("npx")`; raise `RuntimeError` if neither is found.  
   - Add `_get_timeout()` that reads `GEMINI_CLI_TIMEOUT_SEC` via `os.getenv`, attempts `int()`, falls back to `600` with an `INFO` log if invalid.  
   - Modify `dispatch(task_context: dict)` to:  
     a. Resolve CLI command and timeout using the helpers.  
     b. Call the existing git status helper to collect changed files.  
     c. Use the existing `matches_protected_path` function with `task_context["protected_paths"]` to detect violations; on match, log a `WARNING` and raise `CoderError`.  
     d. Branch handling based on `task_context.get("mode", "feature")`:  
        - `"feature"` → create a new branch (e.g., `git checkout -b <generated>`) and invoke the PR‑creation helper after push.  
        - `"fix"` → checkout `task_context["pr_head_ref"]`, commit, push, and **skip** PR creation.  
   - Ensure no secret values are logged; only the selected CLI command and timeout are mentioned.  

2. **`engine/factory_engine/coders/router.py`**  
   - At initialization, read `CURSOR_API_KEY = os.getenv("CURSOR_API_KEY")`. Build provider list: always include `GeminiCliCoder`; include `CursorCloudCoder` only if the env var is truthy, logging the skip case at `INFO`.  
   - Implement the routing loop using the existing `dispatch` contract: iterate providers, call `provider.dispatch(task_context)`.  
   - On catching `httpx.HTTPStatusError`, inspect `exc.response.status_code`:  
     - If `status in (401, 403)`, log `ERROR` and re‑raise (no fallback).  
     - Otherwise, log the fallback reason, set `self.last_used_provider = provider_name`, `self.fallback_occurred = True`, and continue to the next provider.  
   - After a successful provider call, set `self.last_used_provider = provider_name` and `self.fallback_occurred = False` (if no fallback occurred).  

3. **`engine/factory_engine/coders/cursor.py`** (if needed)  
   - Ensure the client does not swallow `httpx.HTTPStatusError`; simply re‑raise so the router can inspect it.  

4. **`engine/factory_engine/stages/code_fix.py`**  
   - Replace the direct `CursorCloudCoder` invocation with `router = CoderRouter()` followed by `result = router.dispatch(task_context)`.  
   - After dispatch, construct the provider line:  
     ```python
     provider_line = f"Provider: {router.last_used_provider}"
     if router.fallback_occurred:
         provider_line += " (fallback from cursor)"
     ```  
   - Prepend this line to the existing comment body **before** calling `format_pr_comment`.  
   - Log the same `provider_line` at `INFO`.  

5. **Unit Tests (`engine/tests/`)**  

   - **`test_coder_router.py`**  
     - Mock `os.getenv` to test both presence and absence of `CURSOR_API_KEY`.  
     - Mock the Cursor client to raise `httpx.HTTPStatusError` with status codes 401, 403, 400, 429, 500 and verify routing/fallback behavior and `last_used_provider`/`fallback_occurred` flags.  
     - Verify that when the API key is missing only `GeminiCliCoder` is present.  

   - **`test_code_fix.py`**  
     - Mock `shutil.which` to force the fallback CLI command and assert the command list used.  
     - Mock `os.getenv("GEMINI_CLI_TIMEOUT_SEC")` for valid, missing, and invalid values; assert the timeout passed to `subprocess.run`.  
     - Use the existing `matches_protected_path` helper (or mock it) to simulate a protected‑path match; ensure `GeminiCliCoder.dispatch` raises `CoderError` and no git commands are executed.  
     - Simulate `"fix"` mode by providing `task_context["mode"] = "fix"` and `pr_head_ref`; assert that the git helper is called with a checkout to the provided ref and that no PR‑creation helper is invoked.  
     - Verify that the final PR comment body starts with the correct `Provider:` line (including fallback note when applicable).  

   - Add a minimal `conftest.py` fixture supplying a default `task_context` dictionary with empty `protected_paths` and `mode="feature"` for tests that do not need special values.  

6. **Documentation/Comments** (inline only)  
   - Add a short comment block at the top of `gemini_cli.py` describing the env var, timeout default, and protected‑path behavior.  

7. **Verification**  
   - Run the full lint and build steps (no changes to `src/` but verify the repo still builds):  
     ```bash
     npx tsc --noEmit && npm run build
     ```  
   - Run engine lint and tests:  
     ```bash
     cd engine
     uv run ruff check .
     uv run pytest -v
     ```  
   - Confirm zero warnings/errors and all new tests pass.  

## 5. Verification, Risks & Rollback  

### Verification  
```bash
# Type‑check / build (no src changes, but ensure whole repo still compiles)
npx tsc --noEmit && npm run build

# Engine lint & test suite
cd engine
uv run ruff check .
uv run pytest -v
```  

All new tests must pass and `ruff` must report **0** warnings/errors.  

### Risks & Mitigations  

| Risk | Impact | Mitigation |
|------|--------|------------|
| Both `gemini` and `npx` binaries missing on a runner | Runtime failure during CI | Raise a clear `RuntimeError`; CI will surface the issue early. |
| Over‑aggressive protected‑path matching aborts legitimate work | Developer frustration | Use the existing glob‑aware matcher (`matches_protected_path`) to stay consistent with current behaviour. |
| Mis‑configured `GEMINI_CLI_TIMEOUT_SEC` (non‑numeric) leads to immediate timeout | Jobs may terminate early | Validate with `int()`, fall back to `600`, and log the fallback decision. |
| Cursor auth errors mistakenly treated as fallback | Silent loss of required provider | Explicitly check for status `401`/`403` and re‑raise without fallback. |
| Branch handling in `"fix"` mode pushes to wrong ref | PR updates lost or duplicate PRs | Use the `pr_head_ref` supplied in `task_context`; unit tests cover the checkout logic. |
| Accidental logging of secret values | Security leak | Audit all new log statements; only provider names and non‑secret config values are logged. |
| Test flakiness due to real subprocess calls | CI instability | All external calls (`shutil.which`, `subprocess.run`, git helpers, Cursor client) are mocked in the test suite. |

### Rollback Strategy  
1. All modifications are confined to files under `engine/`.  
2. If any regression appears in CI, revert the PR or execute `git revert <commit_sha>` to restore previous versions of the affected files.  
3. No database migrations or schema changes are introduced, so data rollback is unnecessary.  
4. Reverting restores the original routing and CLI behaviour instantly.  

---  

**Optional Multi‑Task DAG Manifest (single Wave‑1 task)**  

```json plan-manifest
{
  "tasks": [
    {
      "id": "task-harden-coder-router",
      "title": "Harden CoderRouter & GeminiCliCoder",
      "type": "engine",
      "description": "All code changes, routing updates, and unit tests for Gemini CLI resolution, protected‑path handling, $0 open‑source mode, and /fix stage integration.",
      "depends_on": [],
      "owned_paths": [
        "engine/factory_engine/coders/",
        "engine/factory_engine/stages/code_fix.py",
        "engine/tests/"
      ],
      "skills": ["python"],
      "acceptance_criteria": [
        "CLI binary resolution works",
        "Configurable timeout respects env var",
        "Protected‑path violations raise CoderError",
        "Cursor skipped without API key",
        "401/403 auth errors are fatal",
        "/fix stage includes provider line in PR comment",
        "All new tests pass and ruff reports zero warnings"
      ]
    }
  ]
}
```
