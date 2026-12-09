---
plan_id: 20261209-053231-os-08-local-llm-cli-coder-adapters
status: draft
created_at: 2026-12-09T05:32:31Z
---

# Draft Plan: 20261209-053231-os-08-local-llm-cli-coder-adapters

> **Human Review Required:** Merging this Pull Request to the default branch marks this exact file and commit SHA as approved for implementation.

Slug: `os-08-local-llm-cli-coder-adapters` · Single Wave-1 task (`depends_on: []`)

Add a first-class `ollama` provider for `stages.plan` and `stages.review`, and keep the existing opt-in `custom_cli` coder on one shared git implementation. Local plan/review calls use the OpenAI-compatible chat endpoint with no API key. Coding CLIs stay out of the default coder order.

Implement the recommended defaults in the clarifying questions. A later `/revise` that changes a default overrides only that decision.

## 1. Clarifying Questions and Assumptions

### Clarifying Questions
- When `stages.plan` or `stages.review` sets `provider: ollama` and omits `model`, which model id should the HTTP route send? *(Recommended default: `qwen2.5-coder:14b` for both plan and review.)*
- When the Ollama route has no API key, should `OpenAICompatAdapter` omit `Authorization` or send a placeholder bearer token? *(Recommended default: omit the header; never send `Bearer ollama` or an empty bearer token.)*
- When the local server times out or returns a transient HTTP error, how many times should that single Ollama route retry before the stage chain moves on? *(Recommended default: `retries=0` and `timeout_sec=180` on the Ollama route, overridable by the stage `timeout_sec`, then the existing fallback chain. Do not add a retry loop beyond `RouteConfig.retries`.)*
- If `OLLAMA_BASE_URL` is set to a non-`http`/`https` URL, should the engine call it? *(Recommended default: do not call it. `llm_provider_to_route` returns `None` for any other scheme, including empty-after-strip schemes, `file:`, and `javascript:`. The stage records the existing not-configured skip and continues to the next entry.)*

### Assumptions
- `api_key_optional` defaults to `False` on `RouteConfig`. The waterfall invokes a route with an empty key only when `api_key_optional` is `True`. An empty `api_key_env` with the flag left `False` is a skip, same as a missing cloud key. Do not call `os.environ.get("")`.
- `OLLAMA_BASE_URL` is read only inside `llm_provider_to_route`. Unset, empty, or whitespace uses `http://localhost:11434/v1`. A trailing slash is stripped by the existing `base_url.rstrip("/")` in `OpenAICompatAdapter`. The URL is never taken from YAML.
- `custom_cli` is already registered. `StageProviderCoder` is `Literal["cursor", "gemini_cli", "custom_cli"]`. `_PROVIDER_REGISTRY` already maps `"custom_cli"` to `CustomCliCoder`. `DEFAULT_ORDER` stays `["cursor", "gemini_cli"]`. Do not append `custom_cli` to the implicit chain.
- Shared git helpers already live in `engine/factory_engine/coders/git_ops.py`. `GeminiCliCoder` and `CustomCliCoder` already call `prepare_branch`, `read_head`, `changed_files`, `enforce_protected_paths`, `commit_and_push`, `open_feature_pr`, and `run_git`. Do not move those functions again and do not copy them back into either coder.
- `CustomCliCoder` already tokenizes `CUSTOM_CODER_CMD` with `shlex.split`, requires `{prompt_file}`, writes the prompt outside `target_dir`, runs `subprocess.run` without `shell=True`, unlinks the prompt file in `finally`, and raises `CoderFallbackError` when the env var is missing, blank, or not valid tokenization. Preserve that behavior.
- No new Python or npm dependency. Tests stay offline with `respx`, `monkeypatch`, and `tmp_path`. `pytest`, `respx`, and `ruff` are already in `engine/pyproject.toml`.
- Do not add `ollama` to `DEFAULT_PROFILES_CONFIG` or to `LLMClient.generate` profile routes. Plan and review pick it up only through `resolve_llm_stage` → `run_configured_llm_stage` → `generate_from_routes`.
- `<think>` stripping and fence stripping stay in `strip_code_fences` / `parse_json_response`. Do not add a second stripper in the Ollama route.
- Root `.agent-factory.yml` is not an example target. The new guide shows YAML for a target repo only.

## 2. Scope and Non-Goals

