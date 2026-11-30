---
plan_id: 20261129-182902-llm-execution-telemetry
status: draft
created_at: 2026-11-29T18:29:02Z
model: gemini-4-hydrogen
route_name: gemini-hydrogen
workflow_run_url: https://github.com/ankul01/agent-factory/actions/runs/46295458438
requirement: "Implement Phase 1 of AF-012 (LLM Execution Telemetry) inside `engine/` so every stage (`planner`, `planner_revise`, `pr_review`, `code_fix`) records which LLM routes ran, per-attempt latency/errors, token usage, and surfaces a summary in GitHub without requiring database schema changes.\n\nRequirements:\n1. Add Pydantic models `AttemptTrace` (`route`, `model`, `latency_ms`, `status`, `error_type`, `tokens_in`, `tokens_out`) and `StageTelemetry` (`stage`, `winning_model`, `total_latency_ms`, `fallback_count`, `status`, `attempts`, `schema_valid`) in `engine/factory_engine/llm/telemetry.py`.\n2. Instrument the LLM waterfall loop in `engine/factory_engine/llm/client.py` to record an `AttemptTrace` for every route attempt and return/expose the aggregated `StageTelemetry`.\n3. Write a compact Markdown execution table to `$GITHUB_STEP_SUMMARY` (when the env var is set) at the end of each stage run showing each route attempted, status, latency, and tokens.\n4. Append a single collapsible 1-line telemetry footer (e.g., `\u26a1 gemini-3.8-flash \u00b7 4.2s \u00b7 1 fallback`) to PR review and Plan PR comments posted by `factory-engine`.\n5. Add an optional, fire-and-forget `emit_telemetry()` hook (5s timeout, non-blocking\u2014never fails a CI job) that posts `StageTelemetry` to `FACTORY_TELEMETRY_URL` if configured (no-op if unset, ready for Phase 2).\n6. Do NOT modify protected paths (`.github/workflows/**`, `.agent-factory.yml`, `src/proxy.ts`, `src/db/schema.ts`). Add unit tests in `engine/tests/` verifying trace capture, `$GITHUB_STEP_SUMMARY` formatting, PR footer formatting, and non-blocking emitter behavior. Verify `uv run ruff check .` and `uv run pytest` pass."
---

# Draft Plan: 20261129-182902-llm-execution-telemetry

> **Human Review Required:** Merging this Pull Request to the default branch marks this exact file and commit SHA as approved for implementation.

## 1. Clarifying Questions and Assumptions
### Clarifying Questions
- None

### Assumptions
- **Package & Stage Layout:** `engine/factory_engine/` contains `llm/client.py`, a CLI/runner entrypoint, and stage modules for `planner`, `planner_revise`, `pr_review`, and `code_fix`, using `pydantic` v2, `httpx`, `uv`, `ruff`, and `pytest` (with `respx` and `tmp_path` for offline tests).
- **Waterfall Client Contract:** `engine/factory_engine/llm/client.py` executes an ordered sequence of configured LLM routes (fallback waterfall) and returns the completion payload and/or structured output to stage callers. Exposing `StageTelemetry` either via a response wrapper or an explicit `last_telemetry: StageTelemetry | None` attribute/accessor (plus resetting per invocation) allows all four stages to read telemetry without breaking existing LLM call signatures unnecessarily—or callers can be updated directly inside `engine/factory_engine/` if the client returns a typed result object.
- **Stage Execution Lifecycle:** Each CLI stage invocation runs one primary LLM workflow (or aggregates per-call traces within that stage run) and knows where PR/Plan PR comments are formatted and posted, as well as when the stage completes (both success and failure paths).
- **Environment Variable Ownership:** In accordance with `engine/` architecture rules, `stages/*.py` must remain free of `os.environ` reads; `GITHUB_STEP_SUMMARY` and `FACTORY_TELEMETRY_URL` are read in the CLI/config/telemetry layer and passed explicitly as parameters (or read inside `llm/telemetry.py` when invoked from the CLI runner, never inside `stages/*.py`).
- **GitHub Step Summary Behavior:** `$GITHUB_STEP_SUMMARY` points to a writable file path provided by GitHub Actions runners; telemetry must be **appended** (`mode="a"`, UTF-8) rather than overwriting prior job summary output.
- **Phase 1 Telemetry Endpoint Contract:** `FACTORY_TELEMETRY_URL` (when set to a non-empty `http://` or `https://` URL) accepts an HTTP `POST` with `Content-Type: application/json` containing the serialized `StageTelemetry.model_dump(mode="json")` payload. Phase 1 requires no database persistence or Next.js API route changes.
- **Sanitization:** `AttemptTrace.error_type` records only a sanitized error classification/exception class or HTTP status category (e.g., `"TimeoutError"`, `"HTTP429"`, `"ValidationError"`), never raw exception messages, request headers, API keys, or prompts.

