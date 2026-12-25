import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { execSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import test from "node:test";
import { getBootstrapTemplates, getTier1Templates } from "./bootstrap-templates";
import { classifyWorkflowStage, isDeployWorkflow } from "./status";

const require = createRequire(import.meta.url);
const yaml = require("js-yaml") as {
  load: (content: string) => unknown;
};

type PermissionMap = Record<string, string>;

const PERM_RANK: Record<string, number> = { read: 1, write: 2 };

function normalizePermissions(raw: unknown): PermissionMap {
  if (raw === undefined || raw === null) {
    return {};
  }
  if (typeof raw === "string") {
    if (raw === "read-all") {
      return {
        actions: "read",
        checks: "read",
        contents: "read",
        deployments: "read",
        issues: "read",
        "pull-requests": "read",
        statuses: "read",
      };
    }
    if (raw === "write-all") {
      return {
        contents: "write",
        issues: "write",
        "pull-requests": "write",
        packages: "write",
      };
    }
    return {};
  }
  assert.equal(typeof raw, "object");
  const map: PermissionMap = {};
  for (const [key, value] of Object.entries(raw as Record<string, unknown>)) {
    if (typeof value !== "string") {
      assert.fail(`permission ${key} must be string`);
    }
    map[key] = value;
  }
  return map;
}

function permissionSatisfies(caller: string, required: string): boolean {
  const c = PERM_RANK[caller] ?? 0;
  const r = PERM_RANK[required] ?? 0;
  return c >= r;
}

function assertPermissionsCover(
  caller: PermissionMap,
  required: PermissionMap,
  label: string,
): void {
  for (const [key, need] of Object.entries(required)) {
    const got = caller[key];
    assert.ok(got, `${label} must grant ${key} (reusable requires ${need})`);
    assert.ok(
      permissionSatisfies(got, need),
      `${label} grants ${key}: ${got} but reusable requires ${need}`,
    );
  }
}

function unionJobPermissions(
  jobs: Record<string, { permissions?: unknown }> | undefined,
): PermissionMap {
  const union: PermissionMap = {};
  for (const job of Object.values(jobs ?? {})) {
    if (!job || job.permissions === undefined) {
      continue;
    }
    const perms = normalizePermissions(job.permissions);
    for (const [key, value] of Object.entries(perms)) {
      if (!union[key] || (PERM_RANK[value] ?? 0) > (PERM_RANK[union[key]] ?? 0)) {
        union[key] = value;
      }
    }
  }
  return union;
}

function parseWorkflowYaml(content: string): {
  permissions: PermissionMap;
  jobs: Record<string, { permissions?: unknown; uses?: string }>;
} {
  const doc = yaml.load(content) as {
    permissions?: unknown;
    jobs?: Record<string, { permissions?: unknown; uses?: string }>;
  };
  return {
    permissions: normalizePermissions(doc.permissions),
    jobs: doc.jobs ?? {},
  };
}

const REUSABLE_CALLER_CASES = [
  {
    callerPath: ".github/workflows/planner.yml",
    reusableFile: "reusable-planner.yml",
    callerJobId: "plan",
  },
  {
    callerPath: ".github/workflows/planner-revise.yml",
    reusableFile: "reusable-planner-revise.yml",
    callerJobId: "revise",
  },
  {
    callerPath: ".github/workflows/code-fix.yml",
    reusableFile: "reusable-code-fix.yml",
    callerJobId: "code-fix",
  },
  {
    callerPath: ".github/workflows/trigger-coder.yml",
    reusableFile: "reusable-trigger-coder.yml",
    callerJobId: "launch-cursor-coder",
  },
  {
    callerPath: ".github/workflows/pr-review.yml",
    reusableFile: "reusable-pr-review.yml",
    callerJobId: "pr-review",
  },
] as const;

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
  assert.equal(Object.keys(templates).length, 13);
  assert.ok(templates[".agent-factory.yml"].includes("deploy_mode: local"));
  assert.ok(templates[".github/workflows/ci.yml"].includes("astral-sh/setup-uv"));
  assert.ok(templates[".github/workflows/ci.yml"].includes("uv sync --group dev"));
  assert.ok(templates["pyproject.toml"].includes("ruff>="));
  assert.ok(templates["pyproject.toml"].includes("pytest>="));
  assert.ok(templates["tests/test_smoke.py"].includes("def test_smoke"));
});

test("getBootstrapTemplates generic-local returns nine files without ci.yml", () => {
  const templates = getBootstrapTemplates("generic-local");
  assert.equal(Object.keys(templates).length, 10);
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

test("qa-test.yml serializes per-PR concurrency and filters open pulls", () => {
  const content = getBootstrapTemplates("python-local")[".github/workflows/qa-test.yml"];
  assert.ok(content.includes("group: qa-test-${{ github.event.issue.number || github.event.workflow_run.head_branch }}"));
  assert.ok(content.includes("cancel-in-progress: false"));
  assert.ok(content.includes('[.[] | select(.state == "open")][0].number // empty'));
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

test("tier1 caller workflows grant reusable workflow job permissions at workflow and job level", () => {
  const templates = getTier1Templates({ runtime: "python312" });
  const workflowsDir = join(process.cwd(), ".github/workflows");

  for (const { callerPath, reusableFile, callerJobId } of REUSABLE_CALLER_CASES) {
    const callerYaml = templates[callerPath];
    assert.ok(callerYaml, callerPath);

    const reusableMain = parseWorkflowYaml(
      readFileSync(join(workflowsDir, reusableFile), "utf8"),
    );
    const reusableV1 = parseWorkflowYaml(
      execSync(`git show v1:.github/workflows/${reusableFile}`, {
        cwd: process.cwd(),
        encoding: "utf8",
      }),
    );
    const requiredMain = unionJobPermissions(reusableMain.jobs);
    const requiredV1 = unionJobPermissions(reusableV1.jobs);
    assert.deepEqual(
      requiredMain,
      requiredV1,
      `${reusableFile} job permissions differ between main and git tag v1`,
    );

    const caller = parseWorkflowYaml(callerYaml);
    const callerJob = caller.jobs[callerJobId];
    assert.ok(callerJob, `${callerPath} missing job ${callerJobId}`);

    assertPermissionsCover(
      caller.permissions,
      requiredMain,
      `${callerPath} workflow-level`,
    );
    assertPermissionsCover(
      normalizePermissions(callerJob.permissions),
      requiredMain,
      `${callerPath} job ${callerJobId}`,
    );
  }
});

test("trigger-coder template includes pull-requests write at workflow and job level", () => {
  const content = getTier1Templates()[".github/workflows/trigger-coder.yml"];
  const doc = parseWorkflowYaml(content);
  assert.equal(doc.permissions.contents, "read");
  assert.equal(doc.permissions["pull-requests"], "write");
  const jobPerms = normalizePermissions(doc.jobs["launch-cursor-coder"]?.permissions);
  assert.equal(jobPerms.contents, "read");
  assert.equal(jobPerms["pull-requests"], "write");
});