- **In Scope:**
  1. Accept `provider: ollama` on `stages.plan` and `stages.review`, including fallback entries, and reject it on `stages.code` and `stages.fix`.
  2. Map `ollama` to adapter `openai_compat`, base URL from `OLLAMA_BASE_URL` (default `http://localhost:11434/v1`), default model `qwen2.5-coder:14b`, `timeout_sec=180`, `retries=0`, and `api_key_optional=True`.
  3. Let `RouteConfig` carry `api_key_optional: bool = False`, and let `LLMClient` plus `OpenAICompatAdapter` call that route with no key and no `Authorization` header. Cloud routes with a missing key still skip.
  4. Keep `custom_cli` opt-in on `stages.code` and `stages.fix`, on the existing `git_ops` implementation, with new offline tests in `engine/tests/test_local_adapters.py`.
  5. Add `docs/guides/local-models-and-coders.md` describing `ollama` and `custom_cli`.
- **Non-Goals:**
  - No edits to `.github/workflows/**`, `src/db/schema.ts`, `src/proxy.ts`, `src/**`, root `.agent-factory.yml`, or `engine/factory_engine/stages/**`.
  - No Drizzle change, no new table or column, no `PUBLIC_EXACT_PATHS` change.
  - No new default waterfall entry and no change to `DEFAULT_ORDER`.
  - No rewrite of `docs/guides/coder-providers-and-fallback.md`, `gemini_cli.py`, `custom_cli.py`, or `git_ops.py` unless a test proves a requirement gap. Do not re-extract git helpers.
  - No live call to localhost:11434, no new SaaS, and no `subprocess.run(..., shell=True)`.
  - Do not read `OLLAMA_BASE_URL` or `CUSTOM_CODER_CMD` from YAML, and do not invent an `OLLAMA_API_KEY` env var.

## 3. Acceptance Criteria

1. **Given** a target config whose `stages.plan.provider` is `ollama` and `model` is `llama3.3`, and no provider API key env vars are set, **when** `run_configured_llm_stage` runs for `plan` against a `respx` mock of `POST http://localhost:11434/v1/chat/completions`, **then** the result text is the mocked assistant content, the JSON body `model` is `llama3.3`, and the request has no `Authorization` header.
2. **Given** the same keyless environment and `stages.review.provider: ollama` with `model: llama3.3`, **when** `run_configured_llm_stage` runs for `review`, **then** the same endpoint succeeds with `model` `llama3.3` and no `Authorization` header.
3. **Given** `provider: ollama` and no `model`, **when** `llm_provider_to_route` runs, **then** `http_route.model` is `qwen2.5-coder:14b`, `http_route.adapter` is `openai_compat`, `http_route.api_key_optional` is `True`, `http_route.timeout_sec` is `180.0`, and `http_route.retries` is `0`. **Given** stage `timeout_sec: 90`, **when** `expand_llm_stage_chain` runs, **then** `http_route.timeout_sec` is `90.0`.
4. **Given** `OLLAMA_BASE_URL` is unset, empty, or whitespace, **when** the route is built, **then** `base_url` is `http://localhost:11434/v1`. **Given** `OLLAMA_BASE_URL=http://127.0.0.1:11434/v1/`, **when** the adapter posts, **then** the URL is exactly `http://127.0.0.1:11434/v1/chat/completions`. **Given** `OLLAMA_BASE_URL=file:///tmp/x`, **when** `llm_provider_to_route("ollama", None)` runs, **then** it returns `None`.
5. **Given** `load_config` YAML, **when** `stages.plan` or `stages.review` (including a fallback entry) uses `ollama`, **then** validation succeeds. **When** `stages.code` or `stages.fix` uses `ollama`, **then** `ValueError` matches `Invalid coder provider`. **When** `stages.plan` uses `custom_cli`, **then** `ValueError` still matches `Invalid LLM provider`.
6. **Given** a `RouteConfig` with `api_key_optional=False` and `api_key_env="GEMINI_API_KEY"` and that variable unset, **when** `generate_from_routes` runs, **then** no HTTP request is sent and the `LLMError` text contains `GEMINI_API_KEY not configured`. **Given** `api_key_optional=True` and a 200 chat completion, **then** the call succeeds with zero key env vars.
7. **Given** an Ollama route that returns HTTP `401` or `403` and a later fallback route, **when** `run_configured_llm_stage` runs, **then** it raises and does not call the fallback (`HTTP401` / `HTTP403` stay fatal for the whole chain). **Given** HTTP `400`, `404`, or `410` from Ollama and a later key-backed route that returns 200, **when** the stage runs, **then** the client does not retry that Ollama route and the fallback text is returned. **Given** HTTP `500` with `retries=0`, **then** the client does not POST Ollama a second time and the fallback is attempted. Empty `choices` or empty `content` still fails that route and does not count as success.
8. **Given** `stages.code.provider: custom_cli` and `CUSTOM_CODER_CMD` unset, **when** `CustomCliCoder.dispatch` runs, **then** it raises `CoderFallbackError` and `subprocess.run` is not called. **Given** a template `aider --yes --message-file {prompt_file}`, **when** dispatch runs with a mocked subprocess, **then** `subprocess.run` receives a `list` argv, the call does not pass `shell=True`, `{prompt_file}` is not left in argv, and the temp prompt file exists during the call and is unlinked afterward, including when the subprocess returns non-zero.
9. **Given** `custom_cli` feature mode and a mocked subprocess that leaves a non-protected file dirty, **when** dispatch runs, **then** protected-path enforcement runs before commit and a feature PR is opened through `git_ops.open_feature_pr`. **Given** a porcelain path under `.github/workflows/`, **then** dispatch raises `CoderError` containing `protected path` and does not commit or open a PR. **Given** `mode="fix"` with `pr_head_ref` set, **then** the branch is that ref, no feature PR is opened, and `tracking_url` is the existing `pr_url`.
10. `cd engine && uv run ruff check . && uv run pytest -v` exits `0`. Existing `test_custom_cli.py`, `test_git_ops.py`, `test_coder_router.py`, and `test_llm_client.py` stay green. `git diff --name-only` against `main` does not include `.github/workflows/**`, `src/db/schema.ts`, `src/proxy.ts`, or root `.agent-factory.yml`.
11. `docs/guides/local-models-and-coders.md` exists and documents `OLLAMA_BASE_URL`, the localhost default, the default model, the 180s timeout, keyless `Authorization` omission, that `ollama` is not on the default profile waterfall, `CUSTOM_CODER_CMD` with `{prompt_file}`, `shlex` without a shell, protected paths `.github/workflows/**` and `.agent-factory.yml`, and a link to `docs/guides/coder-providers-and-fallback.md`. It contains no real API key or token.

