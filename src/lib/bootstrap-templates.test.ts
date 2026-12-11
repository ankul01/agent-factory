import assert from "node:assert/strict";
import test from "node:test";
import { getBootstrapTemplates } from "./bootstrap-templates";
import { classifyWorkflowStage, isDeployWorkflow } from "./status";

const REUSABLE = "ankul01/agent-factory/.github/workflows/reusable-";

/** Asserts no `${{` appears inside single-line or multiline workflow `run:` blocks. */
function assertNoGithubExpressionInRunBlocks(content: string, label: string): void {
  const lines = content.split("\n");
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    const trimmed = line.trimStart();
    const runMatch = trimmed.match(/^run:\s*(.*)$/);
    if (runMatch) {
      const rest = runMatch[1];
      if (rest && rest !== "|" && rest !== ">") {
        if (rest.includes("${{")) {
          assert.fail(`${label} must not interpolate inside run: ${line}`);
        }
      } else if (rest === "|" || rest === ">") {
        const baseIndent = line.length - trimmed.length;
        i += 1;
        while (i < lines.length) {
          const bodyLine = lines[i];
          if (bodyLine.trim() === "") {
            i += 1;
            continue;
          }
          const bodyIndent = bodyLine.length - bodyLine.trimStart().length;
          if (bodyIndent <= baseIndent) {
            break;
          }
          if (bodyLine.includes("${{")) {
            assert.fail(`${label} must not interpolate inside run: ${bodyLine}`);
          }
          i += 1;
        }
        continue;
      }
    }
    i += 1;
  }
}

test("getBootstrapTemplates python-local returns twelve files including Python scaffold", () => {
  const templates = getBootstrapTemplates("python-local");
  assert.equal(Object.keys(templates).length, 12);
  assert.ok(templates[".agent-factory.yml"].includes("deploy_mode: local"));
  assert.ok(templates[".github/workflows/ci.yml"].includes("astral-sh/setup-uv"));
  assert.ok(templates[".github/workflows/ci.yml"].includes("uv sync --group dev"));
  assert.ok(templates["pyproject.toml"].includes("ruff>="));
  assert.ok(templates["pyproject.toml"].includes("pytest>="));
  assert.ok(templates["tests/test_smoke.py"].includes("def test_smoke"));
});

test("getBootstrapTemplates generic-local returns nine files without ci.yml", () => {
  const templates = getBootstrapTemplates("generic-local");
  assert.equal(Object.keys(templates).length, 9);
  assert.equal(templates[".github/workflows/ci.yml"], undefined);
});

test("workflow YAML includes reusable workflow references", () => {
  const templates = getBootstrapTemplates("python-local");
  assert.ok(templates[".github/workflows/planner-revise.yml"]);
  assert.ok(templates[".github/workflows/code-fix.yml"]);
  assert.match(
    templates[".github/workflows/planner-revise.yml"],
    new RegExp(`uses: ${REUSABLE}planner-revise\\.yml@v1`),
  );
  assert.match(
    templates[".github/workflows/code-fix.yml"],
    new RegExp(`uses: ${REUSABLE}code-fix\\.yml@v1`),
  );
  for (const [path, content] of Object.entries(templates)) {
  if (
      path.endsWith(".yml") &&
      path.includes("workflows/") &&
      path !== ".github/workflows/ci.yml" &&
      path !== ".github/workflows/ci-main.yml"
    ) {
      assert.match(content, /^name:/m);
      assert.match(content, /^on:/m);
      assert.match(content, /^permissions:/m);
      assert.match(content, /^jobs:/m);
      assert.match(content, new RegExp(`uses: ${REUSABLE}.+@v1$`, "m"));
      assert.equal(content.includes("@main"), false, `${path} must pin @v1, not @main`);
      assert.match(content, /secrets: inherit/);
    }
  }
});

