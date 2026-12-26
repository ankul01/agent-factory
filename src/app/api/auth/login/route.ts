import { NextResponse } from "next/server";
import { z } from "zod";
import {
  createSessionToken,
  getSessionCookieOptions,
  verifyAdminCredentials,
} from "@/lib/auth";
import {
  clearLoginFailures,
  isLoginRateLimited,
  loginClientKey,
  recordLoginFailure,
} from "@/lib/login-rate-limit";

const loginSchema = z.object({
  username: z.string().min(1),
  password: z.string().min(1),
});

export async function POST(request: Request) {
  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ error: "Invalid JSON payload" }, { status: 400 });
  }

  const parsed = loginSchema.safeParse(body);
  if (!parsed.success) {
    return NextResponse.json({ error: "Username and password are required" }, { status: 400 });
  }

  const { username, password } = parsed.data;
  const clientKey = loginClientKey(request);
  if (isLoginRateLimited(clientKey)) {
    return NextResponse.json({ error: "Too many login attempts" }, { status: 429 });
  }
  if (!verifyAdminCredentials(username, password)) {
    recordLoginFailure(clientKey);
    return NextResponse.json({ error: "Invalid credentials" }, { status: 401 });
  }

  const secret = process.env.SESSION_SECRET;
  if (!secret || secret.trim() === "") {
    return NextResponse.json(
      { error: "Server session configuration missing" },
      { status: 500 },
    );
  }

  const token = createSessionToken(username, secret);
  clearLoginFailures(clientKey);
  const response = NextResponse.json({ ok: true, username });
  response.cookies.set({
    ...getSessionCookieOptions(),
    value: token,
  });
  return response;
}
