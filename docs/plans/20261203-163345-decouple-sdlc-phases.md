---
plan_id: 20261203-163345-decouple-sdlc-phases
status: draft
created_at: 2026-12-03T16:33:45Z
revised_at: 2026-12-03T16:41:08Z
---

# Draft Plan: 20261203-163345-decouple-sdlc-phases

> **Human Review Required:** Merging this Pull Request to the default branch marks this exact file and commit SHA as approved for implementation.

## 1. Clarifying Questions and Assumptions

### Clarifying Questions

- Should workflow inputs such as `model_override` / CLI `--model` override `stages.<phase>.model` when both are present? *(Recommended default: `stages.<phase>.model` wins when the `stages` entry exists; `model_override` applies only when that stage entry or its `model` field is omitted.)*
- For `provider: openrouter`, which credential env var should the engine bind? *(Recommended default: `OPENROUTER_API_KEY` with base URL `https://openrouter.ai/api/v1` via `openai_compat` adapter; reserve `OPENAI_COMPATIBLE_*` for `provider: openai_compat` only.)*
- Should a Pydantic validation error on an invalid `stages` block fail `load_config()` immediately in CI? *(Recommended default: yes — fail fast at parse time rather than silently falling back, so misconfigurations surface on bootstrap/plan runs.)*

### Assumptions

- When `stages.plan.provider` is `cursor`, the engine tries **local** `agent --mode plan` first when `shutil.which("agent")` succeeds; when the `agent` binary is **not** on PATH (e.g. standard GitHub Actions runners), it falls back to the **existing Cursor Cloud Agent seeded-PR planner** (today’s `PLAN_PROVIDER` / Cloud path) using `stages.plan.model`, and only then advances to the YAML `fallback` chain on eligible failures. When the `stages` block is absent, **preserve** today’s `PLAN_PROVIDER` / `PLAN_MODEL` / Cloud Agent + `llm.generate(profile="planner")` behavior unchanged.
- When `stages.review.provider` is `cursor`, routing is **CLI-only**: run headless `agent --mode review` when `agent` is on PATH; when `agent` is absent, advance directly to the YAML `fallback` chain (no Cloud Agent API path for review).
- `FactoryConfig`, `load_config()`, `CONFIG_FILENAME`, and all existing fields on `FactoryConfig` remain unchanged in meaning and defaults (`archetype`, `deploy_mode`, `protected_paths`, `plan_dir`, etc.).
- `LLMClient.generate(...)`, `DEFAULT_PROFILES_CONFIG`, `RouteConfig`, `AdapterName` (`gemini`, `openai_compat`, `openai_responses`), `AttemptTrace`, `StageTelemetry`, `build_stage_telemetry`, `append_pr_telemetry_footer`, and `format_pr_telemetry_footer` remain the telemetry contract; this change **extends** them additively where noted.
- `CoderRouter`, `DEFAULT_ORDER` (`["cursor", "gemini_cli"]`), `_is_fallback_error`, and `_auth_fatal_status` in `engine/factory_engine/coders/router.py` remain the behavioral baseline when `stages` is omitted; `CoderRouter` additionally exposes `fallback_from: str | None` recording the primary provider that failed when a later candidate wins.
- `CursorClient.launch_feature_agent` / `launch_pr_fix_agent` already omit the `"model"` JSON key when `model` is `None` or blank; tests must lock that contract for `CursorCloudCoder`.
- Provider API keys are read only via existing pattern `os.environ.get(route.api_key_env, "")` inside `LLMClient` and `task_context["cursor_api_key"]` / `CURSOR_API_KEY` for coders; secrets are never written to plan sidecars, `.plan.json`, or PR bodies.
- New env vars introduced by this plan: `OPENAI_COMPATIBLE_BASE_URL`, `OPENAI_COMPATIBLE_API_KEY` (for `openai_compat` stage entries). Optional: `OPENROUTER_API_KEY` if `openrouter` provider id is implemented as specified above.
- All new tests use `pytest`, `respx`, `tmp_path`, and `monkeypatch` only (100% offline).

## 2. Scope and Non-Goals