## 2. Scope and Non-Goals
- **In Scope:**
  - Create `engine/factory_engine/llm/telemetry.py` defining `AttemptTrace`, `StageTelemetry`, Markdown summary formatting/writing (`GITHUB_STEP_SUMMARY`), PR comment collapsible footer formatting, and the non-blocking `emit_telemetry()` HTTP hook.
  - Instrument the LLM waterfall loop in `engine/factory_engine/llm/client.py` to capture per-attempt timings (`latency_ms`), status, sanitized `error_type`, `tokens_in`, `tokens_out`, `fallback_count`, `winning_model`, `total_latency_ms`, and `schema_valid`.
  - Wire stage completion in `planner`, `planner_revise`, `pr_review`, and `code_fix` (via the CLI/stage orchestration layer) to write the `$GITHUB_STEP_SUMMARY` Markdown table and call `emit_telemetry()` on both success and failure paths (`try/finally` or explicit completion hook).
  - Append the single collapsible 1-line telemetry footer to PR review comments (`pr_review`) and Plan PR comments (`planner` and `planner_revise`).
  - Add offline unit tests in `engine/tests/` using `respx` and `tmp_path` covering trace capture, step summary rendering/file writing, PR footer formatting, and non-blocking emitter behavior.
- **Non-Goals:**
  - Modifying protected paths: `.github/workflows/**`, `.agent-factory.yml`, `src/proxy.ts`, `src/db/schema.ts`.
  - Implementing Phase 2 server-side ingestion endpoints, Drizzle schema migrations, or Next.js dashboard UI components.
  - Changing LLM routing order, prompt templates, retry budgets, or fallback selection logic beyond capturing telemetry.
  - Storing or transmitting prompt bodies, repository diffs, or LLM response text inside telemetry payloads.

## 3. Acceptance Criteria
1. **Telemetry Models Validation:** Given valid and edge-case inputs (e.g., zero tokens, `None` token counts from providers that omit usage, `schema_valid=False`, failed stage with `winning_model=None`), `AttemptTrace` and `StageTelemetry` in `engine/factory_engine/llm/telemetry.py` validate strictly via Pydantic v2 and serialize cleanly to JSON-compatible dicts.
2. **Waterfall Instrumentation:** Given a multi-route LLM waterfall where Route 1 fails (e.g., HTTP 429 or timeout) and Route 2 succeeds:
   - `StageTelemetry.attempts` contains 2 `AttemptTrace` entries in execution order.
   - Attempt 1 records `status != "success"`, a non-empty sanitized `error_type`, and measured `latency_ms >= 0`.
   - Attempt 2 records `status == "success"`, `error_type is None`, `tokens_in`, `tokens_out`, and measured `latency_ms >= 0`.
   - `StageTelemetry` records `winning_model` equal to Route 2's model, `fallback_count == 1`, `status == "success"`, and `total_latency_ms >= sum/wall-clock`.
