import { getDb, type AppDb } from "@/db";
import { requireAdminSession, type SessionPayload } from "@/lib/auth";
import { resolveDeployMode, type DeployMode } from "@/lib/factory-config";

type RequireAdminSessionFn = typeof requireAdminSession;
type GetDbFn = typeof getDb;
type ResolveDeployModeFn = typeof resolveDeployMode;

let requireAdminSessionForTests: RequireAdminSessionFn | null = null;
let getDbForTests: GetDbFn | null = null;
let resolveDeployModeForTests: ResolveDeployModeFn | null = null;

/** Overrides admin session in offline requirements-route tests only. */
export function setRequireAdminSessionForTests(
  fn: RequireAdminSessionFn | null,
): void {
  requireAdminSessionForTests = fn;
}

/** Overrides getDb in offline requirements-route tests only. */
export function setRequirementsGetDbForTests(fn: GetDbFn | null): void {
  getDbForTests = fn;
}

/** Overrides resolveDeployMode in offline requirements-route tests only. */
export function setResolveDeployModeForTests(
  fn: ResolveDeployModeFn | null,
): void {
  resolveDeployModeForTests = fn;
}

export function resolveRequireAdminSession(
  defaultFn: RequireAdminSessionFn,
): Promise<SessionPayload | null> {
  return (requireAdminSessionForTests ?? defaultFn)();
}

export function resolveRequirementsGetDb(defaultFn: GetDbFn): GetDbFn {
  return getDbForTests ?? defaultFn;
}

export function resolveRequirementsDeployMode(
  defaultFn: ResolveDeployModeFn,
): ResolveDeployModeFn {
  return resolveDeployModeForTests ?? defaultFn;
}

export type { AppDb, DeployMode, SessionPayload };
