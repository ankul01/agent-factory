import assert from "node:assert/strict";
import { execFileSync, spawnSync } from "node:child_process";
import { chmodSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";

const REPO_ROOT = join(import.meta.dirname, "..", "..");
const INSTALL = join(REPO_ROOT, "install.sh");
const WORKFLOW_NAMES = [
  "planner.yml",
  "planner-revise.yml",
  "trigger-coder.yml",
  "pr-review.yml",
  "code-fix.yml",
] as const;

function templateRoot(): string {
  return join(REPO_ROOT, "release/tier1");
}

function stubBin(repoPathFile: string): string {
  const bin = mkdtempSync(join(tmpdir(), "af-stub-bin-"));
  const curl = `#!/bin/sh
set -eu
dest=""
url=""
while [ $# -gt 0 ]; do
  case "$1" in
    -o)
      dest="$2"
      shift 2
      ;;
    --connect-timeout|--max-time)
      shift 2
      ;;
    -fsSL)
      shift
      ;;
    http://*|https://*)
      url="$1"
      shift
      ;;
    *)
      shift
      ;;
  esac
done
[ -n "$dest" ] || exit 2
[ -n "$url" ] || exit 2
root="\${AF_LEGACY_TEMPLATE_ROOT:?}"
file="\${url##*/}"
src="\${root}/\${file}"
[ -f "$src" ] || exit 22
mkdir -p "\$(dirname "$dest")"
cp "$src" "$dest"
`;
  writeFileSync(join(bin, "curl"), curl, { mode: 0o755 });
  chmodSync(join(bin, "curl"), 0o755);

  const gh = `#!/bin/sh
set -eu
case "$1" in
  auth) exit 0 ;;
  repo)
    case "$2" in
      create) exit 0 ;;
      clone)
        repo="$3"
        dir="$4"
        mkdir -p "$dir"
        printf '%s' "$dir" > "\${AF_LEGACY_REPO_PATH_FILE:?}"
        (cd "$dir" && git init -q -b main && git remote add origin "https://github.com/$repo.git")
        exit 0
        ;;
    esac
    ;;
  secret) exit 0 ;;
  api) exit 0 ;;
  pr) exit 0 ;;
  workflow) printf 'planner.yml\\n' ;;
  *) exit 0 ;;
esac
`;
  writeFileSync(join(bin, "gh"), gh, { mode: 0o755 });
  chmodSync(join(bin, "gh"), 0o755);

  const gitWrapper = `#!/bin/sh
set -eu
for arg in "$@"; do
  if [ "$arg" = "push" ]; then
    exit 0
  fi
done
if [ "$1" = "-C" ]; then
  dir="$2"
  if [ -d "$dir/.git" ]; then
    /usr/bin/git -C "$dir" config user.email "test@example.com" 2>/dev/null || true
    /usr/bin/git -C "$dir" config user.name "Test User" 2>/dev/null || true
  fi
fi
exec /usr/bin/git "$@"
`;
  writeFileSync(join(bin, "git"), gitWrapper, { mode: 0o755 });
  chmodSync(join(bin, "git"), 0o755);

  writeFileSync(
    join(bin, "rm"),
    `#!/bin/sh
if [ "\${AF_LEGACY_KEEP_TEMPS:-}" = "1" ] && [ "\$1" = "-rf" ]; then
  exit 0
fi
exec /usr/bin/rm "$@"
`,
    { mode: 0o755 },
  );
  chmodSync(join(bin, "rm"), 0o755);
  void repoPathFile;
  return bin;
}

function assertWarningBeforeStage1(stderr: string): void {
  const warningIdx = stderr.indexOf("Warning:");
  const stageIdx = stderr.indexOf("Stage 1/8");
  if (warningIdx >= 0) {
    assert.ok(stageIdx < 0 || warningIdx < stageIdx, `Warning must precede Stage 1/8: ${stderr}`);
  }
}

function assertRenderedWorkflows(repoDir: string): void {
  for (const wf of WORKFLOW_NAMES) {
    const content = readFileSync(join(repoDir, ".github/workflows", wf), "utf8");
    assert.match(content, /@v1\.0\.1/);
    assert.doesNotMatch(content, /__AF_WORKFLOW_REF__/);
    assert.doesNotMatch(content, /@v1([^0-9.]|$)/);
    assert.doesNotMatch(content, /vercel\.app/i);
  }
  const config = readFileSync(join(repoDir, ".agent-factory.yml"), "utf8");
  assert.doesNotMatch(config, /vercel\.app/i);
}

function runLegacyInstall(args: string[]): {
  stdout: string;
  stderr: string;
  status: number;
  repoDir: string | null;
  cleanup: () => void;
} {
  const scratch = mkdtempSync(join(tmpdir(), "af-legacy-scratch-"));
  const repoPathFile = join(scratch, "repo-path.txt");
  const bin = stubBin(repoPathFile);
  const script = readFileSync(INSTALL, "utf8");
  const result = spawnSync("sh", ["-s", "--", ...args], {
    input: script,
    encoding: "utf8",
    env: {
      ...process.env,
      CI: "true",
      PATH: `${bin}:${process.env.PATH ?? ""}`,
      AF_LEGACY_TEMPLATE_ROOT: templateRoot(),
      AF_LEGACY_REPO_PATH_FILE: repoPathFile,
      AF_LEGACY_KEEP_TEMPS: "1",
    },
  });
  let repoDir: string | null = null;
  try {
    repoDir = readFileSync(repoPathFile, "utf8").trim() || null;
  } catch {
    repoDir = null;
  }
  const cleanup = () => {
    rmSync(bin, { recursive: true, force: true });
    if (repoDir) {
      rmSync(repoDir, { recursive: true, force: true });
      const parent = join(repoDir, "..");
      rmSync(parent, { recursive: true, force: true });
    }
    rmSync(scratch, { recursive: true, force: true });
  };
  return {
    stdout: result.stdout ?? "",
    stderr: result.stderr ?? "",
    status: result.status ?? 1,
    repoDir,
    cleanup,
  };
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
    const run = runLegacyInstall(["--yes", ...args]);
    try {
      const { stdout, stderr, status, repoDir } = run;
      assert.equal(status, 0, `form ${args.join(" ")} failed: ${stderr}`);
      assert.ok(repoDir, "expected gh clone destination");
      assert.doesNotMatch(stderr, /Warning:/);
      assertRenderedWorkflows(repoDir);
      assert.doesNotMatch(`${stdout}\n${stderr}`, /vercel\.app/i);
    } finally {
      run.cleanup();
    }
  }
});

