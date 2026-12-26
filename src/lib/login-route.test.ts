import assert from "node:assert/strict";
import test from "node:test";
import { POST } from "@/app/api/auth/login/route";
import { SESSION_COOKIE_NAME } from "@/lib/auth";
import { resetLoginRateLimitForTests } from "./login-rate-limit";

const USER = "admin-user";
const PASS = "correct-horse-battery-staple-32chars";
const SECRET = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef";

function loginRequest(body: unknown, headers: Record<string, string> = {}) {
  return new Request("http://localhost/api/auth/login", {
    method: "POST",
    headers: { "content-type": "application/json", "x-forwarded-for": "203.0.113.10", ...headers },
    body: typeof body === "string" ? body : JSON.stringify(body),
  });
}

async function withLoginEnv(fn: () => Promise<void>): Promise<void> {
  const prevUser = process.env.ADMIN_USERNAME;
  const prevPass = process.env.ADMIN_PASSWORD;
  const prevSecret = process.env.SESSION_SECRET;
  process.env.ADMIN_USERNAME = USER;
  process.env.ADMIN_PASSWORD = PASS;
  process.env.SESSION_SECRET = SECRET;
  resetLoginRateLimitForTests();
  try {
    await fn();
  } finally {
    resetLoginRateLimitForTests();
    if (prevUser === undefined) delete process.env.ADMIN_USERNAME;
    else process.env.ADMIN_USERNAME = prevUser;
    if (prevPass === undefined) delete process.env.ADMIN_PASSWORD;
    else process.env.ADMIN_PASSWORD = prevPass;
    if (prevSecret === undefined) delete process.env.SESSION_SECRET;
    else process.env.SESSION_SECRET = prevSecret;
  }
}

test("POST /api/auth/login returns 400 on invalid JSON", async () => {
  await withLoginEnv(async () => {
    const res = await POST(
      new Request("http://localhost/api/auth/login", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: "{",
      }),
    );
    assert.equal(res.status, 400);
  });
});

test("POST /api/auth/login returns 401 until cap and 200 with af_session before cap", async () => {
  await withLoginEnv(async () => {
    const wrong = await POST(loginRequest({ username: USER, password: "nope" }));
    assert.equal(wrong.status, 401);
    const ok = await POST(loginRequest({ username: USER, password: PASS }));
    assert.equal(ok.status, 200);
    const setCookie = ok.headers.get("set-cookie") ?? "";
    assert.match(setCookie, new RegExp(`${SESSION_COOKIE_NAME}=`));
    const body = (await ok.json()) as { ok: boolean };
    assert.equal(body.ok, true);
  });
});

test("POST /api/auth/login returns 429 after five failures without checking credentials", async () => {
  await withLoginEnv(async () => {
    for (let i = 0; i < 5; i += 1) {
      const res = await POST(loginRequest({ username: USER, password: "wrong" }));
      assert.equal(res.status, 401);
    }
    const sixth = await POST(loginRequest({ username: USER, password: PASS }));
    assert.equal(sixth.status, 429);
    const body = (await sixth.json()) as { error: string };
    assert.equal(body.error, "Too many login attempts");
    const serialized = JSON.stringify(body);
    assert.equal(serialized.includes(PASS), false);
    assert.equal(serialized.includes("ADMIN_PASSWORD"), false);
  });
});
