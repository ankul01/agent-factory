"use client";

import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

export function EmptyProjectsOnboarding() {
  const router = useRouter();
  const [name, setName] = useState("");
  const [repoOwner, setRepoOwner] = useState("");
  const [repoName, setRepoName] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      const payload = {
        name: name.trim(),
        repoOwner: repoOwner.trim(),
        repoName: repoName.trim(),
      };
      const res = await fetch("/api/projects", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (res.status === 201) {
        const data = (await res.json()) as { project: { id: number } };
        router.push(`/projects/${data.project.id}`);
        return;
      }
      if (res.status === 401) {
        router.push("/login");
        return;
      }
      if (res.status === 409) {
        setError("Project repository already exists");
        return;
      }
      const body = (await res.json()) as { error?: unknown };
      const message =
        typeof body.error === "string"
          ? body.error
          : `Could not add project (${res.status})`;
      setError(message);
    } catch {
      setError("Could not add project (network)");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <section className="rounded-xl border border-border bg-card p-6 shadow-sm">
      <h2 className="text-lg font-semibold text-foreground">No projects yet</h2>
      <p className="mt-2 text-sm text-muted-foreground">
        This factory does not auto-register a GitHub repository. Add your target repo
        below, then open the project page and use <strong>Bootstrap Repo</strong> to
        seed workflows and config in that repository.
      </p>
      <form className="mt-4 grid gap-3 sm:max-w-md" onSubmit={(e) => void handleSubmit(e)}>
        <label className="block text-xs font-medium text-muted-foreground">
          Display name
          <input
            value={name}
            onChange={(e) => setName(e.target.value)}
            className="mt-1 w-full rounded-lg border border-border px-3 py-2 text-sm"
            required
            maxLength={120}
          />
        </label>
        <label className="block text-xs font-medium text-muted-foreground">
          GitHub owner
          <input
            value={repoOwner}
            onChange={(e) => setRepoOwner(e.target.value)}
            className="mt-1 w-full rounded-lg border border-border px-3 py-2 text-sm"
            required
            maxLength={100}
          />
        </label>
        <label className="block text-xs font-medium text-muted-foreground">
          Repository name
          <input
            value={repoName}
            onChange={(e) => setRepoName(e.target.value)}
            className="mt-1 w-full rounded-lg border border-border px-3 py-2 text-sm"
            required
            maxLength={100}
          />
        </label>
        {error && <p className="text-sm text-rose-700">{error}</p>}
        <button
          type="submit"
          disabled={submitting}
          className="rounded-lg bg-primary px-4 py-2 text-sm font-semibold text-primary-foreground hover:bg-primary/90 disabled:opacity-50 sm:w-fit"
        >
          {submitting ? "Adding..." : "Add / Bootstrap Project"}
        </button>
      </form>
    </section>
  );
}