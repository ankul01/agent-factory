/**
 * Deterministic bootstrap file templates for greenfield target repositories.
 */

import {
  assertProviderSlug,
  resolveModelForProvider,
  type ProviderSlug,
} from "@/lib/providers";

export type BootstrapPreset = "python-local" | "generic-local";

export type Tier1Runtime = "python312" | "none";

export interface Tier1TemplateOptions {
  ref?: string;
  provider?: string;
  model?: string;
  runtime?: Tier1Runtime;
}

const TIER1_TEMPLATE_PATHS = [
  ".agent-factory.yml",
  ".github/workflows/planner.yml",
  ".github/workflows/planner-revise.yml",
  ".github/workflows/plan-review.yml",
  ".github/workflows/trigger-coder.yml",
  ".github/workflows/pr-review.yml",
  ".github/workflows/qa-test.yml",
  ".github/workflows/code-fix.yml",
] as const;

const FACTORY_REF = "ankul01/agent-factory/.github/workflows";
const FACTORY_WORKFLOW_REF = "v1.1.1";

function escapeRegExp(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function pinWorkflowRef(content: string, ref: string): string {
  if (ref === FACTORY_WORKFLOW_REF) {
    return content;
  }
  return content.replace(
    new RegExp(
      `(uses: ankul01\\/agent-factory\\/\\.github\\/workflows\\/[\\w-]+\\.yml@)${escapeRegExp(FACTORY_WORKFLOW_REF)}`,
      "g",
    ),
    `$1${ref}`,
  );
}

function prReviewYmlForRef(runtime: Tier1Runtime, workflowRef: string): string {
  return pinWorkflowRef(prReviewYml(runtime), workflowRef);
}

/** Minimal Tier-1 `.agent-factory.yml` for a single HTTP provider (V1 install). */
function tier1LlmFallbackLines(primary: ProviderSlug): string[] {
  const candidates: ProviderSlug[] = ["groq", "nvidia", "gemini", "openrouter", "openai", "xai"];
  const fallbacks = candidates.filter((slug) => slug !== primary).slice(0, 2);
  if (fallbacks.length === 0) {
    return [];
  }
  return ["    fallback:", ...fallbacks.map((slug) => `      - provider: ${slug}`)];
}

export function tier1AgentFactoryYaml(provider: ProviderSlug, model: string): string {
  const lines = [
    "archetype: general",
    "deploy_mode: local",
    "protected_paths:",
    '  - ".github/workflows/**"',
    '  - ".agent-factory.yml"',
    "plan_dir: docs/plans",
    "stages:",
    "  plan:",
    `    provider: ${provider}`,
    `    model: ${model}`,
    ...tier1LlmFallbackLines(provider),
    "  review:",
    `    provider: ${provider}`,
    `    model: ${model}`,
    ...tier1LlmFallbackLines(provider),
  ];
  lines.push(
    "  code:",
    `    provider: ${provider}`,
    `    model: ${model}`,
    "    fallback:",
    "      - provider: gemini_cli",
    "        model: gemini-3.8-flash",
    "      - provider: cursor",
    "  fix:",
    `    provider: ${provider}`,
    `    model: ${model}`,
    "    fallback:",
    "      - provider: gemini_cli",
    "        model: gemini-3.8-flash",
    "      - provider: cursor",
  );
  return `${lines.join("\n")}\n`;
}

/** Five caller workflows plus minimal `.agent-factory.yml` (Tier 1 GitHub-only). */
export function getTier1Templates(options: Tier1TemplateOptions = {}): Record<string, string> {
  const workflowRef = (options.ref ?? FACTORY_WORKFLOW_REF).trim() || FACTORY_WORKFLOW_REF;
  const provider = assertProviderSlug((options.provider ?? "gemini").trim() || "gemini");
  const model = resolveModelForProvider(provider, options.model);
  const runtime: Tier1Runtime = options.runtime ?? "none";

  const shared: Record<string, string> = {
    ".agent-factory.yml": tier1AgentFactoryYaml(provider, model),
    ".github/workflows/planner.yml": pinWorkflowRef(PLANNER_YML, workflowRef),
    ".github/workflows/planner-revise.yml": pinWorkflowRef(PLANNER_REVISE_YML, workflowRef),
    ".github/workflows/plan-review.yml": pinWorkflowRef(PLAN_REVIEW_YML, workflowRef),
    ".github/workflows/trigger-coder.yml": pinWorkflowRef(TRIGGER_CODER_YML, workflowRef),
    ".github/workflows/pr-review.yml": prReviewYmlForRef(runtime, workflowRef),
    ".github/workflows/qa-test.yml": pinWorkflowRef(qaTestYml(runtime), workflowRef),
    ".github/workflows/code-fix.yml": pinWorkflowRef(CODE_FIX_YML, workflowRef),
  };

  return Object.fromEntries(Object.entries(shared).sort(([a], [b]) => a.localeCompare(b)));
}

export function listTier1TemplatePaths(): readonly string[] {
  return TIER1_TEMPLATE_PATHS;
}

const TIER1_GEMINI_CODE_FIX_BLOCK = `  code:
    provider: __AF_PROVIDER__
    model: __AF_MODEL__
    fallback:
      - provider: gemini_cli
        model: gemini-3.8-flash
      - provider: cursor
  fix:
    provider: __AF_PROVIDER__
    model: __AF_MODEL__
    fallback:
      - provider: gemini_cli
        model: gemini-3.8-flash
      - provider: cursor`;

/**
 * Unfilled Tier 1 templates for GitHub Release assets (flat filenames, fill tokens).
 */
export function getTier1ReleaseTemplates(): Record<string, string> {
  const filled = getTier1Templates({
    ref: "__AF_WORKFLOW_REF__",
    provider: "gemini",
    model: "__AF_MODEL__",
    runtime: "none",
  });

  let agentFactory = filled[".agent-factory.yml"];
  agentFactory = agentFactory.replace(TIER1_GEMINI_CODE_FIX_BLOCK, "  __AF_CODE_FIX_STAGES__");
  agentFactory = agentFactory.replace(
    /(\n  plan:\n    provider: )gemini(\n    model: )[^\n]+/,
    "$1__AF_PROVIDER__$2__AF_MODEL__",
  );
  agentFactory = agentFactory.replace(
    /(\n  review:\n    provider: )gemini(\n    model: )[^\n]+/,
    "$1__AF_PROVIDER__$2__AF_MODEL__",
  );
  if (!agentFactory.includes("test_command:")) {
    agentFactory = agentFactory.replace(
      "plan_dir: docs/plans",
      'test_command: "__AF_TEST_COMMAND__"\nplan_dir: docs/plans',
    );
  }

  const prReview = filled[".github/workflows/pr-review.yml"].replace(
    /runtime: none/,
    "runtime: __AF_RUNTIME__",
  );

  return {
    "agent-factory.yml": agentFactory,
    "code-fix.yml": filled[".github/workflows/code-fix.yml"],
    "planner-revise.yml": filled[".github/workflows/planner-revise.yml"],
    "planner.yml": filled[".github/workflows/planner.yml"],
    "plan-review.yml": filled[".github/workflows/plan-review.yml"],
    "pr-review.yml": prReview,
    "qa-test.yml": filled[".github/workflows/qa-test.yml"].replace(
      /runtime: none/,
      "runtime: __AF_RUNTIME__",
    ),
    "trigger-coder.yml": filled[".github/workflows/trigger-coder.yml"],
  };
}

const PROTECTED_PATHS_BLOCK = `protected_paths:
  - ".github/workflows/**"
  - ".agent-factory.yml"`;

function agentFactoryYaml(preset: BootstrapPreset): string {
  if (preset === "python-local") {
    return `archetype: general
deploy_mode: local
test_command: "uv run ruff check . && uv run pytest -q"
${PROTECTED_PATHS_BLOCK}
plan_dir: docs/plans
`;
  }
  return `archetype: general
deploy_mode: local
${PROTECTED_PATHS_BLOCK}
plan_dir: docs/plans
`;
}

const PLANNER_WORKFLOW_HEADER = `# Secrets are forwarded via secrets: inherit. Which API keys you need depends on
# stages.plan / stages.review in .agent-factory.yml (for example GEMINI_API_KEY,
# GROQ_API_KEY, NVIDIA_API_KEY, OPENAI_API_KEY, OPENROUTER_API_KEY,
# XAI_API_KEY, OPENAI_COMPATIBLE_API_KEY, CURSOR_API_KEY).
`;

const TRIGGER_CODER_WORKFLOW_HEADER = `# Secrets are forwarded via secrets: inherit. Which credentials you need depends on
# stages.code / stages.fix in .agent-factory.yml. reusable-trigger-coder.yml forwards
# CURSOR_API_KEY, GEMINI_API_KEY, GROQ_API_KEY, NVIDIA_API_KEY, OPENAI_API_KEY,
# OPENROUTER_API_KEY, XAI_API_KEY, OPENAI_COMPATIBLE_API_KEY, and CUSTOM_CODER_CMD
# (repo variable) into the coder engine. The reusable trigger-coder
# job budget is 15 minutes (timeout-minutes cannot be set on a job that uses: a reusable workflow).
`;

const CODE_FIX_WORKFLOW_HEADER = `# Secrets are forwarded via secrets: inherit. Which credentials you need depends on
# stages.code / stages.fix in .agent-factory.yml. reusable-code-fix.yml forwards
# CURSOR_API_KEY, GEMINI_API_KEY, GROQ_API_KEY, NVIDIA_API_KEY, OPENAI_API_KEY,
# OPENROUTER_API_KEY, XAI_API_KEY, OPENAI_COMPATIBLE_API_KEY, and CUSTOM_CODER_CMD
# (repo variable) into the coder engine. The reusable code-fix job budget is 10 minutes
# (timeout-minutes cannot be set on a job that uses: a reusable workflow).
`;

const PLANNER_YML = `${PLANNER_WORKFLOW_HEADER}name: Plan a requirement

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
    uses: ${FACTORY_REF}/reusable-planner.yml@${FACTORY_WORKFLOW_REF}
    with:
      requirement: \${{ inputs.requirement }}
      slug: \${{ inputs.slug }}
      model: \${{ inputs.model }}
      factory_ref: ${FACTORY_WORKFLOW_REF}
    secrets: inherit
`;

const PLANNER_REVISE_YML = `${PLANNER_WORKFLOW_HEADER}name: Revise Plan from PR Feedback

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
    uses: ${FACTORY_REF}/reusable-planner-revise.yml@${FACTORY_WORKFLOW_REF}
    with:
      pr_number: \${{ github.event.issue.number }}
      comment_body: \${{ github.event.comment.body }}
      factory_ref: ${FACTORY_WORKFLOW_REF}
    secrets: inherit
`;

const CODE_FIX_YML = `${CODE_FIX_WORKFLOW_HEADER}name: Fix PR from /fix Comment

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
      trigger_source:
        description: "auto for review/QA dispatch; manual for /fix comments"
        required: false
        type: string
        default: "manual"

permissions:
  contents: write
  pull-requests: write
  issues: write
  actions: write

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
      actions: write
    uses: ${FACTORY_REF}/reusable-code-fix.yml@${FACTORY_WORKFLOW_REF}
    with:
      pr_number: "\${{ github.event_name == 'workflow_dispatch' && inputs.pr_number || github.event.issue.number }}"
      comment_body: \${{ github.event_name == 'workflow_dispatch' && inputs.comment_body || github.event.comment.body }}
      cursor_model: \${{ github.event_name == 'workflow_dispatch' && inputs.cursor_model || vars.CURSOR_MODEL }}
      trigger_source: "\${{ github.event_name == 'workflow_dispatch' && inputs.trigger_source || 'manual' }}"
      factory_ref: ${FACTORY_WORKFLOW_REF}
    secrets: inherit
`;

const PLAN_REVIEW_YML = `${PLANNER_WORKFLOW_HEADER}name: Plan Document Review

on:
  pull_request:
    types: [opened, synchronize, reopened, ready_for_review]
    paths: ["docs/plans/**"]
  issue_comment:
    types: [created]

concurrency:
  group: plan-review-\${{ github.event.pull_request.number || github.event.issue.number }}
  cancel-in-progress: true

jobs:
  plan-review-on-pr:
    if: github.event_name == 'pull_request' && startsWith(github.head_ref, 'plan/') && github.event.pull_request.head.repo.full_name == github.repository
    permissions:
      contents: read
      pull-requests: write
    uses: ${FACTORY_REF}/reusable-plan-review.yml@${FACTORY_WORKFLOW_REF}
    secrets: inherit
    with:
      pr_number: "\${{ github.event.pull_request.number }}"
      head_ref: \${{ github.head_ref }}
      base_ref: \${{ github.base_ref }}
      factory_ref: ${FACTORY_WORKFLOW_REF}

  plan-review-on-comment:
    if: github.event_name == 'issue_comment' && github.event.issue.pull_request && github.event.sender.type != 'Bot' && contains(fromJSON('["OWNER","MEMBER","COLLABORATOR"]'), github.event.comment.author_association) && startsWith(github.event.comment.body, '/review-plan')
    permissions:
      contents: read
      pull-requests: write
    uses: ${FACTORY_REF}/reusable-plan-review.yml@${FACTORY_WORKFLOW_REF}
    secrets: inherit
    with:
      pr_number: "\${{ github.event.issue.number }}"
      head_ref: ""
      base_ref: ""
      factory_ref: ${FACTORY_WORKFLOW_REF}
`;

const TRIGGER_CODER_YML = `${TRIGGER_CODER_WORKFLOW_HEADER}name: Trigger Coding Agent on Approved Plan

on:
  pull_request:
    types: [closed]
    paths:
      - 'docs/plans/**'

permissions:
  contents: write
  pull-requests: write
  actions: write

jobs:
  launch-coder:
    if: github.event.pull_request.merged == true && startsWith(github.head_ref, 'plan/')
    permissions:
      contents: write
      pull-requests: write
      actions: write
    uses: ${FACTORY_REF}/reusable-trigger-coder.yml@${FACTORY_WORKFLOW_REF}
    with:
      head_ref: \${{ github.head_ref }}
      base_ref: \${{ github.base_ref }}
      merge_commit_sha: \${{ github.event.pull_request.merge_commit_sha }}
      pr_number: "\${{ github.event.pull_request.number }}"
      pr_body: \${{ github.event.pull_request.body }}
      factory_ref: ${FACTORY_WORKFLOW_REF}
    secrets: inherit
`;

function qaTestYml(runtime: "python312" | "none"): string {
  const runtimeValue = runtime === "python312" ? "python312" : "none";
  return `${PLANNER_WORKFLOW_HEADER}name: QA Test

on:
  workflow_run:
    workflows:
      - "PR Tests and AI Code Review"
    types: [completed]
  issue_comment:
    types: [created]

permissions:
  contents: read
  pull-requests: write
  issues: write
  actions: write

jobs:
  resolve:
    if: >-
      (github.event_name == 'workflow_run' &&
       github.event.workflow_run.conclusion == 'success') ||
      (github.event_name == 'issue_comment' &&
       github.event.issue.pull_request &&
       github.event.sender.type != 'Bot' &&
       contains(fromJSON('["OWNER","MEMBER","COLLABORATOR"]'), github.event.comment.author_association) &&
       startsWith(github.event.comment.body, '/qa'))
    runs-on: ubuntu-latest
    timeout-minutes: 5
    permissions:
      contents: read
      pull-requests: read
      actions: read
    outputs:
      pr_number: \${{ steps.meta.outputs.pr_number }}
      skip: \${{ steps.meta.outputs.skip }}
    steps:
      - name: Resolve pull request number
        id: meta
        env:
          EVENT_NAME: \${{ github.event_name }}
          ISSUE_NUMBER: \${{ github.event.issue.number }}
          WR_HEAD_SHA: \${{ github.event.workflow_run.head_sha }}
          WR_DISPLAY_TITLE: \${{ github.event.workflow_run.display_title }}
          WR_RUN_ID: \${{ github.event.workflow_run.id }}
          GH_TOKEN: \${{ github.token }}
          GH_REPO: \${{ github.repository }}
        shell: bash
        run: |
          set -euo pipefail
          SKIP=false
          PR_NUMBER=""
          if [ "\$EVENT_NAME" = "issue_comment" ]; then
            PR_NUMBER="\$ISSUE_NUMBER"
          else
            if printf '%s' "\$WR_DISPLAY_TITLE" | grep -qE '^PR Tests and AI Code Review PR #[0-9]+\$'; then
              PR_NUMBER=\$(printf '%s' "\$WR_DISPLAY_TITLE" | sed -nE 's/^PR Tests and AI Code Review PR #([0-9]+)\$/\\1/p')
            elif [ -n "\$WR_HEAD_SHA" ]; then
              PR_NUMBER=\$(gh api "repos/\${GH_REPO}/commits/\${WR_HEAD_SHA}/pulls" --jq '[.[] | select(.state == "open")][0].number // empty' || true)
            fi
            if [ -n "\$PR_NUMBER" ]; then
              PR_JSON=\$(gh api "repos/\${GH_REPO}/pulls/\${PR_NUMBER}" 2>/dev/null || true)
              if [ -z "\$PR_JSON" ]; then
                echo "Pull request #\$PR_NUMBER is missing or not in this repository; skipping QA."
                SKIP=true
                PR_NUMBER=""
              else
                STATE=\$(printf '%s' "\$PR_JSON" | jq -r '.state // empty')
                HEAD_REF=\$(printf '%s' "\$PR_JSON" | jq -r '.head.ref // empty')
                BASE_REPO=\$(printf '%s' "\$PR_JSON" | jq -r '.base.repo.full_name // empty')
                if [ "\$STATE" != "open" ] || [ "\$BASE_REPO" != "\$GH_REPO" ]; then
                  echo "Pull request #\$PR_NUMBER is not an open PR in this repository; skipping QA."
                  SKIP=true
                  PR_NUMBER=""
                elif [[ "\$HEAD_REF" == plan/* ]]; then
                  echo "Resolved PR head ref starts with plan/; skipping QA."
                  SKIP=true
                fi
              fi
            fi
            if [ "\$SKIP" != "true" ] && [ -n "\$WR_RUN_ID" ]; then
              PAGE=1
              MAX_PAGES=10
              FOUND_AUTOFIX=false
              while [ "\$PAGE" -le "\$MAX_PAGES" ]; do
                ARTIFACTS_JSON=\$(gh api "repos/\${GH_REPO}/actions/runs/\${WR_RUN_ID}/artifacts?per_page=100&page=\${PAGE}") || {
                  echo "::error::Failed to list review run artifacts"
                  exit 1
                }
                COUNT=\$(printf '%s' "\$ARTIFACTS_JSON" | jq -r '.artifacts | length')
                NAMES=\$(printf '%s' "\$ARTIFACTS_JSON" | jq -r '.artifacts[].name // empty')
                if printf '%s\\n' "\$NAMES" | grep -qx 'autofix-dispatched'; then
                  FOUND_AUTOFIX=true
                  break
                fi
                if [ "\$COUNT" != "100" ]; then
                  break
                fi
                if [ "\$PAGE" -eq "\$MAX_PAGES" ]; then
                  echo "::error::Artifact listing truncated after \$MAX_PAGES pages"
                  exit 1
                fi
                PAGE=\$((PAGE + 1))
              done
              if [ "\$FOUND_AUTOFIX" = true ]; then
                echo "Review run dispatched auto-fix; skipping QA."
                SKIP=true
              fi
            fi
          fi
          if [ -z "\$PR_NUMBER" ]; then
            SKIP=true
          fi
          echo "pr_number=\$PR_NUMBER" >> "\$GITHUB_OUTPUT"
          echo "skip=\$SKIP" >> "\$GITHUB_OUTPUT"

  qa-test:
    needs: resolve
    if: needs.resolve.outputs.skip != 'true' && needs.resolve.outputs.pr_number != ''
    concurrency:
      group: qa-test-pr-\${{ needs.resolve.outputs.pr_number }}
      cancel-in-progress: false
    permissions:
      contents: read
      pull-requests: write
      issues: write
      actions: write
    uses: ${FACTORY_REF}/reusable-qa-test.yml@${FACTORY_WORKFLOW_REF}
    with:
      pr_number: "\${{ needs.resolve.outputs.pr_number }}"
      runtime: ${runtimeValue}
      factory_ref: ${FACTORY_WORKFLOW_REF}
    secrets: inherit
`;
}

function prReviewYml(runtime: "python312" | "none"): string {
  const runtimeValue = runtime === "python312" ? "python312" : "none";
  return `name: PR Tests and AI Code Review
run-name: "PR Tests and AI Code Review PR #\${{ github.event.pull_request.number || inputs.pr_number }}"

on:
  pull_request:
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
  actions: write

jobs:
  pr-review:
    if: >-
      github.event_name == 'workflow_dispatch' ||
      !startsWith(github.event.pull_request.head.ref, 'plan/')
    concurrency:
      group: pr-review-\${{ github.event.pull_request.number || inputs.pr_number }}
      cancel-in-progress: true
    permissions:
      contents: read
      pull-requests: write
      actions: write
    uses: ${FACTORY_REF}/reusable-pr-review.yml@${FACTORY_WORKFLOW_REF}
    with:
      runtime: ${runtimeValue}
      pr_number: "\${{ github.event_name == 'workflow_dispatch' && inputs.pr_number || github.event.pull_request.number }}"
      factory_ref: ${FACTORY_WORKFLOW_REF}
    secrets: inherit
`;
}

const CI_YML = `name: CI

on:
  pull_request:
    branches: [main]

permissions:
  contents: read

jobs:
  quality:
    runs-on: ubuntu-latest
    timeout-minutes: 15
    steps:
      - name: Checkout
        uses: actions/checkout@v4
        with:
          persist-credentials: false

      - name: Set up uv and Python 3.12
        uses: astral-sh/setup-uv@v5
        with:
          python-version: "3.12"
          enable-cache: true
          cache-dependency-glob: "pyproject.toml"

      - name: Install dev dependencies
        run: uv sync --group dev

      - name: Ruff
        run: uv run ruff check .

      - name: Pytest
        run: uv run pytest -q
`;

function ciMainYml(preset: BootstrapPreset): string {
  if (preset === "python-local") {
    return `name: CI (main)

on:
  push:
    branches: [main]

concurrency:
  group: ci-main-\${{ github.ref }}
  cancel-in-progress: true

permissions:
  contents: read

jobs:
  verify:
    runs-on: ubuntu-latest
    timeout-minutes: 15
    steps:
      - name: Checkout
        uses: actions/checkout@v4
        with:
          persist-credentials: false

      - name: Set up uv and Python 3.12
        uses: astral-sh/setup-uv@v5
        with:
          python-version: "3.12"
          enable-cache: true
          cache-dependency-glob: "pyproject.toml"

      - name: Install dev dependencies
        run: uv sync --group dev

      - name: Ruff
        run: uv run ruff check .

      - name: Pytest
        run: uv run pytest -q
`;
  }

  return `name: CI (main)

on:
  push:
    branches: [main]

concurrency:
  group: ci-main-\${{ github.ref }}
  cancel-in-progress: true

permissions:
  contents: read

jobs:
  verify:
    runs-on: ubuntu-latest
    timeout-minutes: 15
    steps:
      - name: Checkout
        uses: actions/checkout@v4
        with:
          persist-credentials: false

      - name: Run configured test command
        run: |
          set -euo pipefail
          if [ ! -f .agent-factory.yml ]; then
            echo "::notice::No .agent-factory.yml found; skipping verification"
            exit 0
          fi
          TEST_COMMAND="$(grep -E '^[[:space:]]*test_command:[[:space:]]*' .agent-factory.yml | head -n1 | sed -E 's/^[[:space:]]*test_command:[[:space:]]*//; s/[[:space:]]+#.*$//; s/^["'\'']//; s/["'\'']$//' || true)"
          if [ -z "$TEST_COMMAND" ]; then
            echo "::notice::No test_command configured in .agent-factory.yml; skipping verification"
            exit 0
          fi
          bash -c "$TEST_COMMAND"
`;
}

const PYPROJECT_TOML = `[project]
name = "app"
version = "0.1.0"
description = "Greenfield Python project (bootstrap scaffold)"
requires-python = ">=3.12"
dependencies = []

[dependency-groups]
dev = [
    "pytest>=8.0",
    "ruff>=0.6.0",
]

[tool.ruff]
target-version = "py312"
line-length = 100

[tool.pytest.ini_options]
testpaths = ["tests"]
`;

const PULL_REQUEST_TEMPLATE_MD = `## Summary

<!-- Short paragraph: what changed and why. -->

## Linked plan / issue

<!-- Path to an approved plan under docs/plans/ or a GitHub issue link. -->

## Verification

- [ ] Run the \`test_command\` declared in \`.agent-factory.yml\`

## Security / protected paths

- [ ] This PR does **not** modify \`.github/workflows/**\` or \`.agent-factory.yml\` unless the linked plan explicitly allows it.
- [ ] The diff contains no live secrets, API keys, or real \`.env\` values.
`;

const SECURITY_MD = `# Security Policy

## Reporting a vulnerability

If you discover a security issue in a deployment of this software, **use GitHub private vulnerability reporting** on the repository that holds that deployment (Security tab → Advisories → Report a vulnerability).

Do **not** open a public GitHub issue that contains a live token, password, or private key.

When reporting, include:

- Affected repository and deployment context
- Version or commit SHA
- Impact and suggested severity
- A **masked** indicator of any secret (prefix only), not the full value

## Threat model (self-hosted)

Operating a factory-connected repository on your own infrastructure implies the following risks and controls:

- **Forged webhooks:** Public webhook routes must verify **HMAC-SHA256** on the **raw request body** with constant-time comparison before parsing JSON or writing to the database.
- **Forged workflow callbacks:** Callback endpoints must verify \`ORCHESTRATOR_CALLBACK_SECRET\` with constant-time comparison. Weak or missing secrets allow arbitrary status updates.
- **Theft of provider and integration tokens:** Protect \`GEMINI_API_KEY\`, \`NVIDIA_API_KEY\`, \`ANTHROPIC_API_KEY\`, \`GROQ_API_KEY\`, \`GH_TOKEN\` / \`GITHUB_TOKEN\`, \`CURSOR_API_KEY\`, and deployment hook URLs configured for your environment. Never commit them or expose them via public client variables.
- **Secrets in pull request diffs:** The factory engine scans added diff lines for high-confidence credential shapes as a **backstop**. This does not replace GitHub secret scanning or credential rotation.
- **Factory checkout isolation:** CI checks out the centralized factory read-only alongside this repository. Automated stages must mutate only this target checkout.
- **Environment files:** Do not commit \`.env\` files or place real keys in \`.env.example\`. Use placeholders and local-only secret stores.
`;

const TEST_SMOKE_PY = `"""Minimal smoke test so CI and pytest collect at least one test."""


def test_smoke() -> None:
    assert True
`;

/** Return path → file content for the given bootstrap preset (lexically ordered keys). */
export function getBootstrapTemplates(preset: BootstrapPreset): Record<string, string> {
  const shared: Record<string, string> = {
    ".agent-factory.yml": agentFactoryYaml(preset),
    ".github/PULL_REQUEST_TEMPLATE.md": PULL_REQUEST_TEMPLATE_MD,
    ".github/workflows/code-fix.yml": CODE_FIX_YML,
    ".github/workflows/planner.yml": PLANNER_YML,
    ".github/workflows/planner-revise.yml": PLANNER_REVISE_YML,
    ".github/workflows/trigger-coder.yml": TRIGGER_CODER_YML,
    ".github/workflows/qa-test.yml":
      preset === "python-local" ? qaTestYml("python312") : qaTestYml("none"),
    ".github/workflows/pr-review.yml":
      preset === "python-local" ? prReviewYml("python312") : prReviewYml("none"),
    ".github/workflows/ci-main.yml": ciMainYml(preset),
    "SECURITY.md": SECURITY_MD,
  };

  if (preset === "python-local") {
    shared[".github/workflows/ci.yml"] = CI_YML;
    shared["pyproject.toml"] = PYPROJECT_TOML;
    shared["tests/test_smoke.py"] = TEST_SMOKE_PY;
  }

  return Object.fromEntries(Object.entries(shared).sort(([a], [b]) => a.localeCompare(b)));
}