3. **Total Failure & Schema Failure Recording:** Given a waterfall where all routes fail or structured output validation fails, `StageTelemetry` records `status == "failed"` (or `"error"`), `winning_model is None` (when no route succeeded), `schema_valid == False` on schema validation failure, and still preserves all recorded `AttemptTrace` entries without altering the client's fail-closed error propagation.
4. **GitHub Step Summary Output:** Given `GITHUB_STEP_SUMMARY` set to a file path, completing any of `planner`, `planner_revise`, `pr_review`, or `code_fix` appends a compact Markdown section containing the stage name, overall status, total latency, and a table with columns for route, model, status, latency, and tokens (`tokens_in` / `tokens_out`). When `GITHUB_STEP_SUMMARY` is unset or empty, no file is created or written and no error is raised.
5. **PR Comment Telemetry Footer:** Given a PR review comment (`pr_review`) or Plan PR comment (`planner`, `planner_revise`), the rendered comment ends with a single collapsible HTML `<details>`/`<summary>` 1-line telemetry footer formatted as `⚡ <winning_model> · <latency>s · <N> fallback(s)` (e.g., `⚡ gemini-3.8-flash · 4.2s · 1 fallback`, handling singular `fallback` vs plural `fallbacks`, `0 fallbacks`, and a safe fallback label such as `none` if no winning model), with a compact attempt breakdown inside `<details>`.
6. **Fire-and-Forget Telemetry Emitter:** Given `FACTORY_TELEMETRY_URL` is unset or blank, `emit_telemetry()` is a strict no-op (makes zero HTTP requests). Given `FACTORY_TELEMETRY_URL` is set, `emit_telemetry()` sends an HTTP `POST` with `httpx.Timeout(5.0)`; if the server times out, returns HTTP `4xx`/`5xx`, or raises a network exception, `emit_telemetry()` catches/logs a warning without raising or failing the stage.
7. **Protected Paths & Offline Verification:** Zero modifications exist in `.github/workflows/**`, `.agent-factory.yml`, `src/proxy.ts`, or `src/db/schema.ts`; `stages/*.py` contain no `os.environ` reads; `uv run ruff check .` and `uv run pytest` pass 100% offline.

## 4. Proposed Implementation Steps

### Protected Paths Notice
Do **not** modify any of the following protected paths:
- `.github/workflows/**`
- `.agent-factory.yml`
- `src/proxy.ts`
- `src/db/schema.ts`

### Step 1: Define Telemetry Models and Formatters (`engine/factory_engine/llm/telemetry.py`)
- Create `engine/factory_engine/llm/telemetry.py` with strict Pydantic v2 models:
  - `AttemptTrace(BaseModel)`:
    - `route: str` (configured route identifier/provider label)
    - `model: str` (model identifier attempted)
    - `latency_ms: int = Field(ge=0)`
    - `status: Literal["success", "error", "timeout", "rate_limited", "schema_error"]`
    - `error_type: str | None = None` (sanitized short classifier; never raw secret-bearing messages)
    - `tokens_in: int | None = Field(default=None, ge=0)`
    - `tokens_out: int | None = Field(default=None, ge=0)`
  - `StageTelemetry(BaseModel)`:
    - `stage: Literal["planner", "planner_revise", "pr_review", "code_fix"] | str`
    - `winning_model: str | None = None`
    - `total_latency_ms: int = Field(ge=0)`
    - `fallback_count: int = Field(ge=0)`
    - `status: Literal["success", "failed"]`
    - `attempts: list[AttemptTrace] = Field(default_factory=list)`
    - `schema_valid: bool | None = None`