## 4. Proposed Implementation Steps

Protected paths that must not be modified: `.github/workflows/**`, `src/db/schema.ts`, `src/proxy.ts`, and root `.agent-factory.yml`. Do not edit `src/proxy.ts` `PUBLIC_EXACT_PATHS`. This change has no database migration.

`engine/factory_engine/stages/**` is not an owned path. `run_configured_llm_stage` already calls `resolve_llm_stage` and `generate_from_routes`. Leave `stage_orchestrator.py` unchanged. A `401`/`403` in `llm._last_attempts` (`HTTP401` / `HTTP403`) must still abort the chain before the next tier.

### Preserved Invariants
- `FactoryConfig` defaults stay language-agnostic: `archetype="general"`, `deploy_mode="cloud"`, `protected_paths` default `[".github/workflows/**"]`. `load_config` still returns `FactoryConfig()` for a missing, empty, or `null` YAML file.
- `StageProviderCoder` stays `Literal["cursor", "gemini_cli", "custom_cli"]`. `DEFAULT_ORDER` stays `["cursor", "gemini_cli"]`. `resolve_coder_stage` with no `stages` still returns `[("cursor", None), ("gemini_cli", None)]`. `fix` still inherits `code` when `stages.fix` is omitted.
- Cloud `RouteConfig` rows in `DEFAULT_PROFILES_CONFIG` keep their `api_key_env` values (`GEMINI_API_KEY`, `GROQ_API_KEY`, `NVIDIA_API_KEY`, `OPENAI_API_KEY`). Missing keys still append `[SKIP] {route.name}: {api_key_env} not configured` and do not POST.
- Fatal HTTP codes stay `{400, 401, 403, 404, 410}` inside `LLMClient` (no retry). Transient codes stay `{429, 500, 502, 503, 504}` and other `5xx`, retried only while `attempt < route.retries`. `run_configured_llm_stage` still raises on `HTTP401` / `HTTP403` without calling later tiers, and still continues after other `LLMError`s.
- `OpenAICompatAdapter` still POSTs `{base_url}/chat/completions` with `model`, `messages`, and `max_tokens` when set. Non-empty `api_key` still sends `Authorization: Bearer {api_key}`. Empty content and empty `choices` still raise `ValueError`.
- `git_ops.IMMUTABLE_PROTECTED` stays `(".github/workflows/**", ".agent-factory.yml")`. `enforce_protected_paths` still calls `find_protected_path_violations` on the merged list and raises `CoderError` before commit. Rename porcelain lines still contribute both paths via `porcelain_paths`.
- `GeminiCliCoder.name` stays `"gemini_cli"` and `CustomCliCoder.name` stays `"custom_cli"`. Both keep `prompt_style = "local_cli"` and `__init__(self, model: str | None = None, timeout_sec: int | None = None)`. Feature branches stay `feature/ai-` plus 12 hex chars from `prepare_branch`. Fix mode still checks out `pr_head_ref`.
- `CUSTOM_CODER_CMD` must still contain `{prompt_file}`. `{model}` without a configured model still raises `CoderFallbackError`. The prompt file must stay outside `target_dir`.
- Adapter map `ADAPTERS` keeps `"gemini"`, `"openai_compat"`, and `"openai_responses"`. Do not add an `ollama` adapter class.

