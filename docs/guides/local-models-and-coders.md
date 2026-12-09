# Local models and coders

Use these options in a **target repository** `.agent-factory.yml` when you run plan/review against a local OpenAI-compatible server or want an opt-in shell-free custom coding CLI. The Agent Factory default profile waterfall on `agent-factory` itself is unchanged—`ollama` is not added there.

## Plan and review with Ollama (`provider: ollama`)

Ollama exposes an OpenAI-compatible chat API. The engine maps `ollama` to the `openai_compat` adapter with:

- **Base URL:** `OLLAMA_BASE_URL` on the runner (default `http://localhost:11434/v1`). Trailing slashes are stripped before requests. Only `http` and `https` schemes are allowed; `file:`, `javascript:`, or other schemes disable the route without posting.
- **Default model:** `qwen2.5-coder:14b` when `model` is omitted.
- **Timeout:** `180` seconds on the route (`retries=0`), overridable per stage with `timeout_sec`.
- **Auth:** No API key is required. When the route runs keyless, the client **omits** the `Authorization` header (it does not send `Bearer ollama` or an empty bearer token).

Example target config:

```yaml
stages:
  plan:
    provider: ollama
    model: llama3.3          # optional; default qwen2.5-coder:14b
    timeout_sec: 120         # optional; overrides 180s route default
    fallback:
      - provider: gemini
        model: gemini-3.8-flash
  review:
    provider: ollama
    fallback:
      - provider: groq
```

`ollama` is valid only on `stages.plan` and `stages.review` (including fallback entries). It is rejected on `stages.code` and `stages.fix`.

Cloud providers still require their usual API key environment variables. Routes with a missing key are skipped unless the route is explicitly key-optional (Ollama only).

## Code and fix with `custom_cli`

`custom_cli` remains **opt-in** and is not part of the implicit coder order (`cursor` → `gemini_cli`). Configure it only when you intend to run a local tool.

Set **`CUSTOM_CODER_CMD`** on the runner (repository secret or CI variable—never in YAML). The command must include the `{prompt_file}` placeholder. The engine tokenizes the value with `shlex.split`, substitutes placeholders per token, and runs `subprocess.run` with an **argv list** (never `shell=True`). The prompt file is created outside `target_dir` and removed in a `finally` block.

Example:

```yaml
stages:
  code:
    provider: custom_cli
    model: gpt-4o            # optional; required if the template uses {model}
    fallback:
      - provider: gemini_cli
  fix:
    provider: custom_cli
```

Protected paths are always enforced before commit, including immutable **`.github/workflows/**`** and **`.agent-factory.yml`**, plus any `protected_paths` from config. Violations raise before commit or PR creation.

For Aider, Codex CLI, Claude Code, and fallback behavior between coders, see [Coder providers and fallback](coder-providers-and-fallback.md).