- Add pure helper functions in `engine/factory_engine/llm/telemetry.py`:
  - `format_step_summary_markdown(telemetry: StageTelemetry) -> str`: renders a compact Markdown heading/summary line and table (`Route | Model | Status | Latency | Tokens (in/out) | Error`), formatting missing tokens as `-` and latency in ms or seconds consistently.
  - `write_step_summary(telemetry: StageTelemetry, summary_path: str | Path | None) -> bool`: no-op returning `False` when `summary_path` is `None` or empty; otherwise appends UTF-8 Markdown to `Path(summary_path)` wrapped in `try/except OSError` (logs warning on I/O failure, never raises).
  - `format_pr_telemetry_footer(telemetry: StageTelemetry) -> str`: renders a single collapsible `<details><summary>⚡ {model} · {seconds:.1f}s · {fallback_label}</summary>...</details>` block where:
    - `{model}` is `telemetry.winning_model or "none"`
    - `{seconds:.1f}` converts `total_latency_ms / 1000.0`
    - `{fallback_label}` uses singular `"1 fallback"` when `fallback_count == 1` and `"{n} fallbacks"` otherwise
    - Inner body contains a compact Markdown attempt table or bullet list (no secrets/prompts).
  - `emit_telemetry(telemetry: StageTelemetry, telemetry_url: str | None, *, client: httpx.Client | None = None) -> bool`:
    - Returns `False` immediately if `telemetry_url` is `None` or whitespace-only.
    - Uses `httpx.Timeout(5.0)` (either creating a short-lived `httpx.Client(timeout=httpx.Timeout(5.0))` or using an injected test/shared client with a 5s timeout override).
    - Sends `POST telemetry_url` with `json=telemetry.model_dump(mode="json")` and calls `response.raise_for_status()`.
    - Catches `httpx.HTTPError` and `Exception` (non-fatal boundary), logs a concise warning without leaking URL credentials if any, and returns `False` so CI jobs never fail due to telemetry delivery.

### Step 2: Instrument the LLM Waterfall Loop (`engine/factory_engine/llm/client.py`)
- Inspect the existing waterfall loop, route structure, token extraction, and schema validation flow in `engine/factory_engine/llm/client.py`.
- Track wall-clock stage/call start time using
 `time.monotonic()`.
- For each route attempt inside the waterfall loop:
  - Measure per-attempt `start = time.monotonic()` and compute `latency_ms = max(0, int((time.monotonic() - start) * 1000))` in a `finally` or exception handler so timed/failed attempts always record latency.
  - Extract `tokens_in` and `tokens_out` from provider response usage metadata when available (`None` if unavailable).
  - Classify failures deterministically into `status` and sanitized `error_type`:
    - `httpx.TimeoutException` / `TimeoutError` -> `status="timeout"`, `error_type="TimeoutError"`
    - HTTP 429 / rate limit error -> `status="rate_limited"`, `error_type="RateLimitError"` (or `"HTTP429"`)
    - JSON/Pydantic schema validation failure -> `status="schema_error"`, `error_type="SchemaValidationError"`
    - Other HTTP/provider/runtime errors -> `status="error"`, `error_type=type(exc).__name__` (or `"HTTP{status_code}"` for `HTTPStatusError`)
  - Append `AttemptTrace` to the run's `attempts` list.
- Aggregate `StageTelemetry` on completion (both success and exhausted-waterfall failure):
  - `fallback_count`: number of failed/non-winning attempts prior to success (i.e. `max(0, len(attempts) - 1)` on success, or failed attempt count / `max(0, len(attempts) - 1)` consistently documented; specifically: if 1st route succeeds -> `0`, if 1st fails and 2nd succeeds -> `1`, if 2 routes fail -> `1` or `len(attempts)`—state clearly: `sum(1 for a in attempts if a.status != "success")` on success equals `index_of_winning_attempt`, and on total failure equals failed attempts minus 0 or `max(0, len(attempts) - 1)`—using `max(0, len(attempts) - 1)` if counting fallbacks triggered, or `attempts_before_win`: specifically, every retry onto a secondary route increments `fallback_count` by 1, so `max(0, len(attempts) - 1)` cleanly represents the number of fallback transitions regardless of whether the final route succeeded).
  - `winning_model`: winning route's model on success, `None` when all routes fail.
  - `schema_valid`: `True` when structured schema validation ran and passed, `False` when it ran and failed, `None` when the call did not enforce a schema.
  - `status`: `"success"` only when a route succeeded (and passed schema validation if applicable); `"failed"` otherwise.
