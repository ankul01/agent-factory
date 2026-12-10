"use client";

import { PanelLeft, Plus, Search } from "lucide-react";
import { Button } from "@/components/ui/button";

export function TopBar({
  title,
  collapsed,
  canCreate,
  onToggleNavigation,
  onOpenPalette,
  onCreateRequirement,
}: {
  title: string;
  collapsed: boolean;
  canCreate: boolean;
  onToggleNavigation: () => void;
  onOpenPalette: () => void;
  onCreateRequirement: () => void;
}) {
  return (
    <header className="af-topbar">
      <div className="flex min-w-0 items-center gap-3">
        <Button
          type="button"
          variant="ghost"
          size="icon"
          title={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          aria-label="Toggle navigation"
          onClick={onToggleNavigation}
        >
          <PanelLeft />
        </Button>
        <span className="hidden text-xs text-muted-foreground lg:inline">Workspace</span>
        <span className="hidden text-border lg:inline">/</span>
        <span className="truncate text-xs">{title}</span>
      </div>
      <div className="flex items-center gap-3">
        <Button
          type="button"
          variant="outline"
          className="af-search-trigger"
          aria-label="Open command palette"
          onClick={onOpenPalette}
        >
          <Search />
          <span className="hidden sm:inline">Search anything…</span>
          <kbd className="hidden sm:inline">⌘ K</kbd>
        </Button>
        <Button type="button" size="sm" disabled={!canCreate} onClick={onCreateRequirement}>
          <Plus />
          <span className="hidden sm:inline">New Requirement</span>
        </Button>
      </div>
    </header>
  );
}
