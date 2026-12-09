"use client";

import { useEffect, useState, type ReactNode } from "react";
import { usePathname, useRouter } from "next/navigation";
import { ArrowUpRight } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { CommandPalette } from "@/components/layout/command-palette";
import { workspaceTitle } from "@/components/layout/navigation";
import { Sidebar } from "@/components/layout/sidebar";
import { TopBar } from "@/components/layout/top-bar";
import type { ShellData } from "@/components/layout/types";

function persistCollapsed(collapsed: boolean) {
  document.cookie = `af-sidebar=${collapsed ? "1" : "0"}; Path=/; Max-Age=31536000; SameSite=Lax`;
}

export function AppShell({
  username,
  projects,
  requirements,
  counts,
  initialCollapsed,
  children,
}: ShellData & { children: ReactNode }) {
  const router = useRouter();
  const pathname = usePathname();
  const [collapsed, setCollapsed] = useState(initialCollapsed);
  const [palette, setPalette] = useState(false);
  const [mobile, setMobile] = useState(false);
  const [guide, setGuide] = useState(false);
  const [signingOut, setSigningOut] = useState(false);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setPalette((open) => !open);
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);

  useEffect(() => {
    if (pathname !== "/" || projects.length === 0) {
      return;
    }
    const params = new URLSearchParams(window.location.search);
    if (params.get("compose") !== "1") {
      return;
    }
    window.dispatchEvent(new Event("af:new-requirement"));
    params.delete("compose");
    const next = params.toString();
    window.history.replaceState(null, "", next ? `/?${next}` : "/");
  }, [pathname, projects.length]);

  const signOut = async () => {
    setSigningOut(true);
    try {
      await fetch("/api/auth/logout", { method: "POST" });
      router.push("/login");
      router.refresh();
    } finally {
      setSigningOut(false);
    }
  };

  const createRequirement = () => {
    if (projects.length === 0) {
      router.push("/");
      return;
    }
    if (pathname === "/") {
      window.dispatchEvent(new Event("af:new-requirement"));
      return;
    }
    router.push("/?compose=1");
  };

  const sidebarProps = {
    username,
    projects,
    counts,
    signingOut,
    onSignOut: () => {
      void signOut();
    },
    onOpenGuide: () => setGuide(true),
  };

  return (
    <div className="af-shell" data-collapsed={collapsed}>
      <aside className="af-sidebar">
        <Sidebar {...sidebarProps} />
      </aside>
      <main className="af-main">
        <TopBar
          title={workspaceTitle(pathname)}
          collapsed={collapsed}
          canCreate={projects.length > 0}
          onToggleNavigation={() => {
            if (window.innerWidth <= 900) {
              setMobile(true);
              return;
            }
            setCollapsed((current) => {
              const next = !current;
              persistCollapsed(next);
              return next;
            });
          }}
          onOpenPalette={() => setPalette(true)}
          onCreateRequirement={createRequirement}
        />
        <div className="af-content">
          {children}
          <footer className="af-footer">
            <span className="flex items-center gap-2">
              <span className="af-dot text-success" />
              Single-admin control plane
            </span>
            <span>
              Agent Factory <span className="font-mono">v0.1.1</span> · Self-hosted
            </span>
          </footer>
        </div>
      </main>
      <CommandPalette
        open={palette}
        onOpenChange={setPalette}
        projects={projects}
        requirements={requirements}
      />
      <Dialog open={mobile} onOpenChange={setMobile}>
        <DialogContent>
          <DialogTitle>Agent Factory</DialogTitle>
          <DialogDescription>Workspace navigation</DialogDescription>
          <Sidebar {...sidebarProps} onNavigate={() => setMobile(false)} />
        </DialogContent>
      </Dialog>
      <Dialog open={guide} onOpenChange={setGuide}>
        <DialogContent>
          <DialogTitle>Tier-1 · GitHub-Only</DialogTitle>
          <DialogDescription>Zero-infrastructure execution lane</DialogDescription>
          <ol className="space-y-4 text-sm leading-6">
            <li>1. Bootstrap the repository in GitHub-Only mode from its project page.</li>
            <li>2. Configure repository secrets and allow Actions to create pull requests.</li>
            <li>3. Review plans and request revisions through GitHub pull request comments.</li>
            <li>4. Run local verification after the final commit is ready.</li>
          </ol>
          <a
            href="https://docs.github.com/en/actions"
            target="_blank"
            rel="noopener noreferrer"
            className="af-external"
          >
            GitHub Actions documentation
            <ArrowUpRight className="size-3" />
            <span className="sr-only"> (opens in a new tab)</span>
          </a>
          <Button type="button" variant="outline" onClick={() => setGuide(false)}>
            Close
          </Button>
        </DialogContent>
      </Dialog>
    </div>
  );
}
