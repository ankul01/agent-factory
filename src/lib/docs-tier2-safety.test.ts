import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import test from "node:test";
import { GET } from "@/app/install/route";
import { getBootstrapTemplates, getTier1Templates } from "@/lib/bootstrap-templates";
import { NextRequest } from "next/server";

const REPO_ROOT = join(import.meta.dirname, "..", "..");

const REQUIRED_ENV = [
  "DATABASE_URL",
  "DIRECT_DATABASE_URL",
  "GITHUB_PAT",
  "ADMIN_USERNAME",
  "ADMIN_PASSWORD",
  "SESSION_SECRET",
  "GITHUB_WEBHOOK_SECRET",
  "ORCHESTRATOR_CALLBACK_SECRET",
  "FACTORY_WEBHOOK_SECRET",
] as const;

const OPTIONAL_ENV = [
  "GITHUB_TOKEN",
  "GEMINI_API_KEY",
  "GROQ_API_KEY",
  "NVIDIA_API_KEY",
  "OPENAI_API_KEY",
  "CURSOR_API_KEY",
  "XAI_API_KEY",
  "OPENROUTER_API_KEY",
  "OPENAI_COMPATIBLE_API_KEY",
  "RENDER_DEPLOY_HOOK_URL",
  "FACTORY_CALLBACK_URL",
  "ORCHESTRATOR_URL",
] as const;

function pinMatches(content: string): void {
  assert.match(content, /@v1\.1\.0(?:\s|$)/);
  assert.doesNotMatch(content, /@v1(?:\s|$)/);
}

test(".gitignore ignores env files but keeps .env.example trackable", () => {
  const gitignore = readFileSync(join(REPO_ROOT, ".gitignore"), "utf8");
  assert.match(gitignore, /^\.env\*$/m);
  assert.match(gitignore, /^!\.env\.example$/m);
});

test("drizzle-kit is locked at 0.31.11", () => {
  const pkg = JSON.parse(readFileSync(join(REPO_ROOT, "package.json"), "utf8")) as {
    devDependencies: Record<string, string>;
    overrides?: { esbuild?: string };
  };
  assert.equal(pkg.devDependencies["drizzle-kit"], "^0.31.11");
  assert.equal(pkg.overrides?.esbuild, "^0.25.12");
  const lock = JSON.parse(readFileSync(join(REPO_ROOT, "package-lock.json"), "utf8")) as {
    packages: Record<string, { version?: string; overrides?: { esbuild?: string } }>;
  };
  assert.equal(lock.packages["node_modules/drizzle-kit"]?.version, "0.31.11");
  assert.equal(lock.packages[""]?.overrides?.esbuild, "^0.25.12");
  assert.equal(lock.packages["node_modules/esbuild"]?.version, "0.25.12");
});

test(".env.example lists required and optional control-plane env names", () => {
  const envExample = readFileSync(join(REPO_ROOT, ".env.example"), "utf8");
  for (const name of REQUIRED_ENV) {
    assert.match(envExample, new RegExp(`^${name}=`, "m"), name);
  }
  for (const name of OPTIONAL_ENV) {
    assert.match(envExample, new RegExp(name), name);
  }
  assert.match(envExample, /NODE_ENV/);
  assert.match(envExample, /platform-provided/);
  assert.match(envExample, /secure/);
  assert.match(envExample, /not a Vercel secret to set/);
  assert.match(envExample, /plaintext/);
  assert.match(envExample, /long random/);
  assert.doesNotMatch(envExample, /^[#\s]*NEXT_PUBLIC_[A-Z0-9_]+\s*=/m);
});

test("README line 17 is a three-column table with an escaped pipe", () => {
  const readme = readFileSync(join(REPO_ROOT, "README.md"), "utf8");
  const line = readme.split("\n")[16];
  assert.ok(line.includes("\\|"));
  const cells = line
    .replace(/\\\|/g, "PIPE")
    .split("|")
    .map((c) => c.trim())
    .filter((c) => c !== "");
  assert.equal(cells.length, 3);
  assert.match(readme, /npm run db:push/);
  assert.match(readme, /DIRECT_DATABASE_URL/);
  assert.match(readme, /qa_runs/);
  assert.match(readme, /process-local/);
  assert.match(readme, /Vercel Hobby/);
  pinMatches(readme);
});

test("Tier 1 guide, bootstrap templates, and default GET /install pin @v1.1.0", async () => {
  const guide = readFileSync(join(REPO_ROOT, "docs/guides/tier1-github-only.md"), "utf8");
  pinMatches(guide);
  assert.equal(/Recommended for Tier 1/.test(guide), false);
  assert.match(guide, /PLAN_PROVIDER/);
  assert.match(guide, /REPLACE_ME_\*/);
  assert.match(guide, /preflight-secrets/);
  assert.match(guide, /gh secret set/);
  assert.doesNotMatch(guide, /CUSTOM_CODER_CMD/);
  assert.doesNotMatch(guide, /CODER_FALLBACK_TIMEOUT_SEC/);
  assert.doesNotMatch(guide, /GEMINI_CLI_TIMEOUT_SEC/);
  assert.doesNotMatch(guide, /~15 minute/);

  const bootstrap = getBootstrapTemplates("generic-local");
  pinMatches(bootstrap[".github/workflows/planner.yml"]);
  pinMatches(bootstrap[".github/workflows/trigger-coder.yml"]);
  pinMatches(bootstrap[".github/workflows/code-fix.yml"]);

  const tier1 = getTier1Templates();
  pinMatches(tier1[".github/workflows/planner.yml"]);
  pinMatches(tier1[".github/workflows/trigger-coder.yml"]);

  const res = await GET(new NextRequest("http://localhost:3000/install?format=json"));
  assert.equal(res.status, 200);
  const templates = (await res.json()) as Record<string, string>;
  pinMatches(templates[".github/workflows/planner.yml"]);
});
