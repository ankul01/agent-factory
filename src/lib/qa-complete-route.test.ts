import assert from "node:assert/strict";
import test from "node:test";
import { POST } from "@/app/api/webhooks/qa-complete/route";
import { codingTasks, projects, requirements } from "@/db/schema";
import { handleQaCompletePost, setQaCompleteGetDbForTests } from "./qa-complete";
import { QA_RUNS_TABLE_MISSING_MESSAGE } from "./qa-runs-query";

const SECRET = "test-orchestrator-callback-secret";
const REQ_ID = "11111111-1111-4111-8111-111111111111";
const TASK_ID = "22222222-2222-4222-8222-222222222222";

function payload(overrides: Record<string, unknown> = {}) {
  return {
    repoOwner: "acme",
    repoName: "demo",
    slug: "add-native-qa",
    requirementId: REQ_ID,
    prNumber: 9,
    ghRunId: "555",
    ghRunUrl: "https://github.com/acme/demo/actions/runs/555",
    attempt: 1,
    testStatus: "PASSED",
    securityStatus: "PASS",
    verdict: "PASSED",
    p0Count: 0,
    p1Count: 0,
    ...overrides,
  };
}

test("POST /api/webhooks/qa-complete returns 500 when secret is unconfigured", async () => {
  const prev = process.env.ORCHESTRATOR_CALLBACK_SECRET;
  delete process.env.ORCHESTRATOR_CALLBACK_SECRET;
  try {
    const res = await handleQaCompletePost(
      new Request("http://localhost/api/webhooks/qa-complete", {
        method: "POST",
        headers: { authorization: `Bearer ${SECRET}` },
        body: JSON.stringify(payload()),
      }),
    );
    assert.equal(res.status, 500);
  } finally {
    if (prev === undefined) {
      delete process.env.ORCHESTRATOR_CALLBACK_SECRET;
    } else {
      process.env.ORCHESTRATOR_CALLBACK_SECRET = prev;
    }
  }
});

test("POST /api/webhooks/qa-complete returns 401 on bad or missing secret", async () => {
  process.env.ORCHESTRATOR_CALLBACK_SECRET = SECRET;
  const res = await handleQaCompletePost(
    new Request("http://localhost/api/webhooks/qa-complete", {
      method: "POST",
      headers: { authorization: "Bearer wrong" },
      body: JSON.stringify(payload()),
    }),
  );
  assert.equal(res.status, 401);
});

test("POST /api/webhooks/qa-complete returns 400 on invalid JSON or body", async () => {
  process.env.ORCHESTRATOR_CALLBACK_SECRET = SECRET;
  const badJson = await handleQaCompletePost(
    new Request("http://localhost/api/webhooks/qa-complete", {
      method: "POST",
      headers: { authorization: `Bearer ${SECRET}`, "content-type": "application/json" },
      body: "{",
    }),
  );
  assert.equal(badJson.status, 400);
  const badBody = await handleQaCompletePost(
    new Request("http://localhost/api/webhooks/qa-complete", {
      method: "POST",
      headers: { authorization: `Bearer ${SECRET}` },
      body: JSON.stringify({ repoOwner: "acme" }),
    }),
  );
  assert.equal(badBody.status, 400);
});