test("ci-main.yml templates for both presets", () => {
  for (const preset of ["python-local", "generic-local"] as const) {
    const content = getBootstrapTemplates(preset)[".github/workflows/ci-main.yml"];
    assert.ok(content.includes("branches: [main]"));
    assert.ok(content.includes("permissions:\n  contents: read"));
    assert.ok(content.includes("timeout-minutes: 15"));
    assert.ok(!content.includes("pull_request:"));
    assert.equal(classifyWorkflowStage(".github/workflows/ci-main.yml"), "ignored");
    assert.equal(isDeployWorkflow(".github/workflows/ci-main.yml", "CI (main)"), false);
    assertNoGithubExpressionInRunBlocks(content, "ci-main.yml");
  }

  const pythonMain = getBootstrapTemplates("python-local")[".github/workflows/ci-main.yml"];
  assert.ok(pythonMain.includes("uv run ruff check ."));
  assert.ok(pythonMain.includes("uv run pytest -q"));

  const genericMain = getBootstrapTemplates("generic-local")[".github/workflows/ci-main.yml"];
  assert.ok(genericMain.includes("[ ! -f .agent-factory.yml ]"));
  assert.ok(genericMain.includes("^[[:space:]]*test_command:[[:space:]]*"));
  assert.ok(genericMain.includes("|| true"));
  assert.ok(genericMain.includes("::notice::No test_command configured"));
});

const CODER_WORKFLOW_PATHS = [
  ".github/workflows/trigger-coder.yml",
  ".github/workflows/code-fix.yml",
  ".github/workflows/planner.yml",
  ".github/workflows/planner-revise.yml",
] as const;

const SECRET_NAMES = [
  "CURSOR_API_KEY",
  "GEMINI_API_KEY",
  "GROQ_API_KEY",
  "OPENAI_API_KEY",
  "NVIDIA_API_KEY",
] as const;

test("coder, fix, and planner templates forward provider secrets via inherit", () => {
  for (const preset of ["python-local", "generic-local"] as const) {
    const templates = getBootstrapTemplates(preset);
    for (const path of CODER_WORKFLOW_PATHS) {
      const content = templates[path];
      assert.ok(content, `${path} missing for ${preset}`);
      assert.ok(content.startsWith("#"), `${path} should start with header comment`);
      assert.ok(content.includes("secrets: inherit"));
      assert.ok(content.includes("stages"));
      for (const secret of SECRET_NAMES) {
        assert.ok(content.includes(secret), `${path} should mention ${secret}`);
      }
      assert.equal(/^\s+secrets:\s*\n\s+\w+:/m.test(content), false);
    }
  }
});

test("coder and fix templates document 15-minute budget and timeout overrides", () => {
  for (const preset of ["python-local", "generic-local"] as const) {
    const templates = getBootstrapTemplates(preset);
    for (const path of [".github/workflows/trigger-coder.yml", ".github/workflows/code-fix.yml"] as const) {
      const content = templates[path];
      assert.ok(content.includes("CODER_FALLBACK_TIMEOUT_SEC"));
      assert.ok(content.includes("GEMINI_CLI_TIMEOUT_SEC"));
      assert.ok(content.includes("CUSTOM_CODER_CMD"));
      assert.ok(content.includes("15"));
      assert.ok(content.includes("600"));
      assert.equal(content.includes("timeout-minutes:"), false);
    }
  }
});

test("bootstrap templates include SECURITY.md and generic PR template", () => {
  for (const preset of ["python-local", "generic-local"] as const) {
    const templates = getBootstrapTemplates(preset);
    assert.ok(templates["SECURITY.md"]);
    assert.ok(templates[".github/PULL_REQUEST_TEMPLATE.md"]);
    assert.ok(templates["SECURITY.md"].includes("## Reporting a vulnerability"));
    assert.ok(templates["SECURITY.md"].includes("## Threat model (self-hosted)"));
    const prTpl = templates[".github/PULL_REQUEST_TEMPLATE.md"];
    assert.ok(prTpl.includes("## Summary"));
    assert.ok(prTpl.includes("## Security / protected paths"));
    assert.ok(prTpl.includes("test_command"));
    assert.ok(prTpl.includes(".agent-factory.yml"));
    assert.equal(prTpl.includes("src/proxy.ts"), false);
    assert.equal(prTpl.includes("src/db/schema.ts"), false);
    assert.equal(prTpl.includes("engine/"), false);
  }
});

test("pr-review.yml triggers and python ci.yml is pull_request-only", () => {
  const prReview = getBootstrapTemplates("python-local")[".github/workflows/pr-review.yml"];
  assert.ok(prReview.includes("ready_for_review"));
  assert.ok(prReview.includes("!startsWith(github.head_ref, 'plan/')"));
  assert.ok(prReview.includes("secrets: inherit"));
  assert.equal(prReview.includes("branches-ignore"), false);

  const ci = getBootstrapTemplates("python-local")[".github/workflows/ci.yml"];
  assert.equal(ci.includes("push:"), false);
  assert.ok(ci.includes("pull_request:"));
});