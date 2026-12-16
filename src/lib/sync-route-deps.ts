import type { AppDb } from "@/db";
import { getDb, getRequirementDetail } from "@/db";
import type { SessionPayload } from "@/lib/auth";
import { requireAdminSession } from "@/lib/auth";
import {
  listIssueComments,
  listRecentPullRequests,
  listReleases,
  listWorkflowRuns,
  searchPullRequestsBySlug,
} from "@/lib/github";
import { resolveDeployMode } from "@/lib/factory-config";

type GetDbFn = typeof getDb;
type GetRequirementDetailFn = typeof getRequirementDetail;
type RequireAdminSessionFn = typeof requireAdminSession;
type ResolveDeployModeFn = typeof resolveDeployMode;
type SearchPullRequestsBySlugFn = typeof searchPullRequestsBySlug;
type ListRecentPullRequestsFn = typeof listRecentPullRequests;
type ListWorkflowRunsFn = typeof listWorkflowRuns;
type ListReleasesFn = typeof listReleases;
type ListIssueCommentsFn = typeof listIssueComments;

let getDbForTests: GetDbFn | null = null;
let getRequirementDetailForTests: GetRequirementDetailFn | null = null;
let requireAdminSessionForTests: RequireAdminSessionFn | null = null;
let resolveDeployModeForTests: ResolveDeployModeFn | null = null;
let searchPullRequestsBySlugForTests: SearchPullRequestsBySlugFn | null = null;
let listRecentPullRequestsForTests: ListRecentPullRequestsFn | null = null;
let listWorkflowRunsForTests: ListWorkflowRunsFn | null = null;
let listReleasesForTests: ListReleasesFn | null = null;
let listIssueCommentsForTests: ListIssueCommentsFn | null = null;

/** Overrides DB access in offline sync route tests only. */
export function setSyncGetDbForTests(fn: GetDbFn | null): void {
  getDbForTests = fn;
}

export function setSyncGetRequirementDetailForTests(
  fn: GetRequirementDetailFn | null,
): void {
  getRequirementDetailForTests = fn;
}

export function setSyncRequireAdminSessionForTests(
  fn: RequireAdminSessionFn | null,
): void {
  requireAdminSessionForTests = fn;
}

export function setSyncResolveDeployModeForTests(
  fn: ResolveDeployModeFn | null,
): void {
  resolveDeployModeForTests = fn;
}

export function setSyncSearchPullRequestsBySlugForTests(
  fn: SearchPullRequestsBySlugFn | null,
): void {
  searchPullRequestsBySlugForTests = fn;
}

export function setSyncListRecentPullRequestsForTests(
  fn: ListRecentPullRequestsFn | null,
): void {
  listRecentPullRequestsForTests = fn;
}

export function setSyncListWorkflowRunsForTests(
  fn: ListWorkflowRunsFn | null,
): void {
  listWorkflowRunsForTests = fn;
}

export function setSyncListReleasesForTests(fn: ListReleasesFn | null): void {
  listReleasesForTests = fn;
}

export function setSyncListIssueCommentsForTests(
  fn: ListIssueCommentsFn | null,
): void {
  listIssueCommentsForTests = fn;
}

export function resolveSyncGetDb(defaultFn: GetDbFn): AppDb {
  return (getDbForTests ?? defaultFn)();
}

export function resolveSyncGetRequirementDetail(
  defaultFn: GetRequirementDetailFn,
): GetRequirementDetailFn {
  return getRequirementDetailForTests ?? defaultFn;
}

export function resolveSyncRequireAdminSession(
  defaultFn: RequireAdminSessionFn,
): Promise<SessionPayload | null> {
  return (requireAdminSessionForTests ?? defaultFn)();
}

export function resolveSyncResolveDeployMode(
  defaultFn: ResolveDeployModeFn,
): ResolveDeployModeFn {
  return resolveDeployModeForTests ?? defaultFn;
}

export function resolveSyncSearchPullRequestsBySlug(
  defaultFn: SearchPullRequestsBySlugFn,
): SearchPullRequestsBySlugFn {
  return searchPullRequestsBySlugForTests ?? defaultFn;
}

export function resolveSyncListRecentPullRequests(
  defaultFn: ListRecentPullRequestsFn,
): ListRecentPullRequestsFn {
  return listRecentPullRequestsForTests ?? defaultFn;
}

export function resolveSyncListWorkflowRuns(
  defaultFn: ListWorkflowRunsFn,
): ListWorkflowRunsFn {
  return listWorkflowRunsForTests ?? defaultFn;
}

export function resolveSyncListReleases(
  defaultFn: ListReleasesFn,
): ListReleasesFn {
  return listReleasesForTests ?? defaultFn;
}

export function resolveSyncListIssueComments(
  defaultFn: ListIssueCommentsFn,
): ListIssueCommentsFn {
  return listIssueCommentsForTests ?? defaultFn;
}

export type { SessionPayload };