- **In Scope**
  1. Optional `stages:` block on `.agent-factory.yml` parsed by `engine/factory_engine/config.py` with keys `plan`, `code`, `review`, `fix`.
  2. Stage-aware LLM routing for `planner.py`, `planner_revise.py`, and `pr_review.py` plus `openai_compat` custom base URL support; for `cursor` on **plan**, headless CLI when available, then Cloud Agent seeded-PR when CLI is unavailable, then YAML fallbacks; for `cursor` on **review**, headless CLI only, then YAML fallbacks.
  3. Stage-aware coder routing for `trigger_coder.py` and `code_fix.py` via an enhanced `CoderRouter` (with `fallback_from`) and model-aware `CursorCloudCoder`; dynamic `Provider: <provider> (<model>)` comment lines including `(fallback from <fallback_from>)` when applicable.
  4. Telemetry and PR/plan comment metadata: active `provider`, `model`, and `fallback_from` on attempts and summaries.
  5. Unit tests in `engine/tests/` covering config, LLM routing, cursor payload shape, coder failover semantics, CLI temp-dir cleanup, and plan Cloud-Agent bridge when CLI is missing.
  6. Single Wave-1 task in `20261203-163345-decouple-sdlc-phases.plan.json` with `depends_on: []`.

- **Non-Goals**
  - Changes to `.github/workflows/**`, root `.agent-factory.yml`, `src/**`, `skills/**`, or `src/db/schema.ts`.
  - Control-plane UI or API for editing stage routes.
  - New paid SaaS dependencies, unbounded LLM retry loops, or logging/persisting secret values.
  - Replacing `DEFAULT_PROFILES_CONFIG` or removing `PLAN_PROVIDER` / `PLAN_MODEL` legacy env behavior when `stages` is omitted.
  - Multi-PR parallel plan dispatch or Wave-2 DAG tasks.

## 3. Acceptance Criteria

1. **Config parsing** — Given a target repo with a valid `stages` YAML block, `load_config(target_dir)` returns a `FactoryConfig` whose `stages` field exposes `plan` / `code` / `review` / `fix` with `provider`, optional `model`, and optional ordered `fallback` (`dict` with `provider`/`model` or bare provider `str`).
2. **Backward compatibility** — Given no `stages` key (or empty mapping), `load_config` equals today's defaults and planner/reviewer still call `LLMClient.generate(profile="planner"|"reviewer")` waterfalls; coder stages still use `CoderRouter()` with `DEFAULT_ORDER`.
3. **Fix inherits code** — Given `stages.code` defined and `stages.fix` omitted, `resolve_coder_stage(config, "fix")` yields the same provider/model chain as `stages.code` before engine defaults.
4. **Validation** — Given an invalid `provider` for a stage kind (e.g., `gemini` under `code`), `load_config` raises `ValidationError` (or wrapped `ValueError`) without mutating files.
5. **LLM stage routing** — Given `stages.plan` with `provider: groq`, `model: openai/gpt-oss-120b`, and a Groq fallback entry, `run_plan` / `run_revise` invoke Groq first (mocked) and record `route_name` / `model_used` from the winning route.
6. **OpenAI-compatible** — Given `stages.review.provider: openai_compat` and env `OPENAI_COMPATIBLE_BASE_URL` + `OPENAI_COMPATIBLE_API_KEY`, `run_pr_review` posts to `{BASE_URL}/chat/completions` with the configured model (mocked via `respx`).
7. **Cursor plan provider** — Given `stages.plan.provider: cursor` and `CURSOR_API_KEY` set: when `agent` is on PATH (mocked `subprocess.run`), the planner runs `agent --mode plan` with a fresh per-invocation `CURSOR_CONFIG_DIR` and records telemetry; when `agent` is **not** on PATH, the planner uses the existing **Cursor Cloud Agent seeded-PR** path with `stages.plan.model` (mocked HTTP) before attempting YAML `fallback` entries; no secret values in logs or PR bodies.
8. **Cursor review CLI-only** — Given `stages.review.provider: cursor` and `agent` absent from PATH, `run_pr_review` does **not** call the Cloud Agent API and advances to the YAML `fallback` chain (mocked).
9. **CLI temp cleanup** — Given any Cursor CLI invocation (success or failure), the per-call `CURSOR_CONFIG_DIR` directory is removed in a `finally:` block via `shutil.rmtree(..., ignore_errors=True)` so `/tmp` does not accumulate `af-cursor-*` directories.
10. **Cursor concurrency fallback** — Given `stages.plan` primary `cursor` and fallback `gemini`, a mocked CLI failure classified as concurrency/rate-limit (after CLI and, when applicable, Cloud bridge attempts per policy) causes fallback to Gemini HTTP route and sets `fallback_from` on telemetry attempts.
11. **Auth fail-fast** — Given Cursor HTTP `401` or `403` from Cloud API or coder dispatch, the stage raises without attempting further providers (coder and LLM paths aligned with existing `_auth_fatal_status` behavior).
12. **Coder model JSON** — Given `stages.code.model: composer-2.5`, the mocked `POST https://api.cursor.com/v1/agents` body includes `"model": {"id": "composer-2.5"}`; when `model` is omitted, the payload has no `model` key.
13. **Coder router chain** — Given `stages.code: {provider: cursor, fallback: [gemini_cli]}`, `run_trigger_coder` builds a `CoderRouter` that tries Cursor then `GeminiCliCoder` on HTTP `400`/`429`/`5xx`/timeout; `CoderRouter.fallback_from` is set to the failed primary provider name when the secondary wins.
14. **Code fix routing** — Given `stages.fix` with `provider: cursor` and `model: composer-2.5`, `run_code_fix` uses the same router chain (not direct `CursorClient`) and PR comment uses `Provider: <provider> (<model>)` plus `(fallback from <fallback_from>)` when `CoderRouter.fallback_from` is set (not a hardcoded `"from cursor"` string).
15. **Telemetry footer** — Given successful LLM execution with at least one fallback attempt, `append_pr_telemetry_footer` output includes winning model and attempt rows whose `route` reflects `provider` and optional `fallback_from` label (no secret values).
16. **Verification gate** — `cd engine && uv run ruff check . && uv run pytest -v` exits 0.

