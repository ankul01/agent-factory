import type { AppDb } from "@/db";
import type { handlePullRequestWebhook } from "./webhook";

type PullRequestWebhookHandler = typeof handlePullRequestWebhook;

let pullRequestWebhookHandlerForTests: PullRequestWebhookHandler | null = null;
let getDbForTests: (() => AppDb) | null = null;

/** Overrides pull_request dispatch in offline route tests only. */
export function setPullRequestWebhookHandlerForTests(
  handler: PullRequestWebhookHandler | null,
): void {
  pullRequestWebhookHandlerForTests = handler;
}

/** Overrides DB access in offline route tests only. */
export function setGithubWebhookGetDbForTests(getter: (() => AppDb) | null): void {
  getDbForTests = getter;
}

export function resolvePullRequestWebhookHandler(
  defaultHandler: PullRequestWebhookHandler,
): PullRequestWebhookHandler {
  return pullRequestWebhookHandlerForTests ?? defaultHandler;
}

export function resolveGithubWebhookDb(defaultGetDb: () => AppDb): AppDb {
  return getDbForTests ? getDbForTests() : defaultGetDb();
}