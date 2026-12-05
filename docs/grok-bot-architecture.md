# Personal Grok Conversation Bot — Architecture Notes

> Captured from a voice-call architecture discussion (2026-12-04). Status: exploratory design notes, not an approved plan.

## 1. Overall shape

```
┌──────────────┐   HTTPS (JSON / SSE)   ┌───────────────────────────┐   HTTPS + Bearer key   ┌──────────────┐
│  Chat UI     │ ─────────────────────▶ │  Chat service (backend)   │ ─────────────────────▶ │  xAI API     │
│  (front end) │ ◀───────────────────── │  POST /api/chat           │ ◀───────────────────── │  Grok models │
└──────────────┘                        │  ├─ config layer          │                        └──────────────┘
                                        │  ├─ router + fallback     │ ──▶ optional fallback providers
                                        │  └─ provider adapters     │     (OpenAI-compatible, Groq, local…)
                                        └───────────────────────────┘
```

- **Backend chat service** exposes a single chat endpoint (e.g. `POST /api/chat`) that accepts a persona/stage name plus the message history and returns the assistant reply (optionally streamed).
- **xAI integration**: the primary provider is the xAI API for Grok models. The xAI API is OpenAI-compatible (`https://api.x.ai/v1`, chat completions), authenticated with an API key sent as a Bearer token. The key lives server-side only (e.g. `XAI_API_KEY` env var / secret store) and is never shipped to the browser.
- **Config layer** maps each *stage* or *persona* (e.g. `default`, `coder`, `summarizer`, `casual`) to:
  - a `provider` (e.g. `xai`),
  - a `model` name,
  - an ordered `fallback` chain of `{provider, model}` entries,
  - optional per-route settings such as `timeout_sec`, temperature, and system prompt.

Illustrative config (example values only):

```yaml
personas:
  default:
    provider: xai
    model: <grok-model-name>
    timeout_sec: 60
    fallback:
      - provider: xai
        model: <smaller-grok-model-name>
      - provider: openai_compat      # any OpenAI-compatible endpoint
        model: <fallback-model-name>
  coder:
    provider: xai
    model: <grok-code-model-name>
    fallback:
      - provider: groq
        model: <fallback-model-name>
```

## 2. Front end

A simple chat UI (e.g. a single Next.js page or lightweight SPA) that:
- keeps the conversation history in client state,
- lets the user pick a persona/stage,
- calls the backend chat endpoint and renders the (streamed) reply.

The UI holds no provider keys and has no routing logic; everything model-related sits behind the endpoint.

## 3. Key insight: routing and fallback is the hard part

Calling a single Grok model is easy. The real engineering is in the router:
- resolving persona/stage → primary `{provider, model}`,
- walking the ordered fallback chain on retryable failures (timeouts, 429/5xx, missing key/route),
- per-route timeouts and skipping routes whose credentials are absent,
- recording which provider/model actually answered (telemetry, "fallback occurred" flags).

This mirrors the **AgentFactory engine's per-stage provider-plus-model config pattern** in `.agent-factory.yml`, where each SDLC stage declares a primary provider/model and an ordered fallback list:

```yaml
# from the AgentFactory repo's .agent-factory.yml (abridged)
stages:
  plan:
    provider: cursor
    model: claude-opus-5-5
    fallback:
      - provider: groq
        model: openai/gpt-oss-120b
      - provider: gemini
  review:
    provider: gemini
    fallback:
      - provider: groq
        model: openai/gpt-oss-120b
```

For the Grok bot, "stage" becomes "persona", and `xai` becomes the primary provider.

## 4. Reuse from the existing engine stage-config approach

The design can reuse the engine's existing pieces rather than starting over:
- **Schema**: `engine/factory_engine/config.py` — `StagesConfig` / `StageRouteConfig` (`provider`, `model`, `fallback: [StageFallbackEntry{provider, model}]`, with shorthand string fallbacks normalized) and provider validation. Rename stages → personas and add `xai` as a provider.
- **Routing/fallback**: the LLM stage routing and orchestration in `engine/factory_engine/llm/` (`models.py` `RouteConfig`, `client.py`, `stage_orchestrator.py`, `telemetry.py`) already implement ordered fallback, key-presence skipping, and telemetry. An `xai` route can reuse the OpenAI-compatible client path with `XAI_API_KEY`.
- **Related backlog**: OS-08 (Local LLM & CLI Coder Adapters) adds `ollama` and optional-API-key routes, which a personal bot could also use for a local fallback.

## Open questions
- Streaming (SSE) vs. single response for v1.
- Where conversation history persists (client only vs. a small DB).
- Whether the bot service lives inside this repo (as a package reusing `factory_engine`) or as a separate app that vendors the config/router pattern.


## Local Voice Agent Vision

Additional requirements captured later in the same call.

1. **Motivation: cost.** Current hosted-assistant usage is expensive. The goal is a local / self-hosted alternative the caller controls and pays for only at the model level.
2. **Voice-first.** It is a voice agent the caller can talk to. The backend receives spoken instructions (speech-to-text), interprets them, and initiates the corresponding API calls, replying back by voice (text-to-speech).
3. **Fully flexible model choice.** Any purchased model (e.g. Grok via the xAI API) or any local model (via Ollama or a similar local runtime) can be used, selectable per use case. This reuses the persona → `{provider, model, fallback}` config layer above: for example, a local Ollama model for everyday or private tasks, Grok for harder reasoning, and a fallback chain across both.
4. **Local, private context.** Conversation history, memory and any personal context stay local to the caller's machine / self-hosted backend. Only the prompt for a given request is sent to a remote model, and only when a remote provider is chosen for that use case.
5. **Backend orchestration.** Instruction-taking and tool calling live in the backend, in the same pattern as the current assistant loop: receive the instruction, let the selected model plan and call tools (APIs), feed the results back, and respond, all behind the chat/voice endpoint. The front end (voice or chat UI) stays thin.

```
mic ──▶ STT ──▶ backend orchestrator ──▶ router (persona → provider/model/fallback) ──▶ xAI Grok | Ollama (local) | …
                  │   ▲                                                           
                  ▼   │ tool results
               tool / API calls
                  │
speaker ◀── TTS ◀─┘ reply
```

Open questions for this section:
- Which speech-to-text and text-to-speech engines to use (local vs. hosted).
- Which tools/APIs the voice agent can call in v1, and how actions are confirmed before they run.
- Where local context and memory are stored and how they are encrypted.
