import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import test from "node:test";
import {
  normalizePlanManifestPayload,
  planIdFromPlanPath,
  planManifestSchema,
  scrubZodIssues,
  slugFromPlanId,
} from "@/app/api/plans/_schemas";

const RF03_PATH = join(
  process.cwd(),
  "engine/tests/fixtures/legacy-rf/rf-03.plan.json",
);

test("normalize rf-03 fixture from disk with empty override", () => {
  const raw = JSON.parse(readFileSync(RF03_PATH, "utf8")) as unknown;
  const { value, warnings } = normalizePlanManifestPayload(raw, "");
  assert.equal(value.requirement, "RF-03");
  assert.equal((value.tasks as unknown[]).length, 1);
  const dropped = warnings.find((w) => w.startsWith("dropped top-level keys:"));
  assert.ok(dropped);
  assert.match(dropped!, /depends_on_plan/);
  assert.equal(
    warnings.some((w) => w.includes("requirement_ref")),
    false,
  );

  const parsed = planManifestSchema.safeParse({
    ...value,
    plan_id: "20261216-030000-legacy-rf-03",
    slug: "legacy-rf-03",
  });
  assert.equal(parsed.success, true);
  const task = parsed.success ? parsed.data.tasks[0] : null;
  assert.ok(task);
  assert.deepEqual(task!.owned_paths, []);
  assert.equal(JSON.stringify(task!.owned_paths), "[]");
});

test("legacy task without type safeParses as general", () => {
  const { value } = normalizePlanManifestPayload(
    {
      requirement: "req",
      tasks: [
        {
          id: "t1",
          title: "T",
          description: "d",
        },
      ],
    },
    "",
  );
  const parsed = planManifestSchema.safeParse({
    ...value,
    plan_id: "p1",
    slug: "p1",
  });
  assert.equal(parsed.success, true);
  assert.equal(parsed.success && parsed.data.tasks[0].type, "general");
});

test("two-wave flatten adds cross-wave depends_on", () => {
  const { value, warnings } = normalizePlanManifestPayload(
    {
      waves: [
        {
          tasks: [
            { id: "task-a", title: "A", description: "a" },
            { id: "task-b", title: "B", description: "b" },
          ],
        },
        {
          tasks: [
            {
              id: "task-c",
              title: "C",
              description: "c",
              depends_on: [],
            },
          ],
        },
      ],
    },
    "req",
  );
  const ids = (value.tasks as Array<{ id: string }>).map((t) => t.id);
  assert.deepEqual(ids, ["task-a", "task-b", "task-c"]);
  const taskC = (value.tasks as Array<{ depends_on: string[] }>)[2];
  assert.deepEqual(taskC.depends_on, ["task-a", "task-b"]);
  assert.ok(warnings.some((w) => w.includes("flattened legacy waves")));
});

test("protected_paths is ignored and not copied to owned_paths", () => {
  const { value, warnings } = normalizePlanManifestPayload(
    {
      requirement: "r",
      tasks: [
        {
          id: "t",
          title: "T",
          description: "d",
          protected_paths: [".github/workflows/**"],
        },
      ],
    },
    "",
  );
  assert.ok(warnings.some((w) => w.includes("protected_paths ignored")));
  const task = (value.tasks as Array<{ owned_paths: string[] }>)[0];
  assert.deepEqual(task.owned_paths, []);
});

test("RF requirement replaced when override is non-RF", () => {
  const { value, warnings } = normalizePlanManifestPayload(
    {
      requirement: "RF-03",
      tasks: [{ id: "t", title: "T", description: "d" }],
    },
    "Ship the normalizer",
  );
  assert.equal(value.requirement, "Ship the normalizer");
  assert.ok(warnings.some((w) => w.includes("replaced from frontmatter")));
});

test("normalizer hard errors match Python message strings", () => {
  const cases: Array<{ payload: unknown; message: string }> = [
    { payload: { tasks: ["not-a-dict"] }, message: "tasks: element 0 is not an object" },
    { payload: { waves: [] }, message: "waves: value is empty or not a list" },
    { payload: { waves: {} }, message: "waves: value is empty or not a list" },
    { payload: {}, message: "tasks: normalized task list is empty" },
  ];
  for (const { payload, message } of cases) {
    assert.throws(
      () => normalizePlanManifestPayload(payload, ""),
      (err: unknown) => err instanceof Error && err.message === message,
    );
  }
});

test("planIdFromPlanPath and slugFromPlanId", () => {
  assert.equal(
    planIdFromPlanPath("docs/plans/20261216-030000-legacy-rf-03.md"),
    "20261216-030000-legacy-rf-03",
  );
  assert.equal(slugFromPlanId("20261216-030000-legacy-rf-03"), "legacy-rf-03");
});

test("scrubZodIssues returns loc and msg only", () => {
  const parsed = planManifestSchema.safeParse({ plan_id: "", slug: "", requirement: "", tasks: [] });
  assert.equal(parsed.success, false);
  if (!parsed.success) {
    const details = scrubZodIssues(parsed.error.issues);
    assert.ok(details.length > 0);
    for (const row of details) {
      assert.equal(Object.keys(row).sort().join(","), "loc,msg");
    }
  }
});