test("deprecated --ref and --allow-unpinned warn once then install succeeds", () => {
  const cases = [
    ["--ref", "v1"],
    ["--ref", "v1.0.0"],
    ["--ref", "v2"],
    ["--ref", "main"],
    ["--allow-unpinned", "--ref", "main"],
  ];
  for (const extra of cases) {
    const run = runLegacyInstall([
      "--yes",
      "--repo",
      "octo/demo",
      "--placeholder-secret",
      ...extra,
    ]);
    try {
      const { stdout, stderr, status, repoDir } = run;
      assert.equal(status, 0, stderr);
      assert.ok(repoDir, "expected gh clone destination");
      const warnings = stderr.split("\n").filter((line) => line.startsWith("Warning:"));
      assert.ok(warnings.length >= 1);
      assert.match(stderr, /deprecated and ignored/i);
      if (extra.includes("--allow-unpinned") && extra.includes("main")) {
        assert.ok(warnings.length >= 2);
      }
      if (extra.includes("--ref") && extra[extra.indexOf("--ref") + 1] === "v1") {
        assert.match(stderr, /Warning: --ref 'v1' is deprecated/);
      }
      assertWarningBeforeStage1(stderr);
      assertRenderedWorkflows(repoDir);
      assert.doesNotMatch(`${stdout}\n${stderr}`, /vercel\.app/i);
    } finally {
      run.cleanup();
    }
  }
});

test("unsafe --ref and unknown options exit before Stage 1", () => {
  for (const args of [["--ref", ".."], ["--ref", "bad ref"], ["--ref", "evil;rm"], ["--nope"]]) {
    const run = runLegacyInstall(["--dry-run", "--yes", "--repo", "octo/demo", ...args]);
    try {
      const { stderr, status, stdout } = run;
      assert.notEqual(status, 0);
      assert.doesNotMatch(stdout, /Stage 1\/8/);
      assert.doesNotMatch(stderr, /Stage 1\/8/);
    } finally {
      run.cleanup();
    }
  }
});