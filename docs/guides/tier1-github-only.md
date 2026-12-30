# Tier-1 GitHub-only setup

Run the full Agent Factory pipeline—plan, revise, code, review, QA, and fix—using **GitHub Actions** and **one free LLM API key**. You do not need Vercel, Neon Postgres, or the Agent Factory dashboard. Humans always merge; QA never auto-merges.

## Quickstart (one-command install)

**Architecture:** [ADR-0004 — No-fail install without API key](../decisions/0004-no-fail-install-without-api-key.md)

### 1. Prerequisites

- `git` and [GitHub CLI](https://cli.github.com/) (`gh auth login` with `repo` and `workflow` scopes)

### 2. Install into your repository

Install from the published GitHub Release (`install.sh` always pins caller workflows to `@v1.1.1`, not `@v1`). Publish GitHub Release `v1.1.1` (including `qa-test.yml`) before promoting this installer; until then the installer fails closed if that asset is missing. Generated callers pass `factory_ref: v1.1.1`.

Pass `--test-command 'npm test'` to write a real test command, or let the installer detect `package.json` `scripts.test`, then `pyproject.toml` (`pytest`), then `pom.xml` (`mvn -B test`). If none exists, install warns and does not write a fake pass. QA stays `PENDING` until you add `test_command: "<command>"` to `.agent-factory.yml`. Optional `--coder cursor` writes Cursor as the primary code/fix provider with `gemini_cli` fallback; the default is `gemini_cli` with a `cursor` fallback. Coding will not work until `GEMINI_API_KEY` or `CURSOR_API_KEY` is set.

Planner model precedence (primary route only): workflow `model` input, then `PLAN_MODEL`, then `stages.plan.model`.

CLI-opened PRs dispatch `pr-review.yml` on the trusted base ref. Caller `run-name` is `PR Tests and AI Code Review PR #<n>` so QA can parse `github.event.workflow_run.display_title` with `^PR Tests and AI Code Review PR #([0-9]+)$`. The QA `resolve` job uses `actions: read` (and keeps `contents: read`) to list review artifacts and skip a run that published `autofix-dispatched`.

```bash
# Interactive (prompts for --provider when omitted)
curl -fsSL https://github.com/ankul01/agent-factory/releases/latest/download/install.sh | sh -s -- --repo OWNER/REPO

# Non-interactive + API key from your shell (never pass the key as a CLI flag)
export GEMINI_API_KEY="…"
curl -fsSL https://github.com/ankul01/agent-factory/releases/latest/download/install.sh | sh -s -- --repo OWNER/REPO --yes --provider gemini --key-env GEMINI_API_KEY

# Zero-friction: no key at install time (placeholder secret slot + same Stage 8 reminder)
curl -fsSL https://github.com/ankul01/agent-factory/releases/latest/download/install.sh | sh -s -- --repo OWNER/REPO --yes --provider gemini --placeholder-secret
```

`--placeholder-secret` writes a `REPLACE_ME_*` value into the GitHub Actions secret slot so install can finish without an API key ([ADR-0004](../decisions/0004-no-fail-install-without-api-key.md)). Workflows then fail in `preflight-secrets` until you replace that placeholder (`gh secret set GEMINI_API_KEY`, or the matching provider secret).

> **Optional:** Password managers (`pass`, 1Password CLI, etc.) can pipe into `sh -s -- --key-stdin`; this is advanced and not required for Tier 1.

**Provider registry** (`providers.json` at the factory repo root) defines valid `--provider` slugs:

| Slug | Default model | GitHub secret |
|------|----------------|---------------|
| `gemini` | `gemini-3.8-flash` | `GEMINI_API_KEY` |
| `openai` | `gpt-6-luna` | `OPENAI_API_KEY` |
| `groq` | `openai/gpt-oss-120b` | `GROQ_API_KEY` |
| `nvidia` | `z-ai/glm-5.3-flash` | `NVIDIA_API_KEY` |
| `xai` | `grok-3-mini` | `XAI_API_KEY` |
| `openrouter` | `openai/gpt-4o` | `OPENROUTER_API_KEY` |

**Single-key full loop:** `--provider gemini` with `GEMINI_API_KEY` covers plan, review, code (`gemini_cli`), and fix.

**Non-gemini providers** (`groq`, `openai`, `nvidia`, `xai`, `openrouter`) set the plan/review secret in the table above, but **code and fix** still need `GEMINI_API_KEY` or `CURSOR_API_KEY` for `trigger-coder.yml` and `code-fix.yml`. Newly installed repos write explicit `gemini_cli` code/fix stages for every provider.

Override the model for all plan/review stages: `--model PROVIDER/MODEL` or repository variables such as `PLAN_MODEL` / `CURSOR_MODEL`.

### 3. Set the secret and run `planner.yml`

If you skipped a real key at install time, open **Repo Settings → Secrets and variables → Actions**, add or replace the provider secret (for example `GEMINI_API_KEY`), then dispatch:

```bash
gh workflow run planner.yml -f requirement="Add a health endpoint"
```

## What this mode is

- **In scope:** Reusable workflows in your repository (pinned to `@v1.1.1`, e.g. `uses: ankul01/agent-factory/.github/workflows/reusable-planner.yml@v1.1.1`), the Python `factory-engine` stages they invoke, and GitHub’s built-in `GITHUB_TOKEN`.
- **Out of scope:** Deploying the Next.js control plane, provisioning `DATABASE_URL`, `FACTORY_WEBHOOK_SECRET`, `RENDER_DEPLOY_HOOK_URL`, or workflow callbacks to a live dashboard.

For Tier 2 callback and webhook setup, see the [README Tier 2 quickstart](../../README.md#tier-2-quickstart-control-plane).

## Caller workflow templates

Add these six files under `.github/workflows/` in your **target** repository. Each pins `ankul01/agent-factory` reusable workflows at **`@v1.1.1`** and uses **`secrets: inherit`** (same content as bootstrap templates in `src/lib/bootstrap-templates.ts`). Include `qa-test.yml` so QA runs after an approved code review (or on a collaborator `/qa` comment). Bootstrap and install against `@v1.1.1` require that GitHub Release to exist.

<details>
<summary><code>.github/workflows/planner.yml</code></summary>

```yaml
# Secrets are forwarded via secrets: inherit. Which API keys you need depends on
# stages.plan / stages.review in .agent-factory.yml (for example GEMINI_API_KEY,
# GROQ_API_KEY, NVIDIA_API_KEY, OPENAI_API_KEY, OPENROUTER_API_KEY,
# XAI_API_KEY, OPENAI_COMPATIBLE_API_KEY, CURSOR_API_KEY).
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
    secrets: inherit
```

</details>

<details>
<summary><code>.github/workflows/planner-revise.yml</code></summary>

```yaml
# Secrets are forwarded via secrets: inherit. Which API keys you need depends on
# stages.plan / stages.review in .agent-factory.yml (for example GEMINI_API_KEY,
# GROQ_API_KEY, NVIDIA_API_KEY, OPENAI_API_KEY, OPENROUTER_API_KEY,
# XAI_API_KEY, OPENAI_COMPATIBLE_API_KEY, CURSOR_API_KEY).
name: Revise Plan from PR Feedback

on:
  issue_comment:
    types: [created]

permissions:
  contents: write
  pull-requests: write
  issues: write

jobs:
  revise:
    if: >-
      github.event.issue.pull_request &&
      github.event.sender.type != 'Bot' &&
      contains(fromJSON('["OWNER","MEMBER","COLLABORATOR"]'), github.event.comment.author_association) &&
      startsWith(github.event.comment.body, '/revise')
    permissions:
      contents: write
      pull-requests: write
      issues: write
    uses: ankul01/agent-factory/.github/workflows/reusable-planner-revise.yml@v1.1.1
    with:
      pr_number: ${{ github.event.issue.number }}
      comment_body: ${{ github.event.comment.body }}
    secrets: inherit
```

</details>

<details>
<summary><code>.github/workflows/trigger-coder.yml</code></summary>

```yaml
# Secrets are forwarded via secrets: inherit. Which credentials you need depends on
# stages.code / stages.fix in .agent-factory.yml. reusable-trigger-coder.yml maps
# CURSOR_API_KEY and GEMINI_API_KEY (cursor → CURSOR_API_KEY; gemini_cli → GEMINI_API_KEY).
# Other repo secrets such as GROQ_API_KEY, OPENAI_API_KEY, and NVIDIA_API_KEY are
# inherited but not mapped by that job. The reusable trigger-coder job budget is 15 minutes
# (timeout-minutes cannot be set on a job that uses: a reusable workflow).
name: Trigger Coding Agent on Approved Plan

on:
  pull_request:
    branches: [main]
    types: [closed]
    paths:
      - 'docs/plans/**'

permissions:
  contents: write
  pull-requests: write

jobs:
  launch-cursor-coder:
    if: github.event.pull_request.merged == true && startsWith(github.head_ref, 'plan/')
    permissions:
      contents: write
      pull-requests: write
    uses: ankul01/agent-factory/.github/workflows/reusable-trigger-coder.yml@v1.1.1
    with:
      head_ref: ${{ github.head_ref }}
      base_ref: ${{ github.base_ref }}
      merge_commit_sha: ${{ github.event.pull_request.merge_commit_sha }}
      pr_number: "${{ github.event.pull_request.number }}"
      pr_body: ${{ github.event.pull_request.body }}
    secrets: inherit
```

</details>

<details>
<summary><code>.github/workflows/pr-review.yml</code></summary>

```yaml
name: PR Tests and AI Code Review
run-name: PR Tests and AI Code Review PR #${{ github.event.pull_request.number || inputs.pr_number }}

on:
  pull_request:
    branches: [main]
    types: [opened, synchronize, reopened, ready_for_review]
    paths-ignore:
      - 'docs/plans/**'
  workflow_dispatch:
    inputs:
      pr_number:
        description: "Pull request number"
        required: true
        type: string

permissions:
  contents: read
  pull-requests: write

jobs:
  pr-review:
    if: github.event_name == 'workflow_dispatch' || !startsWith(github.event.pull_request.head.ref, 'plan/')
    permissions:
      contents: read
      pull-requests: write
      actions: write
    uses: ankul01/agent-factory/.github/workflows/reusable-pr-review.yml@v1.1.1
    with:
      runtime: none
      factory_ref: v1.1.1
    secrets: inherit
```

Set `runtime: python312` instead of `none` if your target repo is a Python project with `pyproject.toml` (see bootstrap **python-local** preset).

</details>

<details>
<summary><code>.github/workflows/qa-test.yml</code></summary>

The installer writes a caller that listens for **`workflow_run`** of `PR Tests and AI Code Review` and for **`/qa`** comments. It calls `reusable-qa-test.yml@v1.1.1` with a quoted string `pr_number` and `runtime: none` (or `python312`). Collaborators (`OWNER` / `MEMBER` / `COLLABORATOR`) can comment `/qa` on a non-`plan/` pull request. Auto-run starts only after `pr-review.yml` succeeds. Humans merge. See `src/lib/bootstrap-templates.ts` (`qaTestYml`).

</details>

<details>
<summary><code>.github/workflows/code-fix.yml</code></summary>

```yaml
# Secrets are forwarded via secrets: inherit. Which credentials you need depends on
# stages.code / stages.fix in .agent-factory.yml. reusable-code-fix.yml maps
# CURSOR_API_KEY and GEMINI_API_KEY (cursor → CURSOR_API_KEY; gemini_cli → GEMINI_API_KEY).
# Other repo secrets such as GROQ_API_KEY, OPENAI_API_KEY, and NVIDIA_API_KEY are
# inherited but not mapped by that job. The reusable code-fix job budget is 10 minutes
# (timeout-minutes cannot be set on a job that uses: a reusable workflow).
name: Fix PR from /fix Comment

on:
  issue_comment:
    types: [created]
  workflow_dispatch:
    inputs:
      pr_number:
        description: "Pull request number"
        required: true
        type: string
      comment_body:
        description: "Fix instructions / QA failure summary"
        required: false
        type: string
        default: ""
      cursor_model:
        description: "Optional Cursor model ID override"
        required: false
        type: string
        default: ""

permissions:
  contents: write
  pull-requests: write
  issues: write

jobs:
  code-fix:
    if: >-
      github.event_name == 'workflow_dispatch' ||
      (github.event.issue.pull_request &&
       github.event.sender.type != 'Bot' &&
       contains(fromJSON('["OWNER","MEMBER","COLLABORATOR"]'), github.event.comment.author_association) &&
       startsWith(github.event.comment.body, '/fix'))
    permissions:
      contents: write
      pull-requests: write
      issues: write
    uses: ankul01/agent-factory/.github/workflows/reusable-code-fix.yml@v1.1.1
    with:
      pr_number: "${{ github.event_name == 'workflow_dispatch' && inputs.pr_number || github.event.issue.number }}"
      comment_body: ${{ github.event_name == 'workflow_dispatch' && inputs.comment_body || github.event.comment.body }}
      cursor_model: ${{ github.event_name == 'workflow_dispatch' && inputs.cursor_model || vars.CURSOR_MODEL }}
    secrets: inherit
```

</details>

Also add a minimal `.agent-factory.yml` in the repo root (see [README example](../../README.md#example-agent-factoryyml-target-repo)).

## Repository secrets and variables

**Fastest start:** `GEMINI_API_KEY` alone powers plan, code, review, and fix at $0 on GitHub-hosted runners (default stages use Gemini with Groq fallback for plan/review and `gemini_cli` for code/fix).

| Name | Required? | Purpose |
|------|-----------|---------|
| `GEMINI_API_KEY` | Required for the default Gemini path | Default **planner** and **reviewer** routes, plus **code** and **fix** via `gemini_cli` on newly installed repos. |
| `GROQ_API_KEY` | Optional | Extra **fallback chain** for plan/review only (for example `groq-oss`). Does **not** run code/fix by itself. |
| `CURSOR_API_KEY` | Optional | Preferred when your `stages.code` / `stages.fix` use `cursor`; otherwise `gemini_cli` uses `GEMINI_API_KEY`. |
| `PLAN_PROVIDER` | Optional Actions variable | Used when `.agent-factory.yml` omits `stages.plan`. The reusable planner workflow default is `auto`. |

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

Add **`.github/workflows/planner.yml`** from the [templates above](#caller-workflow-templates), then in the repository **Actions** tab run **Plan a requirement** via **workflow_dispatch**.

- **Input `requirement`:** Your feature description (required).
- **Input `slug`:** Optional short slug.
- **Input `model`:** Optional model override.

An input named `requirement_id` exists only when the Tier 2 dashboard dispatches planning; manual Tier 1 runs do not use it.

Local equivalent: `factory-engine plan --requirement "..."`.

### 2. Revise the draft plan (`/revise`)

On the open **plan/** pull request, add a comment whose body **starts with** `/revise` (for example `/revise clarify error handling`). The comment must come from an `OWNER`, `MEMBER`, or `COLLABORATOR`, not a Bot account.

Local equivalent: `factory-engine revise --pr-number <n> --head-ref plan/<plan_id> --comment-body "/revise ..."`.

### 3. Merge the plan PR → coding

Merge the pull request whose **head ref starts with** `plan/` (for example `plan/20261207-120000-add-auth`). That merge starts **`.github/workflows/trigger-coder.yml`**.

Local equivalent: `factory-engine trigger-coder --head-ref plan/<plan_id> ...`.

### 4. Automated review on the feature PR

**`.github/workflows/pr-review.yml`** runs on **non-draft** pull requests whose head branch **does not** start with `plan/`.

Local equivalent: `factory-engine review --pr-number <n>`.

### 5. QA after approved review (`qa-test.yml` / `/qa`)

**`.github/workflows/qa-test.yml`** starts after **PR Tests and AI Code Review** completes successfully, and also on a **`/qa`** comment from an `OWNER`, `MEMBER`, or `COLLABORATOR` (bots are skipped). QA runs tests, scans the diff, and may dispatch **`code-fix.yml`** at most twice. It applies `ready-for-human-review` only when review is `APPROVED` and QA passes. Humans merge.

Local equivalent: `factory-engine qa-test --pr-number <n>`.

### 6. Fix loop (`/fix`)

On the **feature** pull request (not a `plan/` head), add a comment whose body **starts with** `/fix`, from an `OWNER`, `MEMBER`, or `COLLABORATOR`, not a Bot. `/fix` does **not** run on branches whose head starts with `plan/`.

Local equivalent: `factory-engine fix-pr --pr-number <n> --head-ref <feature-branch>`.

## Coder key caveat

Newly installed repos write explicit `code` / `fix` stages with `provider: gemini_cli`. Those stages use `GEMINI_API_KEY` (edit `.agent-factory.yml` to use `cursor` with `CURSOR_API_KEY` instead). Planner/reviewer can use a **fallback chain** (Gemini → Groq), but **GROQ alone does not run the default code/fix dispatch**.

Configs that **omit** `stages.code` / `stages.fix` still use the engine default order **`cursor` → `gemini_cli`**. Without `CURSOR_API_KEY`, `cursor` is skipped and **`gemini_cli` uses `GEMINI_API_KEY`**.

See [coder-providers-and-fallback.md](./coder-providers-and-fallback.md) for overrides.

## Self-Hosting a Fork

Reusable workflows checkout `ankul01/agent-factory` by default (`repository: ankul01/agent-factory` plus `factory_ref`, default `main`). If you **fork** this repository:

1. Point caller workflows at **your fork** (`uses: <you>/agent-factory/.github/workflows/reusable-*.yml@<ref>`) **or** keep using `ankul01/agent-factory@v1.1.1` and only override `factory_ref` when you need engine code from your fork.
2. To run engine and prompts from a specific version of your fork, add **`factory_ref`** to your **caller** workflow’s **`with:`** block when you `uses:` a reusable workflow—for example `factory_ref: main` or `factory_ref: v1.1.1`. GitHub Actions then checks out that branch or tag of the factory repository alongside your target repo.
3. Configure **Settings → Actions → General**: enable **Read and write permissions** and **Allow GitHub Actions to create and approve pull requests**. Fork PRs from other users do **not** receive your repository secrets; only runs in your repo (or `workflow_dispatch` on your fork) can use keys you set under **Settings → Secrets and variables → Actions**.
4. Set at least one LLM secret (`GEMINI_API_KEY` for the simplest path; optionally `GROQ_API_KEY` / `CURSOR_API_KEY`). Leave `FACTORY_CALLBACK_URL`, `ORCHESTRATOR_URL`, and `ORCHESTRATOR_CALLBACK_SECRET` unset unless you also run the control plane.

## What you do not need to change

- Do not patch factory **`reusable-*.yml`** files for Tier-1 beyond adding the **6 caller workflow files above** to your target repo.
- Do not deploy Vercel or provision Neon for this mode.
