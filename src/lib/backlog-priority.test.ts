import assert from "node:assert/strict";
import test from "node:test";
import {
  compareBacklogRows,
  formatPromptWithPriority,
  parseBacklogPriority,
  stripBacklogPriorityPrefix,
} from "./backlog-priority";

test("parseBacklogPriority handles untagged and prefixed promptText", () => {
  const untagged = parseBacklogPriority("Ship dark mode");
  assert.equal(untagged.priority, null);
  assert.equal(untagged.description, "Ship dark mode");

  const tagged = parseBacklogPriority("[P1] Ship dark mode");
  assert.equal(tagged.priority, "P1");
  assert.equal(tagged.description, "Ship dark mode");

  const multiline = parseBacklogPriority("[P2] Line one\nLine two");
  assert.equal(multiline.priority, "P2");
  assert.equal(multiline.description, "Line one\nLine two");

  const inlineOnly = parseBacklogPriority("[P0]no-space");
  assert.equal(inlineOnly.priority, null);
  assert.equal(inlineOnly.description, "[P0]no-space");
});

test("formatPromptWithPriority and stripBacklogPriorityPrefix round-trip", () => {
  assert.equal(formatPromptWithPriority("Fix login", "P3"), "[P3] Fix login");
  assert.equal(formatPromptWithPriority("Fix login", null), "Fix login");
  assert.equal(stripBacklogPriorityPrefix("[P0] Fix login"), "Fix login");
  assert.equal(stripBacklogPriorityPrefix("No prefix"), "No prefix");
});

test("compareBacklogRows sorts by priority then createdAt ascending", () => {
  const rows = [
    { promptText: "[P2] mid", createdAt: "2026-01-03T10:00:00Z" },
    { promptText: "[P0] first", createdAt: "2026-01-05T10:00:00Z" },
    { promptText: "untagged", createdAt: "2026-01-01T10:00:00Z" },
    { promptText: "[P1] second", createdAt: "2026-01-02T10:00:00Z" },
    { promptText: "[P0] older p0", createdAt: "2026-01-01T10:00:00Z" },
  ];
  const sorted = [...rows].sort(compareBacklogRows);
  assert.deepEqual(
    sorted.map((r) => r.promptText),
    ["[P0] older p0", "[P0] first", "[P1] second", "[P2] mid", "untagged"],
  );
});