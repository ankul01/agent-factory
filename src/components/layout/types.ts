/** Sidebar mission badge: requirements that need attention. Backlog is counted separately. */
export const MISSION_ACTION_STATUSES = [
  "AWAITING_PLAN_APPROVAL",
  "IN_REVIEW",
  "FAILED",
] as const;

/** Sidebar backlog badge counts only this status. */
export const BACKLOG_COUNT_STATUS = "BACKLOG";

export interface ShellProject {
  id: number;
  name: string;
  repoOwner: string;
  repoName: string;
}

export interface ShellRequirement {
  id: string;
  title: string;
  slug: string;
  status: string;
  projectLabel: string;
}

export interface ShellCounts {
  mission: number;
  backlog: number;
}

export interface ShellData {
  username: string;
  projects: ShellProject[];
  requirements: ShellRequirement[];
  counts: ShellCounts;
  initialCollapsed: boolean;
}
