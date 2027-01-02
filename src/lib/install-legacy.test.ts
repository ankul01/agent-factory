import assert from "node:assert/strict";
import { execFileSync, spawnSync } from "node:child_process";
import { mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";

const REPO_ROOT = join(import.meta.dirname, "..", "..");
const INSTALL = join(REPO_ROOT, "install.sh");
const TIER1 = join(REPO_ROOT, "release/tier1");

const WORKFLOW_FILES = [
  "planner.yml",
  "planner-revise.yml",
  "plan-review.yml",
  "trigger-coder.yml",
  "pr-review.yml",
  "qa-test.yml",
  "code-fix.yml",
] as const;

type LegacyArgs = {
  provider: string;
  model: string;
  runtime: string;
  refCli: string;
  allowUnpinned: boolean;
};

function parseLegacyArgs(argv: string[]): LegacyArgs {
  let provider = "gemini";
  let model = "";
  let runtime = "none";
  let refCli = "v1.1.1";
  let allowUnpinned = false;
  for (let i = 0; i < argv.length; i += 1) {
    const flag = argv[i];
    if (flag === "--provider") {
      provider = argv[++i] ?? provider;
    } else if (flag === "--model") {
      model = argv[++i] ?? model;
    } else if (flag === "--runtime") {
      runtime = argv[++i] ?? runtime;
    } else if (flag === "--ref") {
      refCli = argv[++i] ?? refCli;
    } else if (flag === "--allow-unpinned") {
      allowUnpinned = true;
    }
  }
  return { provider, model, runtime, refCli, allowUnpinned };
}

function copyTier1AssetsTo(dir: string): void {
  for (const name of [
    "agent-factory.yml",
    "code-fix.yml",
    "plan-review.yml",
    "planner-revise.yml",
    "planner.yml",
    "pr-review.yml",
    "qa-test.yml",
    "trigger-coder.yml",
    "SHA256SUMS",
  ]) {
    writeFileSync(join(dir, name), readFileSync(join(TIER1, name), "utf8"));
  }
}

function runStage3Fill(parsed: LegacyArgs): string {
  const assets = mkdtempSync(join(tmpdir(), "af-legacy-assets-"));
  const out = mkdtempSync(join(tmpdir(), "af-legacy-out-"));
  copyTier1AssetsTo(assets);
  const modelShell =
    parsed.model === "" ? 'MODEL=""' : `MODEL='${parsed.model.replace(/'/g, `'\"'\"'`)}'`;
  const script = `. "${INSTALL}"
PROVIDER='${parsed.provider}'
${modelShell}
RUNTIME='${parsed.runtime}'
REF_CLI='${parsed.refCli}'
ALLOW_UNPINNED=${parsed.allowUnpinned ? "true" : "false"}
verify_assets "${assets}" "${assets}/SHA256SUMS"
fill_templates "${assets}" "${out}"`;
  execFileSync("sh", ["-c", script], { env: { ...process.env, AF_INSTALL_SOURCE_ONLY: "1" } });
  return out;
}

function assertWorkflowPinsAtV110(repoRoot: string): void {
  for (const wf of WORKFLOW_FILES) {
    const content = readFileSync(join(repoRoot, ".github/workflows", wf), "utf8");
    assert.match(content, /@v1\.1\.1/, wf);
    assert.doesNotMatch(content, /@v1([^0-9.]|$)/, wf);
    assert.doesNotMatch(content, /vercel\.app/i, wf);
  }
}

function assertReviseFixGuardsAndCoderWrite(repoRoot: string): void {
  const association =
    'contains(fromJSON(\'["OWNER","MEMBER","COLLABORATOR"]\'), github.event.comment.author_association)';
  const revise = readFileSync(join(repoRoot, ".github/workflows/planner-revise.yml"), "utf8");
  const fix = readFileSync(join(repoRoot, ".github/workflows/code-fix.yml"), "utf8");
  const trigger = readFileSync(join(repoRoot, ".github/workflows/trigger-coder.yml"), "utf8");
  for (const content of [revise, fix]) {
    assert.ok(content.includes(association));
    const ifStart = content.indexOf("if:");
    const permAfterIf = content.indexOf("permissions:", ifStart);
    const ifBlock = content.slice(ifStart, permAfterIf === -1 ? undefined : permAfterIf);
    assert.equal(ifBlock.includes("repository_owner"), false);
  }
  assert.ok(fix.includes("contents: write"));
  assert.ok(trigger.includes("contents: write"));
}

function runInstallScript(args: string[]): { stdout: string; stderr: string; status: number } {
  const script = readFileSync(INSTALL, "utf8");
  const result = spawnSync("sh", ["-s", "--", ...args], {
    input: script,
    encoding: "utf8",
    env: { ...process.env, CI: "true", DEBIAN_FRONTEND: "noninteractive" },
  });
  return {
    stdout: result.stdout ?? "",
    stderr: result.stderr ?? "",
    status: result.status ?? 1,
  };
}

function assertWarningBeforeStage1(stderr: string, stdout: string): void {
  assert.match(stderr, /Warning:/);
  assert.match(stdout, /Stage 1\/8/);
}

test("--help marks deprecated pin flags", () => {
  const out = execFileSync("sh", ["-s", "--", "--help"], {
    input: readFileSync(INSTALL, "utf8"),
    encoding: "utf8",
  });
  assert.match(out, /--ref TAG/);
  assert.match(out, /--allow-unpinned/);
  assert.match(out, /Deprecated/i);
});

test("legacy install forms pin @v1.1.1 via verify/fill without vercel.app", () => {
  const forms: string[][] = [
    ["--repo", "octo/demo", "--yes", "--placeholder-secret", "--provider", "gemini"],
    ["--repo", "octo/demo", "--yes", "--key-env", "GEMINI_API_KEY", "--provider", "gemini"],
    [
      "--repo",
      "octo/demo",
      "--yes",
      "--placeholder-secret",
      "--provider",
      "groq",
      "--model",
      "openai/gpt-oss-120b",
      "--runtime",
      "python312",
    ],
    ["--repo", "octo/demo", "--yes", "--placeholder-secret", "--create", "--provider", "gemini"],
    ["--repo", "octo/demo", "--yes", "--placeholder-secret", "--force", "--provider", "gemini"],
    ["--repo", "octo/demo", "--yes", "--placeholder-secret", "--ref", "v1.0.1", "--provider", "gemini"],
  ];
  for (const args of forms) {
    const outDir = runStage3Fill(parseLegacyArgs(args));
    assertWorkflowPinsAtV110(outDir);
    assertReviseFixGuardsAndCoderWrite(outDir);
    const config = readFileSync(join(outDir, ".agent-factory.yml"), "utf8");
    assert.doesNotMatch(config, /vercel\.app/i);
  }
});

test("deprecated --ref and --allow-unpinned warn before Stage 1 and still pin @v1.1.1", () => {
  const cases: string[][] = [
    ["--dry-run", "--yes", "--repo", "octo/demo", "--placeholder-secret", "--provider", "gemini", "--ref", "v1"],
    ["--dry-run", "--yes", "--repo", "octo/demo", "--placeholder-secret", "--provider", "gemini", "--ref", "v1.0.0"],
    ["--dry-run", "--yes", "--repo", "octo/demo", "--placeholder-secret", "--provider", "gemini", "--ref", "v2"],
    ["--dry-run", "--yes", "--repo", "octo/demo", "--placeholder-secret", "--provider", "gemini", "--ref", "main"],
    [
      "--dry-run",
      "--yes",
      "--repo",
      "octo/demo",
      "--placeholder-secret",
      "--provider",
      "gemini",
      "--allow-unpinned",
      "--ref",
      "main",
    ],
  ];
  for (const extra of cases) {
    const { stdout, stderr, status } = runInstallScript(extra);
    assert.equal(status, 0, stderr);
    const warnings = stderr.split("\n").filter((line) => line.startsWith("Warning:"));
    assert.ok(warnings.length >= 1);
    assert.match(stderr, /deprecated and ignored/i);
    if (extra.includes("--allow-unpinned") && extra.includes("main")) {
      assert.ok(warnings.length >= 2);
    }
    if (extra.includes("--ref") && extra[extra.indexOf("--ref") + 1] === "v1") {
      assert.match(stderr, /Warning: --ref 'v1' is deprecated/);
    }
    assertWarningBeforeStage1(stderr, stdout);

    const parsed = parseLegacyArgs(extra);
    const outDir = runStage3Fill(parsed);
    assertWorkflowPinsAtV110(outDir);
  }
});

test("unsafe --ref and unknown options exit before Stage 1", () => {
  for (const args of [
    ["--dry-run", "--yes", "--repo", "octo/demo", "--ref", ".."],
    ["--dry-run", "--yes", "--repo", "octo/demo", "--ref", "bad ref"],
    ["--dry-run", "--yes", "--repo", "octo/demo", "--ref", "evil;rm"],
    ["--dry-run", "--yes", "--repo", "octo/demo", "--nope"],
  ]) {
    const { stderr, status, stdout } = runInstallScript(args);
    assert.notEqual(status, 0);
    assert.doesNotMatch(stdout, /Stage 1\/8/);
    assert.doesNotMatch(stderr, /Stage 1\/8/);
  }
});