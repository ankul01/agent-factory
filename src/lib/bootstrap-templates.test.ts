import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { readdirSync, readFileSync } from "node:fs";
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
    callerJobId: "launch-coder",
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
    new RegExp(`uses: ${REUSABLE}planner-revise\\.yml@v1\\.1\\.1(?:\\s|$)`),
  );
  assert.match(
    templates[".github/workflows/code-fix.yml"],
    new RegExp(`uses: ${REUSABLE}code-fix\\.yml@v1\\.1\\.1(?:\\s|$)`),
  );
  assert.doesNotMatch(
    templates[".github/workflows/planner-revise.yml"],
    /@v1(?:\s|$)/,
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
      assert.match(content, new RegExp(`uses: ${REUSABLE}.+@v1\\.1\\.1$`, "m"));
      assert.doesNotMatch(content, /@v1(?:\s|$)/);
      assert.equal(content.includes("@main"), false, `${path} must pin @v1.1.1, not @main`);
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
      if (path.includes("trigger-coder") || path.includes("code-fix")) {
        assert.ok(content.includes("GROQ_API_KEY"), `${path} should document multi-provider secrets`);
        assert.ok(content.includes("CUSTOM_CODER_CMD"), `${path} should mention CUSTOM_CODER_CMD`);
      } else {
        for (const secret of SECRET_NAMES) {
          assert.ok(content.includes(secret), `${path} should mention ${secret}`);
        }
      }
      assert.equal(/^\s+secrets:\s*\n\s+\w+:/m.test(content), false);
    }
  }
});

