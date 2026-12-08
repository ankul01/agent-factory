# Voice Assistant HLD v3: Voice Front Door + Jev Cloud Decision Router

> **Status:** Draft for review (Dec 8, 2026). Design only. Nothing here is implemented.
> **Version:** v3. See [Version history](#1-version-history).
> **Naming:** The TypeSafe AI decision model is always written **Jev (TypeSafe AI)**.
> **Labels used below:** **[Source]** means the point comes from earlier design work in this conversation thread (EM orchestrator HLD Rev 3, the proposed LFM front-door changes, the Liquid AI LFM3 research, the Jev (TypeSafe AI) 1.14.0 facts, or the Jev (TypeSafe AI) decision-flow design). **[Proposal]** or **[Assumption]** means a new suggestion in this draft that still needs Ankul's decision. **[Illustrative]** marks example values, such as scores and timings, that were not measured.

---

## 1. Version history

**Versioning note.** Ankul asked for this document to be versioned against the two earlier voice assistant design docs in `ankul01/agent-factory`. A search on Dec 8, 2026 covered `main`, every branch, all pull-request refs and all issues. It did **not** find two prior files labelled as voice assistant HLD v1 and v2. Only one design doc in the repo covers the voice assistant: `docs/grok-bot-architecture.md`. It is on branch `cursor/docs-grok-bot-architecture-acbb`, in open PR #53, and is **not on `main`**. The second prior design, the EM orchestrator HLD Rev 3 (Dec 5, 2026), was written in chat and was never committed. The table below lists what was found. It does not assign v1 or v2 labels to either prior doc, because neither doc carries a version number.

| Order | Document | Location | Version / date | What it covered |
|---|---|---|---|---|
| Prior (earlier) | *Personal Grok Conversation Bot — Architecture Notes* | `docs/grok-bot-architecture.md` on branch `cursor/docs-grok-bot-architecture-acbb` (PR #53, open) | No version number. Captured from a voice-call discussion on **Dec 4, 2026**. Marked "exploratory design notes, not an approved plan". | A thin chat/voice front end in front of a backend chat service (`POST /api/chat`). The backend has a persona/stage config layer and a router with an ordered provider fallback (xAI Grok, OpenAI-compatible, Groq, local Ollama), reusing the AgentFactory engine's per-stage provider config. The appended **"Local Voice Agent Vision"** section sets out a cost-driven, voice-first, local or self-hosted agent: mic → STT → backend orchestrator → router → models → TTS → speaker. It keeps conversation history and personal context local, and says tool calling and instruction-taking live in the backend. |
| Prior (later) | *EM orchestrator HLD, Rev 3* | Not in the repo. Drafted and revised in chat; never committed. | **Rev 3, Dec 5, 2026** | Vision. An event bus with `started`, `progress`, `blocked`, `done` and `failed` events. A **shared-state layer as the centrepiece**: a common DB or bucket that both the orchestrator repo (planning) and the agent repo (specialists) read and write. An automation feedback loop. Four layers: intake, matching, supervision and decision. Stage order. One agent pipeline, where **review is an ordinary node, not a layer**. Read-only review surfaces. Orchestrator.inc as the starting point. An email customer agent example. Open questions. |
| **This doc** | *Voice Assistant HLD v3: Voice Front Door + Jev Cloud Decision Router* | `docs/design/voice-assistant-hld-v3-voice-front-door-jev-router.md` | **v3, Dec 8, 2026** | Adds the **local LFM voice front door lane** and the **Jev (TypeSafe AI) cloud decision router** on top of the Rev 3 shared-state, event-bus and pipeline design. Also adds `received` and `routed` bus events, a spoken return path, a front-door intake area in shared state, routing fallbacks, and a step-by-step real-time example. |

**What v3 changes, in short.** v3 keeps the Rev 3 centrepiece (shared state), the bus and the single pipeline with review as a node. It adds a local voice lane in front of them. A small Liquid AI LFM3 model on the device listens, acknowledges and hands off, but never plans. It also adds a hosted decision step: Jev (TypeSafe AI) scores typed questions against shared state and picks `local_simple`, `cloud_agent` or `escalate`. From the earlier voice notes, v3 keeps the voice-first, local-private-context and thin-front-end ideas. It narrows the local model's job to a front door instead of a general backend orchestrator.

---

## 2. Updated high-level components

```mermaid
flowchart LR
    U([User speaking])

    subgraph DEVICE["On device: voice app (third client)"]
        LFM["Local LFM voice front door<br/>Liquid AI LFM3 (1.7B text / Audio-2B)<br/>acknowledge + hand off, never plan<br/>offline queue, on-device privacy rules"]
    end

    subgraph CLOUD["Cloud"]
        BUS{{"Event bus<br/>received, routed,<br/>started, progress, blocked, done, failed"}}
        JEV["Jev (TypeSafe AI)<br/>hosted System One decision API<br/>scores typed questions<br/>picks local_simple / cloud_agent / escalate"]
        ORCH["Cloud orchestrator<br/>intake, matching, supervision, decision<br/>one agent pipeline (review = a node)"]
    end

    SS[("Shared state (centrepiece)<br/>+ front-door intake area")]

    U -- speech --> LFM
    LFM -- "transcript + intake record" --> SS
    LFM -- received --> BUS
    SS -- "intake + context snapshot" --> JEV
    JEV -- "route + scores -> routed" --> BUS
    BUS -- "routed: cloud_agent / escalate" --> ORCH
    BUS -- "routed: local_simple" --> LFM
    ORCH <-- "read / write work + results" --> SS
    ORCH -- "started / progress / blocked / done / failed" --> BUS
    BUS -- "spoken return path" --> LFM
    LFM -- spoken reply --> U
```

### 2.1 Local LFM voice front door (new in v3)

| Aspect | Design |
|---|---|
| Role | The voice lane's entry point. It **listens, transcribes, acknowledges and hands off. It never plans.** [Source: proposed LFM front-door changes] |
| Model | Small Liquid AI LFM3 models, **LFM3-1.7B** (text) and **LFM3-Audio-2B** (audio), running locally at about **50 ms to first token**. [Source: Liquid AI LFM3 research] |
| Where it lives | In the **voice app**, as a **third client** alongside the orchestrator repo and the agent repo. It uses a **scoped token** limited to writing intake and reading its own results. [Source: proposed LFM front-door changes] |
| Offline | Has an **offline queue**. When the cloud can't be reached, requests are stored on the device and sent later. [Source: proposed LFM front-door changes] |
| Privacy | **On-device privacy rules** decide what may leave the device. Audio stays on the device; only the transcript (text) goes to the cloud. [Source: proposed LFM front-door changes; Jev (TypeSafe AI) accepts text and image only] |
| Local answers | For `local_simple` routes, the front door answers directly on the device. [Proposal: follows from the route name] |

### 2.2 Jev (TypeSafe AI) cloud decision router (new in v3)

| Aspect | Design |
|---|---|
| What it is | A **hosted** System One decision API: `POST https://api.typesafe.ai/v1/systemone` with **Bearer** auth. [Source: Jev (TypeSafe AI) 1.14.0 facts] |
| Job | **Scores typed questions against shared state** and picks one route: **`local_simple`**, **`cloud_agent`** or **`escalate`**. It can also return fetch scores. [Source: Jev (TypeSafe AI) decision-flow design] |
| Question types | **Choice** questions are single-select (the route). **Noul** questions return a **0–1 score**. [Source: Jev (TypeSafe AI) facts] |
| Input | Text and image only. **No audio**, so the LFM transcript is what gets sent. [Source: Jev (TypeSafe AI) facts] |
| Context | 64k tokens by default, up to 262k. [Source: Jev (TypeSafe AI) facts] |
| Latency | About **70–500 ms**. [Source: Jev (TypeSafe AI) facts] |
| Price | **$0.042 per million input tokens**; output is free. A 50-decision session costs about **$0.0015–$0.017**. [Source: Jev (TypeSafe AI) facts] |
| Region / SLA | **US-only processing**. **No published SLA**. [Source: Jev (TypeSafe AI) facts] |
| Who calls it | [Proposal] A thin cloud-side caller (part of the cloud orchestrator's matching layer) reads the intake record from shared state, builds the typed questions, calls Jev (TypeSafe AI) and writes back the route. The earlier proposal said the simple-vs-complex decision stays in the cloud matching layer. |

### 2.3 Cloud orchestrator (from Rev 3, unchanged in role)

- Plans and supervises work. It owns planning, while the agent repo owns the specialists. [Source: Rev 3 §3]
- Has four layers: **intake, matching, supervision and decision**. [Source: Rev 3 §5]
- Runs **one agent pipeline**, where **review is an ordinary node**, not a separate layer. [Source: Rev 3 §7]
- v3 change: it now receives voice-originated work as a `routed` event with route `cloud_agent` or `escalate`, instead of only through its earlier inputs. [Proposal on how the new events connect to it]

### 2.4 Event bus (Rev 3 bus + v3 additions)

| Event | Since | Meaning |
|---|---|---|
| `started`, `progress`, `blocked`, `done`, `failed` | Rev 3 | Lifecycle of orchestrated work. [Source] |
| `received` | **v3** | The front door has captured a user utterance and written it to the front-door intake. [Source: proposed LFM front-door changes] |
| `routed` | **v3** | Jev (TypeSafe AI) has scored the request and a route has been chosen. [Source: proposed LFM front-door changes] |
| Spoken return path | **v3** | Results (`done`, `failed`, `blocked`) flow back to the front door, which speaks them to the user. [Source: proposed LFM front-door changes] |

### 2.5 Shared state (Rev 3 centrepiece + v3 intake)

- A common DB or bucket that all clients read and write, replacing direct handoffs. [Source: Rev 3 §3]
- **New in v3: a front-door intake area.** It holds each voice request's transcript, timestamp, device/session id, route decision, Jev (TypeSafe AI) scores, and a pointer to the result. [Source: proposed LFM front-door changes; field list is a Proposal]
- Also new in v3: records for the offline queue, and the on-device privacy rules. [Source: proposed LFM front-door changes]

---

## 3. How the components connect: end-to-end flow

**Evolution from the prior designs.**
- **Earlier voice notes (Dec 4):** speech went mic → STT → backend orchestrator → provider router → model → TTS. One backend did everything.
- **Rev 3 (Dec 5):** direct handoffs were replaced by **shared state** as the centrepiece, with an **event bus** reporting lifecycle events. The design was split into intake, matching, supervision and decision layers in one pipeline.
- **v3 (this doc):** the voice path is split into two lanes. A **local lane** (the LFM front door) handles listening, acknowledging, simple answers and speaking. A **cloud lane** handles decisions and heavy work. Jev (TypeSafe AI) sits in the cloud matching step and decides which lane handles each request. The two lanes meet only through shared state and the bus.

**Steps of one request (v3):**

1. **Speak.** The user talks to the voice app.
2. **Local capture.** The LFM front door transcribes the speech on the device and gives a short spoken acknowledgement. It does not plan or act.
3. **Intake.** The front door writes the transcript to the **front-door intake area** in shared state, using its scoped token, and emits **`received`** on the bus. If the device is offline, the request waits in the offline queue.
4. **Decision.** The cloud-side caller reads the intake record plus a small context snapshot from shared state. It sends typed questions (a Choice question for the route, optionally Noul scores) to **Jev (TypeSafe AI)**.
5. **Route.** Jev (TypeSafe AI) returns a route and scores. The caller writes them to the intake record and emits **`routed`**.
   - `local_simple` → the front door answers on the device.
   - `cloud_agent` → the cloud orchestrator runs the request through its pipeline.
   - `escalate` → the request is held for Ankul (for example, anything that would merge, deploy or send something). [Proposal: the definition of escalate]
6. **Work.** The cloud orchestrator does the work, writing progress to shared state and emitting `started` / `progress` / `blocked` / `done` / `failed`. Review, if needed, is a normal node in the pipeline.
7. **Return.** Through the **spoken return path**, the front door reads the result from shared state and speaks it to the user.

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant LFM as Local LFM voice front door<br/>(voice app, on device)
    participant SS as Shared state<br/>(front-door intake)
    participant BUS as Event bus
    participant JEV as Jev (TypeSafe AI)<br/>hosted decision API
    participant ORCH as Cloud orchestrator

    User->>LFM: speaks request
    LFM->>LFM: transcribe locally, speak acknowledgement
    LFM->>SS: write transcript to front-door intake
    LFM->>BUS: received
    BUS->>JEV: intake + context snapshot (text only)
    JEV-->>BUS: route (Choice) + scores (Noul)
    BUS->>SS: store route + scores
    BUS-->>BUS: routed
    alt local_simple
        BUS->>LFM: routed: local_simple
        LFM->>User: spoken local answer
    else cloud_agent
        BUS->>ORCH: routed: cloud_agent
        ORCH->>SS: read intake, write progress / result
        ORCH->>BUS: started / progress / done
        BUS->>LFM: spoken return path (result)
        LFM->>User: spoken result
    else escalate
        BUS->>ORCH: routed: escalate
        ORCH->>SS: mark for Ankul's decision
        BUS->>LFM: spoken return path (needs your decision)
        LFM->>User: spoken notice
    end
```

---

## 4. Real-time example: OS-04 plan PR check (routed to `cloud_agent`)

**Scenario.** Ankul says: *"Check whether the OS-04 plan PR is ready and summarise what's blocking it."*

All timings below are **[Illustrative] estimates**, not measurements. The only sourced latency figures are LFM3 at about 50 ms to first token (local) and Jev (TypeSafe AI) at about 70–500 ms. The network round trip from India to the US-hosted Jev (TypeSafe AI) is not included and is still unmeasured (see §6).

| # | Time (est.) | Component | What happens |
|---|---|---|---|
| 1 | 0.0 s | User | Ankul finishes saying the request. |
| 2 | ~0.05–0.5 s | **Local LFM voice front door** | Transcribes the speech on the device (first token about 50 ms [Source]) and speaks an acknowledgement, for example *"Got it, checking the OS-04 plan PR."* [Illustrative wording] It does **not** decide what to do. |
| 3 | ~0.5–0.8 s | Front door → **Shared state** → **Event bus** | Writes the transcript to the **front-door intake area** with its scoped token. The bus emits **`received`**. |
| 4 | ~0.8–1.0 s | Cloud caller (matching layer) [Proposal] | Reads the intake record and a small context snapshot (for example, the list of open plan PRs) from shared state. It builds typed questions for Jev (TypeSafe AI). |
| 5 | ~1.0–1.5 s | **Jev (TypeSafe AI): routing decision** | Scores the questions and returns **`cloud_agent`**. See the example question below. The route and scores are written to the intake record, and the bus emits **`routed`**. |
| 6 | ~1.5 s onward | **Cloud orchestrator** | Picks up `routed: cloud_agent` and emits `started`. It looks up the OS-04 plan PR and its review and check status in read-only mode. It summarises what is blocking it. If a review node is part of the pipeline, it runs as an ordinary node. |
| 7 | later (depends on the work) | Cloud orchestrator → Shared state → Event bus | Writes the summary to shared state and emits `done`. |
| 8 | after `done` | **Spoken return path** → Front door → User | The front door reads the result and speaks it, for example: *"The plan PR for OS-04 is still waiting on review. Here's what's blocking it: …"* [Illustrative wording and content. This is not a live status check.] |

**Jev (TypeSafe AI) routing decision at step 5 [Illustrative example]:**

```text
Choice question (single-select):
  "Which lane should handle this request?"
  Options: local_simple | cloud_agent | escalate
  Request transcript: "Check whether the OS-04 plan PR is ready and
                       summarise what's blocking it."
  Context from shared state: open plan PRs and their review status (snapshot)

Example result:
  route       = cloud_agent
  confidence  = 0.82          (illustrative)
  Noul scores = needs_repo_or_pr_lookup: 0.91   (illustrative)
                answerable_locally:      0.08   (illustrative)
```

Why `cloud_agent`: the request needs a live lookup of a PR's review state and a summary of blockers. That is cloud work that the local front door should not plan or do. The confidence (0.82) is above the 0.5 threshold, so no fallback applies.

**Contrast: a `local_simple` case.** Ankul says *"Repeat that"* or *"What time is it?"* If the answer is already in the local context or recent conversation on the device, Jev (TypeSafe AI) returns `local_simple` and the LFM front door answers directly. No cloud orchestrator work is needed. [Illustrative]

**Contrast: an `escalate` case.** Ankul says *"Merge the OS-04 plan PR."* [Proposal] This should go to `escalate`, because merging is Ankul's decision. The front door then says it needs his confirmation. The escalate definition still needs to be agreed (see §6).

---

## 5. Fallbacks

All fallbacks send the request to **`cloud_agent`**, so a request is never dropped because the decision step failed. [Source: Jev (TypeSafe AI) decision-flow design]

| Condition | Behaviour |
|---|---|
| **Low confidence** | If Jev (TypeSafe AI)'s confidence is **below 0.5**, route to `cloud_agent`. [Source] |
| **Timeout** | If Jev (TypeSafe AI) does not answer within **800 ms**, route to `cloud_agent`. [Source] |
| **Circuit breaker** | Trips after **3 failures in 60 s**. While it is open, skip Jev (TypeSafe AI) and route to `cloud_agent`. [Source] |
| Device offline | The front door keeps the request in the **offline queue** and sends it when connectivity returns. [Source: proposed LFM front-door changes] The front door can still acknowledge locally. [Proposal] |

```mermaid
flowchart TD
    A[Intake record in shared state] --> B{Circuit breaker open?<br/>3 failures in 60 s}
    B -- yes --> C[cloud_agent]
    B -- no --> D[Call Jev TypeSafe AI<br/>800 ms timeout]
    D -- timeout / error --> C
    D -- answer --> E{Confidence >= 0.5?}
    E -- no --> C
    E -- yes --> F[Use Jev route:<br/>local_simple / cloud_agent / escalate]
```

---

## 6. Open questions

1. **Measure Jev (TypeSafe AI)'s real response latency from India before building.** Processing is **US-only**, so the published 70–500 ms figure may not include the round trip from India. The **800 ms timeout** should be checked against measured p50/p95 latency from India. [Source: earlier suggestion to measure first]
2. **Misroute metric.** Track how often Jev (TypeSafe AI) sends a request to the wrong lane, for example `local_simple` when cloud work was needed, or `cloud_agent` for a trivial request. The earlier proposal kept a misroute metric for the simple-vs-complex decision. [Source]
3. **No published SLA.** Jev (TypeSafe AI) has no published SLA. The timeout and circuit breaker cover outages, but availability targets need to be set. [Source: facts; target is a Proposal]
4. **No audio input to Jev (TypeSafe AI).** It accepts text and image only, so **LFM's transcript** is what gets sent. Transcription errors in the front door will directly affect routing. [Source]
5. **Data leaving the device.** Transcripts sent to Jev (TypeSafe AI) are processed in the US. The on-device privacy rules need to define what may be sent. [Source: privacy rules; details are a Proposal]
6. **Definition of `escalate`.** Which requests must go to Ankul, for example merges, deploys or sends? [Proposal]
7. **Cost vs. the $0 free-tier rule.** AGENTS.md rule 3 sets a $0 free-tier limit. Jev (TypeSafe AI) is cheap (about $0.0015–$0.017 per 50-decision session [Source]) but not free. Confirm this is acceptable.
8. **Where the cloud-side caller lives.** Should the caller that builds Jev (TypeSafe AI) questions and writes `routed` be part of the cloud orchestrator's matching layer, or a separate small service? [Proposal]
9. **Version lineage.** The repo does not contain two prior docs labelled v1 and v2 (see §1). Ankul should confirm which earlier docs count as v1 and v2. [Proposal]

---

## 7. Sources

- *Personal Grok Conversation Bot — Architecture Notes*, `docs/grok-bot-architecture.md` (branch `cursor/docs-grok-bot-architecture-acbb`, PR #53), Dec 4, 2026, including "Local Voice Agent Vision".
- EM orchestrator HLD Rev 3 (Dec 5, 2026), drafted in chat and not committed.
- Proposed LFM voice front-door changes to the HLD, posted in chat and not applied.
- Liquid AI LFM3 research (LFM3-1.7B, LFM3-Audio-2B; about 50 ms to first token; local).
- Jev (TypeSafe AI) 1.14.0 facts and the Jev (TypeSafe AI) decision-flow design, from chat.