### Negative / out-of-order cases
- `ollama` on `code` or `fix` is a config `ValueError`, not a runtime coder attempt.
- `custom_cli` on `plan` or `review` stays a config `ValueError`.
- Non-`http`/`https` `OLLAMA_BASE_URL` yields `http_route is None`. The orchestrator already records `RouteNotConfigured` and continues. It must not POST.
- Missing cloud keys skip. They must not fall through into the keyless Ollama call unless the YAML chain actually lists `ollama`.
- HTTP `401` and `403` from Ollama abort the stage (`run_configured_llm_stage` raises on `HTTP401` / `HTTP403`). HTTP `400`, `404`, and `410` fail that route immediately and may use a later fallback. HTTP `500` with `retries=0` does not sleep and does not POST Ollama twice.
- `CUSTOM_CODER_CMD` unset, blank, or bad quoting raises `CoderFallbackError` before `subprocess.run`, so `CoderRouter` can try the next coder. `CoderError` from a protected path still does not fall through (`_is_fallback_error` is false for `CoderError`).
- A `custom_cli` process that moves `HEAD` still raises `CoderError` (`custom CLI must leave changes uncommitted`) and does not commit. A zero-diff tree still raises `CoderFallbackError`.
- Fix mode without `pr_head_ref` still raises `RuntimeError` before the subprocess. Dispatch without `github_token` or `target_dir` still raises `RuntimeError`.
- Idempotent re-run: building the Ollama route does not write files. Prompt-file cleanup runs in `finally` on success and on failure.