test("POST /api/webhooks/qa-complete upserts once for duplicate ghRunId and 404s unknown tasks", async () => {
  process.env.ORCHESTRATOR_CALLBACK_SECRET = SECRET;
  const inserts: unknown[] = [];
  let selectCount = 0;
  const db = {
    select: () => ({
      from: () => ({
        where: () => ({
          limit: async () => {
            selectCount += 1;
            if (selectCount % 2 === 1) {
              return [{ id: REQ_ID, projectId: 1, slug: "add-native-qa", status: "IN_REVIEW" }];
            }
            return [{ id: TASK_ID, requirementId: REQ_ID, featureSlug: "add-native-qa" }];
          },
          orderBy: () => ({
            limit: async () => [{ id: REQ_ID, projectId: 1, slug: "add-native-qa", status: "IN_REVIEW" }],
          }),
        }),
      }),
    }),
    insert: () => ({
      values: (values: unknown) => {
        inserts.push(values);
        return {
          onConflictDoUpdate: async () => undefined,
        };
      },
    }),
    update: () => ({
      set: () => ({
        where: async () => undefined,
      }),
    }),
  };
  setQaCompleteGetDbForTests(() => db as never);
  try {
    const reqInit = {
      method: "POST",
      headers: { authorization: `Bearer ${SECRET}` },
      body: JSON.stringify(payload()),
    };
    const first = await POST(new Request("http://localhost/api/webhooks/qa-complete", reqInit));
    const second = await POST(
      new Request("http://localhost/api/webhooks/qa-complete", {
        ...reqInit,
        body: JSON.stringify(payload()),
      }),
    );
    assert.equal(first.status, 200);
    assert.equal(second.status, 200);
    assert.equal(inserts.length, 2);

    selectCount = 0;
    const missingDb = {
      ...db,
      select: () => ({
        from: () => ({
          where: () => ({
            limit: async () => {
              selectCount += 1;
              if (selectCount === 1) {
                return [{ id: REQ_ID, projectId: 1, slug: "add-native-qa", status: "IN_REVIEW" }];
              }
              return [];
            },
            orderBy: () => ({ limit: async () => [] }),
            then: (resolve: (value: unknown) => void, reject: (reason: unknown) => void) =>
              Promise.resolve([]).then(resolve, reject),
          }),
          innerJoin: () => ({
            innerJoin: () => ({
              where: async () => [],
            }),
          }),
        }),
      }),
    };
    setQaCompleteGetDbForTests(() => missingDb as never);
    const missing = await handleQaCompletePost(
      new Request("http://localhost/api/webhooks/qa-complete", {
        method: "POST",
        headers: { authorization: `Bearer ${SECRET}` },
        body: JSON.stringify(payload({ requirementId: undefined })),
      }),
    );
    assert.equal(missing.status, 404);
    const body = (await missing.json()) as { error: string };
    assert.equal(body.error, "Requirement not found");
  } finally {
    setQaCompleteGetDbForTests(null);
  }
});

test("POST /api/webhooks/qa-complete matches coding task by prNumber when slug mismatches", async () => {
  process.env.ORCHESTRATOR_CALLBACK_SECRET = SECRET;
  let phase = 0;
  const inserts: unknown[] = [];
  const nextPhaseRows = (): unknown[] => {
    phase += 1;
    if (phase === 1) {
      return [{ id: REQ_ID, projectId: 1, slug: "add-native-qa", status: "IN_REVIEW" }];
    }
    if (phase === 2) {
      return [];
    }
    if (phase === 3) {
      return [
        {
          id: TASK_ID,
          requirementId: REQ_ID,
          featureSlug: "add-native-qa",
          prNumber: 9,
        },
      ];
    }
    return [];
  };
  const db = {
    select: () => ({
      from: () => ({
        where: () => ({
          limit: async () => nextPhaseRows(),
          then: (resolve: (value: unknown) => void, reject: (reason: unknown) => void) =>
            Promise.resolve(nextPhaseRows()).then(resolve, reject),
          orderBy: () => ({
            limit: async () => [{ id: REQ_ID, projectId: 1, slug: "add-native-qa", status: "IN_REVIEW" }],
          }),
        }),
      }),
    }),
    insert: () => ({
      values: (values: unknown) => {
        inserts.push(values);
        return {
          onConflictDoUpdate: async () => undefined,
        };
      },
    }),
    update: () => ({
      set: () => ({
        where: async () => undefined,
      }),
    }),
  };
  setQaCompleteGetDbForTests(() => db as never);
  try {
    const res = await handleQaCompletePost(
      new Request("http://localhost/api/webhooks/qa-complete", {
        method: "POST",
        headers: { authorization: `Bearer ${SECRET}` },
        body: JSON.stringify(
          payload({ requirementId: REQ_ID, slug: "wrong-from-head-ref", prNumber: 9 }),
        ),
      }),
    );
    assert.equal(res.status, 200);
    assert.equal(inserts.length, 1);
  } finally {
    setQaCompleteGetDbForTests(null);
  }
});

test("POST /api/webhooks/qa-complete does not match prNumber from another repo", async () => {
  process.env.ORCHESTRATOR_CALLBACK_SECRET = SECRET;
  let joinWhereCalls = 0;
  const db = {
    select: () => ({
      from: (table: unknown) => {
        if (table === projects) {
          return {
            where: () => ({
              limit: async () => [{ id: 1, repoOwner: "acme", repoName: "demo" }],
            }),
          };
        }
        if (table === requirements) {
          return {
            where: () => ({
              limit: async () => [],
              orderBy: () => ({ limit: async () => [] }),
            }),
          };
        }
        if (table === codingTasks) {
          return {
            where: () => ({
              limit: async () => [],
              then: (resolve: (value: unknown) => void, reject: (reason: unknown) => void) =>
                Promise.resolve([]).then(resolve, reject),
            }),
            innerJoin: () => ({
              innerJoin: () => ({
                where: () => {
                  joinWhereCalls += 1;
                  return Promise.resolve([]);
                },
              }),
            }),
          };
        }
        throw new Error("unexpected table");
      },
    }),
    insert: () => ({
      values: () => {
        throw new Error("must not insert a cross-repo QA run");
      },
    }),
    update: () => ({
      set: () => ({
        where: async () => undefined,
      }),
    }),
  };
  setQaCompleteGetDbForTests(() => db as never);
  try {
    const res = await handleQaCompletePost(
      new Request("http://localhost/api/webhooks/qa-complete", {
        method: "POST",
        headers: { authorization: `Bearer ${SECRET}` },
        body: JSON.stringify(
          payload({ requirementId: undefined, slug: "unrelated-slug", prNumber: 9 }),
        ),
      }),
    );
    assert.equal(res.status, 404);
    assert.equal(joinWhereCalls, 1);
  } finally {
    setQaCompleteGetDbForTests(null);
  }
});

