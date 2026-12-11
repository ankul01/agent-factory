# Agent Factory

Agent Factory is a single-admin **control plane** (Next.js 16, Drizzle ORM, Neon Postgres, Tailwind v4) plus a Python **`factory-engine`** that drives plan → code → review → fix loops through reusable GitHub Actions workflows. A typical requirement flows: **Plan → Human Approve → Code → AI Review → Auto-Fix → Deploy** (or **Local** when the target repo uses `deploy_mode: local`).

```mermaid
flowchart LR
  Plan --> Approve[Human Approve]
  Approve --> Code
  Code --> Review[AI Review]
  Review --> Fix[Auto-Fix]
  Fix --> Deploy
```

| Tier | What you get | Time & cost |
| --- | --- | --- |
| **Tier 1 — GitHub-only, $0** | Run the full plan, code, review, and fix loop from GitHub Actions only; no Vercel app and no database. Needs GitHub Actions plus `GEMINI_API_KEY` (see [Tier 1 guide](docs/guides/tier1-github-only.md)). | ~5 minutes. |
| **Tier 2 — Control plane, $0** | Vercel Hobby dashboard, Neon free tier, same GitHub Actions engine. Secrets match [.env.example](.env.example). | ~10 minutes. |

## Prerequisites

### Accounts & keys

