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
    <div className="mt-2 rounded-lg border border-teal-200 bg-teal-50/80 p-2">
      <div className="flex items-center justify-between gap-2">
        <span className="text-[10px] font-semibold uppercase tracking-wide text-teal-800">
          Test locally
        </span>
        <button
          type="button"
          onClick={handleCopy}
          className="rounded border border-teal-300 bg-white px-2 py-0.5 text-[11px] font-medium text-teal-900 hover:bg-teal-100"
        >
          {copied ? "Copied" : "Copy"}
        </button>
      </div>
      <code className="mt-1 block overflow-x-auto font-mono text-xs text-teal-950">{command}</code>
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
    <span className="inline-flex items-center rounded-full bg-teal-100 px-2 py-0.5 text-[11px] font-semibold text-teal-900 ring-1 ring-inset ring-teal-300">
      Local
    </span>
  );
}