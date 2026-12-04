import assert from "node:assert/strict";
import test from "node:test";
import { POST } from "@/app/api/webhooks/github/route";
import {
  setGithubWebhookGetDbForTests,
  setPullRequestWebhookHandlerForTests,
} from "./github-webhook-route-deps";
import { verifyGitHubWebhookSignature } from "./webhook";
import { computeHmacSha256Hex } from "./crypto";

const SECRET = "test-webhook-secret-for-route";

test("POST /api/webhooks/github returns sanitized 500 when handler throws", async () => {
  process.env.GITHUB_WEBHOOK_SECRET = SECRET;
  setGithubWebhookGetDbForTests(() => ({}) as never);
  setPullRequestWebhookHandlerForTests(async () => {
    throw new Error("sensitive internal failure https://user:token@evil.com/x");
  });

  try {
    const body = JSON.stringify({ action: "opened" });
    const sig = `sha256=${computeHmacSha256Hex(body, SECRET)}`;
    assert.equal(verifyGitHubWebhookSignature(body, sig, SECRET), true);

    const res = await POST(
      new Request("http://localhost/api/webhooks/github", {
        method: "POST",
        headers: {
          "content-type": "application/json",
          "x-github-event": "pull_request",
          "x-github-delivery": "delivery-test-1",
          "x-hub-signature-256": sig,
        },
        body,
      }),
    );

    assert.equal(res.status, 500);
    const json = (await res.json()) as Record<string, unknown>;
    assert.deepEqual(json, {
      error: "Webhook handler failed",
      event: "pull_request",
      delivery: "delivery-test-1",
    });
    const bodyText = JSON.stringify(json);
    assert.equal(bodyText.includes("sensitive"), false);
    assert.equal(bodyText.includes("token"), false);
    assert.equal(bodyText.includes("stack"), false);
  } finally {
    setPullRequestWebhookHandlerForTests(null);
    setGithubWebhookGetDbForTests(null);
  }
});