export const BACKLOG_PRIORITIES = ["P0", "P1", "P2", "P3"] as const;
export type BacklogPriority = (typeof BACKLOG_PRIORITIES)[number];

const PRIORITY_PREFIX_RE = /^\[(P0|P1|P2|P3)\]\s/;

const PRIORITY_RANK: Record<BacklogPriority, number> = {
  P0: 0,
  P1: 1,
  P2: 2,
  P3: 3,
};

const UNTAGGED_RANK = 4;

export function parseBacklogPriority(promptText: string): {
  priority: BacklogPriority | null;
  description: string;
} {
  const match = PRIORITY_PREFIX_RE.exec(promptText);
  if (!match) {
    return { priority: null, description: promptText };
  }
  const priority = match[1] as BacklogPriority;
  return { priority, description: promptText.slice(match[0].length) };
}

export function formatPromptWithPriority(
  description: string,
  priority?: BacklogPriority | null,
): string {
  const body = description.trimStart();
  if (!priority) {
    return body;
  }
  return `[${priority}] ${body}`;
}

export function stripBacklogPriorityPrefix(promptText: string): string {
  return parseBacklogPriority(promptText).description;
}

export interface BacklogSortableRow {
  promptText: string;
  createdAt: Date | string;
}

function priorityRank(promptText: string): number {
  const { priority } = parseBacklogPriority(promptText);
  if (!priority) {
    return UNTAGGED_RANK;
  }
  return PRIORITY_RANK[priority];
}

function createdAtMs(value: Date | string): number {
  if (value instanceof Date) {
    return value.getTime();
  }
  const parsed = Date.parse(value);
  return Number.isNaN(parsed) ? 0 : parsed;
}

export function compareBacklogRows(a: BacklogSortableRow, b: BacklogSortableRow): number {
  const rankDiff = priorityRank(a.promptText) - priorityRank(b.promptText);
  if (rankDiff !== 0) {
    return rankDiff;
  }
  return createdAtMs(a.createdAt) - createdAtMs(b.createdAt);
}