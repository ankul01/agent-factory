# Agent Factory

Agent Factory is a single-admin **control plane** (Next.js 16, Drizzle ORM, Neon Postgres, Tailwind v4) plus a Python **`factory-engine`** that drives plan → code → review → QA → fix loops through reusable GitHub Actions workflows. A typical requirement flows: **Plan → Human Approve → Code → AI Review → QA → Auto-Fix → Deploy** (or **Local** when the target repo uses `deploy_mode: local`). Humans always merge.

```mermaid
flowchart LR
  Plan --> Approve[Human Approve]
  Approve --> Code
  Code --> Review[AI Review]
  Review --> QA
  QA --> Fix[Auto-Fix]
  Fix --> Deploy
```

| Tier | What you get | Time & cost |
| --- | --- | --- |
| **Tier 1 — GitHub-only, $0** | Run the full plan, code, review, QA, and fix loop from GitHub Actions only; no Vercel app and no database. One-command install via `curl -fsSL https://github.com/ankul01/agent-factory/releases/latest/download/install.sh \| sh -s -- --repo OWNER/REPO` (the installer prompts for `--provider`; non-interactive `--yes` requires `--provider gemini` or another slug) ([Tier 1 guide](docs/guides/tier1-github-only.md), [ADR-0004](docs/decisions/0004-no-fail-install-without-api-key.md)). | ~5 minutes. |
| **Tier 2 — Control plane, $0** | Vercel Hobby dashboard, Neon free tier, same GitHub Actions engine. Secrets match [.env.example](.env.example). | ~10 minutes. |

## Prerequisites

### Accounts & keys