- Expose the aggregated `StageTelemetry` cleanly from `client.py` (e.g., store `self.last_telemetry: StageTelemetry | None` per call and/or provide a `build_stage_telemetry(stage: str)` / `accumulate_telemetry` helper if a single stage makes multiple LLM calls such as `code_fix` or `planner_revise`), ensuring thread/call isolation and resetting state at the start of a new stage run.

### Step 3: Wire Stage Telemetry Summary, PR Footer, and Emission (`engine/factory_engine/cli.py` and `stages/*.py`)
- **Stage-to-Telemetry Aggregation:** Ensure each of the 4 stages (`planner`, `planner_revise`, `pr_review`, `code_fix`) produces a `StageTelemetry` with `stage` set to the exact stage name:
  - If a stage performs a single waterfall call, attach `stage` to that `StageTelemetry`.
  - If a stage (e.g., `code_fix` or multi-step `planner_revise`) performs multiple LLM calls, aggregate their `AttemptTrace` entries in order, sum `total_latency_ms` (or measure stage wall-clock), set `winning_model` to the final successful model (or primary winning model), compute `fallback_count` across fallback transitions, and combine `schema_valid` (`False` if any required schema check failed).
- **PR Review & Plan PR Comment Footers (Cross-Stage Parity):**
  - Locate the PR comment builder/poster functions used by `pr_review` and the Plan PR comment builders used by both `planner` and `planner_revise`.
  - Append `\n\n` + `format_pr_telemetry_footer(telemetry)` to the comment body before posting to GitHub. Ensure Plan PR comments in **both** `planner` and `planner_revise` include the footer (maintaining sibling-stage parity).
  - Guard against duplicate footers if a comment builder is invoked more than once.
- **Step Summary & `emit_telemetry()` Invocation (No `os.environ` in `stages/*.py`):**
  - Read `GITHUB_STEP_SUMMARY` and `FACTORY_TELEMETRY_URL` in the CLI entrypoint (`cli.py` / config loader), **not** inside `stages/*.py`.
  - Pass `summary_path` and `telemetry_url` (or an explicit telemetry reporter callback/config object) into the stage runner or execute `write_step_summary(telemetry, summary_path)` and `emit_telemetry(telemetry, telemetry_url)` inside a `finally:` block in `cli.py` around stage execution so both succeeded and failed stage runs emit telemetry and write `$GITHUB_STEP_SUMMARY`.

