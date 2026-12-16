import type { SessionPayload } from "@/lib/auth";
import { requireAuthSession } from "@/lib/auth";
import {
  fetchGithub,
  type GithubFetchResult,
} from "@/app/api/plans/_github";

type RequireAuthSessionFn = typeof requireAuthSession;
type FetchGithubFn = typeof fetchGithub;

let requireAuthSessionForTests: RequireAuthSessionFn | null = null;
let fetchGithubForTests: FetchGithubFn | null = null;

/** Overrides session auth in offline manifest route tests only. */
export function setRequireAuthSessionForTests(
  fn: RequireAuthSessionFn | null,
): void {
  requireAuthSessionForTests = fn;
}

/** Overrides GitHub fetch in offline manifest route tests only. */
export function setFetchGithubForTests(fn: FetchGithubFn | null): void {
  fetchGithubForTests = fn;
}

export function resolveRequireAuthSession(
  defaultFn: RequireAuthSessionFn,
): Promise<SessionPayload | null> {
  return (requireAuthSessionForTests ?? defaultFn)();
}

export function resolveFetchGithub(
  defaultFn: FetchGithubFn,
): FetchGithubFn {
  return fetchGithubForTests ?? defaultFn;
}

export type { GithubFetchResult, SessionPayload };