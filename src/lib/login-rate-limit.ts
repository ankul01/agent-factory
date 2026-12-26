const WINDOW_MS = 15 * 60 * 1000;
const MAX_FAILURES = 5;
const MAX_KEYS = 1000;

interface LoginFailureWindow {
  count: number;
  windowStart: number;
}

const windows = new Map<string, LoginFailureWindow>();

function dropExpiredWindows(nowMs: number): void {
  for (const [key, entry] of windows) {
    if (nowMs - entry.windowStart >= WINDOW_MS) {
      windows.delete(key);
    }
  }
}

function evictOldestWindowStart(): void {
  let oldestKey: string | undefined;
  let oldestStart = Number.POSITIVE_INFINITY;
  for (const [key, entry] of windows) {
    if (entry.windowStart < oldestStart) {
      oldestStart = entry.windowStart;
      oldestKey = key;
    }
  }
  if (oldestKey !== undefined) {
    windows.delete(oldestKey);
  }
}

export function loginClientKey(request: Request): string {
  const forwarded = request.headers.get("x-forwarded-for");
  if (forwarded) {
    const first = forwarded.split(",")[0]?.trim() ?? "";
    if (first !== "") {
      return first;
    }
  }
  const realIp = request.headers.get("x-real-ip")?.trim() ?? "";
  if (realIp !== "") {
    return realIp;
  }
  return "unknown";
}

export function isLoginRateLimited(key: string, nowMs: number = Date.now()): boolean {
  const entry = windows.get(key);
  if (!entry) {
    return false;
  }
  if (nowMs - entry.windowStart >= WINDOW_MS) {
    windows.delete(key);
    return false;
  }
  return entry.count >= MAX_FAILURES;
}

export function recordLoginFailure(key: string, nowMs: number = Date.now()): void {
  const existing = windows.get(key);
  if (existing && nowMs - existing.windowStart < WINDOW_MS) {
    existing.count += 1;
    return;
  }
  if (existing) {
    windows.delete(key);
  }
  dropExpiredWindows(nowMs);
  if (windows.size >= MAX_KEYS) {
    evictOldestWindowStart();
  }
  windows.set(key, { count: 1, windowStart: nowMs });
}

export function clearLoginFailures(key: string): void {
  windows.delete(key);
}

export function resetLoginRateLimitForTests(): void {
  windows.clear();
}