| Tier | What you need |
| --- | --- |
| **Tier 1** | A GitHub repository with Actions enabled and a free [Google AI Studio](https://aistudio.google.com/apikey) `GEMINI_API_KEY`. No GitHub PAT, Neon, or Vercel account required. |
| **Tier 2** | Everything in Tier 1, plus [Neon](https://neon.tech) (free Postgres), [Vercel](https://vercel.com) (Hobby), and a repo-scoped **Fine-Grained GitHub PAT** with the scopes listed in [.env.example](.env.example). |

### Local tools

| Tier | What you need on your laptop |
| --- | --- |
| **Tier 1** | Nothing—GitHub-hosted runners execute the factory for you. |
| **Tier 2** | **Node.js 22+** to run `npm run db:push` once and optional local dashboard development. **Python 3.12+** and [uv](https://docs.astral.sh/uv/) only if you hack on `engine/` locally. |

## Tier 1 quickstart (GitHub-only)

Run plan → revise → code → review → fix with **GitHub Actions** and a single **`GEMINI_API_KEY`**. No Vercel, Neon, `DATABASE_URL`, or dashboard variables.

1. **Actions permissions** — In your **target** repository, open **Settings → Actions → General**. Under **Workflow permissions**, choose **Read and write permissions** and enable **Allow GitHub Actions to create and approve pull requests**.
2. **Repository secret** — Under **Settings → Secrets and variables → Actions**, add **`GEMINI_API_KEY`** (from [Google AI Studio](https://aistudio.google.com/apikey)).
3. **Caller workflow** — Add `.github/workflows/planner.yml` (pin reusable workflows to `@v1`):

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
    uses: ankul01/agent-factory/.github/workflows/reusable-planner.yml@v1
    with:
      requirement: ${{ inputs.requirement }}
      slug: ${{ inputs.slug }}
      model: ${{ inputs.model }}
    secrets: inherit
```

Copy-paste templates for the other four caller workflows (`planner-revise.yml`, `trigger-coder.yml`, `pr-review.yml`, `code-fix.yml`), plus `.agent-factory.yml` and bootstrap files, are in **[Tier 1 — GitHub-only](docs/guides/tier1-github-only.md)**.

## Tier 2 quickstart (control plane)

Deploy the Next.js dashboard on Vercel, connect Neon Postgres, then wire your target product repository.

### Step 1 — Prepare Neon, GitHub PAT, and hex secrets

1. **Neon** — Create a free database. Copy the **pooled** connection string (hostname contains `-pooler`) and the **direct** (non-pooled) string. You will paste them into Vercel as `DATABASE_URL` and `DIRECT_DATABASE_URL` (see [.env.example](.env.example); do not commit real URLs).
2. **`GITHUB_PAT`** — Create a **Fine-Grained** personal access token limited to this factory repo and your target repos, with scopes matching [.env.example](.env.example) (Actions read/write, Contents read, Pull requests read, Metadata read).
3. **Random secrets** — Generate four values (each 64 hex characters):

```bash
openssl rand -hex 32   # SESSION_SECRET
openssl rand -hex 32   # GITHUB_WEBHOOK_SECRET
openssl rand -hex 32   # ORCHESTRATOR_CALLBACK_SECRET
openssl rand -hex 32   # FACTORY_WEBHOOK_SECRET
```

Also choose `ADMIN_USERNAME` and `ADMIN_PASSWORD` for the single-admin login.

### Step 2 — Deploy with Vercel

Click **Deploy with Vercel** and fill in the nine required server-side variables (no `NEXT_PUBLIC_` prefix):

[![Deploy with Vercel](https://vercel.com/button)](https://vercel.com/new/clone?repository-url=https%3A%2F%2Fgithub.com%2Fankul01%2Fagent-factory&env=DATABASE_URL%2CDIRECT_DATABASE_URL%2CGITHUB_PAT%2CADMIN_USERNAME%2CADMIN_PASSWORD%2CSESSION_SECRET%2CGITHUB_WEBHOOK_SECRET%2CORCHESTRATOR_CALLBACK_SECRET%2CFACTORY_WEBHOOK_SECRET&envDescription=Server-side%20secrets%20for%20Agent%20Factory%20(Tier%202)&envLink=https%3A%2F%2Fgithub.com%2Fankul01%2Fagent-factory%2Fblob%2Fmain%2F.env.example)

### Step 3 — Push the database schema

From a machine with Node 22+:

```bash
git clone <your-vercel-cloned-repo-url> && cd agent-factory
npm install
DIRECT_DATABASE_URL="postgresql://..." npm run db:push
```

Use the **direct** Neon URI (not the pooler URL) for `DIRECT_DATABASE_URL`.

### Step 4 — First login and bootstrap the target repo

1. Open your deployed Vercel URL and sign in with `ADMIN_USERNAME` / `ADMIN_PASSWORD`.
2. Click **Add / Bootstrap Project**, then on the project page click **Bootstrap Repo** for your target GitHub repository.

**Bootstrap Repo** opens a pull request in the target repo that adds `.agent-factory.yml`, the five factory caller workflows (`planner`, `planner-revise`, `trigger-coder`, `pr-review`, `code-fix`), `SECURITY.md`, and a pull request template (and for the Python preset: `pyproject.toml`, `tests/`, and CI workflows)—matching the templates in `src/lib/bootstrap-templates.ts`.

### Step 5 — Target repo Actions permissions and secrets

In the **target product repository** (not the factory repo):

1. **Settings → Actions → General** — **Read and write permissions** and **Allow GitHub Actions to create and approve pull requests** (same as Tier 1).
2. **Settings → Secrets and variables → Actions** — Under **Secrets**, add **`GEMINI_API_KEY`** (or **`CURSOR_API_KEY`** if your `.agent-factory.yml` uses Cursor for code/fix) and **`ORCHESTRATOR_CALLBACK_SECRET`** (must match Vercel). Under **Variables**, set **`ORCHESTRATOR_URL`** and **`FACTORY_CALLBACK_URL`** to your deployed factory base URL (e.g. `https://your-app.vercel.app`).

Pin caller workflows to **`@v1`**: `ankul01/agent-factory/.github/workflows/reusable-*.yml@v1` with `secrets: inherit`.

### Step 6 — GitHub webhook on the target repo

In the target repo, add a webhook:

| Field | Value |
| --- | --- |
| Payload URL | `https://<your-vercel-app>.vercel.app/api/webhooks/github` |
| Content type | `application/json` |
| Secret | same value as Vercel `GITHUB_WEBHOOK_SECRET` |
| Events | `pull_request`, `workflow_run`, `issue_comment`, `release` |

(Full field reference is also under [Operator appendix — GitHub webhooks](#github-webhooks-per-target-repo).)

### Where things live

| Concern | Factory repo (Vercel) | Target product repo | Neon Postgres |
| --- | --- | --- | --- |
| Dashboard login | `ADMIN_USERNAME`, `ADMIN_PASSWORD`, `SESSION_SECRET` | — | — |
| Database | `DATABASE_URL`, `DIRECT_DATABASE_URL` | — | holds requirements, runs, deployments |
| GitHub API (dashboard) | `GITHUB_PAT` | — | — |
| Inbound webhooks | `GITHUB_WEBHOOK_SECRET`, `FACTORY_WEBHOOK_SECRET` | webhook pointing at Vercel | — |
| Workflow callbacks | `ORCHESTRATOR_CALLBACK_SECRET` | same secret + `ORCHESTRATOR_URL` / `FACTORY_CALLBACK_URL` | — |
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
- This repository **dogfoods reusable workflows at `@main`**. Adopters should pin target-repo callers to `@v1` (see quickstarts above). Tagging `v1` / `v1.0.0` is a release step, not part of everyday commits.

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