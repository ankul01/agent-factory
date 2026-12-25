import assert from "node:assert/strict";
import test from "node:test";
import {
  collaboratorPermissionAllowsPlanComments,
  fetchGithubCollaboratorPermission,
  patLoginTriggersPlanCommentWorkflows,
} from "@/app/api/plans/_github";

test("patLoginTriggersPlanCommentWorkflows allows case-insensitive owner login", () => {
  assert.equal(patLoginTriggersPlanCommentWorkflows("octocat", "octocat"), true);
  assert.equal(patLoginTriggersPlanCommentWorkflows("OctoCat", "octocat"), true);
  assert.equal(patLoginTriggersPlanCommentWorkflows("octocat", "acme-org"), false);
});

test("collaboratorPermissionAllowsPlanComments allows write-equivalent only", () => {
  assert.equal(collaboratorPermissionAllowsPlanComments("write"), true);
  assert.equal(collaboratorPermissionAllowsPlanComments("maintain"), true);
  assert.equal(collaboratorPermissionAllowsPlanComments("admin"), true);
  assert.equal(collaboratorPermissionAllowsPlanComments("read"), false);
  assert.equal(collaboratorPermissionAllowsPlanComments("triage"), false);
  assert.equal(collaboratorPermissionAllowsPlanComments("none"), false);
});

test("fetchGithubCollaboratorPermission maps GitHub statuses without logging the PAT", async (t) => {
  const previousPat = process.env.GITHUB_PAT;
  process.env.GITHUB_PAT = "test-pat-not-for-logs";

  async function withFetch(
    impl: () => Promise<Response>,
  ): Promise<Awaited<ReturnType<typeof fetchGithubCollaboratorPermission>>> {
    const restore = t.mock.method(globalThis, "fetch", impl);
    try {
      return await fetchGithubCollaboratorPermission("acme", "demo", "octocat");
    } finally {
      restore.mock.restore();
    }
  }

  try {
    const write = await withFetch(
      async () =>
        new Response(JSON.stringify({ permission: "write" }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
    );
    assert.equal(write.permission, "write");
    assert.equal(write.timedOut, false);
    assert.equal(write.notAllowed, undefined);
    assert.equal(
      write.permission !== null &&
        collaboratorPermissionAllowsPlanComments(write.permission),
      true,
    );

    const read = await withFetch(
      async () =>
        new Response(JSON.stringify({ permission: "read" }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
    );
    assert.equal(read.permission, "read");
    assert.equal(collaboratorPermissionAllowsPlanComments(read.permission ?? ""), false);

    const none = await withFetch(
      async () =>
        new Response(JSON.stringify({ permission: "none" }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
    );
    assert.equal(none.permission, "none");
    assert.equal(collaboratorPermissionAllowsPlanComments(none.permission ?? ""), false);

    const notFound = await withFetch(
      async () => new Response(null, { status: 404 }),
    );
    assert.equal(notFound.notAllowed, true);
    assert.equal(notFound.timedOut, false);

    const forbidden = await withFetch(
      async () => new Response(null, { status: 403 }),
    );
    assert.equal(forbidden.notAllowed, true);

    const upstream = await withFetch(
      async () => new Response(null, { status: 500 }),
    );
    assert.equal(upstream.upstreamError, true);
  } finally {
    if (previousPat === undefined) {
      delete process.env.GITHUB_PAT;
    } else {
      process.env.GITHUB_PAT = previousPat;
    }
  }
});
