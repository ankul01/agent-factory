import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import test from "node:test";
import { GET } from "@/app/install/route";
import { getBootstrapTemplates, getTier1Templates } from "@/lib/bootstrap-templates";
import {
  generateInstallScript,
  validateInstallProviderFlag,
} from "@/lib/generate-install-script";
import { listProviderSlugs } from "@/lib/providers";
import { NextRequest } from "next/server";

const ORIGIN = "https://example.test";

function runInstallSh(args: string[], input?: string): string {
  const script = generateInstallScript({ origin: ORIGIN });
  return execFileSync("sh", ["-s", "--", ...args], {
    input: input ?? script,
    encoding: "utf8",
    env: { ...process.env, CI: "true", DEBIAN_FRONTEND: "noninteractive" },
  });
}

test("GET /install returns shell script with correct headers and shebang", async () => {
  const request = new NextRequest("http://localhost:3000/install");
  const response = await GET(request);
  assert.equal(response.status, 200);
  assert.equal(response.headers.get("Content-Type"), "text/x-shellscript; charset=utf-8");
  const body = await response.text();
  assert.ok(body.startsWith("#!/bin/sh"));
});

test("generated install.sh passes sh -n syntax check", () => {
  const script = generateInstallScript({ origin: ORIGIN });
  execFileSync("sh", ["-n", "-"], { input: script });
});

test("--help prints real origin and not literal $ORIGIN", () => {
  const script = generateInstallScript({ origin: ORIGIN });
  const out = execFileSync("sh", ["-s", "--", "--help"], { input: script, encoding: "utf8" });
  assert.match(out, new RegExp(`${ORIGIN}/install\\.sh`));
  assert.doesNotMatch(out, /\$ORIGIN/);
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
  const out = runInstallSh(["--dry-run", "--yes", "--repo", "octo/demo"]);
  assert.match(out, /Stage 8/);
  assert.match(out, /Secrets and variables/);
  assert.doesNotMatch(out, /placeholder/);
});

test("--placeholder-secret --dry-run --yes logs placeholder and Stage 8", () => {
  const out = runInstallSh([
    "--placeholder-secret",
    "--dry-run",
    "--yes",
    "--repo",
    "octo/demo",
  ]);
  assert.match(out, /placeholder/i);
  assert.match(out, /Stage 8/);
  assert.match(out, /Secrets and variables/);
});

test("strict-mode dry-run without --yes in non-tty exits 0 with Stage 8 only", () => {
  const out = runInstallSh(["--dry-run", "--repo", "octo/demo"]);
  assert.match(out, /Stage 8/);
  assert.match(out, /Secrets and variables/);
  assert.doesNotMatch(out, /placeholder/i);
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
  assert.equal(Object.keys(tier1).length, 6);
  assert.match(tier1[".github/workflows/planner.yml"], /@v2/);
  assert.doesNotMatch(tier1[".github/workflows/planner.yml"], /@v1/);
  const python = getBootstrapTemplates("python-local");
  assert.match(python[".github/workflows/planner.yml"], /@v1/);
});
