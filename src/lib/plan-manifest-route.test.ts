import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import test from "node:test";
import { GET } from "@/app/api/plans/manifest/route";
import {
  setFetchGithubForTests,
  setRequireAuthSessionForTests,
} from "./plan-manifest-route-deps";

const RF03_PATH = join(
  process.cwd(),
  "engine/tests/fixtures/legacy-rf/rf-03.plan.json",
);
const RF03_BYTES = readFileSync(RF03_PATH, "utf8");

function restoreGithubPat(priorPat: string | undefined) {
  if (priorPat === undefined) {
    delete process.env.GITHUB_PAT;
  } else {
    process.env.GITHUB_PAT = priorPat;
  }
}

test("GET manifest normalizes rf-03 and fills plan_id and slug from planPath", async () => {
  const priorPat = process.env.GITHUB_PAT;
  process.env.GITHUB_PAT = "test-pat";
  setRequireAuthSessionForTests(async () => ({
    sub: "tester",
    exp: Date.now() + 60_000,
  }));
  setFetchGithubForTests(async () => ({
    timedOut: false,
    response: new Response(RF03_BYTES, { status: 200 }),
  }));

  try {
    const url = new URL("http://localhost/api/plans/manifest");
    url.searchParams.set("owner", "ankul01");
    url.searchParams.set("repo", "agent-factory");
    url.searchParams.set("planPath", "docs/plans/20261216-030000-legacy-rf-03.md");
    url.searchParams.set("ref", "main");

    const res = await GET(new Request(url));
    assert.equal(res.status, 200);
    const body = (await res.json()) as {
      available: boolean;
      manifest: {
        plan_id: string;
        slug: string;
        tasks: unknown[];
      };
    };
    assert.equal(body.available, true);
    assert.equal(body.manifest.plan_id, "20261216-030000-legacy-rf-03");
    assert.equal(body.manifest.slug, "legacy-rf-03");
    assert.equal(body.manifest.tasks.length, 1);
    const owned = (body.manifest.tasks[0] as { owned_paths: string[] }).owned_paths;
    assert.equal(owned.includes(".github/workflows/**"), false);
  } finally {
    restoreGithubPat(priorPat);
    setRequireAuthSessionForTests(null);
    setFetchGithubForTests(null);
  }
});

test("GET manifest keeps non-empty JSON plan_id and slug", async () => {
  const priorPat = process.env.GITHUB_PAT;
  process.env.GITHUB_PAT = "test-pat";
  setRequireAuthSessionForTests(async () => ({
    sub: "tester",
    exp: Date.now() + 60_000,
  }));
  const json = JSON.stringify({
    plan_id: "custom-plan-id",
    slug: "custom-slug",
    requirement: "need",
    tasks: [
      {
        id: "t",
        title: "T",
        type: "general",
        description: "d",
        depends_on: [],
        owned_paths: [],
        skills: [],
        acceptance_criteria: [],
      },
    ],
  });
  setFetchGithubForTests(async () => ({
    timedOut: false,
    response: new Response(json, { status: 200 }),
  }));

  try {
    const url = new URL("http://localhost/api/plans/manifest");
    url.searchParams.set("owner", "o");
    url.searchParams.set("repo", "r");
    url.searchParams.set("planPath", "docs/plans/ignored.md");
    url.searchParams.set("ref", "main");
    const res = await GET(new Request(url));
    const body = (await res.json()) as { manifest: { plan_id: string; slug: string } };
    assert.equal(body.manifest.plan_id, "custom-plan-id");
    assert.equal(body.manifest.slug, "custom-slug");
  } finally {
    restoreGithubPat(priorPat);
    setRequireAuthSessionForTests(null);
    setFetchGithubForTests(null);
  }
});

test("GET manifest invalid after normalization returns scrubbed 422 details", async () => {
  const priorPat = process.env.GITHUB_PAT;
  process.env.GITHUB_PAT = "test-pat";
  setRequireAuthSessionForTests(async () => ({
    sub: "tester",
    exp: Date.now() + 60_000,
  }));
  const json = JSON.stringify({
    requirement: "need",
    tasks: [
      {
        id: "t",
        title: "T",
        type: "not-a-valid-type",
        description: "d",
        depends_on: [],
        owned_paths: [],
        skills: [],
        acceptance_criteria: [],
      },
    ],
  });
  setFetchGithubForTests(async () => ({
    timedOut: false,
    response: new Response(json, { status: 200 }),
  }));

  try {
    const url = new URL("http://localhost/api/plans/manifest");
    url.searchParams.set("owner", "o");
    url.searchParams.set("repo", "r");
    url.searchParams.set("planPath", "docs/plans/x.md");
    url.searchParams.set("ref", "main");
    const res = await GET(new Request(url));
    assert.equal(res.status, 422);
    const body = (await res.json()) as {
      error: string;
      details: Array<Record<string, string>>;
    };
    assert.equal(body.error, "Plan manifest failed validation");
    assert.ok(Array.isArray(body.details));
    for (const item of body.details) {
      assert.equal(Object.keys(item).sort().join(","), "loc,msg");
      assert.equal("input" in item, false);
    }
    const serialized = JSON.stringify(body.details);
    assert.equal(serialized.includes("input_value"), false);
  } finally {
    restoreGithubPat(priorPat);
    setRequireAuthSessionForTests(null);
    setFetchGithubForTests(null);
  }
});

test("GET manifest invalid JSON returns 422 without details", async () => {
  const priorPat = process.env.GITHUB_PAT;
  process.env.GITHUB_PAT = "test-pat";
  setRequireAuthSessionForTests(async () => ({
    sub: "tester",
    exp: Date.now() + 60_000,
  }));
  setFetchGithubForTests(async () => ({
    timedOut: false,
    response: new Response("not-json", { status: 200 }),
  }));

  try {
    const url = new URL("http://localhost/api/plans/manifest");
    url.searchParams.set("owner", "o");
    url.searchParams.set("repo", "r");
    url.searchParams.set("planPath", "docs/plans/x.md");
    url.searchParams.set("ref", "main");
    const res = await GET(new Request(url));
    assert.equal(res.status, 422);
    const body = (await res.json()) as Record<string, unknown>;
    assert.equal(body.error, "Plan manifest is not valid JSON");
    assert.equal(body.details, undefined);
  } finally {
    restoreGithubPat(priorPat);
    setRequireAuthSessionForTests(null);
    setFetchGithubForTests(null);
  }
});