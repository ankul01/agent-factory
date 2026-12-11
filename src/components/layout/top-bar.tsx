"use client";

import Link from "next/link";
import { PanelLeft, Plus, Search } from "lucide-react";
import { Button } from "@/components/ui/button";

export function TopBar({
  title,
  isHome,
  collapsed,
  canCreate,
  onToggleNavigation,
  onOpenPalette,
  onCreateRequirement,
}: {
  title: string;
  isHome: boolean;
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
        {isHome ? (
          <span className="truncate text-xs">{title}</span>
        ) : (
          <>
            <Link
              href="/"
              className="hidden text-xs text-muted-foreground transition-colors hover:text-foreground lg:inline"
            >
              Mission Control
            </Link>
            <span className="hidden text-muted-foreground/60 lg:inline" aria-hidden>
              /
            </span>
            <span className="truncate text-xs">{title}</span>
          </>
        )}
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