| Step | File | Change |
|---|---|---|
| 1 | `engine/factory_engine/config.py` | Add `"ollama"` to `StageProviderLLM`. In `_validate_stage_provider`, validate LLM stages with `set(get_args(StageProviderLLM))` the same way coder stages use `get_args(StageProviderCoder)`, so the literal and the validator cannot drift. Keep the existing `ValueError` text (`Invalid LLM provider` / `Invalid coder provider`) and `sorted(allowed)`. Do not add `ollama` to `StageProviderCoder`. Leave `resolve_llm_stage`, `resolve_coder_routes`, `resolve_coder_stage`, and `load_config` signatures unchanged. |
| 2 | `engine/factory_engine/stage_routing.py` | Add `"ollama": "qwen2.5-coder:14b"` to `_PROVIDER_DEFAULT_MODELS`. In `llm_provider_to_route`, before `return None`, handle `provider == "ollama"`: resolve the base URL from `os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434/v1")`, and if the stripped value is empty use the same default. Parse the scheme with `urllib.parse.urlparse`. If the scheme is not `http` or `https`, or there is no network location, return `None`. Otherwise return `RouteConfig(name="stage-ollama", adapter="openai_compat", base_url=stripped_base, model=resolved_model, api_key_env="", api_key_optional=True, max_tokens=8192, timeout_sec=180.0, retries=0, backoff_sec=10.0)`. Do not change `gemini`, `groq`, `nvidia`, `openrouter`, `openai`, or `openai_compat` branches. `expand_llm_stage_chain` already copies a positive stage `timeout_sec` onto the route; leave that function in place. |
| 3 | `engine/factory_engine/llm/models.py` | Add `api_key_optional: bool = False` on `RouteConfig` after `api_key_env`. Do not change `AdapterName`, `LLMResponse`, `DEFAULT_PROFILES_CONFIG`, or existing route constructors. |
| 4 | `engine/factory_engine/llm/client.py` | In `_run_waterfall`, set `api_key = ""`. If `route.api_key_env` is non-empty, set `api_key = os.environ.get(route.api_key_env, "").strip()`. If `api_key` is empty and `route.api_key_optional` is false, append the existing `[SKIP] {route.name}: {route.api_key_env} not configured` line and `continue`. In `OpenAICompatAdapter.invoke`, start headers as `Content-Type: application/json` and add `Authorization: Bearer {api_key}` only when `api_key` is non-empty. Do not change `GeminiAdapter` or `OpenAIResponsesAdapter`. Do not log the key, the bearer header, or the prompt. Leave `_FATAL_CODES`, `_TRANSIENT_CODES`, and `generate_from_routes` signatures as they are. |
| 5 | `engine/factory_engine/coders/custom_cli.py`, `git_ops.py`, `gemini_cli.py`, `router.py` | No behavioral edit. Confirm `subprocess.run` in `custom_cli.py` is called with an argv list and without `shell=True`, and that the prompt file is unlinked in `finally`. Confirm `GeminiCliCoder` still delegates branch, protected-path, commit, and PR work to `git_ops`. If a test in step 6 shows a real gap against acceptance criteria 8–9, patch only that gap inside `custom_cli.py` without forking a second git implementation. |
| 6 | `engine/tests/test_local_adapters.py` | New offline module. Cover acceptance criteria 1–9: `respx` for plan and review `llama3.3` with a keyless environment; default model and timeout; YAML `timeout_sec` override; blank and non-http `OLLAMA_BASE_URL`; `load_config` accept/reject; cloud-key skip; `401` aborts the chain; `404` and single-shot `500` reach a mocked fallback; `CustomCliCoder` argv list, no `shell=True`, protected path blocks commit, prompt file unlinked on success and on non-zero exit, `mode="feature"` opens a PR, `mode="fix"` does not. Monkeypatch `subprocess.run` and git/PR boundaries. Do not open a socket to port 11434. Leave `engine/tests/test_custom_cli.py` and `engine/tests/test_git_ops.py` in place. |
| 7 | `docs/guides/local-models-and-coders.md` | New guide. Include a target-repo YAML sample for `stages.plan` and `stages.review` with `provider: ollama`, an optional `model`, optional `timeout_sec`, and a `fallback` entry. State the env default, keyless header rule, scheme limit, and that the default profile waterfall is unchanged. Include a `stages.code` / `stages.fix` sample with `provider: custom_cli`, the `CUSTOM_CODER_CMD` placeholder rule, no shell, and immutable protected paths. Link `docs/guides/coder-providers-and-fallback.md` for Aider, Codex CLI, and Claude Code templates. No secrets. |

### Requirement traceability

| Deliverable | Step | Acceptance criteria |
|---|---|---|
| 1. `ollama` on plan/review, `openai_compat`, base URL, default model, 180s timeout, optional key | 1, 2, 3, 4 | 1, 2, 3, 4, 5, 6 |
| 2. `custom_cli` registry, safe argv, protected paths, feature and fix, shared `git_ops` | 5, 6 | 5, 8, 9, 10 |
| 3. `engine/tests/test_local_adapters.py` and `docs/guides/local-models-and-coders.md` | 6, 7 | 1–11 |

## 5. Verification, Risks & Rollback

- **Verification:**
  - `cd engine && uv run ruff check . && uv run pytest -v`
  - Do not run `npm run lint`, `npx tsc --noEmit`, `npm run build`, or `npm test`. This plan does not touch `src/`.
  - Do not run workflow YAML parsing or `actionlint`. This plan does not touch `.github/workflows/**`.
  - Confirm `git diff --name-only` against `main` stays inside the owned paths plus this plan pair.
