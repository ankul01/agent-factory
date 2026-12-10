"use client";

import { useRouter } from "next/navigation";
import { Activity, GitBranch, LayoutDashboard, ListOrdered, Workflow } from "lucide-react";
import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from "@/components/ui/command";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { NAV_ITEMS } from "@/components/layout/navigation";
import type { ShellProject, ShellRequirement } from "@/components/layout/types";

const ICONS = {
  "/": LayoutDashboard,
  "/backlog": ListOrdered,
  "/analytics": Activity,
} as const;

export function CommandPalette({
  open,
  onOpenChange,
  projects,
  requirements,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  projects: ShellProject[];
  requirements: ShellRequirement[];
}) {
  const router = useRouter();

  const go = (href: string) => {
    onOpenChange(false);
    router.push(href);
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="overflow-hidden p-0">
        <DialogTitle className="sr-only">Command palette</DialogTitle>
        <DialogDescription className="sr-only">
          Find a page, repository, or requirement.
        </DialogDescription>
        <Command>
          <CommandInput placeholder="Search pages, repos, requirements…" />
          <CommandList>
            <CommandEmpty>No results found.</CommandEmpty>
            <CommandGroup heading="Pages">
              {NAV_ITEMS.map((item) => {
                const Icon = ICONS[item.href as keyof typeof ICONS] ?? item.icon;
                return (
                  <CommandItem key={item.href} value={item.title} onSelect={() => go(item.href)}>
                    <Icon />
                    {item.title}
                  </CommandItem>
                );
              })}
            </CommandGroup>
            <CommandGroup heading="Projects">
              {projects.map((project) => {
                const label = `${project.repoOwner}/${project.repoName}`;
                return (
                  <CommandItem
                    key={project.id}
                    value={`${label} ${project.name}`}
                    onSelect={() => go(`/projects/${project.id}`)}
                  >
                    <GitBranch />
                    <span className="min-w-0">
                      <span className="block truncate">{label}</span>
                      <span className="block truncate text-[10px] text-muted-foreground">
                        {project.name}
                      </span>
                    </span>
                  </CommandItem>
                );
              })}
            </CommandGroup>
            <CommandGroup heading="Requirements">
              {requirements.map((requirement) => (
                <CommandItem
                  key={requirement.id}
                  value={`${requirement.slug} ${requirement.title} ${requirement.status} ${requirement.projectLabel}`}
                  onSelect={() => go(`/requirements/${requirement.id}`)}
                >
                  <Workflow />
                  <span className="min-w-0">
                    <span className="block truncate">{requirement.title}</span>
                    <span className="block truncate font-mono text-[10px] text-muted-foreground">
                      {requirement.slug} · {requirement.status.replaceAll("_", " ")} ·{" "}
                      {requirement.projectLabel}
                    </span>
                  </span>
                </CommandItem>
              ))}
            </CommandGroup>
          </CommandList>
        </Command>
      </DialogContent>
    </Dialog>
  );
}
