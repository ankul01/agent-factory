# Tier-1 GitHub-only setup

Run the full Agent Factory pipeline—plan, revise, code, review, and fix—using **GitHub Actions** and **one free LLM API key**. You do not need Vercel, Neon Postgres, or the Agent Factory dashboard. Leave orchestrator callback environment variables unset; the engine skips callback HTTP and still completes each stage.

## What this mode is

- **In scope:** Reusable workflows in your repository (pinned to `@v1`, e.g. `uses: ankul01/agent-factory/.github/workflows/reusable-planner.yml@v1`), the Python `factory-engine` stages they invoke, and GitHub’s built-in `GITHUB_TOKEN`.
- **Out of scope:** Deploying the Next.js control plane, provisioning `DATABASE_URL`, `FACTORY_WEBHOOK_SECRET`, `RENDER_DEPLOY_HOOK_URL`, or any live `/api/callbacks/workflow` endpoint.

## Repository secrets and variables

| Name | Required? | Purpose |
|------|-----------|---------|
| `GEMINI_API_KEY` | One of `GEMINI_API_KEY` or `GROQ_API_KEY` | Powers the default **planner** and **reviewer** HTTP waterfall. Also powers default **code** and **fix** via `gemini_cli` when `CURSOR_API_KEY` is absent (`cursor` is skipped first). |
| `GROQ_API_KEY` | Alternative to `GEMINI_API_KEY` | Powers planner/reviewer routes only (for example `groq-oss`). **Does not** dispatch the default coder chain by itself—code and fix still need `GEMINI_API_KEY` or `CURSOR_API_KEY`. |
| `CURSOR_API_KEY` | Optional | Preferred coder when set; otherwise `gemini_cli` uses `GEMINI_API_KEY`. |

`GH_TOKEN` / `GITHUB_TOKEN` is already supplied by GitHub Actions (`github.token`) in the reusable workflows. **Do not** create a separate personal access token secret for routine factory runs.

- In **fresh repositories**, enable **Settings → Actions → General → Workflow permissions → Read and write permissions** and **Allow GitHub Actions to create and approve pull requests** so `GITHUB_TOKEN` can open plan and feature pull requests.

## Do not set (orchestrator / dashboard)

Leave these **unset** or blank in GitHub Actions (and locally) for Tier-1:

- `FACTORY_CALLBACK_URL`
- `ORCHESTRATOR_URL`
- `ORCHESTRATOR_CALLBACK_SECRET`

When they are unset, the engine logs an INFO skip line and does not POST callbacks. Stages still exit successfully.

## End-to-end flow

### 1. Start a plan (`workflow_dispatch`)

In the repository **Actions** tab, run **`.github/workflows/planner.yml`** via **workflow_dispatch**.

- **Input `requirement`:** Your feature description (required).
- **Input `slug`:** Optional short slug.
- **Input `requirement_id`:** Leave empty for Tier-1.

Local equivalent: `factory-engine plan --requirement "..."`.

### 2. Revise the draft plan (`/revise`)

On the open **plan/** pull request, add a comment whose body **starts with** `/revise` (for example `/revise clarify error handling`). The comment must come from the **repository owner**, not a Bot account.

Local equivalent: `factory-engine revise --pr-number <n> --head-ref plan/<plan_id> --comment-body "/revise ..."`.

### 3. Merge the plan PR → coding

Merge the pull request whose **head ref starts with** `plan/` (for example `plan/20261207-120000-add-auth`). That merge starts **`.github/workflows/trigger-coder.yml`**.

Local equivalent: `factory-engine trigger-coder --head-ref plan/<plan_id> ...`.

### 4. Automated review on the feature PR

**`.github/workflows/pr-review.yml`** runs on **non-draft** pull requests whose head branch **does not** start with `plan/`.

Local equivalent: `factory-engine review --pr-number <n>`.

### 5. Fix loop (`/fix`)

On the **feature** pull request (not a `plan/` head), add a comment whose body **starts with** `/fix`, from the **repository owner**, not a Bot. `/fix` does **not** run on branches whose head starts with `plan/`.

Local equivalent: `factory-engine fix-pr --pr-number <n> --head-ref <feature-branch>`.

## Coder key caveat

Default coder order is **`cursor` → `gemini_cli`**. Without `CURSOR_API_KEY`, `cursor` is skipped and **`gemini_cli` uses `GEMINI_API_KEY`**. Planner/reviewer can use `GROQ_API_KEY` alone, but **GROQ alone does not run the default code/fix dispatch**.

See [coder-providers-and-fallback.md](./coder-providers-and-fallback.md) for overrides.

## Self-Hosting a Fork

Reusable workflows checkout `ankul01/agent-factory` by default (`repository: ankul01/agent-factory` plus `factory_ref`, default `main`). If you **fork** this repository:

1. Point caller workflows at **your fork** (`uses: <you>/agent-factory/.github/workflows/reusable-*.yml@<ref>`) **or** keep using `ankul01/agent-factory@v1` and only override `factory_ref` when you need engine code from your fork.
2. Pass `factory_ref` (a branch, tag, or SHA on the factory repo you checkout) so the sparse checkout of `engine/`, `skills/`, and `.agent-factory/prompts/` matches the workflows you invoke.
3. Configure **Settings → Actions → General**: enable **Read and write permissions** and **Allow GitHub Actions to create and approve pull requests**. Fork PRs from other users do **not** receive your repository secrets; only runs in your repo (or `workflow_dispatch` on your fork) can use keys you set under **Settings → Secrets and variables → Actions**.
4. Set at least one LLM secret (`GEMINI_API_KEY` or `GROQ_API_KEY` for plan/review; `GEMINI_API_KEY` or `CURSOR_API_KEY` for code/fix). Leave `FACTORY_CALLBACK_URL`, `ORCHESTRATOR_URL`, and `ORCHESTRATOR_CALLBACK_SECRET` unset unless you also run the control plane.

## What you do not need to change

- Do not patch `.github/workflows/**` for Tier-1 beyond wiring the existing reusable workflows in your repo.
- Do not deploy Vercel or provision Neon for this mode.