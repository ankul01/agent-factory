import assert from "node:assert/strict";
import test from "node:test";
import {
  clearLoginFailures,
  isLoginRateLimited,
  loginClientKey,
  recordLoginFailure,
  resetLoginRateLimitForTests,
} from "./login-rate-limit";

const WINDOW_MS = 15 * 60 * 1000;

test("loginClientKey uses first x-forwarded-for hop, else x-real-ip, else unknown", () => {
  assert.equal(
    loginClientKey(
      new Request("http://localhost/login", {
        headers: { "x-forwarded-for": " 1.1.1.1, 2.2.2.2", "x-real-ip": "9.9.9.9" },
      }),
    ),
    "1.1.1.1",
  );
  assert.equal(
    loginClientKey(new Request("http://localhost/login", { headers: { "x-real-ip": "8.8.8.8" } })),
    "8.8.8.8",
  );
  assert.equal(loginClientKey(new Request("http://localhost/login")), "unknown");
});

test("fixed 15-minute window: five failures limit, later failures do not extend", () => {
  resetLoginRateLimitForTests();
  const t0 = 1_700_000_000_000;
  for (let i = 0; i < 5; i += 1) {
    recordLoginFailure("k", t0 + i * 60_000);
  }
  assert.equal(isLoginRateLimited("k", t0 + 5 * 60_000), true);
  assert.equal(isLoginRateLimited("k", t0 + WINDOW_MS - 1), true);
  assert.equal(isLoginRateLimited("k", t0 + WINDOW_MS), false);
});

test("successful clear removes the client key", () => {
  resetLoginRateLimitForTests();
  const now = 1_800_000_000_000;
  for (let i = 0; i < 4; i += 1) {
    recordLoginFailure("k", now);
  }
  clearLoginFailures("k");
  assert.equal(isLoginRateLimited("k", now), false);
  recordLoginFailure("k", now);
  assert.equal(isLoginRateLimited("k", now), false);
});

test("cap 1000 keys: drop expired windows first, then oldest window-start", () => {
  resetLoginRateLimitForTests();
  const t0 = 2_000_000_000_000;
  for (let i = 0; i < 1000; i += 1) {
    recordLoginFailure(`expired-${i}`, t0);
  }
  recordLoginFailure("fresh", t0 + WINDOW_MS + 1);
  assert.equal(isLoginRateLimited("expired-0", t0 + WINDOW_MS + 1), false);
  assert.equal(isLoginRateLimited("fresh", t0 + WINDOW_MS + 1), false);

  resetLoginRateLimitForTests();
  for (let i = 0; i < 1000; i += 1) {
    recordLoginFailure(`live-${i}`, t0 + i);
  }
  recordLoginFailure("new", t0 + 1000);
  assert.equal(isLoginRateLimited("live-0", t0 + 1000), false);
  recordLoginFailure("live-1", t0 + 1000);
  assert.equal(isLoginRateLimited("live-1", t0 + 1000), false);
});