## 4. Proposed Implementation Steps

| Step | Deliverable / Requirement | Target module(s) | Implementation notes |
|------|---------------------------|------------------|----------------------|
| 1 | §1 Config schema | `engine/factory_engine/config.py` | Add `StageProviderLLM = Literal["gemini","groq","nvidia","openai","openrouter","openai_compat","cursor"]`, `StageProviderCoder = Literal["cursor","gemini_cli"]`, `StageFallbackEntry`, `StageRouteConfig`, `StagesConfig`, optional `stages: StagesConfig \| None = None` on `FactoryConfig`. Pydantic validators: enforce provider literals per stage key; normalize `fallback` str entries to `{provider: str, model: None}`. Export helpers (same file): `resolve_llm_stage(config, stage: Literal["plan","review"]) -> list[ResolvedStageRoute]`, `resolve_coder_stage(config, stage: Literal["code","fix"]) -> list[tuple[str, str \| None]]` applying fix→code inheritance then `DEFAULT_ORDER` + env models. **Preserve** existing `load_config` early-return paths for missing/empty YAML. |
| 2 | §2 Provider → route mapping | **New** `engine/factory_engine/stage_routing.py` (or `llm/stage_routes.py`) | Pure functions: `llm_provider_to_route(provider, model: str \| None) -> RouteConfig` using a static map: `gemini`→`GeminiAdapter`/`GEMINI_API_KEY`; `groq`/`nvidia`/`openrouter`→`openai_compat` with documented default base URLs and `api_key_env`; `openai`→`openai_responses`/`OPENAI_API_KEY`; `openai_compat`→reads `OPENAI_COMPATIBLE_BASE_URL` (required when selected; validate non-empty at invoke time, skip route if unset like other missing keys) and `OPENAI_COMPATIBLE_API_KEY`. Default model when `model` omitted: first matching model from `DEFAULT_PROFILES_CONFIG.profiles["planner"|"reviewer"]` for that adapter family, else a documented per-provider default string in code comments only. `expand_stage_chain(stage_route, fallbacks) -> list[RouteConfig]` preserving order. |
| 3 | §2 Cursor CLI adapter | **New** `engine/factory_engine/llm/cursor_cli.py` | `invoke_cursor_cli_plan_review(*, mode: Literal["plan","review"], prompt: str, model: str \| None, timeout_sec: float) -> str` runs `shutil.which("agent")` or raises catchable `CursorCliUnavailable`. Per call: `config_dir = tempfile.mkdtemp(prefix="af-cursor-")`, set `env = {**os.environ, "CURSOR_CONFIG_DIR": config_dir}`, and in a `finally:` block call `shutil.rmtree(config_dir, ignore_errors=True)` whether the subprocess succeeds or fails. Command shape: `agent --mode {mode} -p <prompt> --model <model>` when model set; omit `--model` when unset. Map subprocess failures and stderr containing rate/concurrency hints to typed errors distinguishable from auth failures. **Never** log prompt content containing keys. |
| 4 | §2 Telemetry (AF-012) | `engine/factory_engine/llm/telemetry.py`, `engine/factory_engine/llm/client.py` | Add optional fields on `AttemptTrace`: `provider: str \| None = None`, `fallback_from: str \| None = None`. When waterfall advances past primary route, set `fallback_from` to prior route's `name` or `provider`. Update `format_pr_telemetry_footer` / `format_step_summary_markdown` to show provider when present (additive columns or append to route cell). Ensure `LLMClient._record_attempt` accepts provider metadata. **Preserved:** existing fields and JSON shape remain valid for consumers ignoring new keys. |
| 5 | §2 LLM client hooks | `engine/factory_engine/llm/client.py`, `engine/factory_engine/llm/models.py` | Add method `generate_from_routes(routes: list[RouteConfig], *, profile_label: str, system_prompt, user_prompt, global_timeout_sec: float \| None)` reusing `_run_waterfall` without mutating `DEFAULT_PROFILES_CONFIG`. Optionally extend `LLMResponse` with `provider: str \| None` derived from route metadata. Document that `_FATAL_CODES` still breaks single-route retries; stage-level fallback to next YAML entry happens **outside** per-route retry when primary route exhausts (wrap in stage orchestrator). For Cursor CLI primary, bypass HTTP waterfall and call `cursor_cli` module; on fallback-eligible failure, continue chain. **401/403:** fail entire stage (no YAML fallback) for invalid credentials. |
| 6 | §2 Planner / revise | `engine/factory_engine/stages/planner.py`, `engine/factory_engine/stages/planner_revise.py` | After `load_config`, if `config.stages` and `config.stages.plan` present: build route chain via helpers; for `provider: cursor`, orchestrate **(1)** headless CLI when `agent` on PATH, **(2)** on `CursorCliUnavailable` (binary missing), invoke existing **Cursor Cloud Agent seeded-PR** planner with `stages.plan.model`, **(3)** on eligible failures, continue YAML `fallback` HTTP/CLI routes. If `stages.plan` absent: **preserve** current `PLAN_PROVIDER` / `PLAN_MODEL` / Cursor Cloud Agent seed-PR flow and `llm.generate(profile="planner")` fallback. Set `PlanResult.model_used`, `route_name`, and `stage_telemetry` from winning route; call `append_pr_telemetry_footer` on PR bodies when telemetry exists. **Preserved invariants:** `plan/{plan_id}` branch naming, `.plan.json` sidecar path, callback payload keys, monotonic `open_questions_count` logic, dry-run behavior. **Negative cases:** stale partial YAML ignored via validation; out-of-order callbacks unchanged (not touched). |
| 7 | §2 PR review | `engine/factory_engine/stages/pr_review.py` | Mirror planner routing for `stages.review` with `profile_label="reviewer"` default timeouts from `DEFAULT_PROFILES_CONFIG.profiles["reviewer"].global_timeout_sec`. For `provider: cursor`, **CLI-only** (no Cloud Agent bridge): CLI when `agent` on PATH, else YAML `fallback`. When no diff, **preserve** early return without LLM. On total failure, **preserve** fallback notice comment behavior. |
| 8 | §3 Coder router | `engine/factory_engine/coders/router.py` | Extend `CoderRouter.__init__` to accept optional `candidates: list[tuple[str, str \| None]]` where each tuple is `(provider_name, model)`. Instantiate `CursorCloudCoder(model=m)` / `GeminiCliCoder()` accordingly; unknown provider raises `ValueError`. **Preserve** existing `providers` and `provider_names` constructor paths. In `dispatch`, pass per-candidate `model` into `task_context["model"]` for each attempt. Track `last_used_model: str \| None` and **`fallback_from: str \| None`** (set to the first failed primary provider when a later candidate succeeds). **Preserved:** skip cursor without key; 401/403 fail-fast; 400/429/5xx/timeout fallback. |
| 9 | §3 Cursor coder | `engine/factory_engine/coders/cursor.py` | Confirm `dispatch` prefers `task_context["model"]` then `self.model` then `CURSOR_MODEL` (existing). No behavioral change except documenting contract in tests; fix only if tests prove gap. |
| 10 | §3 Trigger / fix | `engine/factory_engine/stages/trigger_coder.py`, `engine/factory_engine/stages/code_fix.py` | Build `CoderRouter(candidates=resolve_coder_stage(config, "code"|"fix"))`. Map `stages.*.model` to `cursor_model` / `task_context["model"]` only when stage config supplies it (else retain env `cursor_model` arg for backward compat). In `code_fix.py`, format PR comments as `Provider: {provider} ({model})` and append `(fallback from {router.fallback_from})` when `router.fallback_from` is set — do not hardcode provider-specific fallback strings. **Preserve** `use_router=False` legacy path, multi-task manifest fan-out, and `protected_paths` in `task_context`. |
| 11 | §4 Tests | `engine/tests/test_config.py`, `test_llm_client.py`, `test_planner.py`, `test_planner_cursor.py`, `test_planner_revise.py`, `test_pr_review.py`, `test_coder_router.py`, `test_trigger_coder.py`, `test_code_fix.py`, **new** `test_stage_routing.py` | Add cases listed in §3 Acceptance Criteria; mock `subprocess.run` for Cursor CLI; mock Cloud seeded-PR when CLI missing on plan; assert `shutil.rmtree` on config dir in `finally`; mock `OPENAI_COMPATIBLE_*` endpoints; assert `AttemptTrace.fallback_from` and `CoderRouter.fallback_from` when chains used; assert dynamic Provider comment formatting in `code_fix`. Update existing tests if constructor signatures change but behavior without `stages` must stay green. |
| 12 | Exports | `engine/factory_engine/llm/__init__.py` | Export new public types only if imported by stages/tests; avoid breaking existing `__all__`. |

