import assert from "node:assert/strict";
import test from "node:test";
import { getBootstrapTemplates } from "./bootstrap-templates";
import { classifyWorkflowStage, isDeployWorkflow } from "./status";

const REUSABLE = "ankul01/agent-factory/.github/workflows/reusable-";

test("getBootstrapTemplates python-local returns ten files including Python scaffold", () => {
  const templates = getBootstrapTemplates("python-local");
  assert.equal(Object.keys(templates).length, 10);
  assert.ok(templates[".agent-factory.yml"].includes("deploy_mode: local"));
  assert.ok(templates[".github/workflows/ci.yml"].includes("astral-sh/setup-uv"));
  assert.ok(templates[".github/workflows/ci.yml"].includes("uv sync --group dev"));
  assert.ok(templates["pyproject.toml"].includes("ruff>="));
  assert.ok(templates["pyproject.toml"].includes("pytest>="));
  assert.ok(templates["tests/test_smoke.py"].includes("def test_smoke"));
});

test("getBootstrapTemplates generic-local returns seven files without ci.yml", () => {
  const templates = getBootstrapTemplates("generic-local");
  assert.equal(Object.keys(templates).length, 7);
  assert.equal(templates[".github/workflows/ci.yml"], undefined);
});

test("workflow YAML includes reusable workflow references", () => {
  const templates = getBootstrapTemplates("python-local");
  assert.ok(templates[".github/workflows/planner-revise.yml"]);
  assert.ok(templates[".github/workflows/code-fix.yml"]);
  assert.match(
    templates[".github/workflows/planner-revise.yml"],
    new RegExp(`uses: ${REUSABLE}planner-revise\\.yml@main`),
  );
  assert.match(
    templates[".github/workflows/code-fix.yml"],
    new RegExp(`uses: ${REUSABLE}code-fix\\.yml@main`),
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
      assert.match(content, new RegExp(`uses: ${REUSABLE}`));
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
    for (const line of content.split("\n")) {
      if (line.trimStart().startsWith("run:") || line.includes("run: |")) {
        continue;
      }
      if (line.includes("run:") && line.includes("${{")) {
        assert.fail(`ci-main.yml must not interpolate inside run: ${line}`);
      }
    }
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