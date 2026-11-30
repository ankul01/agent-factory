---
plan_id: 20261129-182649-pluggable-coder-router
status: draft
created_at: 2026-11-29T18:26:49Z
revised_at: "2026-11-30T03:41:45Z"
model: openai/gpt-oss-120b
route_name: groq-oss
workflow_run_url: https://github.com/ankul01/agent-factory/actions/runs/46295252629
requirement: "Implement a pluggable CoderRouter with headless fallback in `engine/factory_engine/coders/` so that when Cursor Cloud Agent fails due to plan concurrency limits (HTTP 400/429) or availability errors, `trigger_coder` falls back cleanly instead of failing the workflow.\n\nRequirements:\n1. Define a common `CoderProvider` interface/protocol (`name`, `dispatch(task_context) -> CoderResult`) in `engine/factory_engine/coders/base.py`.\n2. Wrap the existing Cursor Cloud Agent dispatch logic into `CursorCloudCoder` (`engine/factory_engine/coders/cursor.py`).\n3. Add a headless fallback provider `GeminiCliCoder` (`engine/factory_engine/coders/gemini_cli.py`) that invokes Gemini CLI in non-interactive headless mode (`gemini -p <prompt> --yolo --output-format json`) inside a fresh feature branch, commits the changes, pushes the branch, and opens a GitHub PR with the standard plan/task metadata.\n4. Implement `CoderRouter` (`engine/factory_engine/coders/router.py`) that tries providers in configured order (default: `[\"cursor\", \"gemini_cli\"]`), automatically falling back when Cursor returns HTTP 400 (concurrency limit), HTTP 429, or 5xx/timeout, and logs which provider succeeded.\n5. Wire `CoderRouter` into `engine/factory_engine/stages/trigger_coder.py` without changing the existing GitHub Actions workflow inputs or protected paths (do NOT touch `.github/workflows/**`, `.agent-factory.yml`, `src/proxy.ts`, or `src/db/schema.ts`).\n6. Add unit tests in `engine/tests/` using `pytest` + `respx` covering: Cursor success (no fallback), Cursor HTTP 400 -> GeminiCliCoder fallback success, and all-providers-failed error reporting. Verify `uv run ruff check .` and `uv run pytest` pass."
---

# Draft Plan: 20261129-182649-pluggable-coder-router

> **Human Review Required:** Merging this Pull Request to the default branch marks this exact file and commit SHA as approved for implementation.

## 1. Clarifying Questions and Assumptions  

### Clarifying Questions  
- **None** – all required details are present in the prompt.

### Assumptions  
1. The repository already contains an `engine/factory_engine/coders/` package with at least one concrete implementation (the current Cursor Cloud Agent logic) and a `trigger_coder.py` stage that directly calls that implementation.  
2. The existing Cursor Cloud Agent dispatch function raises a custom exception (`CursorError` or similar) that includes the HTTP status code when a request fails. If it only returns a response object, we will wrap it to surface the status code.  
3. The Gemini CLI (`gemini`) is installed in the CI environment and is callable via subprocess. It returns JSON on `--output-format json`.  
4. A helper library already exists for Git operations (branch creation, commit, push, PR creation) that can be reused; otherwise we will invoke `git` via subprocess and use the GitHub REST API (already used elsewhere).  
5. `engine/factory_engine/stages/trigger_coder.py` imports a single callable (`dispatch_coder` or similar) that we can replace with a router without altering its public signature.  
6. The Python monorepo uses `uv` for linting (`ruff`) and testing (`pytest`). No type‑checking step is required beyond `ruff` (no mypy).  
7. The CI pipeline already fails on unhandled exceptions, so a clean fallback must return a `CoderResult` object matching the existing contract.  

---

## 2. Scope and Non-Goals  

### In Scope  
- Add a **`base.py`** defining the `CoderProvider` protocol with `name: str` and `dispatch(task_context) -> CoderResult`.  
- Create **`cursor.py`** implementing `CoderProvider` by delegating to the existing Cursor Cloud Agent logic.  
- Create **`gemini_cli.py`** implementing `CoderProvider` that runs the Gemini CLI headlessly, performs git branch/commit/push, and opens a PR with appropriate metadata.  
- Add **`router.py`** implementing `CoderRouter` that:
  - Reads an ordered provider list from a constant (or environment variable if later needed).  
  - Calls each provider in turn, catching failures that match the defined fallback criteria (HTTP 400, 429, 5xx, timeout).  
  - Logs the chosen provider and returns its `CoderResult`.  
- Modify **`trigger_coder.py`** to instantiate `CoderRouter` and invoke it instead of the former single‑provider call, preserving the original function signature.  
- Add **unit tests** under `engine/tests/` covering:
  1. Successful Cursor dispatch (no fallback).  
  2. Cursor returns HTTP 400 → Gemini CLI succeeds.  
  3. Both providers fail → `CoderRouter` raises a descriptive exception.  