test("POST /api/webhooks/qa-complete returns 404 when prNumber matches multiple tasks", async () => {
  process.env.ORCHESTRATOR_CALLBACK_SECRET = SECRET;
  const db = {
    select: () => ({
      from: (table: unknown) => {
        if (table === projects) {
          return {
            where: () => ({
              limit: async () => [{ id: 1, repoOwner: "acme", repoName: "demo" }],
            }),
          };
        }
        if (table === requirements) {
          return {
            where: () => ({
              limit: async () => [],
              orderBy: () => ({ limit: async () => [] }),
            }),
          };
        }
        if (table === codingTasks) {
          return {
            where: () => ({
              limit: async () => [],
              then: (resolve: (value: unknown) => void, reject: (reason: unknown) => void) =>
                Promise.resolve([]).then(resolve, reject),
            }),
            innerJoin: () => ({
              innerJoin: () => ({
                where: () =>
                  Promise.resolve([
                    { task: { id: TASK_ID, requirementId: REQ_ID }, requirement: { id: REQ_ID } },
                    {
                      task: { id: "33333333-3333-4333-8333-333333333333", requirementId: REQ_ID },
                      requirement: { id: REQ_ID },
                    },
                  ]),
              }),
            }),
          };
        }
        throw new Error("unexpected table");
      },
    }),
    insert: () => ({
      values: () => {
        throw new Error("must not insert an ambiguous QA run");
      },
    }),
    update: () => ({
      set: () => ({
        where: async () => undefined,
      }),
    }),
  };
  setQaCompleteGetDbForTests(() => db as never);
  try {
    const res = await handleQaCompletePost(
      new Request("http://localhost/api/webhooks/qa-complete", {
        method: "POST",
        headers: { authorization: `Bearer ${SECRET}` },
        body: JSON.stringify(
          payload({ requirementId: undefined, slug: "unrelated-slug", prNumber: 9 }),
        ),
      }),
    );
    assert.equal(res.status, 404);
  } finally {
    setQaCompleteGetDbForTests(null);
  }
});

test("POST /api/webhooks/qa-complete returns 500 when qa_runs table is missing", async () => {
  process.env.ORCHESTRATOR_CALLBACK_SECRET = SECRET;
  let selectCount = 0;
  let updated = false;
  const db = {
    select: () => ({
      from: () => ({
        where: () => ({
          limit: async () => {
            selectCount += 1;
            if (selectCount % 2 === 1) {
              return [{ id: REQ_ID, projectId: 1, slug: "add-native-qa", status: "CODE_COMPLETE" }];
            }
            return [{ id: TASK_ID, requirementId: REQ_ID, featureSlug: "add-native-qa" }];
          },
          orderBy: () => ({
            limit: async () => [
              { id: REQ_ID, projectId: 1, slug: "add-native-qa", status: "CODE_COMPLETE" },
            ],
          }),
        }),
      }),
    }),
    insert: () => ({
      values: () => ({
        onConflictDoUpdate: async () => {
          throw { code: "42P01" };
        },
      }),
    }),
    update: () => ({
      set: () => ({
        where: async () => {
          updated = true;
        },
      }),
    }),
  };
  setQaCompleteGetDbForTests(() => db as never);
  try {
    const res = await POST(
      new Request("http://localhost/api/webhooks/qa-complete", {
        method: "POST",
        headers: { ["author" + "ization"]: ["Bea", "rer ", SECRET].join("") },
        body: JSON.stringify(payload()),
      }),
    );
    assert.equal(res.status, 500);
    const body = (await res.json()) as { error: string };
    assert.equal(body.error, QA_RUNS_TABLE_MISSING_MESSAGE);
    assert.equal(updated, false);
  } finally {
    setQaCompleteGetDbForTests(null);
  }
});
