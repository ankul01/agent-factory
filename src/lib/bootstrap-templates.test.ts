import assert from "node:assert/strict";
import test from "node:test";
import { getBootstrapTemplates } from "./bootstrap-templates";

const REUSABLE = "ankul01/agent-factory/.github/workflows/reusable-";

test("getBootstrapTemplates python-local returns nine files including Python scaffold", () => {
  const templates = getBootstrapTemplates("python-local");
  assert.equal(Object.keys(templates).length, 9);
  assert.ok(templates[".agent-factory.yml"].includes("deploy_mode: local"));
  assert.ok(templates[".github/workflows/ci.yml"].includes("astral-sh/setup-uv"));
  assert.ok(templates[".github/workflows/ci.yml"].includes("uv sync --group dev"));
  assert.ok(templates["pyproject.toml"].includes("ruff>="));
  assert.ok(templates["pyproject.toml"].includes("pytest>="));
  assert.ok(templates["tests/test_smoke.py"].includes("def test_smoke"));
});

test("getBootstrapTemplates generic-local returns six files without ci.yml", () => {
  const templates = getBootstrapTemplates("generic-local");
  assert.equal(Object.keys(templates).length, 6);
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
    if (path.endsWith(".yml") && path.includes("workflows/") && path !== ".github/workflows/ci.yml") {
      assert.match(content, /^name:/m);
      assert.match(content, /^on:/m);
      assert.match(content, /^permissions:/m);
      assert.match(content, /^jobs:/m);
      assert.match(content, new RegExp(`uses: ${REUSABLE}`));
      assert.match(content, /secrets: inherit/);
    }
  }
});