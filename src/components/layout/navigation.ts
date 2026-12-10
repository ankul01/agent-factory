import { Activity, LayoutDashboard, ListOrdered, type LucideIcon } from "lucide-react";

export interface NavItem {
  title: string;
  href: string;
  icon: LucideIcon;
}

export const NAV_ITEMS: NavItem[] = [
  { title: "Mission Control", href: "/", icon: LayoutDashboard },
  { title: "Backlog Queue", href: "/backlog", icon: ListOrdered },
  { title: "Agent Analytics", href: "/analytics", icon: Activity },
];

export function isNavActive(href: string, pathname: string): boolean {
  if (href === "/") {
    return pathname === "/";
  }
  return pathname === href || pathname.startsWith(`${href}/`);
}

export function workspaceTitle(pathname: string): string {
  const match = NAV_ITEMS.find((item) => isNavActive(item.href, pathname));
  if (match) {
    return match.title;
  }
  if (pathname.startsWith("/requirements/")) {
    return "Requirement workspace";
  }
  if (pathname.startsWith("/projects/")) {
    return "Project";
  }
  return "Workspace";
}
