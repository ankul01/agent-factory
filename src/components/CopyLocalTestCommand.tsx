"use client";

import { useCallback, useState } from "react";

interface CopyLocalTestCommandProps {
  command: string;
}

export function CopyLocalTestCommand({ command }: CopyLocalTestCommandProps) {
  const [copied, setCopied] = useState(false);

  const handleCopy = useCallback(async () => {
    try {
      await navigator.clipboard.writeText(command);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2000);
    } catch {
      setCopied(false);
    }
  }, [command]);

  return (
    <div className="mt-2 rounded-lg border border-border bg-card p-3">
      <div className="flex items-center justify-between gap-2">
        <span className="rounded px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide bg-success-soft text-success">
          Test locally
        </span>
        <button
          type="button"
          onClick={handleCopy}
          className="rounded border border-border bg-card px-2 py-0.5 text-[11px] font-medium text-foreground hover:bg-muted"
        >
          {copied ? "Copied" : "Copy"}
        </button>
      </div>
      <code className="mt-2 block overflow-x-auto font-mono text-xs text-foreground">{command}</code>
    </div>
  );
}

interface DeployModeBadgeProps {
  deployMode: "cloud" | "local";
}

export function DeployModeBadge({ deployMode }: DeployModeBadgeProps) {
  if (deployMode !== "local") {
    return null;
  }
  return (
    <span className="inline-flex items-center rounded-full bg-success-soft px-2 py-0.5 text-[11px] font-semibold text-success ring-1 ring-inset ring-border">
      Local
    </span>
  );
}