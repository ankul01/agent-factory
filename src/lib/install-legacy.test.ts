import assert from "node:assert/strict";
import { execFileSync, spawnSync } from "node:child_process";
import { chmodSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";

const REPO_ROOT = join(import.meta.dirname, "..", "..");
const INSTALL = join(REPO_ROOT, "install.sh");

function stubBin(): string {
  const bin = mkdtempSync(join(tmpdir(), "af-stub-bin-"));
  const curl = `#!/bin/sh
# stub: emit tokenized tier1 templates from repo
set -eu
url="\$3"
base="\${url%/*}"
file="\${url##*/}"
root="\${AF_LEGACY_TEMPLATE_ROOT:?}"
dest="\$root/\$file"
[ -f "\$dest" ] || exit 22
cat "\$dest"
`;
  writeFileSync(join(bin, "curl"), curl, { mode: 0o755 });
  chmodSync(join(bin, "curl"), 0o755);

  for (const name of ["gh", "git"]) {
    writeFileSync(
      join(bin, name),
      `#!/bin/sh
set -eu
case "\$1" in
  auth) exit 0 ;;
  repo) exit 0 ;;
  secret) exit 0 ;;
  api) exit 0 ;;
  workflow) printf 'planner.yml\\n' ;;
  pr) exit 0 ;;
  *) exit 0 ;;
esac
`,
      { mode: 0o755 },
    );
    chmodSync(join(bin, name), 0o755);
  }
  return bin;
}

function templateRoot(): string {
  const tier1 = join(REPO_ROOT, "release/tier1");
  return tier1;
}

function runLegacy(args: string[]): { stdout: string; stderr: string; status: number } {
  const bin = stubBin();
  const script = readFileSync(INSTALL, "utf8");
  const result = spawnSync("sh", ["-s", "--", ...args], {
    input: script,
    encoding: "utf8",
    env: {
      ...process.env,
      CI: "true",
      PATH: `${bin}:${process.env.PATH ?? ""}`,
      AF_LEGACY_TEMPLATE_ROOT: templateRoot(),
    },
  });
  return {
    stdout: result.stdout ?? "",
    stderr: result.stderr ?? "",
    status: result.status ?? 1,
  };
}

function assertPinsV101(stdout: string, stderr: string): void {
  const combined = `${stdout}\n${stderr}`;
  assert.doesNotMatch(combined, /vercel\.app/i);
  assert.match(combined, /v1\.0\.1/);
}

test("--help marks deprecated pin flags", () => {
  const script = readFileSync(INSTALL, "utf8");
  const out = execFileSync("sh", ["-s", "--", "--help"], { input: script, encoding: "utf8" });
  assert.match(out, /--ref TAG/);
  assert.match(out, /--allow-unpinned/);
  assert.match(out, /Deprecated/i);
});

test("legacy install forms exit 0 without deprecation warnings", () => {
  const forms = [
    ["--repo", "octo/demo", "--yes", "--placeholder-secret"],
    ["--repo", "octo/demo", "--yes", "--key-env", "GEMINI_API_KEY"],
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
    ["--repo", "octo/demo", "--yes", "--placeholder-secret", "--create"],
    ["--repo", "octo/demo", "--yes", "--placeholder-secret", "--force"],
    ["--repo", "octo/demo", "--yes", "--placeholder-secret", "--ref", "v1.0.1"],
  ];
  for (const args of forms) {
    const { stdout, stderr, status } = runLegacy(["--dry-run", ...args]);
    assert.equal(status, 0, `form ${args.join(" ")} failed: ${stderr}`);
    assert.doesNotMatch(stderr, /Warning:/);
    assertPinsV101(stdout, stderr);
  }
});

test("deprecated --ref and --allow-unpinned warn once then dry-run succeeds", () => {
  const cases = [
    ["--ref", "v1"],
    ["--ref", "v1.0.0"],
    ["--ref", "v2"],
    ["--ref", "main"],
    ["--allow-unpinned", "--ref", "main"],
  ];
  for (const extra of cases) {
    const { stdout, stderr, status } = runLegacy([
      "--dry-run",
      "--yes",
      "--repo",
      "octo/demo",
      "--placeholder-secret",
      ...extra,
    ]);
    assert.equal(status, 0, stderr);
    const warnings = stderr.split("\n").filter((line) => line.startsWith("Warning:"));
    assert.ok(warnings.length >= 1);
    assert.match(stderr, /deprecated and ignored/i);
    if (extra.includes("--allow-unpinned") && extra.includes("main")) {
      assert.ok(warnings.length >= 2);
    }
    assertPinsV101(stdout, stderr);
  }
});

test("unsafe --ref and unknown options exit before Stage 1", () => {
  for (const args of [["--ref", ".."], ["--ref", "bad ref"], ["--ref", "evil;rm"], ["--nope"]]) {
    const { stderr, status, stdout } = runLegacy(["--dry-run", "--yes", "--repo", "octo/demo", ...args]);
    assert.notEqual(status, 0);
    assert.doesNotMatch(stdout, /Stage 1\/8/);
    assert.doesNotMatch(stderr, /Stage 1\/8/);
  }
});