### Step 4: Add Comprehensive Offline Unit Tests (`engine/tests/`)
- Create `engine/tests/test_telemetry.py` (and/or extend existing `test_llm_client.py` / stage tests) with 100% offline tests using `pytest`, `respx`, and `tmp_path`:
  - **Model & Serialization Tests:** Validate `AttemptTrace` and `StageTelemetry` field constraints (`latency_ms >= 0`, `tokens >= 0`, `schema_valid` tri-state, JSON round-trip).
  - **Waterfall Client Instrumentation Tests (`respx`):**
    - Primary route succeeds on first try -> `1` attempt, `fallback_count == 0`, `winning_model` set, `tokens_in`/`tokens_out` recorded, `status == "success"`.
    - Primary route returns HTTP 429 or times out, secondary route succeeds -> `2` attempts, `fallback_count == 1`, Attempt 1 has `"rate_limited"`/`"timeout"` and sanitized `error_type`, Attempt 2 has `"success"`.
    - Schema validation failure triggers fallback or fails stage -> `schema_error` / `schema_valid=False`.
    - All routes fail -> `status == "failed"`, `winning_model is None`, all attempts preserved, client still raises/fails closed.
  - **Step Summary Tests (`tmp_path`):**
    - `write_step_summary` creates/appends Markdown table when `summary_path` is provided; preserves pre-existing content in the file (append semantics); no-op when `None` or `""`; gracefully handles unwritable path without raising.
  - **PR Footer Formatting Tests:**
    - Exact 1-line summary formatting (`⚡ gemini-3.8-flash · 4.2s · 1 fallback`), singular/plural (`0 fallbacks`, `1 fallback`, `2 fallbacks`), failed run (`⚡ none · ...`), and collapsible `<details>`/`<summary>` tags.
    - Verify `pr_review`, `planner`, and `planner_revise` comment builders all append the footer.
  - **Non-Blocking Emitter Tests (`respx`):**
    - `FACTORY_TELEMETRY_URL` unset/empty -> zero HTTP requests made (`respx` asserts not called).
    - `FACTORY_TELEMETRY_URL` set -> `POST` receives valid JSON payload matching `StageTelemetry`, enforces `5.0s` timeout.
    - `httpx.TimeoutException`, connection error, or HTTP 500 response -> `emit_telemetry()` returns `False` and never raises.
  - **Stage Wiring & Guardrail Verification:**
    - Verify all 4 stages (`planner`, `planner_revise`, `pr_review`, `code_fix`) produce `StageTelemetry` and invoke summary/emitter hooks even when a stage raises an error, and verify no `os.environ` usage exists inside `engine/factory_engine/stages/*.py`.

## 5. Verification, Risks & Rollback
- **Verification:**
  Run inside `engine/` (and repo root status checks to confirm protected paths were untouched):
  - `git status --short` (confirm zero changes to `.github/workflows/**`, `.agent-factory.yml`, `src/proxy.ts`, `src/db/schema.ts`)
  - `cd engine && uv run ruff check .`
  - `cd engine && uv run pytest -v`
- **Risks & Mitigations:**
  - *Risk: Telemetry failure (unwritable `$GITHUB_STEP_SUMMARY`, unreachable `FACTORY_TELEMETRY_URL`, or slow telemetry endpoint) delays or fails CI stages.*
    - **Mitigation:** Wrap `$GITHUB_STEP_SUMMARY` writes in `try/except OSError`, enforce `httpx.Timeout(5.0)` in `emit_telemetry()`, catch all exceptions in `emit_telemetry()`, and assert these boundaries in `respx`/`tmp_path` tests.
  - *Risk: Secret or prompt leakage in `AttemptTrace.error_type`, GitHub summaries, PR comments, or telemetry JSON.*
    - **Mitigation:** Record only exception class names / HTTP status codes in `error_type` (never `str(exc)` or response bodies) and exclude prompt/response payloads from `AttemptTrace` and `StageTelemetry`.
  - *Risk: Telemetry aggregation breaks fail-closed behavior or misses failure paths when a stage raises early.*
    - **Mitigation:** Record each attempt in `finally:` blocks inside the waterfall loop, invoke `write_step_summary` and `emit_telemetry` in a `finally:` block at the stage runner boundary without suppressing stage exceptions.
  - *Risk: Drift between sibling stages (`planner` vs `planner_revise`) or accidental `os.environ` reads inside `stages/*.py`.*
    - **Mitigation:** Keep environment lookups strictly in the CLI/config layer, share a single `format_pr_telemetry_footer()` helper across `planner`, `planner_revise`, and `pr_review`, and test all 4 stages explicitly.
- **Rollback:**
  - Because Phase 1 requires zero database schema migrations and zero workflow/API contract changes, rollback is a clean revert of the `engine/` commit/PR. Setting `FACTORY_TELEMETRY_URL=""` (or unsetting it) also immediately disables outbound telemetry HTTP calls in CI with zero code changes.
