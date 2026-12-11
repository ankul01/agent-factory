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
| **Tier 1 — GitHub-only, $0** | Dispatch plan/review/fix from GitHub only; no Vercel app and no `DATABASE_URL`. Needs GitHub Actions plus one of `GEMINI_API_KEY` or `GROQ_API_KEY` for plan/review and `GEMINI_API_KEY` or `CURSOR_API_KEY` for code/fix (see [Tier 1 guide](docs/guides/tier1-github-only.md)). | ~5 minutes. |
| **Tier 2 — Control plane, $0** | Vercel Hobby dashboard, Neon free tier, same GitHub Actions engine. Secrets match [.env.example](.env.example). | ~10 minutes. |

**Prerequisites:** Node.js 22+, Python 3.12+, and [uv](https://docs.astral.sh/uv/) for the `engine/` package. GitHub Actions runners already provide these for workflow jobs.

## Tier 2 quickstart (control plane)

1. **Deploy to Vercel** — use the button below (clone URL points at this repository).
2. **Neon** — create a free database; copy **pooled** and **direct** connection strings from the Neon console into Vercel **Environment Variables** (names only here — see [.env.example](.env.example) for placeholder shape). Do not commit real URLs to git.
3. **Configure Vercel env** — set all nine required server-side variables (no `NEXT_PUBLIC_` prefix). Generate hex secrets with `openssl rand -hex 32` where noted in `.env.example`.
4. **Schema** — from your machine with `DIRECT_DATABASE_URL` set, run `npm run db:push` against Neon.
5. **First login** — open the deployed URL, sign in with `ADMIN_USERNAME` / `ADMIN_PASSWORD`, click **Add / Bootstrap Project**, then **Bootstrap Repo** on the project page for your target GitHub repository.

[![Deploy with Vercel](https://vercel.com/button)](https://vercel.com/new/clone?repository-url=https%3A%2F%2Fgithub.com%2Fankul01%2Fagent-factory&env=DATABASE_URL%2CDIRECT_DATABASE_URL%2CGITHUB_PAT%2CADMIN_USERNAME%2CADMIN_PASSWORD%2CSESSION_SECRET%2CGITHUB_WEBHOOK_SECRET%2CORCHESTRATOR_CALLBACK_SECRET%2CFACTORY_WEBHOOK_SECRET&envDescription=Server-side%20secrets%20for%20Agent%20Factory%20(Tier%202)&envLink=https%3A%2F%2Fgithub.com%2Fankul01%2Fagent-factory%2Fblob%2Fmain%2F.env.example)

- **Pin reusable workflows to `@v1`** — target repo caller workflows (`.github/workflows/{planner,planner-revise,trigger-coder,pr-review,code-fix}.yml`) reference `ankul01/agent-factory/.github/workflows/reusable-*.yml@v1` with `secrets: inherit`.

## Example `stages` for a target repo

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
- This repository **dogfoods reusable workflows at `@main`**. Adopters should pin target-repo callers to `@v1` (see the Vercel quickstart above). Tagging `v1` / `v1.0.0` is a release step, not part of everyday commits.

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