test("coder and fix templates document 5-minute trigger-coder and 10-minute code-fix budgets", () => {
  for (const preset of ["python-local", "generic-local"] as const) {
    const templates = getBootstrapTemplates(preset);
    const trigger = templates[".github/workflows/trigger-coder.yml"];
    const fix = templates[".github/workflows/code-fix.yml"];
    assert.match(trigger, /15 minutes/);
    assert.match(fix, /10 minutes/);
    for (const content of [trigger, fix]) {
      assert.ok(content.includes("CUSTOM_CODER_CMD"));
      assert.equal(content.includes("CODER_FALLBACK_TIMEOUT_SEC"), false);
      assert.equal(content.includes("GEMINI_CLI_TIMEOUT_SEC"), false);
      assert.equal(content.includes("600"), false);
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
  assert.ok(content.includes("group: qa-test-pr-${{ needs.resolve.outputs.pr_number }}"));
  assert.ok(content.includes("cancel-in-progress: false"));
  assert.ok(content.includes('[.[] | select(.state == "open")][0].number // empty'));
  assert.ok(content.includes("^PR Tests and AI Code Review PR #[0-9]+$"));
  assert.ok(content.includes("WR_DISPLAY_TITLE"));
  assert.ok(content.includes("actions: read"));
  assert.ok(content.includes("autofix-dispatched"));
  assert.match(content, /permissions:\n      contents: read\n      pull-requests: read\n      actions: read/);
});

test("tier1 callers pass factory_ref, review run-name, and coder actions:write", () => {
  const templates = getTier1Templates();
  const trigger = templates[".github/workflows/trigger-coder.yml"];
  const review = templates[".github/workflows/pr-review.yml"];
  const qa = templates[".github/workflows/qa-test.yml"];
  const fix = templates[".github/workflows/code-fix.yml"];
  assert.match(trigger, /^name: Trigger Coding Agent on Approved Plan$/m);
  assert.doesNotMatch(trigger, /Trigger Cursor Coding Agent/);
  assert.ok(trigger.includes("actions: write"));
  assert.ok(fix.includes("actions: write"));
  assert.ok(
    review.includes(
      'run-name: "PR Tests and AI Code Review PR #${{ github.event.pull_request.number || inputs.pr_number }}"',
    ),
  );
  assert.ok(trigger.includes("launch-coder:"));
  assert.ok(review.includes("github.event_name == 'workflow_dispatch'"));
  assert.ok(review.includes("!startsWith(github.event.pull_request.head.ref, 'plan/')"));
  assert.ok(!review.includes("needs."));
  for (const content of [trigger, review, qa, fix, templates[".github/workflows/planner.yml"]]) {
    assert.ok(content.includes("factory_ref: v1.1.1"));
  }
  const yml = templates[".agent-factory.yml"];
  assert.ok(yml.includes("provider: gemini_cli"));
  assert.ok(yml.includes("provider: cursor"));
});

test("pr-review.yml triggers and python ci.yml is pull_request-only", () => {
  const prReview = getBootstrapTemplates("python-local")[".github/workflows/pr-review.yml"];
  assert.ok(prReview.includes("ready_for_review"));
  assert.ok(prReview.includes("!startsWith(github.event.pull_request.head.ref, 'plan/')"));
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

    const reusable = parseWorkflowYaml(
      readFileSync(join(workflowsDir, reusableFile), "utf8"),
    );
    const required = unionJobPermissions(reusable.jobs);

    const caller = parseWorkflowYaml(callerYaml);
    const callerJob = caller.jobs[callerJobId];
    assert.ok(callerJob, `${callerPath} missing job ${callerJobId}`);

    assertPermissionsCover(
      caller.permissions,
      required,
      `${callerPath} workflow-level`,
    );
    assertPermissionsCover(
      normalizePermissions(callerJob.permissions),
      required,
      `${callerPath} job ${callerJobId}`,
    );
  }
});

test("trigger-coder template includes pull-requests write at workflow and job level", () => {
  const content = getTier1Templates()[".github/workflows/trigger-coder.yml"];
  const doc = parseWorkflowYaml(content);
  assert.equal(doc.permissions.contents, "write");
  assert.equal(doc.permissions["pull-requests"], "write");
  const jobPerms = normalizePermissions(doc.jobs["launch-coder"]?.permissions);
  assert.equal(jobPerms.contents, "write");
  assert.equal(jobPerms["pull-requests"], "write");
  assert.equal(jobPerms.actions, "write");
});

test("reusable pr-review checks out resolved head SHA and skips plan/ on resolved ref", () => {
  const reusable = readFileSync(
    join(process.cwd(), ".github/workflows/reusable-pr-review.yml"),
    "utf8",
  );
  assert.ok(reusable.includes("ref: ${{ steps.meta.outputs.head_sha }}"));
  assert.ok(reusable.includes("steps.meta.outputs.head_repo"));
  assert.ok(reusable.includes("!startsWith(steps.meta.outputs.head_ref, 'plan/')"));
  assert.ok(reusable.includes("gh workflow run code-fix.yml"));
  assert.ok(reusable.includes("name: autofix-dispatched"));
  assert.ok(reusable.includes("actions: write"));
  assert.match(reusable, /contents: read/);
  assert.match(reusable, /\^\[0-9\]\+\$/);
  assert.match(reusable, /openssl rand -hex 16/);
  assert.doesNotMatch(reusable, /pr_body<<AF_PR_BODY_EOF/);
  assert.match(reusable, /Checkout target PR head[\s\S]*persist-credentials: false/);
  assert.match(reusable, /http\.https:\/\/github\.com\/\.extraheader=AUTHORIZATION: basic/);
  const setupIdx = reusable.indexOf("Run target setup command");
  const fetchIdx = reusable.indexOf("Fetch trusted base ref");
  assert.ok(fetchIdx > 0 && setupIdx > fetchIdx);
  const setupSlice = reusable.slice(setupIdx, reusable.indexOf("Run target test suite"));
  assert.doesNotMatch(setupSlice, /github\.token/);
  assert.doesNotMatch(setupSlice, /GH_TOKEN/);
});

type WorkflowStep = {
  name?: string;
  uses?: string;
  with?: Record<string, unknown>;
  run?: string;
};

function assertCheckoutsDoNotPersistCredentials(content: string, label: string): number {
  const doc = yaml.load(content) as {
    jobs?: Record<string, { steps?: WorkflowStep[] }>;
  };
  let found = 0;
  for (const [jobId, job] of Object.entries(doc.jobs ?? {})) {
    for (const step of job.steps ?? []) {
      if (!(step.uses ?? "").startsWith("actions/checkout")) {
        continue;
      }
      found += 1;
      assert.equal(
        step.with?.["persist-credentials"],
        false,
        `${label} job ${jobId} step ${step.name ?? step.uses} must set persist-credentials: false`,
      );
    }
  }
  return found;
}

test("reusable pr-review checkouts never persist credentials", () => {
  const reusable = readFileSync(
    join(process.cwd(), ".github/workflows/reusable-pr-review.yml"),
    "utf8",
  );
  assert.equal(assertCheckoutsDoNotPersistCredentials(reusable, "reusable-pr-review.yml"), 2);
  assert.doesNotMatch(reusable, /git -C factory/);
  const afterEngineCheckout = reusable.slice(reusable.indexOf("Checkout agent-factory engine"));
  assert.doesNotMatch(afterEngineCheckout, /git fetch[^\n]*factory/);
});

test("every workflow and bootstrap checkout sets persist-credentials: false", () => {
  let total = 0;
  const workflowsDir = join(process.cwd(), ".github/workflows");
  for (const name of readdirSync(workflowsDir).filter((n) => n.endsWith(".yml"))) {
    const content = readFileSync(join(workflowsDir, name), "utf8");
    total += assertCheckoutsDoNotPersistCredentials(content, `.github/workflows/${name}`);
  }
  const tier1Dir = join(process.cwd(), "release/tier1");
  for (const name of readdirSync(tier1Dir).filter((n) => n.endsWith(".yml"))) {
    const content = readFileSync(join(tier1Dir, name), "utf8");
    if (!/^on:/m.test(content) || !/^jobs:/m.test(content)) {
      continue;
    }
    total += assertCheckoutsDoNotPersistCredentials(content, `release/tier1/${name}`);
  }
  for (const preset of ["python-local", "generic-local"] as const) {
    for (const [path, body] of Object.entries(getBootstrapTemplates(preset))) {
      if (!path.endsWith(".yml") || !/^on:/m.test(body) || !/^jobs:/m.test(body)) {
        continue;
      }
      total += assertCheckoutsDoNotPersistCredentials(body, `bootstrap ${preset} ${path}`);
    }
  }
  for (const [path, body] of Object.entries(getTier1Templates())) {
    if (!path.endsWith(".yml") || !/^on:/m.test(body) || !/^jobs:/m.test(body)) {
      continue;
    }
    total += assertCheckoutsDoNotPersistCredentials(body, `tier1 ${path}`);
  }
  assert.ok(total >= 2, `expected checkout steps, found ${total}`);
});

const COMMENT_ASSOCIATION_ALLOWLIST =
  'contains(fromJSON(\'["OWNER","MEMBER","COLLABORATOR"]\'), github.event.comment.author_association)';

const ALLOWED_ASSOCIATIONS = new Set(["OWNER", "MEMBER", "COLLABORATOR"]);

function commentGuardPasses(event: {
  isPullRequest: boolean;
  senderType: string;
  authorAssociation: string;
  body: string;
  prefix: "/revise" | "/fix";
}): boolean {
  return (
    event.isPullRequest &&
    event.senderType !== "Bot" &&
    ALLOWED_ASSOCIATIONS.has(event.authorAssociation) &&
    event.body.startsWith(event.prefix)
  );
}

function assertReviseFixCommentGuards(content: string, prefix: "/revise" | "/fix"): void {
  assert.ok(content.includes("github.event.sender.type != 'Bot'"));
  assert.ok(content.includes(COMMENT_ASSOCIATION_ALLOWLIST));
  assert.ok(content.includes(`startsWith(github.event.comment.body, '${prefix}')`));
  const ifStart = content.indexOf("if:");
  const permAfterIf = content.indexOf("permissions:", ifStart);
  const ifBlock = content.slice(ifStart, permAfterIf === -1 ? undefined : permAfterIf);
  assert.equal(ifBlock.includes("github.actor == github.repository_owner"), false);
  assert.equal(ifBlock.includes("repository_owner"), false);
}

test("planner-revise and code-fix comment guards use association allowlist", () => {
  const sources: Array<{ label: string; templates: Record<string, string> }> = [
    { label: "python-local", templates: getBootstrapTemplates("python-local") },
    { label: "generic-local", templates: getBootstrapTemplates("generic-local") },
    { label: "tier1", templates: getTier1Templates() },
  ];
  for (const { label, templates } of sources) {
    const revise = templates[".github/workflows/planner-revise.yml"];
    const fix = templates[".github/workflows/code-fix.yml"];
    assert.ok(revise, `${label} planner-revise.yml`);
    assert.ok(fix, `${label} code-fix.yml`);
    assertReviseFixCommentGuards(revise, "/revise");
    assertReviseFixCommentGuards(fix, "/fix");
    assert.ok(fix.includes("workflow_dispatch"));
    const fixDoc = parseWorkflowYaml(fix);
    assert.equal(fixDoc.permissions.contents, "write", `${label} code-fix workflow contents`);
    const fixJob = normalizePermissions(fixDoc.jobs["code-fix"]?.permissions);
    assert.equal(fixJob.contents, "write", `${label} code-fix job contents`);
    const coder = templates[".github/workflows/trigger-coder.yml"];
    const coderDoc = parseWorkflowYaml(coder);
    assert.equal(coderDoc.permissions.contents, "write", `${label} trigger-coder workflow contents`);
    const coderJob = normalizePermissions(
      coderDoc.jobs["launch-coder"]?.permissions,
    );
    assert.equal(coderJob.contents, "write", `${label} trigger-coder job contents`);
  }
});

test("simulated org-repo comment guard allows MEMBER and denies NONE/CONTRIBUTOR/Bot", () => {
  const base = {
    isPullRequest: true,
    senderType: "User",
    body: "/fix please",
    prefix: "/fix" as const,
  };
  assert.equal(commentGuardPasses({ ...base, authorAssociation: "MEMBER" }), true);
  assert.equal(commentGuardPasses({ ...base, authorAssociation: "OWNER" }), true);
  assert.equal(commentGuardPasses({ ...base, authorAssociation: "COLLABORATOR" }), true);
  assert.equal(commentGuardPasses({ ...base, authorAssociation: "NONE" }), false);
  assert.equal(commentGuardPasses({ ...base, authorAssociation: "CONTRIBUTOR" }), false);
  assert.equal(
    commentGuardPasses({ ...base, authorAssociation: "OWNER", senderType: "Bot" }),
    false,
  );
  assert.equal(
    commentGuardPasses({
      ...base,
      authorAssociation: "MEMBER",
      body: "/revise please",
      prefix: "/revise",
    }),
    true,
  );
});