| Tier | What you need |
| --- | --- |
| **Tier 1** | A GitHub repository with Actions enabled and a free [Google AI Studio](https://aistudio.google.com/apikey) `GEMINI_API_KEY`. Optional `GROQ_API_KEY` helps plan/review fallbacks only—see [Coder key caveat](docs/guides/tier1-github-only.md#coder-key-caveat). No GitHub PAT, Neon, or Vercel account required. |
| **Tier 2** | Everything in Tier 1, plus [Neon](https://neon.tech) (free Postgres), [Vercel](https://vercel.com) (Hobby), and a repo-scoped **Fine-Grained GitHub PAT** with the scopes listed in [.env.example](.env.example). |

### Local tools

| Tier | What you need on your laptop |
| --- | --- |
| **Tier 1** | Nothing—GitHub-hosted runners execute the factory for you. |
| **Tier 2** | **Node.js 22+** to run `npm run db:push` once and optional local dashboard development. **Python 3.12+** and [uv](https://docs.astral.sh/uv/) only if you hack on `engine/` locally. |

## Tier 1 quickstart (GitHub-only)

In Tier 1, Agent Factory runs entirely inside GitHub. You describe a feature, and it writes a plan, writes the code, reviews that code, and fixes problems it finds.

**Two words you'll see:**

- **GitHub Actions** is GitHub's built-in automation. It runs small jobs for you on GitHub's own computers, so you don't install anything on your laptop.
- **GitHub secrets** are saved passwords or API keys. Your workflows can use them, but nobody can read them back, and they never appear in logs.

All you need is a GitHub repository and one free AI key.

### Step 1 — Let the automation open pull requests

A pull request is a proposed change that you review before it is merged.

1. In your **target** repository (the project you want Agent Factory to work on), open **Settings → Actions → General**.
2. Under **Workflow permissions**, choose **Read and write permissions**.
3. Tick **Allow GitHub Actions to create and approve pull requests**.

Without this, the jobs can't open the plan and code pull requests.

### Step 2 — Save your AI key as a secret

1. Get a free key from [Google AI Studio](https://aistudio.google.com/apikey). This is your `GEMINI_API_KEY`.
2. In your target repository, open **Settings → Secrets and variables → Actions**.
3. Add a new secret named **`GEMINI_API_KEY`** and paste the key as its value.

This one key is enough for planning, coding, review, and fixes.

### Step 3 — Add the starter workflow file

A workflow file tells GitHub Actions what to run and when. Create the file `.github/workflows/planner.yml` in your target repository and paste this in exactly as written. The `@v1.1.1` at the end pins the published `v1.1.1` GitHub Release of Agent Factory (that release must exist).

```yaml
# Secrets are forwarded via secrets: inherit. Which API keys you need depends on
# stages.plan / stages.review in .agent-factory.yml (for example GEMINI_API_KEY,
# GROQ_API_KEY, NVIDIA_API_KEY, OPENAI_API_KEY, OPENROUTER_API_KEY,
# OPENAI_COMPATIBLE_API_KEY, CURSOR_API_KEY).
name: Plan a requirement

on:
  workflow_dispatch:
    inputs:
      requirement:
        description: "A small, non-sensitive product requirement"
        required: true
        type: string
      slug:
        description: "Short filename label (optional, e.g. add-due-dates)"
        required: false
        type: string
      model:
        description: "Optional model override (e.g. gemini-3.8-flash). Activates single-route mode."
        required: false
        type: string

permissions:
  contents: write
  pull-requests: write

jobs:
  plan:
    permissions:
      contents: write
      pull-requests: write
    uses: ankul01/agent-factory/.github/workflows/reusable-planner.yml@v1.1.1
    with:
      requirement: ${{ inputs.requirement }}
      slug: ${{ inputs.slug }}
      model: ${{ inputs.model }}
      factory_ref: v1.1.1
    secrets: inherit
```

This file starts the planning step. The other four workflow files (`planner-revise.yml`, `trigger-coder.yml`, `pr-review.yml`, `code-fix.yml`) handle revising the plan, coding, reviewing, and fixing. Copy-paste versions of those four, plus `.agent-factory.yml` (the small settings file for your project), are in **[Tier 1 — GitHub-only](docs/guides/tier1-github-only.md)**. Add them too, so the whole loop can run.

When everything is in place, go to **[Verify your first run](#verify-your-first-run)**.

## How quality is ensured

Agent Factory doesn't hand your request to one AI and hope for the best. Each phase has its own written instructions. Nothing gets coded until you approve a plan. Every code change is reviewed, and automatic checks can block approval when something looks unsafe.

### The instructions behind each phase

These prompt files live in this repository, under `.agent-factory/prompts/`:

| Prompt file | Phase | What it does |
| --- | --- | --- |
| [`.agent-factory/prompts/planner.md`](.agent-factory/prompts/planner.md) | Plan | Turns your requirement into a step-by-step plan with open questions (each with a suggested default), scope and non-goals, testable acceptance criteria, files to change, and verification/rollback steps. |
| [`.agent-factory/prompts/planner-revise.md`](.agent-factory/prompts/planner-revise.md) | Revise | Rewrites the draft plan to match your `/revise` feedback while keeping its structure and moving answered questions into assumptions. |
| [`.agent-factory/prompts/coder.md`](.agent-factory/prompts/coder.md) | Code and Fix | Tells the coding agent to follow the approved plan without touching protected files or weakening tests, run full checks before opening a PR, and record the plan and test results in the PR. |
| [`.agent-factory/prompts/reviewer.md`](.agent-factory/prompts/reviewer.md) | Review | Checks a pull request against the approved plan plus security and reliability rules, tagging issues `[P0]`/`[P1]` or `[P2]`/`[NIT]` and returning `CHANGES_REQUESTED` if any `[P0]` or `[P1]` exists. |

There is no separate fix prompt file: the fix stage reuses `coder.md`, and the plan-document review stage reuses `reviewer.md`. Each phase also receives a stack guide from `skills/` based on `archetype` in `.agent-factory.yml` (`skills/fullstack-next.md`, `skills/frontend-ui.md`, or `skills/backend-java.md`).

- **Planner rules:** Reference only real names, columns, and packages in the repo; ask only about real product decisions (with a default); document invariants and failure cases for state machines, webhooks, or APIs; map every requirement to an implementation step and a test.
- **Coder rules:** Avoid unrelated refactors and extra scope; validate inputs; add timeouts on network and AI calls; never expose secrets or stack traces.
- **Reviewer checks:** Auth/authorization bugs, injection and path traversal, unbounded queries, missing timeouts, secrets in logs, and missing or weakened tests.

### How the phases connect

```mermaid
flowchart LR
  Req[Your requirement] --> Plan[Plan PR on plan/ branch]
  Plan -- "/revise (owner)" --> Plan
  Plan -- "You merge = approve" --> Code[Coding opens feature PR]
  Code --> Review[Automated AI review]
  Review -- "/fix (owner)" --> Fix[Fix pushed to the same PR]
  Fix --> Review
  Review --> Merge[You decide to merge]
```

1. **Plan.** You submit a requirement. The planner opens a pull request on a `plan/` branch marked **Human Review Required**.
2. **Revise (optional).** Comment `/revise …` on the plan PR (repository owner only, never bots) to rewrite the plan.
3. **Approve.** Merging the plan PR is your approval and starts the coding step.
4. **Code.** The coder implements the approved plan on a new branch and opens a feature PR linked back to the plan.
5. **Review.** Automated review compares the PR to the approved plan and posts `APPROVED` or `CHANGES_REQUESTED`.
6. **Fix (optional).** Comment `/fix …` on the feature PR (repository owner only) to push a fix to the same branch and re-run review.
7. **Merge.** You make the final decision to merge.

### Guardrails that don't depend on the AI

Some checks are plain code, so they never rely on an AI grading itself:

- **Secret scan.** Before AI review runs, added diff lines are scanned for leaked credentials (GitHub tokens, OpenAI/Anthropic/Google/Groq/NVIDIA/Cursor keys, private key headers, Postgres URLs with passwords). Any hit posts a finding and marks the PR `CHANGES_REQUESTED` without calling the AI.
- **Protected paths.** Sensitive paths like `.github/workflows/**` are protected using fixed defaults plus the trusted base branch's `.agent-factory.yml` (never the PR's own copy). Touching one forces `CHANGES_REQUESTED`, adds a "Human Approval Required" label, and disables auto-fix.
- **No approval on truncated diffs.** If a diff exceeds 100,000 characters and is truncated, an `APPROVED` verdict is downgraded to `PENDING` for human review.
- **Owner-only commands.** `/revise` and `/fix` only run for the repository owner, never for bot accounts.

### Repository primitives: your project's own rules for the agents

A **primitive** is a short description of one area of your codebase and the rules it must preserve, stored in an optional `.agent-factory/primitives.yaml` file in your target repo ([full guide](docs/guides/repo-primitives.md)).

- **What it contains:** Covered file paths, optional **invariants** agents must respect, and links to `active` Architecture Decision Records (ADRs) under `docs/decisions/`.
- **How it's enforced:** The engine injects the same "Repository Primitives and ADR Constraints" block (capped at 4,000 characters, `active` ADRs only) into the planner, revise, coder, and review prompts.
- **Fail closed:** An invalid primitives file or duplicate ADR number halts the run before any AI call. If the file isn't present, the run simply skips it.
- **Local check:** Run `factory-engine check-primitives --target-dir /path/to/target-repo` to validate without calling an AI.

This repository dogfoods primitives on itself—its `.agent-factory/primitives.yaml` defines seven areas (including webhook security, the requirement state machine, and PR review) enforcing rules like timing-safe webhook verification before parsing or writing to the database, state transitions only through the shared state machine, and never treating a truncated diff or skipped secret scan as approved.

## Tier 2 quickstart (control plane)

Tier 2 adds a **dashboard**, which is a private web page where you can submit requirements and watch each one move through planning, coding, review, and fixing. It uses the same GitHub Actions engine as Tier 1.

**Words you'll see:**

- **Vercel** is a hosting service. It runs the dashboard website for you.
- **Neon** is a hosted Postgres database. It stores your requirements, runs, and deployments.
- **Environment variables** are named settings that the dashboard reads when it starts, such as database addresses and passwords. You type them into Vercel.
- **GitHub PAT** (personal access token) is a key that lets the dashboard talk to GitHub on your behalf.

Please follow the steps in order. Gather your Neon details and secrets first, because Vercel will ask for them as soon as you click Deploy.

### Step 1 — Prepare Neon, your GitHub token, and your secrets

1. **Create a Neon database.** Sign up at [Neon](https://neon.tech) (the free tier is enough) and create a database. Neon gives you two connection strings, which are the addresses the dashboard uses to reach the database:
   - the **pooled** string (its hostname contains `-pooler`). Paste this later as `DATABASE_URL`.
   - the **direct** string (not pooled). Paste this later as `DIRECT_DATABASE_URL`.

   See [.env.example](.env.example) for details. Never commit real connection strings to Git.
2. **Create `GITHUB_PAT`.** In GitHub, create a **Fine-Grained** personal access token. Limit it to this factory repo and your target repos. Give it the permissions listed in [.env.example](.env.example): Actions read/write, Contents read, Pull requests read, Metadata read.
3. **Create four random secrets.** Each command prints a random 64-character value. Save each value with the name shown in its comment:

```bash
openssl rand -hex 32   # SESSION_SECRET
openssl rand -hex 32   # GITHUB_WEBHOOK_SECRET
openssl rand -hex 32   # ORCHESTRATOR_CALLBACK_SECRET
openssl rand -hex 32   # FACTORY_WEBHOOK_SECRET
```

4. **Choose your dashboard login.** Pick an `ADMIN_USERNAME` and an `ADMIN_PASSWORD`. `ADMIN_PASSWORD` is stored in env as plaintext, so use a long random password (for example `openssl rand -hex 32`). Login is rate-limited in memory (five failed attempts per client in a fixed 15-minute window). That limiter is process-local and resets across serverless instances on Vercel Hobby.

### Step 2 — Deploy the dashboard on Vercel

Click **Deploy with Vercel**. Vercel makes your own copy of the repo and asks for nine settings. Fill in each one with the value you prepared in Step 1: `DATABASE_URL`, `DIRECT_DATABASE_URL`, `GITHUB_PAT`, `ADMIN_USERNAME`, `ADMIN_PASSWORD`, `SESSION_SECRET`, `GITHUB_WEBHOOK_SECRET`, `ORCHESTRATOR_CALLBACK_SECRET`, `FACTORY_WEBHOOK_SECRET`.

[![Deploy with Vercel](https://vercel.com/button)](https://vercel.com/new/clone?repository-url=https%3A%2F%2Fgithub.com%2Fankul01%2Fagent-factory&env=DATABASE_URL%2CDIRECT_DATABASE_URL%2CGITHUB_PAT%2CADMIN_USERNAME%2CADMIN_PASSWORD%2CSESSION_SECRET%2CGITHUB_WEBHOOK_SECRET%2CORCHESTRATOR_CALLBACK_SECRET%2CFACTORY_WEBHOOK_SECRET&envDescription=Server-side%20secrets%20for%20Agent%20Factory%20(Tier%202)&envLink=https%3A%2F%2Fgithub.com%2Fankul01%2Fagent-factory%2Fblob%2Fmain%2F.env.example)

### Step 3 — Set up the database tables

The database exists now, but it is still empty. This step creates the tables the dashboard needs. Run it once from a computer with Node.js 22 or newer:

```bash
git clone <your-vercel-cloned-repo-url> && cd agent-factory
npm install
DIRECT_DATABASE_URL="postgresql://..." npm run db:push
```

Use the **direct** Neon string here (`DIRECT_DATABASE_URL`), not the pooled one. After deploying a revision that includes the `qa_runs` table, re-run `npm run db:push` with `DIRECT_DATABASE_URL` so dashboard QA reads succeed. Until that push, the dashboard treats QA data as empty.

### Step 4 — Sign in and set up your target repo

1. Open your deployed Vercel URL and sign in with `ADMIN_USERNAME` / `ADMIN_PASSWORD`.
2. Click **Add / Bootstrap Project**. On the project page, click **Bootstrap Repo** for your target GitHub repository.

**Bootstrap Repo** opens a pull request in your target repo. That pull request adds `.agent-factory.yml`, the five factory workflow files (`planner`, `planner-revise`, `trigger-coder`, `pr-review`, `code-fix`), `SECURITY.md`, and a pull request template. With the Python preset, it also adds `pyproject.toml`, `tests/`, and CI workflows. These files match the templates in `src/lib/bootstrap-templates.ts`. Review and merge that pull request.

### Step 5 — Give your target repo its permissions and secrets

Do this in the **target product repository**, not the factory repo.

1. **Allow pull requests.** Open **Settings → Actions → General**. Choose **Read and write permissions** and tick **Allow GitHub Actions to create and approve pull requests**, the same as in Tier 1.
2. **Add secrets.** Open **Settings → Secrets and variables → Actions**. Under **Secrets**, add:
   - **`GEMINI_API_KEY`** (or **`CURSOR_API_KEY`** if your `.agent-factory.yml` uses Cursor for coding and fixing)
   - **`ORCHESTRATOR_CALLBACK_SECRET`**, with exactly the same value you entered in Vercel
3. **Add variables.** On the same page, under **Variables**, set **`ORCHESTRATOR_URL`** to your deployed dashboard origin (for example `https://your-app.vercel.app`). Workflow jobs post progress to `{ORCHESTRATOR_URL}/api/callbacks/workflow`. Leave **`FACTORY_CALLBACK_URL`** unset unless you need a different endpoint; if you set it, use the **full** callback URL (including `/api/callbacks/workflow`)—the engine does not append the path when `FACTORY_CALLBACK_URL` is set.

Make sure the workflow files point to **`@v1.1.1`**: `ankul01/agent-factory/.github/workflows/reusable-*.yml@v1.1.1`, with `secrets: inherit`. Bootstrap and install against `@v1.1.1` require that GitHub Release to exist.

### Step 6 — Let GitHub notify the dashboard (webhook)

A webhook is a message GitHub sends to another service when something happens, such as a pull request being opened or merged. The dashboard uses these messages to keep its status up to date.

In the target repo, open **Settings → Webhooks → Add webhook** and fill in:

| Field | Value |
| --- | --- |
| Payload URL | `https://<your-vercel-app>.vercel.app/api/webhooks/github` |
| Content type | `application/json` |
| Secret | same value as Vercel `GITHUB_WEBHOOK_SECRET` |
| Events | `pull_request`, `workflow_run`, `issue_comment`, `release` |

(The full field reference is also under [Operator appendix — GitHub webhooks](#github-webhooks-per-target-repo).)

### Where things live

This table shows where each setting goes.

| Concern | Factory repo (Vercel) | Target product repo | Neon Postgres |
| --- | --- | --- | --- |
| Dashboard login | `ADMIN_USERNAME`, `ADMIN_PASSWORD`, `SESSION_SECRET` | — | — |
| Database | `DATABASE_URL`, `DIRECT_DATABASE_URL` | — | holds requirements, runs, deployments |
| GitHub API (dashboard) | `GITHUB_PAT` | — | — |
| Inbound webhooks | `GITHUB_WEBHOOK_SECRET`, `FACTORY_WEBHOOK_SECRET` | webhook pointing at Vercel | — |
| Workflow callbacks | `ORCHESTRATOR_CALLBACK_SECRET` | same secret + `ORCHESTRATOR_URL` (dashboard origin; `/api/callbacks/workflow` is appended automatically). Optional `FACTORY_CALLBACK_URL` only when overriding with the full callback URL | — |
| LLM / coder keys | optional (dashboard enhance) | `GEMINI_API_KEY`, `CURSOR_API_KEY`, etc. | — |
| Caller workflows | reusable `reusable-*.yml` only | `planner.yml`, …, `code-fix.yml` | — |

## Verify your first run

1. **Submit a requirement** — Tier 2: create it in the dashboard. Tier 1: run **Plan a requirement** (`planner.yml`) via **Actions → workflow_dispatch**.
2. **Approve the plan** — Review and merge the opened **`plan/`** pull request.
3. **Coding and review** — Confirm **`trigger-coder.yml`** runs after the merge and opens a feature PR; **`pr-review.yml`** posts an AI review on that PR.
4. **Optional fix** — On the feature PR, comment `/fix …` from the repository owner to run **`code-fix.yml`**.

## Local development

For hacking on this repository (Tier 2 operators and contributors):

```bash
cp .env.example .env.local   # fill values locally; never commit
npm install
npm run dev                    # Next.js control plane on http://localhost:3000
npm test                       # control-plane tests
cd engine && uv sync && uv run pytest -v
```

Provider keys (`GEMINI_API_KEY`, etc.) go in `.env.local` when testing LLM routes locally.

## Example `.agent-factory.yml` (target repo)

Place this in **your target repository** (bootstrap presets extend it with `test_command` for Python):

```yaml
archetype: general
deploy_mode: local
test_command: "uv run ruff check . && uv run pytest -q"
protected_paths:
  - ".github/workflows/**"
  - ".agent-factory.yml"
plan_dir: docs/plans
stages:
  plan:
    provider: gemini
    fallback:
      - provider: groq
        model: openai/gpt-oss-120b
  review:
    provider: gemini
    fallback:
      - provider: groq
        model: openai/gpt-oss-120b
  code:
    provider: gemini_cli
  fix:
    provider: gemini_cli
```

### Provider `stages` examples

These snippets belong in **your target repository's** `.agent-factory.yml`, not as a patch to this factory repo.

**$0 free tier** (Gemini + Groq + Gemini CLI — works out of the box on GitHub-hosted runners):

```yaml
stages:
  plan:
    provider: gemini
    fallback:
      - provider: groq
        model: openai/gpt-oss-120b
  review:
    provider: gemini
    fallback:
      - provider: groq
        model: openai/gpt-oss-120b
  code:
    provider: gemini_cli
  fix:
    provider: gemini_cli
```

**Local / Self-Hosted (`ollama` + `custom_cli`)**:

```yaml
stages:
  plan:
    provider: ollama
    model: qwen2.5-coder:14b
  review:
    provider: ollama
    model: qwen2.5-coder:14b
  code:
    provider: custom_cli
    fallback:
      - provider: gemini_cli
  fix:
    provider: custom_cli
```

See [Local models and custom CLIs](docs/guides/local-models-and-coders.md) for `ollama` (`OLLAMA_BASE_URL`) and `custom_cli` (`CUSTOM_CODER_CMD`) setup.

**Cursor Pro**:

```yaml
stages:
  plan:
    provider: cursor
    model: claude-opus-5-5
  review:
    provider: cursor
    model: claude-opus-5-5
  code:
    provider: cursor
    model: composer-2.5
  fix:
    provider: cursor
    model: composer-2.5
```

See [Coder providers and fallback](docs/guides/coder-providers-and-fallback.md) for API keys and provider behavior.

## Guides

- [Tier 1 — GitHub-only](docs/guides/tier1-github-only.md)
- [Coder providers and fallback](docs/guides/coder-providers-and-fallback.md)
- [Local models and custom CLIs](docs/guides/local-models-and-coders.md)
- [Repository primitives and ADRs](docs/guides/repo-primitives.md)
- [CHANGELOG.md](CHANGELOG.md)
- [SECURITY.md](SECURITY.md)
- [CONTRIBUTING.md](CONTRIBUTING.md)
- [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)

## Current scope and limitations

- The dashboard is a **single-admin** app (`ADMIN_USERNAME` / `ADMIN_PASSWORD`); there is no multi-user org model.
- Factory control boundaries (`.github/workflows/**`, `src/proxy.ts`, `src/db/schema.ts`, root `.agent-factory.yml`) are **protected paths** — see [CONTRIBUTING.md](CONTRIBUTING.md).
- This repository **dogfoods reusable workflows at `@main`**. Adopters should pin target-repo callers to `@v1.1.1` (see quickstarts above). Publishing `v1.1.1` or moving `v1` is a release step, not part of everyday commits.

## Operator appendix

### GitHub webhooks (per target repo)

| Field | Value |
| --- | --- |
| Payload URL | `https://your-factory.vercel.app/api/webhooks/github` |
| Content type | `application/json` |
| Secret | value of `GITHUB_WEBHOOK_SECRET` |
| Events | `pull_request`, `workflow_run`, `issue_comment`, `release` |

### Local-first targets (`deploy_mode: local`)

When the target `.agent-factory.yml` sets `deploy_mode: local`, a merged requirement moves to **`READY_FOR_LOCAL`** instead of **`DEPLOYING`**, the dashboard shows a **Local** badge, and Render / `render.yaml` deploy prompts are omitted. Default remains `cloud`.

### Failed requirements

Authenticated admins can still:

- `GET /api/requirements/{id}/diagnostics` — failed GitHub Actions job metadata and log links.
- `POST /api/requirements/{id}/retry` — re-dispatch planning and return the requirement to **PLANNING**.

Both routes require an admin session.