- Ensure lint (`uv run ruff check .`) and tests (`uv run pytest -q`) pass.  

### Non-Goals  
- Implementing a full‑featured Gemini CLI wrapper beyond the described headless invocation.  
- Adding configuration UI or GitHub Action inputs to reorder providers.  
- Supporting additional providers beyond `cursor` and `gemini_cli`.  
- Changing any `.github/workflows/**`, `.agent-factory.yml`, or front‑end code (`src/`).  
- Performing database schema migrations.  

---

## 3. Acceptance Criteria  

1. **Interface Definition** – `engine/factory_engine/coders/base.py` contains a `Protocol` named `CoderProvider` with attributes:
   - `name: str`
   - `def dispatch(self, task_context: dict) -> CoderResult: ...`  
   The module is import‑able without side effects.

2. **Cursor Provider** – `engine/factory_engine/coders/cursor.py` exports `CursorCloudCoder` that implements `CoderProvider` and forwards the call to the existing Cursor Cloud Agent code, preserving error types.

3. **Gemini CLI Provider** – `engine/factory_engine/coders/gemini_cli.py` exports `GeminiCliCoder` implementing `CoderProvider`. When invoked it:
   - Calls `gemini -p "<prompt>" --yolo --output-format json` in a temporary directory.
   - Parses the JSON output into a `CoderResult`.
   - Creates a new git branch (`feature/<uuid>`), commits the generated files, pushes, and opens a PR via the GitHub API containing the original task metadata.
   - Returns a `CoderResult` identical in shape to the Cursor provider.
   - **Validates `GITHUB_TOKEN` presence and `gemini` CLI availability at dispatch time (not import time)** so the module imports cleanly in offline unit tests.

4. **Router Logic** – `engine/factory_engine/coders/router.py` exports `CoderRouter` with:
   - Constructor accepting `providers: List[CoderProvider]` (default order `["cursor", "gemini_cli"]`).
   - `def dispatch(self, task_context: dict) -> CoderResult` that iterates providers, invoking `dispatch`.  
   - Fallback occurs when the caught exception or returned `CoderResult` indicates HTTP 400, 429, any 5xx, or a `TimeoutError`.  
   - **Catches `httpx.HTTPStatusError`, `httpx.TimeoutException`, `TimeoutError`, and any existing Cursor exception** (since `engine/` uses `httpx`, not `requests`).  
   - Logs (via standard logger) which provider succeeded or why each provider failed.  
   - Raises `RuntimeError` with a clear message if all providers fail.

5. **Stage Wiring** – `engine/factory_engine/stages/trigger_coder.py` now imports `CoderRouter`, constructs it (using default order), and calls `router.dispatch(task_context)`. **No `os.environ` reads**—any optional config (provider order, rollback flag) is passed in explicitly from the CLI/config layer. No change to the function signature or external inputs.

6. **Unit Test Coverage** – `engine/tests/test_coder_router.py` includes three test functions:
   - `test_cursor_success` – mocks Cursor HTTP 200 response, asserts router returns the Cursor result, and that Gemini CLI is never called.
   - `test_cursor_400_fallback_to_gemini` – mocks Cursor HTTP 400, mocks Gemini CLI subprocess call and git actions, asserts router returns Gemini result.
   - `test_all_providers_fail` – mocks Cursor 5xx and Gemini CLI subprocess failure, asserts router raises `RuntimeError` with an informative message.

7. **CI Pass** – Running `uv run ruff check .` yields **zero** warnings/errors. Running `uv run pytest -q` passes all new and existing tests.

---

## 4. Proposed Implementation Steps  

