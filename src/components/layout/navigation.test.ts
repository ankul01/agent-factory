import assert from "node:assert/strict";
import test from "node:test";
import { isNavActive, workspaceTitle } from "./navigation";

test("isNavActive matches exact root and nested section paths, not prefix collisions", () => {
  assert.equal(isNavActive("/", "/"), true);
  assert.equal(isNavActive("/", "/backlog"), false);
  assert.equal(isNavActive("/", "/analytics"), false);

  assert.equal(isNavActive("/backlog", "/backlog"), true);
  assert.equal(isNavActive("/backlog", "/backlog/item"), true);
  assert.equal(isNavActive("/backlog", "/backlog-foo"), false);

  assert.equal(isNavActive("/analytics", "/analytics"), true);
  assert.equal(isNavActive("/analytics", "/analytics/daily"), true);
  assert.equal(isNavActive("/analytics", "/analytics-foo"), false);
});

test("workspaceTitle names known console routes and falls back otherwise", () => {
  assert.equal(workspaceTitle("/"), "Mission Control");
  assert.equal(workspaceTitle("/backlog"), "Backlog Queue");
  assert.equal(workspaceTitle("/backlog/item"), "Backlog Queue");
  assert.equal(workspaceTitle("/analytics"), "Agent Analytics");
  assert.equal(workspaceTitle("/analytics/daily"), "Agent Analytics");
  assert.equal(workspaceTitle("/requirements/req-1"), "Requirement workspace");
  assert.equal(workspaceTitle("/projects/12"), "Project");
  assert.equal(workspaceTitle("/unknown"), "Workspace");
});
