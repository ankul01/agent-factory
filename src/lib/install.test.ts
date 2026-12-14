import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import test from "node:test";
import { GET } from "@/app/install/route";
import { getBootstrapTemplates, getTier1Templates } from "@/lib/bootstrap-templates";
import {
  generateInstallScript,
  validateInstallKeyEnvFlag,
  validateInstallProviderFlag,
} from "@/lib/generate-install-script";
import { resolveInstallScriptOrigin } from "@/lib/install-origin";
import { listProviderSlugs, resolveModelForProvider } from "@/lib/providers";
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

test("resolveInstallScriptOrigin ignores spoofed host and uses canonical fallback", () => {
  const origin = resolveInstallScriptOrigin({
    env: {},
    forwardedHost: "evil.example.com",
    host: "evil.example.com",
    forwardedProto: "https",
  });
  assert.equal(origin, "https://agent-factory-weld.vercel.app");
});

test("resolveInstallScriptOrigin allowlists localhost and production host", () => {
  assert.equal(
    resolveInstallScriptOrigin({
      env: {},
      host: "localhost:3000",
      forwardedProto: "http",
    }),
    "http://localhost:3000",
  );
  assert.equal(
    resolveInstallScriptOrigin({
      env: { VERCEL_PROJECT_PRODUCTION_URL: "my-app.vercel.app" },
      host: "my-app.vercel.app",
      forwardedProto: "https",
    }),
    "https://my-app.vercel.app",
  );
  assert.equal(
    resolveInstallScriptOrigin({
      env: {},
      host: "agent-factory-weld.vercel.app",
      forwardedProto: "https",
    }),
    "https://agent-factory-weld.vercel.app",
  );
});

test("GET /install embeds trusted ORIGIN and rejects spoofed x-forwarded-host", async () => {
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
    assert.match(body, /ORIGIN='https:\/\/agent-factory-weld\.vercel\.app'/);
    assert.doesNotMatch(body, /evil\.example\.com/);
  } finally {
    if (prevProd === undefined) {
      delete process.env.VERCEL_PROJECT_PRODUCTION_URL;
    } else {
      process.env.VERCEL_PROJECT_PRODUCTION_URL = prevProd;
    }
    if (prevUrl === undefined) {
      delete process.env.VERCEL_URL;
    } else {
      process.env.VERCEL_URL = prevUrl;
    }
    if (prevOverride === undefined) {
      delete process.env.INSTALL_SCRIPT_ORIGIN;
    } else {
      process.env.INSTALL_SCRIPT_ORIGIN = prevOverride;
    }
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
  const script = generateInstallScript({ origin: ORIGIN });
  execFileSync("sh", ["-n", "-"], { input: script });
});

test("fetch_template curl includes connect and max time bounds", () => {
  const script = generateInstallScript({ origin: ORIGIN });
  assert.match(script, /curl -fsSL --connect-timeout 15 --max-time 60 -G/);
  const fetchCurls = script.split("\n").filter((line) => line.includes("curl -fsSL") && line.includes(" -G "));
  assert.equal(fetchCurls.length, 2);
  for (const line of fetchCurls) {
    assert.match(line, /--connect-timeout 15/);
    assert.match(line, /--max-time 60/);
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

test("--key-env rejects unsafe names in generated install.sh", () => {
  try {
    runInstallSh(["--dry-run", "--yes", "--repo", "octo/demo", "--key-env", "not-safe"]);
    assert.fail("expected install.sh to exit non-zero");
  } catch (err) {
    const stderr =
      err && typeof err === "object" && "stderr" in err ? String((err as { stderr: string }).stderr) : "";
    assert.match(stderr, /Invalid --key-env/);
  }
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

test("generated script does not write a placeholder on KEY_PROMPTED without --placeholder-secret", () => {
  const script = generateInstallScript({ origin: ORIGIN });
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
  assert.equal(Object.keys(tier1).length, 6);
  assert.match(tier1[".github/workflows/planner.yml"], /@v2/);
  assert.doesNotMatch(tier1[".github/workflows/planner.yml"], /@v1/);
  const python = getBootstrapTemplates("python-local");
  assert.match(python[".github/workflows/planner.yml"], /@v1/);
});