| Step | File(s) | Action | Invariant / Guard |
|------|---------|--------|-------------------|
| 1 | `engine/factory_engine/coders/base.py` | Create new module; import `Protocol` from `typing`. Define `CoderProvider` protocol and a `CoderResult` dataclass (if not already existing). | No side‑effects; only type definitions. |
| 2 | `engine/factory_engine/coders/cursor.py` | - Import existing Cursor dispatch logic.<br>- Implement `class CursorCloudCoder(CoderProvider): ...` delegating to that logic.<br>- Ensure any exception is re‑raised unchanged (so router can inspect status). | Preserve original behavior; do not alter request timing or auth. |
| 3 | `engine/factory_engine/coders/gemini_cli.py` | - Implement `class GeminiCliCoder(CoderProvider): ...`.<br>- Use `subprocess.run([...], capture_output=True, text=True, check=True, timeout=120)`.<br>- Parse JSON output.<br>- Use helper `git` wrapper (or subprocess) to: create branch, add files, commit, push.<br>- Use existing `github_client` (if present) to open PR with title/description containing task metadata.<br>- **Move `GITHUB_TOKEN` validation and `shutil.which("gemini")` check into `dispatch()` method** so import succeeds without env/CLI. | All filesystem writes must be confined to a temporary directory; raise `RuntimeError` on any non‑zero exit code. |
| 4 | `engine/factory_engine/coders/router.py` | - Define `DEFAULT_ORDER = ["cursor", "gemini_cli"]`.<br>- Map provider names to classes (`provider_registry`).<br>- Implement `CoderRouter` constructor that builds provider instances in order.<br>- Implement `dispatch` with try/except catching `httpx.HTTPStatusError`, `httpx.TimeoutException`, `TimeoutError`, or custom `CursorError`.<br>- Helper `_is_fallback_error(exc)` returning `True` for 400, 429, 5xx, timeout. | Logging must use the repository's standard logger (`import logging`). |
| 5 | `engine/factory_engine/stages/trigger_coder.py` | - Replace direct import of old dispatch function with `from ..coders.router import CoderRouter`.<br>- Instantiate `router = CoderRouter()` at module load or inside the stage function (no `os.environ` reads).<br>- Call `result = router.dispatch(task_context)` and continue processing as before. | Do **not** read environment variables; config passed explicitly from caller. |
| 6 | `engine/tests/test_coder_router.py` | - Add three test functions using `pytest` fixtures.<br>- Use `respx` to mock HTTP calls made by Cursor provider (status 200, 400, 500).<br>- Use `unittest.mock.patch` to mock `subprocess.run` for Gemini CLI, and git/PR helpers.<br>- Assert correct provider selection via logger capture (`caplog`). | All mocks must be scoped to the test; no real network or git operations. |
| 7 | Update `engine/tests/__init__.py` (if needed) to expose any new fixtures or utilities. | No functional change. |
| 8 | Run lint and tests locally: `uv run ruff check .` and `uv run pytest -q`. Fix any failures. | Ensure no new `any` types; strict typing enforced by ruff. |
| 9 | Commit changes; open PR. Verify CI pipeline runs lint & tests successfully. | No modifications to protected paths (`.github/workflows/**`, `.agent-factory.yml`, `src/`). |

**Protected Paths Note:**  
- Do **not** edit any files under `.github/workflows/`, `.agent-factory.yml`, `src/proxy.ts`, or `src/db/schema.ts`.  
- All new modules live strictly under `engine/factory_engine/coders/` and `engine/tests/`.  

---

## 5. Verification, Risks & Rollback  

### Verification  
```bash
# 1. Lint
uv run ruff check .

# 2. Unit tests
uv run pytest -q engine/tests/test_coder_router.py

# 3. Full test suite (ensure nothing else broke)
uv run pytest -q
```

All commands must exit with status 0 and no warnings.

### Risks & Mitigations  

| Risk | Impact | Mitigation |
|------|--------|------------|
| **Authentication/Authorization** – Gemini CLI may need GitHub token for PR creation. | PR creation fails, causing router to treat Gemini as failed. | Use the same token mechanism already used elsewhere (e.g., `GITHUB_TOKEN` env var). **Validate its presence at dispatch time (not import time)**; raise a clear error if missing. |
| **Git state contamination** – Running git commands in the repository could affect the working tree. | Unintended commits/pushes in CI. | Perform all git work in a fresh temporary clone (`git clone --depth 1 <repo> <tmpdir>`), or use `git worktree add`. Clean up after operation. |
| **Timeouts / Subprocess hangs** – Gemini CLI may block. | Router stalls, causing CI timeout. | Enforce a subprocess timeout (e.g., 120 s). Treat timeout as fallback‑eligible error. |
| **Schema/metadata mismatches** – PR metadata may not match expected format, breaking downstream consumers. | Downstream stages error. | Re‑use existing helper that builds PR description from `task_context`; unit test ensures format. |
| **Dependency on external CLI** – Gemini CLI not installed in some environments. | Router fails early. | Detect `shutil.which("gemini")` **at dispatch time**; if missing, register Gemini provider but mark it as unavailable, causing immediate fallback to next provider (or final failure). |
| **Concurrent PR creation** – Multiple CI runs could create duplicate branches. | Git conflicts or PR collisions. | Include a UUID in branch name (`feature/ai-<uuid4>`). |
| **Logging leakage** – Sensitive prompt content could be logged. | Security breach. | Log only provider name and status codes; never log full prompt or response payloads. |

### Rollback Strategy  

1. **Feature flag via explicit config** – The router is instantiated in `trigger_coder.py` with an optional `use_router` parameter (default `True`). If a deployment issue is observed, the CLI/config layer can pass `use_router=False` to bypass the router and revert to the legacy direct call (the old import can be kept behind a conditional). **No `os.environ` reads in `trigger_coder.py`.**  
2. **Git revert** – The PR introducing these files can be reverted cleanly because it only adds new modules and a small change in `trigger_coder.py`. No database migrations or workflow changes are involved, guaranteeing zero‑downtime rollback.  
3. **CI gating** – The CI pipeline will fail on lint or test errors before merge, preventing a broken router from reaching production.  

---  

*End of technical specification.*