- **Risks & Mitigations:**
  - **Auth / secrets:** Cloud routes stay fail-closed on a missing key because `api_key_optional` defaults to `False`. The keyless path omits `Authorization` instead of sending a placeholder. Do not log `api_key`, `Authorization`, `GITHUB_TOKEN`, `CUSTOM_CODER_CMD`, or prompt bodies. `git_ops.scrub_cli_secrets` and `SECRET_ENV_KEYS` stay as they are.
  - **SSRF / untrusted config:** The base URL comes from the runner env, not from YAML. Non-`http`/`https` values do not POST. A pull request can still select `provider: ollama` in the target `.agent-factory.yml`, which will call the runner's `OLLAMA_BASE_URL` or localhost. That matches other stage providers, which already trust target stage YAML. Do not add `ollama` to the default profile, so an untouched config never calls localhost.
  - **Timeouts:** The route timeout is 180s with `retries=0`, overridable by stage `timeout_sec`. `httpx.Timeout` stays explicit. No new unbounded loop. `global_timeout_sec` on the profile (default `540`) still bounds `generate_from_routes`. CLI coder timeouts stay on `resolve_cli_timeout` (`CODER_FALLBACK_TIMEOUT_SEC`, then route, then 600). Do not raise workflow job timeouts.
  - **Backward compatibility:** Existing `cursor` and `gemini_cli` constructors, `DEFAULT_ORDER`, and cloud skip messages stay. `RouteConfig` gains one defaulted field, so current constructors and `llm_profiles` JSON remain valid. `custom_cli` stays out of the implicit coder chain.
  - **Schema / migration:** No Drizzle change and no `drizzle-kit push`. Rollback does not touch Neon.
  - **Protected paths:** `enforce_protected_paths` still unions immutable `.github/workflows/**` and `.agent-factory.yml` with configured patterns, including both rename ends. This plan does not edit those protected files.
  - **Command injection:** `CUSTOM_CODER_CMD` is split with `shlex.split` and placeholders are replaced per token. `subprocess.run` must not receive `shell=True`. A failing test that only string-matches the template is not enough; assert the argv type and the absence of `shell=True`.
  - **External dependency:** Tests mock HTTP and subprocess. A missing local Ollama daemon is a stage failure or fallback, not an import error.
- **Rollback:** Revert the merge commit. There is no migration and no workflow edit. Targets that do not set `provider: ollama` or `provider: custom_cli` behave as before. Targets that already set `custom_cli` keep working as soon as this commit is reverted only if `custom_cli` was already on `main`; if `main` already contains `custom_cli`, reverting only the Ollama files is sufficient. Prefer reverting the whole commit. In-flight runs that already selected `ollama` will fail closed on the previous engine with `Invalid LLM provider`, which does not write partial plan files outside the existing stage error path.

```json plan-manifest
{
  "plan_id": "20261209-053231-os-08-local-llm-cli-coder-adapters",
  "slug": "os-08-local-llm-cli-coder-adapters",
  "requirement": "Add an ollama provider for stages.plan and stages.review that uses the openai_compat adapter against OLLAMA_BASE_URL (default http://localhost:11434/v1), default model qwen2.5-coder:14b, a 180s timeout, and no API key. Add RouteConfig.api_key_optional so local routes run keyless while cloud routes with missing keys still skip. Keep custom_cli as an opt-in coder on the existing git_ops helpers, with offline tests and a local-models guide. Do not edit workflows, schema, proxy, or root .agent-factory.yml.",
  "tasks": [
    {
      "id": "task-local-llm-cli-adapters",
      "title": "Add Ollama plan/review routes and lock local coder tests",
      "type": "engine",
      "description": "Accept ollama on stages.plan and stages.review only, map it to openai_compat with a keyless RouteConfig, and skip non-http(s) base URLs. Preserve cursor, gemini_cli, DEFAULT_ORDER, and the existing custom_cli/git_ops implementation. Add offline tests in engine/tests/test_local_adapters.py and docs/guides/local-models-and-coders.md.",
      "depends_on": [],
      "owned_paths": [
        "engine/factory_engine/config.py",
        "engine/factory_engine/stage_routing.py",
        "engine/factory_engine/llm/models.py",
        "engine/factory_engine/llm/client.py",
        "engine/tests/test_local_adapters.py",
        "docs/guides/local-models-and-coders.md"
      ],
      "skills": ["fullstack-next"],
      "acceptance_criteria": [
        "stages.plan and stages.review with provider ollama and model llama3.3 succeed through run_configured_llm_stage with no API key and no Authorization header against a mocked localhost:11434/v1/chat/completions",
        "Omitted ollama model resolves to qwen2.5-coder:14b, timeout_sec defaults to 180 and honors stage timeout_sec, and a non-http OLLAMA_BASE_URL yields no HTTP route",
        "Cloud routes with api_key_optional false still skip when the key env var is unset; HTTP 401 from ollama aborts the chain; HTTP 404 fails over",
        "custom_cli stays opt-in, runs argv via shlex without shell=True, blocks protected paths before commit, unlinks the prompt file, and supports feature and fix modes",
        "docs/guides/local-models-and-coders.md documents ollama and custom_cli with no secrets",
        "cd engine && uv run ruff check . && uv run pytest -v passes offline"
      ]
    }
  ]
}
```
