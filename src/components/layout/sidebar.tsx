"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { CircleHelp, GitBranch, LockKeyhole, LogOut, Workflow } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { NAV_ITEMS, isNavActive } from "@/components/layout/navigation";
import { ThemeToggle } from "@/components/layout/theme-toggle";
import type { ShellCounts, ShellProject } from "@/components/layout/types";

export function Sidebar({
  username,
  projects,
  counts,
  signingOut,
  onSignOut,
  onOpenGuide,
  onNavigate,
}: {
  username: string;
  projects: ShellProject[];
  counts: ShellCounts;
  signingOut: boolean;
  onSignOut: () => void;
  onOpenGuide: () => void;
  onNavigate?: () => void;
}) {
  const pathname = usePathname();
  const router = useRouter();
  const projectMatch = pathname.match(/^\/projects\/(\d+)(?:\/|$)/);
  const selectedProject =
    projectMatch && projects.some((project) => String(project.id) === projectMatch[1])
      ? projectMatch[1]
      : "all";

  const countFor = (href: string) => {
    if (href === "/") return counts.mission;
    if (href === "/backlog") return counts.backlog;
    return null;
  };

  return (
    <>
      <Link href="/" className="af-brand" onClick={onNavigate}>
        <span className="af-logo">
          <Workflow className="size-5" />
        </span>
        <span className="af-nav-text">Agent Factory</span>
      </Link>
      <div className="af-version af-nav-text">
        <span className="font-mono">v0.1.1</span>
        <span className="text-success">Open Source</span>
      </div>
      <div className="af-repo-switch af-nav-text">
        <p className="mb-1.5 text-[10px] text-muted-foreground">Repo settings & bootstrap</p>
        <Select
          value={selectedProject}
          onValueChange={(value) => {
            onNavigate?.();
            router.push(value === "all" ? "/" : `/projects/${value}`);
          }}
        >
          <SelectTrigger
            aria-label="Workspace repository"
            className="h-auto min-h-11 min-w-0 overflow-hidden text-xs"
          >
            <div className="flex min-w-0 flex-1 items-center gap-2 overflow-hidden">
              <GitBranch className="size-3.5 shrink-0" />
              <span className="truncate">
                <SelectValue />
              </span>
            </div>
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="all">All Projects</SelectItem>
            {projects.map((project) => (
              <SelectItem key={project.id} value={String(project.id)}>
                <span>
                  {project.repoOwner}/{project.repoName}
                  <span className="block text-[10px] text-muted-foreground">{project.name}</span>
                </span>
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>
      <div className="af-sidebar-label af-nav-text">Workspace</div>
      <nav className="af-nav" aria-label="Workspace">
        {NAV_ITEMS.map((item) => {
          const active = isNavActive(item.href, pathname);
          const count = countFor(item.href);
          return (
            <Button
              key={item.href}
              variant="ghost"
              asChild
              className="af-nav-item"
              data-active={active}
              title={item.title}
            >
              <Link
                href={item.href}
                aria-current={active ? "page" : undefined}
                onClick={onNavigate}
              >
                <item.icon className="size-4" />
                <span className="af-nav-text">{item.title}</span>
                {count != null && <span className="af-nav-count">{count}</span>}
              </Link>
            </Button>
          );
        })}
      </nav>
      <div className="af-sidebar-label af-nav-text">Repos & Bootstrap</div>
      <nav className="af-nav" aria-label="Repositories">
        {projects.length === 0 ? (
          <p className="px-5 text-[10px] text-muted-foreground">Connect a repo from Mission Control.</p>
        ) : (
          projects.map((project) => {
            const active =
              pathname === `/projects/${project.id}` ||
              pathname.startsWith(`/projects/${project.id}/`);
            return (
              <Button
                key={project.id}
                variant="ghost"
                asChild
                className="af-nav-item"
                data-active={active}
                title={`${project.repoOwner}/${project.repoName}`}
              >
                <Link href={`/projects/${project.id}`} onClick={onNavigate}>
                  <GitBranch className="size-4 shrink-0" />
                  <span className="af-nav-text truncate">
                    {project.repoOwner}/{project.repoName}
                  </span>
                </Link>
              </Button>
            );
          })
        )}
      </nav>
      <div className="af-sidebar-label af-nav-text">Execution lanes</div>
      <div className="af-nav-text space-y-4 px-5">
        <div className="lane">
          <span className="af-dot text-success" />
          Free tier
          <span className="ml-auto font-mono">$0</span>
        </div>
        <div className="lane">
          <span className="af-dot text-info" />
          Cursor Pro
          <span className="af-status ml-auto" data-tone="neutral">
            Supported
          </span>
        </div>
      </div>
      <div className="af-sidebar-bottom">
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="w-full justify-start text-muted-foreground"
          onClick={onOpenGuide}
          title="Tier-1 GitHub-Only Guide"
        >
          <CircleHelp />
          <span className="af-nav-text">Tier-1 GitHub-Only Guide</span>
        </Button>
        <div className="af-admin">
          <span className="af-avatar">
            <LockKeyhole className="size-3.5" />
          </span>
          <div className="af-nav-text min-w-0">
            <p>Admin session</p>
            <p className="truncate text-[10px] text-muted-foreground">Signed in as {username}</p>
          </div>
          <div className="af-admin-actions ml-auto flex shrink-0">
            <ThemeToggle />
            <Button
              type="button"
              variant="ghost"
              size="icon"
              title="Sign out"
              aria-label="Sign out"
              disabled={signingOut}
              onClick={onSignOut}
            >
              <LogOut />
            </Button>
          </div>
        </div>
      </div>
    </>
  );
}
