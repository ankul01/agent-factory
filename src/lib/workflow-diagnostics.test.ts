import assert from "node:assert/strict";
import test from "node:test";
import type { GitHubHttpResponse } from "./bootstrap-github";
import {
  EMPTY_WORKFLOW_DIAGNOSTIC,
  extractHintFromText,
  getWorkflowDiagnostics,
  parseWorkflowJobsPayload,
} from "./workflow-diagnostics";

function res(status: number, json: unknown = {}): GitHubHttpResponse {
  return {
    status,
    json,
    bodyText: JSON.stringify(json),
  };
}

test("parseWorkflowJobsPayload extracts failed job, step, and hint", () => {
  const payload = {
    jobs: [
      {
        id: 99,
        name: "plan",
        conclusion: "success",
        html_url: "https://github.com/o/r/actions/jobs/1",
        steps: [{ name: "Checkout", conclusion: "success" }],
      },
      {
        id: 100,
        name: "plan",
        conclusion: "failure",
        html_url: "https://github.com/o/r/actions/jobs/2",
        steps: [
          { name: "Run planner", conclusion: "success" },
          { name: "Open Plan PR", conclusion: "failure" },
        ],
      },
    ],
  };

  const parsed = parseWorkflowJobsPayload(
    payload,
    "resource not accessible by integration",
    null,
  );
  assert.ok(parsed);
  assert.equal(parsed.failedJob, "plan");
  assert.equal(parsed.failedStep, "Open Plan PR");
  assert.match(parsed.hint ?? "", /denied access/i);
  assert.equal(parsed.htmlUrl, "https://github.com/o/r/actions/jobs/2");
});

test("parseWorkflowJobsPayload returns null for malformed payload", () => {
  assert.equal(parseWorkflowJobsPayload(null, null, null), null);
  assert.equal(parseWorkflowJobsPayload({ jobs: [] }, null, null), null);
});

test("extractHintFromText covers secret and LLM failures", () => {
  assert.match(extractHintFromText("missing secret FOO") ?? "", /secrets/i);
  assert.match(extractHintFromText("GEMINI_API_KEY not configured") ?? "", /secrets/i);
  assert.match(extractHintFromText("LLMError: upstream timeout") ?? "", /LLM route/i);
  assert.equal(extractHintFromText("generic traceback only"), null);
});

test("getWorkflowDiagnostics returns empty diagnostic on jobs 404", async () => {
  const result = await getWorkflowDiagnostics({
    owner: "o",
    repo: "r",
    runId: 42,
    skipCache: true,
    githubRequest: async () => res(404, { message: "Not Found" }),
  });
  assert.deepEqual(result, EMPTY_WORKFLOW_DIAGNOSTIC);
});

test("getWorkflowDiagnostics returns empty diagnostic on jobs 500", async () => {
  const result = await getWorkflowDiagnostics({
    owner: "o",
    repo: "r",
    runId: 42,
    skipCache: true,
    githubRequest: async () => res(500, { message: "Server error" }),
  });
  assert.deepEqual(result, EMPTY_WORKFLOW_DIAGNOSTIC);
});

test("getWorkflowDiagnostics fetches annotations for failed job", async () => {
  const calls: string[] = [];
  const result = await getWorkflowDiagnostics({
    owner: "o",
    repo: "r",
    runId: 123,
    skipCache: true,
    githubRequest: async (path) => {
      calls.push(path);
      if (path.endsWith("/jobs")) {
        return res(200, {
          jobs: [
            {
              id: 555,
              name: "plan",
              conclusion: "failure",
              html_url: "https://github.com/o/r/actions/jobs/555",
              steps: [{ name: "Run planner", conclusion: "failure" }],
            },
          ],
        });
      }
      if (path.includes("/check-runs/") && path.endsWith("/annotations")) {
        return res(200, [
          { annotation_level: "failure", message: "pull-requests: write required" },
        ]);
      }
      return res(404, {});
    },
  });
  assert.equal(result.failedStep, "Run planner");
  assert.match(result.hint ?? "", /pull-requests/i);
  assert.ok(calls.some((p) => p.includes("/check-runs/") && p.endsWith("/annotations")));
});

test("getWorkflowDiagnostics fetches log tail when annotation yields no hint", async () => {
  const longPrefix = "A".repeat(5000);
  const tailMarker = "LLMError: model unavailable";
  const logBody = `${longPrefix}${tailMarker}`;

  const result = await getWorkflowDiagnostics({
    owner: "o",
    repo: "r",
    runId: 123,
    skipCache: true,
    githubRequest: async (path) => {
      if (path.endsWith("/jobs")) {
        return res(200, {
          jobs: [
            {
              id: 777,
              name: "plan",
              conclusion: "failure",
              html_url: "https://github.com/o/r/actions/jobs/777",
              steps: [{ name: "Run planner", conclusion: "failure" }],
            },
          ],
        });
      }
      if (path.includes("/check-runs/") && path.endsWith("/annotations")) {
        return res(200, [
          { annotation_level: "failure", message: "Process completed with exit code 1." },
        ]);
      }
      if (path.endsWith("/logs")) {
        return {
          status: 200,
          json: null,
          bodyText: logBody,
        };
      }
      return res(404, {});
    },
  });

  assert.match(result.hint ?? "", /LLM route/i);
});

test("fetchLogTail uses the end of the log body", async () => {
  const end = "missing secret FOO in env";
  const bodyText = `START${"x".repeat(5000)}${end}`;

  const result = await getWorkflowDiagnostics({
    owner: "o",
    repo: "r",
    runId: 1,
    skipCache: true,
    githubRequest: async (path) => {
      if (path.endsWith("/jobs")) {
        return res(200, {
          jobs: [
            {
              id: 1,
              name: "job",
              conclusion: "failure",
              html_url: "https://github.com/o/r/actions/jobs/1",
              steps: [],
            },
          ],
        });
      }
      if (path.includes("/check-runs/") && path.endsWith("/annotations")) {
        return res(200, []);
      }
      if (path.endsWith("/logs")) {
        return { status: 200, json: null, bodyText };
      }
      return res(404, {});
    },
  });

  assert.equal(result.failedJob, "job");
  assert.match(result.hint ?? "", /secrets/i);
  const tailSlice = bodyText.slice(-4096);
  assert.ok(tailSlice.includes("missing secret FOO"));
  assert.ok(!tailSlice.startsWith("START"));
});