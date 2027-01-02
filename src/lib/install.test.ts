import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { execFileSync, spawnSync } from "node:child_process";
import { mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import { GET } from "@/app/install/route";
import {
  getBootstrapTemplates,
  getTier1ReleaseTemplates,
  getTier1Templates,
} from "@/lib/bootstrap-templates";
import {
  generateInstallScript,
  validateInstallKeyEnvFlag,
  validateInstallProviderFlag,
} from "@/lib/generate-install-script";
import {
  GITHUB_RELEASES_LATEST_DOWNLOAD,
  RELEASE_TAG,
  githubReleaseAssetUrl,
} from "@/lib/install-origin";
import { getProvider, listProviderSlugs, resolveModelForProvider } from "@/lib/providers";
import { NextRequest } from "next/server";

const REPO_ROOT = join(import.meta.dirname, "..", "..");
const COMMITTED_INSTALL = join(REPO_ROOT, "install.sh");

function runInstallSh(args: string[], input?: string): string {
  const script = readFileSync(COMMITTED_INSTALL, "utf8");
  return execFileSync("sh", ["-s", "--", ...args], {
    input: input ?? script,
    encoding: "utf8",
    env: { ...process.env, CI: "true", DEBIAN_FRONTEND: "noninteractive" },
  });
}

test("install-origin has no vercel substring and exposes GitHub release URLs", () => {
  const src = readFileSync(join(REPO_ROOT, "src/lib/install-origin.ts"), "utf8");
  assert.doesNotMatch(src, /vercel/i);
  assert.match(src, /https:\/\/github\.com\/ankul01\/agent-factory\/releases\//);
  assert.equal(RELEASE_TAG, "v1.1.1");
  assert.equal(
    githubReleaseAssetUrl("planner.yml"),
    "https://github.com/ankul01/agent-factory/releases/download/v1.1.1/planner.yml",
  );
  assert.throws(() => githubReleaseAssetUrl(".agent-factory.yml"));
  assert.throws(() => githubReleaseAssetUrl("evil/path"));
});

test("committed install.sh matches generateInstallScript byte-for-byte", () => {
  const onDisk = readFileSync(COMMITTED_INSTALL, "utf8");
  const generated = generateInstallScript();
  assert.equal(onDisk, generated);
  assert.ok(onDisk.startsWith("#!/bin/sh"));
  assert.doesNotMatch(onDisk, /vercel\.app/i);
  assert.doesNotMatch(onDisk, /\$ORIGIN/);
  assert.match(onDisk, /releases\/download\/v1\.1\.1/);
  assert.match(onDisk, /PINNED_REF='v1\.1\.1'/);
  assert.ok(onDisk.includes(GITHUB_RELEASES_LATEST_DOWNLOAD));
});

test("GET /install returns static script regardless of hostile Host", async () => {
  const prevProd = process.env.VERCEL_PROJECT_PRODUCTION_URL;
  const prevUrl = process.env.VERCEL_URL;
  const prevOverride = process.env.INSTALL_SCRIPT_ORIGIN;
  delete process.env.VERCEL_PROJECT_PRODUCTION_URL;
  delete process.env.VERCEL_URL;
  delete process.env.INSTALL_SCRIPT_ORIGIN;
  try {
    const request = new NextRequest("http://127.0.0.1:3000/install", {
      headers: {
        "x-forwarded-host": "evil.example.com",
        host: "evil.example.com",
        "x-forwarded-proto": "https",
      },
    });
    const response = await GET(request);
    const body = await response.text();
    assert.equal(body, generateInstallScript());
    assert.doesNotMatch(body, /evil\.example\.com/);
    assert.doesNotMatch(body, /vercel\.app/i);
  } finally {
    if (prevProd === undefined) delete process.env.VERCEL_PROJECT_PRODUCTION_URL;
    else process.env.VERCEL_PROJECT_PRODUCTION_URL = prevProd;
    if (prevUrl === undefined) delete process.env.VERCEL_URL;
    else process.env.VERCEL_URL = prevUrl;
    if (prevOverride === undefined) delete process.env.INSTALL_SCRIPT_ORIGIN;
    else process.env.INSTALL_SCRIPT_ORIGIN = prevOverride;
  }
});

test("GET /install returns shell script with correct headers and shebang", async () => {
  const request = new NextRequest("http://localhost:3000/install");
  const response = await GET(request);
  assert.equal(response.status, 200);
  assert.equal(response.headers.get("Content-Type"), "text/x-shellscript; charset=utf-8");
  assert.equal(response.headers.get("Cache-Control"), "private, no-store");
  const body = await response.text();
  assert.ok(body.startsWith("#!/bin/sh"));
});

test("GET /install?format=json and path= keep public cache headers", async () => {
  const jsonRequest = new NextRequest("http://localhost:3000/install?format=json");
  const jsonResponse = await GET(jsonRequest);
  assert.equal(jsonResponse.status, 200);
  assert.equal(jsonResponse.headers.get("Cache-Control"), "public, s-maxage=300");

  const pathRequest = new NextRequest(
    "http://localhost:3000/install?path=.github/workflows/planner.yml",
  );
  const pathResponse = await GET(pathRequest);
  assert.equal(pathResponse.status, 200);
  assert.equal(pathResponse.headers.get("Cache-Control"), "public, s-maxage=300");
});

test("GET /install?path=% does not throw URIError and returns 404", async () => {
  const request = new NextRequest("http://localhost:3000/install?path=%");
  const response = await GET(request);
  assert.equal(response.status, 404);
  const body = (await response.json()) as { error: string };
  assert.match(body.error, /Unknown template path/i);
});

test("GET /install rejects unknown runtime with HTTP 400", async () => {
  const request = new NextRequest(
    "http://localhost:3000/install?format=json&runtime=node22",
  );
  const response = await GET(request);
  assert.equal(response.status, 400);
  const body = (await response.json()) as { error: string };
  assert.match(body.error, /Invalid runtime/i);
  assert.match(body.error, /python312/);
});

test("GET /install accepts runtime=python312", async () => {
  const request = new NextRequest(
    "http://localhost:3000/install?format=json&runtime=python312",
  );
  const response = await GET(request);
  assert.equal(response.status, 200);
});

test("resolveModelForProvider keeps multi-slash model ids after provider prefix", () => {
  assert.equal(
    resolveModelForProvider("openrouter", "openrouter/openai/gpt-4o"),
    "openai/gpt-4o",
  );
  assert.equal(
    resolveModelForProvider("groq", "groq/openai/gpt-oss-120b"),
    "openai/gpt-oss-120b",
  );
  assert.equal(resolveModelForProvider("gemini", "gemini-2.0-flash"), "gemini-2.0-flash");
});

test("GET /install?format=json preserves multi-slash OpenRouter model in YAML", async () => {
  const request = new NextRequest(
    "http://localhost:3000/install?format=json&provider=openrouter&model=openrouter/openai/gpt-4o",
  );
  const response = await GET(request);
  assert.equal(response.status, 200);
  const templates = (await response.json()) as Record<string, string>;
  assert.match(templates[".agent-factory.yml"], /model: openai\/gpt-4o/);
  assert.doesNotMatch(templates[".agent-factory.yml"], /model: openai$/m);
});

test("generated install.sh passes sh -n syntax check", () => {
  const script = readFileSync(COMMITTED_INSTALL, "utf8");
  execFileSync("sh", ["-n", "-"], { input: script });
});

test("install script downloads release assets with curl timeouts", () => {
  const script = readFileSync(COMMITTED_INSTALL, "utf8");
  assert.match(script, /curl -fsSL --connect-timeout 15 --max-time 60/);
  assert.match(script, /RELEASE_DOWNLOAD_BASE/);
  assert.doesNotMatch(script, / -G /);
});

test("release/tier1/SHA256SUMS matches on-disk digests and lists agent-factory.yml", () => {
  const sumsPath = join(REPO_ROOT, "release/tier1/SHA256SUMS");
  const sums = readFileSync(sumsPath, "utf8");
  assert.match(sums, /^[0-9a-f]{64}  agent-factory\.yml$/m);
  for (const line of sums.trim().split("\n")) {
    const [hex, name] = line.split("  ");
    assert.match(hex, /^[0-9a-f]{64}$/);
    const path =
      name === "install.sh" ? join(REPO_ROOT, "install.sh") : join(REPO_ROOT, "release/tier1", name);
    const digest = createHash("sha256").update(readFileSync(path, "utf8")).digest("hex");
    assert.equal(digest, hex);
  }
});

test("verify_assets accepts matching templates and rejects tampered planner.yml", () => {
  const tier1 = join(REPO_ROOT, "release/tier1");
  const work = mkdtempSync(join(tmpdir(), "af-verify-"));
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
    writeFileSync(join(work, name), readFileSync(join(tier1, name), "utf8"));
  }
  const source = `. "${COMMITTED_INSTALL}"; verify_assets "${work}" "${work}/SHA256SUMS"`;
  execFileSync("sh", ["-c", source], { env: { ...process.env, AF_INSTALL_SOURCE_ONLY: "1" } });

  writeFileSync(join(work, "planner.yml"), "tampered\n");
  assert.throws(() => {
    execFileSync("sh", ["-c", source], {
      env: { ...process.env, AF_INSTALL_SOURCE_ONLY: "1" },
      stdio: "pipe",
    });
  });

  const missingPlanner = mkdtempSync(join(tmpdir(), "af-sums-"));
  writeFileSync(
    join(missingPlanner, "SHA256SUMS"),
    readFileSync(join(tier1, "SHA256SUMS"), "utf8").replace(/^.*planner\.yml$/m, ""),
  );
  for (const name of [
    "agent-factory.yml",
    "code-fix.yml",
    "plan-review.yml",
    "planner-revise.yml",
    "planner.yml",
    "pr-review.yml",
    "qa-test.yml",
    "trigger-coder.yml",
  ]) {
    writeFileSync(join(missingPlanner, name), readFileSync(join(tier1, name), "utf8"));
  }
  const sourceMissing = `. "${COMMITTED_INSTALL}"; verify_assets "${missingPlanner}" "${missingPlanner}/SHA256SUMS"`;
  assert.throws(() => {
    execFileSync("sh", ["-c", sourceMissing], {
      env: { ...process.env, AF_INSTALL_SOURCE_ONLY: "1" },
      stdio: "pipe",
    });
  });
});

test("fill_templates pins @v1.1.1 and supports groq runtime python312", () => {
  const tier1 = join(REPO_ROOT, "release/tier1");
  const assets = mkdtempSync(join(tmpdir(), "af-assets-"));
  const out = mkdtempSync(join(tmpdir(), "af-out-"));
  for (const name of [
    "agent-factory.yml",
    "code-fix.yml",
    "plan-review.yml",
    "planner-revise.yml",
    "planner.yml",
    "pr-review.yml",
    "qa-test.yml",
    "trigger-coder.yml",
  ]) {
    writeFileSync(join(assets, name), readFileSync(join(tier1, name), "utf8"));
  }
  const fillGroq = `. "${COMMITTED_INSTALL}"
PROVIDER=groq
MODEL=
RUNTIME=python312
fill_templates "${assets}" "${out}"`;
  execFileSync("sh", ["-c", fillGroq], { env: { ...process.env, AF_INSTALL_SOURCE_ONLY: "1" } });
  const config = readFileSync(join(out, ".agent-factory.yml"), "utf8");
  assert.match(config, /provider: groq/);
  assert.match(config, /openai\/gpt-oss-120b/);
  assert.match(config, /gemini_cli/);
  assert.match(config, /code:/);
  assert.match(config, /fix:/);
  assert.doesNotMatch(config, /__AF_CODE_FIX_STAGES__/);
  const prReview = readFileSync(join(out, ".github/workflows/pr-review.yml"), "utf8");
  assert.match(prReview, /runtime: python312/);
  for (const wf of ["planner.yml", "planner-revise.yml", "plan-review.yml", "trigger-coder.yml", "pr-review.yml", "qa-test.yml", "code-fix.yml"]) {
    const content = readFileSync(join(out, ".github/workflows", wf), "utf8");
    assert.match(content, /@v1\.1\.1/);
    assert.doesNotMatch(content, /__AF_WORKFLOW_REF__/);
    assert.doesNotMatch(content, /@v1([^0-9.]|$)/);
  }

  try {
    execFileSync(
      "sh",
      [
        "-c",
        `. "${COMMITTED_INSTALL}"
PROVIDER=gemini
MODEL=
RUNTIME=java21
validate_runtime_or_exit`,
      ],
      { env: { ...process.env, AF_INSTALL_SOURCE_ONLY: "1" }, stdio: "pipe" },
    );
    assert.fail("expected runtime reject");
  } catch {
  }
});

function runFillTemplates(
  provider: string,
  model: string,
  runtime: string,
  testCommand = "",
): { assets: string; out: string } {
  const tier1 = join(REPO_ROOT, "release/tier1");
  const assets = mkdtempSync(join(tmpdir(), "af-assets-"));
  const out = mkdtempSync(join(tmpdir(), "af-out-"));
  for (const name of [
    "agent-factory.yml",
    "code-fix.yml",
    "plan-review.yml",
    "planner-revise.yml",
    "planner.yml",
    "pr-review.yml",
    "qa-test.yml",
    "trigger-coder.yml",
  ]) {
    writeFileSync(join(assets, name), readFileSync(join(tier1, name), "utf8"));
  }
  const modelShell = model === "" ? 'MODEL=""' : `MODEL='${model.replace(/'/g, `'\"'\"'`)}'`;
  const testShell =
    testCommand === "" ? 'TEST_COMMAND=""' : `TEST_COMMAND='${testCommand.replace(/'/g, `'\"'\"'`)}'`;
  const script = `. "${COMMITTED_INSTALL}"
PROVIDER='${provider}'
${modelShell}
${testShell}
RUNTIME='${runtime}'
fill_templates "${assets}" "${out}"`;
  execFileSync("sh", ["-c", script], { env: { ...process.env, AF_INSTALL_SOURCE_ONLY: "1" } });
  return { assets, out };
}

test("fill_templates YAML-escapes test_command with && and quotes", () => {
  const filled = runFillTemplates(
    "gemini",
    "",
    "none",
    'npm run lint && npm test -- --grep "foo"',
  );
  const config = readFileSync(join(filled.out, ".agent-factory.yml"), "utf8");
  assert.match(config, /test_command: "npm run lint && npm test -- --grep \\"foo\\""/);
  assert.doesNotMatch(config, /__AF_TEST_COMMAND__/);
  assert.doesNotMatch(config, /__AF_TEST_COMMAND____AF_TEST_COMMAND__/);
  const generated = generateInstallScript();
  assert.match(generated, /sprintf\("%c", 92\)/);
  assert.doesNotMatch(generated, /gsub\(\/__AF_TEST_COMMAND__/);
});

test("fill_templates writes gemini_cli block and strips provider/model prefixes", () => {
  const gemini = runFillTemplates("gemini", "", "none");
  const geminiConfig = readFileSync(join(gemini.out, ".agent-factory.yml"), "utf8");
  assert.match(geminiConfig, /provider: gemini_cli/);
  assert.match(geminiConfig, /code:/);

  const openrouter = runFillTemplates("openrouter", "openrouter/openai/gpt-4o", "none");
  const orConfig = readFileSync(join(openrouter.out, ".agent-factory.yml"), "utf8");
  assert.match(orConfig, /provider: openrouter/);
  assert.match(orConfig, /model: openai\/gpt-4o/);
  assert.doesNotMatch(orConfig, /model: openrouter\//);
  assert.match(orConfig, /provider: gemini_cli/);
});

test("fill_templates writes gemini_cli code/fix for every non-gemini provider", () => {
  for (const slug of ["openai", "groq", "nvidia", "xai", "openrouter"] as const) {
    const filled = runFillTemplates(slug, "", "none");
    const config = readFileSync(join(filled.out, ".agent-factory.yml"), "utf8");
    assert.match(config, new RegExp(`provider: ${slug}`));
    assert.match(config, /code:/);
    assert.match(config, /fix:/);
    assert.match(config, /provider: gemini_cli/);
    assert.doesNotMatch(config, /__AF_CODE_FIX_STAGES__/);
  }
});

test("validateInstallKeyEnvFlag accepts POSIX env identifiers only", () => {
  assert.equal(validateInstallKeyEnvFlag(["--yes"]), null);
  assert.equal(validateInstallKeyEnvFlag(["--key-env", "GEMINI_API_KEY"]), null);
  assert.equal(validateInstallKeyEnvFlag(["--key-env", "XAI_API_KEY"]), null);
  assert.match(validateInstallKeyEnvFlag(["--key-env", "gemini-key"]) ?? "", /Invalid --key-env/);
  assert.match(validateInstallKeyEnvFlag(["--key-env", "1ABC"]) ?? "", /Invalid --key-env/);
  assert.match(validateInstallKeyEnvFlag(["--key-env"]) ?? "", /empty/);
});

test("--key-env rejects unsafe names in committed install.sh", () => {
  try {
    runInstallSh(["--dry-run", "--yes", "--repo", "octo/demo", "--key-env", "not-safe"]);
    assert.fail("expected install.sh to exit non-zero");
  } catch (err) {
    const stderr =
      err && typeof err === "object" && "stderr" in err ? String((err as { stderr: string }).stderr) : "";
    assert.match(stderr, /Invalid --key-env/);
  }
});

test("--help prints GitHub latest install URL", () => {
  const out = runInstallSh(["--help"]);
  assert.match(out, /github\.com\/ankul01\/agent-factory\/releases\/latest\/download\/install\.sh/);
  assert.doesNotMatch(out, /\$ORIGIN/);
  assert.doesNotMatch(out, /vercel\.app/i);
  assert.doesNotMatch(out, /default: gemini(?:\s|$)/);
});

test("--provider validation lists every slug from providers.json", () => {
  const err = validateInstallProviderFlag(["--provider", "grok"]);
  assert.ok(err);
  for (const slug of listProviderSlugs()) {
    assert.equal(validateInstallProviderFlag(["--provider", slug]), null);
  }
  assert.match(err ?? "", new RegExp(listProviderSlugs().join("|")));
});

test("install --dry-run --yes without key exits 0 and prints Stage 8 reminder", () => {
  const out = runInstallSh(["--dry-run", "--yes", "--repo", "octo/demo", "--provider", "gemini"]);
  assert.match(out, /Stage 8/);
  assert.match(out, /Secrets and variables/);
  assert.doesNotMatch(out, /placeholder/);
  assert.doesNotMatch(out, /Checksum mismatch/i);
});

test("--placeholder-secret --dry-run --yes logs placeholder and Stage 8", () => {
  const out = runInstallSh([
    "--placeholder-secret",
    "--dry-run",
    "--yes",
    "--repo",
    "octo/demo",
    "--provider",
    "gemini",
  ]);
  assert.match(out, /placeholder/i);
  assert.match(out, /Stage 8/);
  assert.match(out, /Secrets and variables/);
});

test("strict-mode dry-run without --yes still needs --provider in non-tty", () => {
  const out = runInstallSh(["--dry-run", "--repo", "octo/demo", "--provider", "gemini"]);
  assert.match(out, /Stage 8/);
  assert.match(out, /Secrets and variables/);
  assert.doesNotMatch(out, /placeholder/i);
});

test("missing --repo value exits non-zero with Missing value for --repo", () => {
  try {
    runInstallSh(["--dry-run", "--yes", "--repo"]);
    assert.fail("expected install.sh to exit non-zero");
  } catch (err) {
    const stderr =
      err && typeof err === "object" && "stderr" in err ? String((err as { stderr: string }).stderr) : "";
    assert.match(stderr, /Missing value for --repo/);
  }
});

test("committed script does not write a placeholder on KEY_PROMPTED without --placeholder-secret", () => {
  const script = readFileSync(COMMITTED_INSTALL, "utf8");
  assert.match(script, /elif \[ "\$PLACEHOLDER_SECRET" = true \]; then/);
  assert.doesNotMatch(
    script,
    /PLACEHOLDER_SECRET" = true \] \|\| \[ "\$KEY_PROMPTED" = true \]/,
  );
  assert.match(script, /KEY_PROMPTED=true/);
});

test("GET /install rejects ref injection in path= template fetch", async () => {
  const request = new NextRequest(
    "http://localhost:3000/install?path=.github/workflows/planner.yml&ref=v2%0arun:+evil&provider=gemini",
  );
  const response = await GET(request);
  assert.equal(response.status, 400);
  const body = (await response.json()) as { error: string };
  assert.match(body.error, /Invalid ref/i);
});

test("GET /install rejects model injection in path= agent-factory.yml", async () => {
  const request = new NextRequest(
    "http://localhost:3000/install?path=.agent-factory.yml&provider=gemini&model=foo%0ainject:+true",
  );
  const response = await GET(request);
  assert.equal(response.status, 400);
  const body = (await response.json()) as { error: string };
  assert.match(body.error, /Invalid model/i);
});

test("GET /install?format=json&provider=invalid returns HTTP 400", async () => {
  const request = new NextRequest("http://localhost:3000/install?format=json&provider=invalid");
  const response = await GET(request);
  assert.equal(response.status, 400);
  const body = (await response.json()) as { error: string };
  assert.match(body.error, /Unknown provider/);
  for (const slug of listProviderSlugs()) {
    assert.match(body.error, new RegExp(slug));
  }
});

test("getTier1Templates pins workflow ref and does not change bootstrap presets", () => {
  const tier1 = getTier1Templates({ ref: "v2", provider: "groq" });
  assert.equal(Object.keys(tier1).length, 8);
  assert.match(tier1[".github/workflows/planner.yml"], /@v2(?:\s|$)/);
  assert.doesNotMatch(tier1[".github/workflows/planner.yml"], /@v2\.1\.0/);
  assert.doesNotMatch(tier1[".github/workflows/planner.yml"], /@v1(?:\s|$)/);
  const asV1 = getTier1Templates({ ref: "v1", provider: "groq" });
  assert.match(asV1[".github/workflows/planner.yml"], /@v1(?:\s|$)/);
  assert.doesNotMatch(asV1[".github/workflows/planner.yml"], /@v1\.1\.1/);
  const python = getBootstrapTemplates("python-local");
  assert.match(python[".github/workflows/planner.yml"], /@v1\.1\.1(?:\s|$)/);
  assert.doesNotMatch(python[".github/workflows/planner.yml"], /@v1(?:\s|$)/);
});

test("release/tier1 on disk matches getTier1ReleaseTemplates and SHA256SUMS", () => {
  const expected = getTier1ReleaseTemplates();
  for (const [name, content] of Object.entries(expected)) {
    assert.equal(readFileSync(join(REPO_ROOT, "release/tier1", name), "utf8"), content);
  }
  const sumsPath = join(REPO_ROOT, "release/tier1/SHA256SUMS");
  const sums = readFileSync(sumsPath, "utf8");
  const names = [
    "agent-factory.yml",
    "code-fix.yml",
    "install.sh",
    "planner-revise.yml",
    "planner.yml",
    "pr-review.yml",
    "qa-test.yml",
    "trigger-coder.yml",
  ] as const;
  for (const name of names) {
    const path = name === "install.sh" ? COMMITTED_INSTALL : join(REPO_ROOT, "release/tier1", name);
    const digest = createHash("sha256").update(readFileSync(path, "utf8")).digest("hex");
    const line = sums.split("\n").find((row) => row.endsWith(`  ${name}`));
    assert.equal(line, `${digest}  ${name}`);
  }
});

test("release/tier1 planner-revise and code-fix use association allowlist and contents write", () => {
  const association =
    'contains(fromJSON(\'["OWNER","MEMBER","COLLABORATOR"]\'), github.event.comment.author_association)';
  const revise = readFileSync(join(REPO_ROOT, "release/tier1", "planner-revise.yml"), "utf8");
  const fix = readFileSync(join(REPO_ROOT, "release/tier1", "code-fix.yml"), "utf8");
  const trigger = readFileSync(join(REPO_ROOT, "release/tier1", "trigger-coder.yml"), "utf8");
  for (const [name, content, prefix] of [
    ["planner-revise.yml", revise, "/revise"],
    ["code-fix.yml", fix, "/fix"],
  ] as const) {
    assert.ok(content.includes("github.event.sender.type != 'Bot'"), name);
    assert.ok(content.includes(association), name);
    assert.ok(content.includes(`startsWith(github.event.comment.body, '${prefix}')`), name);
    const ifStart = content.indexOf("if:");
    const permAfterIf = content.indexOf("permissions:", ifStart);
    const ifBlock = content.slice(ifStart, permAfterIf === -1 ? undefined : permAfterIf);
    assert.equal(ifBlock.includes("repository_owner"), false, name);
  }
  assert.ok(fix.includes("workflow_dispatch"));
  assert.ok(fix.includes("contents: write"));
  assert.ok(trigger.includes("contents: write"));
  assert.equal(trigger.includes("contents: read"), false);
});

const PROVIDER_SECRET: Record<string, string> = Object.fromEntries(
  listProviderSlugs().map((slug) => [slug, getProvider(slug)?.secretEnv ?? ""]),
);

function runInstallShStatus(args: string[]): { stdout: string; stderr: string; status: number } {
  const script = readFileSync(COMMITTED_INSTALL, "utf8");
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

test("dry-run --yes --provider matrix logs secret names and qa-test.yml download", () => {
  for (const slug of listProviderSlugs()) {
    const out = runInstallSh(["--dry-run", "--yes", "--repo", "octo/demo", "--provider", slug]);
    assert.match(out, new RegExp(PROVIDER_SECRET[slug]));
    assert.match(
      out,
      /download https:\/\/github\.com\/ankul01\/agent-factory\/releases\/download\/v1\.1\.1\/qa-test\.yml/,
    );
  }
});

test("non-interactive dry-run without --provider lists slugs and skips Stage 3", () => {
  for (const args of [
    ["--dry-run", "--yes", "--repo", "octo/demo"],
    ["--dry-run", "--repo", "octo/demo"],
  ]) {
    const { stdout, stderr, status } = runInstallShStatus(args);
    assert.notEqual(status, 0);
    for (const slug of listProviderSlugs()) {
      assert.match(stderr, new RegExp(slug));
    }
    assert.doesNotMatch(stdout, /Stage 3\/8/);
  }
});

test("non-gemini dry-run prints coder-key note before Stage 3", () => {
  const out = runInstallSh(["--provider", "openai", "--dry-run", "--yes", "--repo", "octo/demo"]);
  const noteIdx = out.indexOf("GEMINI_API_KEY or CURSOR_API_KEY");
  const stage3Idx = out.indexOf("Stage 3/8");
  assert.ok(noteIdx >= 0);
  assert.ok(stage3Idx >= 0);
  assert.ok(noteIdx < stage3Idx);
});

test("gemini dry-run does not print extra coder-key note before Stage 3", () => {
  const out = runInstallSh(["--provider", "gemini", "--dry-run", "--yes", "--repo", "octo/demo"]);
  const beforeStage3 = out.slice(0, out.indexOf("Stage 3/8"));
  assert.doesNotMatch(beforeStage3, /GEMINI_API_KEY or CURSOR_API_KEY/);
});

test("generated install.sh names PINNED_REF and qa-test.yml on download failure", () => {
  const script = readFileSync(COMMITTED_INSTALL, "utf8");
  assert.match(script, /PINNED_REF/);
  assert.match(script, /missing qa-test\.yml/);
  assert.match(script, /qa-test\.yml/);
});

test("pinned-ref consistency: RELEASE_TAG, filled workflows, SHA256SUMS, QA reusable", () => {
  assert.equal(RELEASE_TAG, "v1.1.1");
  const script = readFileSync(COMMITTED_INSTALL, "utf8");
  assert.match(script, /PINNED_REF='v1\.1\.1'/);
  const filled = runFillTemplates("gemini", "", "none");
  for (const wf of ["planner.yml", "planner-revise.yml", "plan-review.yml", "trigger-coder.yml", "pr-review.yml", "qa-test.yml", "code-fix.yml"]) {
    const content = readFileSync(join(filled.out, ".github/workflows", wf), "utf8");
    assert.match(content, /@v1\.1\.1/);
    assert.doesNotMatch(content, /__AF_WORKFLOW_REF__/);
  }
  const qaCaller = readFileSync(join(filled.out, ".github/workflows/qa-test.yml"), "utf8");
  assert.match(qaCaller, /reusable-qa-test\.yml@v1\.1\.1/);
  assert.ok(readFileSync(join(REPO_ROOT, ".github/workflows/reusable-qa-test.yml"), "utf8").length > 0);
  const sums = readFileSync(join(REPO_ROOT, "release/tier1/SHA256SUMS"), "utf8");
  assert.match(sums, /  qa-test\.yml$/m);
  assert.match(sums, /  install\.sh$/m);
});

test("--key-env not-safe without --provider still reports Invalid --key-env", () => {
  const { stdout, stderr, status } = runInstallShStatus([
    "--dry-run",
    "--yes",
    "--repo",
    "octo/demo",
    "--key-env",
    "not-safe",
  ]);
  assert.notEqual(status, 0);
  assert.match(stderr, /Invalid --key-env/);
  assert.doesNotMatch(stderr, /Missing --provider/);
  assert.doesNotMatch(stdout, /Stage 3\/8/);
});

function runInstallShPty(args: string[], ttyInput: string): { stdout: string; stderr: string; status: number } {
  const py = `
import os, pty, select, sys
script = sys.argv[1]
argv = sys.argv[2:]
incoming = sys.stdin.buffer.read()
pid, fd = pty.fork()
if pid == 0:
    os.execvp("sh", ["sh", script, *argv])
sent = False
chunks = []
while True:
    ready, _, _ = select.select([fd], [], [], 20)
    if not ready:
        os.kill(pid, 9)
        break
    try:
        data = os.read(fd, 4096)
    except OSError:
        data = b""
    if not data:
        break
    chunks.append(data)
    if not sent and incoming:
        os.write(fd, incoming)
        sent = True
_, wait_status = os.waitpid(pid, 0)
sys.stdout.buffer.write(b"".join(chunks))
raise SystemExit(os.waitstatus_to_exitcode(wait_status))
`;
  const result = spawnSync("python3", ["-c", py, COMMITTED_INSTALL, ...args], {
    input: ttyInput,
    encoding: "utf8",
    env: { ...process.env, CI: "true", DEBIAN_FRONTEND: "noninteractive" },
  });
  return {
    stdout: result.stdout ?? "",
    stderr: result.stderr ?? "",
    status: result.status ?? 1,
  };
}

test("PTY prompt accepts groq and rejects empty or invalid provider", () => {
  const ok = runInstallShPty(
    ["--dry-run", "--repo", "octo/demo", "--placeholder-secret"],
    "groq\n",
  );
  assert.equal(ok.status, 0, ok.stderr + ok.stdout);
  assert.match(ok.stdout, /provider=groq/);

  for (const typed of ["\n", "grok\n"]) {
    const bad = runInstallShPty(["--dry-run", "--repo", "octo/demo", "--placeholder-secret"], typed);
    assert.notEqual(bad.status, 0);
    assert.doesNotMatch(bad.stdout, /provider=gemini/);
    assert.doesNotMatch(bad.stdout, /Stage 3\/8/);
  }
});