**Protected paths (do not modify):** `.github/workflows/**`, `src/proxy.ts`, `src/db/schema.ts`, repository root `.agent-factory.yml`.

**Preserved invariants (cross-cutting):**
- File mutations in stages remain under `target_dir` only (`factory_dir` read-only).
- Webhook/callback payloads and GitHub client usage unchanged except allowed metadata fields (`model_used`, telemetry footers).
- `DEFAULT_PROFILES_CONFIG` remains language-agnostic and unchanged when `stages` absent.
- No secret values in logs, exceptions surfaced to PRs, or `.plan.json`.

**Negative / out-of-order cases:**
- Missing API key for a configured HTTP route: skip route (log `[SKIP]` equivalent), try next fallback entry; stage fails only when chain exhausted (`LLMError` / `RuntimeError`).
- **Plan `cursor`:** CLI missing → Cloud seeded-PR bridge (not YAML yet); CLI or Cloud concurrency `400`/`429` → eligible for YAML/configured fallback; `401`/`403` fail-fast.
- **Review `cursor`:** CLI missing → YAML fallback directly (no Cloud bridge).
- Invalid JSON from LLM: **preserve** existing schema handling in planner/reviewer (failed telemetry, callback `FAILED` where applicable).
- Empty `stages: {}`: treat as unset (full legacy behavior).
- Duplicate providers in fallback chain: attempt in order (no dedupe required).

