import assert from "node:assert/strict";
import test from "node:test";
import { isPublicPath } from "@/proxy";

test("isPublicPath allows install routes, health, callbacks, and webhooks", () => {
  for (const path of [
    "/install",
    "/install.sh",
    "/api/health",
    "/api/callbacks/workflow",
    "/api/webhooks/github",
    "/api/webhooks/deploy",
    "/api/webhooks/qa-complete",
    "/login",
  ]) {
    assert.equal(isPublicPath(path), true, path);
  }
});

test("isPublicPath keeps dashboard and admin APIs protected", () => {
  for (const path of ["/", "/analytics", "/api/analytics", "/api/projects", "/api/requirements"]) {
    assert.equal(isPublicPath(path), false, path);
  }
});
