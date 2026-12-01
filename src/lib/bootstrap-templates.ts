/**
 * Deterministic bootstrap file templates for greenfield target repositories.
 */

export type BootstrapPreset = "python-local" | "generic-local";

const FACTORY_REF = "ankul01/agent-factory/.github/workflows";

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

const PLANNER_YML = `name: Plan a requirement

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
    uses: ${FACTORY_REF}/reusable-planner.yml@main
    with:
      requirement: \${{ inputs.requirement }}
      slug: \${{ inputs.slug }}
      model: \${{ inputs.model }}
    secrets: inherit
`;

const TRIGGER_CODER_YML = `name: Trigger Cursor Coding Agent on Approved Plan

on:
  pull_request:
    branches: [main]
    types: [closed]
    paths:
      - 'docs/plans/**'

permissions:
  contents: read

jobs:
  launch-cursor-coder:
    if: github.event.pull_request.merged == true && startsWith(github.head_ref, 'plan/')
    permissions:
      contents: read
    uses: ${FACTORY_REF}/reusable-trigger-coder.yml@main
    with:
      head_ref: \${{ github.head_ref }}
      base_ref: \${{ github.base_ref }}
      merge_commit_sha: \${{ github.event.pull_request.merge_commit_sha }}
      pr_number: "\${{ github.event.pull_request.number }}"
      pr_body: \${{ github.event.pull_request.body }}
    secrets: inherit
`;

function prReviewYml(runtime: "python312" | "none"): string {
  const runtimeValue = runtime === "python312" ? "python312" : "none";
  return `name: PR Tests and AI Code Review

on:
  pull_request:
    branches: [main]
    types: [opened, synchronize, reopened]
    paths-ignore:
      - 'docs/plans/**'

permissions:
  contents: read
  pull-requests: write

jobs:
  pr-review:
    if: \${{ !startsWith(github.head_ref, 'plan/') }}
    permissions:
      contents: read
      pull-requests: write
    uses: ${FACTORY_REF}/reusable-pr-review.yml@main
    with:
      runtime: ${runtimeValue}
    secrets: inherit
`;
}

const CI_YML = `name: CI

on:
  push:
    branches: [main]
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

      - name: Set up uv and Python 3.12
        uses: astral-sh/setup-uv@v5
        with:
          python-version: "3.12"
          enable-cache: true

      - name: Ruff
        run: uv run ruff check .

      - name: Pytest
        run: uv run pytest -q
`;

/** Return path → file content for the given bootstrap preset (lexically ordered keys). */
export function getBootstrapTemplates(preset: BootstrapPreset): Record<string, string> {
  const shared: Record<string, string> = {
    ".agent-factory.yml": agentFactoryYaml(preset),
    ".github/workflows/planner.yml": PLANNER_YML,
    ".github/workflows/trigger-coder.yml": TRIGGER_CODER_YML,
    ".github/workflows/pr-review.yml":
      preset === "python-local" ? prReviewYml("python312") : prReviewYml("none"),
  };

  if (preset === "python-local") {
    shared[".github/workflows/ci.yml"] = CI_YML;
  }

  return Object.fromEntries(Object.entries(shared).sort(([a], [b]) => a.localeCompare(b)));
}