## 5. Verification, Risks & Rollback

### Verification

```bash
cd engine && uv run ruff check . && uv run pytest -v
```

Optionally after implementation PR merges, target repos validate YAML locally:

```bash
cd engine && uv run python -c "from pathlib import Path; from factory_engine.config import load_config; load_config(Path('..'))"
```

### Risks & Mitigations

| Risk | Mitigation |
|------|------------|
| **Auth / authorization** — Invalid API keys swallowed by fallback, masking misconfiguration | Treat HTTP `401`/`403` as stage-fatal across Cursor and HTTP LLM routes; only skip routes when key env is empty (today's pattern). |
| **Secret leakage** — Prompts or errors echo keys | Reuse `_scrub_secrets` / existing Cursor client scrubbing; never add keys to `AttemptTrace.error_type` bodies; truncate HTTP error snippets to ≤300 chars without Authorization headers. |
| **Backward compatibility** — Repos without `stages` behave differently | Gate all new logic on `config.stages.<phase>` presence; keep `PLAN_PROVIDER`, `DEFAULT_ORDER`, and `DEFAULT_PROFILES_CONFIG` paths untouched when unset. |
| **Schema / migration** — N/A (engine-only, no Drizzle) | No DB changes in this PR. |
| **External timeouts** — Headless CLI or OpenAI-compat hangs | Bound subprocess with explicit timeout; reuse `httpx.Timeout` and `global_timeout_sec` caps in `LLMClient`. |
| **Concurrency pool shared across stages** — Cursor `400` storms | Treat `400`/`429` as fallback-eligible for **coder** stages; for LLM HTTP routes keep `_FATAL_CODES` per-route but advance to next **stage fallback** entry when route exhausts. Document in code comment near orchestrator. |
| **Misconfigured `openai_compat`** — Missing base URL | Skip route with clear log line; do not default to public OpenAI endpoint. |
| **CURSOR_CONFIG_DIR isolation & cleanup** — Max Mode leakage or `/tmp` accumulation | Always `mkdtemp` per CLI invocation; remove directory in `finally:` with `shutil.rmtree(..., ignore_errors=True)`; do not reuse dirs across subprocess calls. |

### Rollback

- Revert the single engine PR; no migrations or workflow flags required.
- Target repositories that added `stages:` blocks can leave YAML in place — older engine versions should ignore unknown keys only if Pydantic configured with `model_config = ConfigDict(extra="ignore")`; **if not already ignored**, add `extra="ignore"` for forward compatibility on `FactoryConfig` so rollback does not break parse. *(Implement `extra="ignore"` on `FactoryConfig` when adding `stages` so partial forward compatibility holds.)*
- No data backfill or Neon changes.

```json plan-manifest
{
  "plan_id": "20261203-163345-decouple-sdlc-phases",
  "slug": "decouple-sdlc-phases",
  "requirement": "Decouple SDLC phases from hardcoded models via optional stages block in .agent-factory.yml (engine-only).",
  "tasks": [
    {
      "id": "task-decouple-sdlc-stages",
      "title": "Declarative per-project stage routing (engine)",
      "type": "engine",
      "description": "Add stages schema to FactoryConfig, stage-aware LLM and coder routing, Cursor CLI + Cloud plan bridge + openai_compat support, CoderRouter fallback_from and dynamic Provider comments, telemetry metadata, and comprehensive offline unit tests.",
      "depends_on": [],
      "owned_paths": [
        "engine/factory_engine/config.py",
        "engine/factory_engine/stage_routing.py",
        "engine/factory_engine/llm/",
        "engine/factory_engine/coders/",
        "engine/factory_engine/stages/planner.py",
        "engine/factory_engine/stages/planner_revise.py",
        "engine/factory_engine/stages/pr_review.py",
        "engine/factory_engine/stages/trigger_coder.py",
        "engine/factory_engine/stages/code_fix.py",
        "engine/tests/"
      ],
      "skills": [],
      "acceptance_criteria": [
        "stages YAML parses with provider/model/fallback and fix inherits code",
        "Omitting stages preserves DEFAULT_PROFILES_CONFIG and CoderRouter DEFAULT_ORDER",
        "stages.plan cursor: CLI when agent on PATH, else Cloud seeded-PR, then YAML fallback; stages.review cursor is CLI-only then YAML fallback",
        "Cursor CLI removes CURSOR_CONFIG_DIR temp dir in finally via shutil.rmtree",
        "CoderRouter.fallback_from set on coder fallback; code_fix Provider line uses dynamic fallback_from",
        "CursorCloudCoder sends model.id only when model is configured",
        "401/403 fail-fast; 400/429/5xx/timeout trigger fallback for coders and stage chains",
        "Telemetry records provider, model, and fallback_from without secrets",
        "cd engine && uv run ruff check . && uv run pytest -v passes"
      ]
    }
  ]
}
```