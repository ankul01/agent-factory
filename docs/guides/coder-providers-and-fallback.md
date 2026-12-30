# Coder providers and fallback

Every SDLC stage (`plan`, `code`, `fix`, `review`) can be routed through `stages.<stage>` in `.agent-factory.yml` using `provider`, `model`, optional `timeout_sec`, and ordered `fallback`.

## Code and fix stages (default chain)

When `stages` or `stages.code` / `stages.fix` is omitted, the engine uses:

```yaml
# implicit default
provider order: cursor → gemini_cli
```

Example: `gemini_cli` primary with Cursor fallback:

```yaml
stages:
  code:
    provider: gemini_cli
    model: gemini-2.5-flash
    fallback:
      - provider: cursor
        model: composer-2.5
  fix:
    provider: gemini_cli
```

`fix` inherits `code` when `stages.fix` is absent.

## custom_cli

Run any owner-installed coding CLI via repository secret/variable `CUSTOM_CODER_CMD` (never in `.agent-factory.yml`):

```yaml
stages:
  code:
    provider: custom_cli
    model: gpt-4o
    fallback:
      - provider: gemini_cli
```

Example templates (tokenize with `shlex`, no shell):

| CLI | Example `CUSTOM_CODER_CMD` |
|-----|---------------------------|
| Aider | `aider --yes --model {model} --message-file {prompt_file}` |
| Codex CLI | `codex --approval-mode full-auto -m {model} -f {prompt_file}` |
| Claude Code | `claude -p --dangerously-skip-permissions --model {model} {prompt_file}` |

Rules:

- Never embed API keys or tokens inside `CUSTOM_CODER_CMD`; use repository secrets mapped into the process environment (for example `OPENAI_API_KEY`) instead.
- `{prompt_file}` is required; `{model}` only when the route supplies a model.
- The command must leave changes **uncommitted**; the engine commits and pushes.
- Protected paths always include `.github/workflows/**` and `.agent-factory.yml`.

## Provider registry

| Provider | Secret / env |
|----------|----------------|
| `cursor` | `CURSOR_API_KEY` |
| `gemini_cli` | `GEMINI_API_KEY` |
| `custom_cli` | `CUSTOM_CODER_CMD` plus keys your CLI reads (e.g. `OPENAI_API_KEY`) |

## CLI timeout precedence

For `gemini_cli` and `custom_cli` subprocess timeouts:

1. `CODER_FALLBACK_TIMEOUT_SEC` (repo variable/secret)
2. `GEMINI_CLI_TIMEOUT_SEC` (alias, **gemini_cli only**)
3. Route `timeout_sec` in `.agent-factory.yml`
4. Stage default (`cli_timeout_sec`: 720 trigger-coder, 540 code-fix)
5. `600`

Invalid env or config timeout values are ignored. Keep the sum of CLI timeouts within the reusable workflow job budget (15 minutes for trigger-coder).

## Planner / revise model precedence

For every planner and revise provider, the primary route uses:

1. Non-empty workflow `model` input
2. Non-empty `PLAN_MODEL`
3. Configured `stages.plan.model`

Fallback providers keep their own configured models. HTTP planner and revise paths receive `PLAN_MODEL` when the workflow `model` input is empty.

## Fallback vs fatal errors

| Error | Behavior |
|-------|----------|
| `CoderFallbackError` | Try next provider (CLI missing, timeout, no changes, bad `CUSTOM_CODER_CMD` template) |
| `CoderError` | Stop (protected path violation, custom CLI committed on its own) |
| Cursor `401` / `403` | Stop (auth failure) |

## Reusable coder workflows

`.github/workflows/reusable-trigger-coder.yml` and `reusable-code-fix.yml` grant `contents: write` so `gemini_cli` / `custom_cli` fallbacks can push with `github.token`. Bootstrap templates document required secrets via `secrets: inherit` header comments. Targets still pinned to published `@v1` reusable workflows keep the tag’s `contents: read` intersection until a later release.

## Rollback

To revert a `custom_cli` experiment safely, remove `provider: custom_cli` (and any `custom_cli` fallback entries) from `stages.code` / `stages.fix` in `.agent-factory.yml` **before** merging a revert commit that rolls back the engine to a build without `custom_cli` support. Otherwise config validation fails with `Invalid coder provider` when the reverted YAML still names `custom_cli`. Removing the provider first also avoids dispatch reading `CUSTOM_CODER_CMD` on the old configuration.

## OS-08 closure

Delivered here: `custom_cli`, shared `git_ops`, per-stage coder config, timeout hardening. Still pending: `ollama` adapter and optional-API-key plan/review routes.