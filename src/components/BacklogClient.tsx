"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useMemo, useState } from "react";
import { EmptyProjectsOnboarding } from "./EmptyProjectsOnboarding";
import { StatusBadge } from "./StatusBadge";
import type { ProjectOption } from "./NewRequirementModal";
import {
  BACKLOG_PRIORITIES,
  compareBacklogRows,
  type BacklogPriority,
} from "@/lib/backlog-priority";

export interface BacklogListItem {
  id: string;
  projectId: number;
  title: string;
  slug: string;
  promptText: string;
  status: string;
  failureReason: string | null;
  createdAt: string;
  updatedAt: string;
  priority: BacklogPriority | null;
  description: string;
  project: {
    id: number;
    name: string;
    repoOwner: string;
    repoName: string;
  } | null;
}

interface BacklogClientProps {
  initialProjects: ProjectOption[];
  initialItems: BacklogListItem[];
}

export function BacklogClient({ initialProjects, initialItems }: BacklogClientProps) {
  const router = useRouter();
  const [projects] = useState<ProjectOption[]>(initialProjects);
  const [items, setItems] = useState<BacklogListItem[]>(initialItems);
  const [selectedProjectId, setSelectedProjectId] = useState<string>("all");
  const [loading, setLoading] = useState(false);
  const [bannerError, setBannerError] = useState<string | null>(null);
  const [triggeringId, setTriggeringId] = useState<string | null>(null);
  const [triggerNextLoading, setTriggerNextLoading] = useState(false);
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editTitle, setEditTitle] = useState("");
  const [editDescription, setEditDescription] = useState("");
  const [editPriority, setEditPriority] = useState<BacklogPriority | "">("");
  const [savingId, setSavingId] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);

  const [addTitle, setAddTitle] = useState("");
  const [addDescription, setAddDescription] = useState("");
  const [addPriority, setAddPriority] = useState<BacklogPriority | "">("");
  const [addProjectId, setAddProjectId] = useState<string>(
    String(projects[0]?.id ?? ""),
  );
  const [adding, setAdding] = useState(false);

  const fetchBacklog = useCallback(async (projectFilter: string) => {
    setLoading(true);
    setBannerError(null);
    try {
      const qs =
        projectFilter !== "all"
          ? `?projectId=${encodeURIComponent(projectFilter)}`
          : "";
      const res = await fetch(`/api/backlog${qs}`, { cache: "no-store" });
      if (res.status === 401) {
        router.push("/login");
        return;
      }
      if (!res.ok) {
        throw new Error(`Failed to load backlog (${res.status})`);
      }
      const data = (await res.json()) as { items: BacklogListItem[] };
      const sorted = [...data.items].sort(compareBacklogRows);
      setItems(sorted);
    } catch (err: unknown) {
      setBannerError(err instanceof Error ? err.message : "Failed to load backlog");
    } finally {
      setLoading(false);
    }
  }, [router]);

  const handleProjectChange = (value: string) => {
    setSelectedProjectId(value);
    void fetchBacklog(value);
  };

  const sortedForProject = useMemo(() => {
    if (selectedProjectId === "all") {
      return items;
    }
    const pid = Number.parseInt(selectedProjectId, 10);
    return items.filter((i) => i.projectId === pid);
  }, [items, selectedProjectId]);

  const queueCount = sortedForProject.length;
  const hasProjects = projects.length > 0;

  const handleLogout = async () => {
    await fetch("/api/auth/logout", { method: "POST" });
    router.push("/login");
    router.refresh();
  };

  const confirmTrigger = (item: BacklogListItem): boolean => {
    const repo = item.project
      ? `${item.project.repoOwner}/${item.project.repoName}`
      : "unknown project";
    return window.confirm(
      `Trigger planner for "${item.title}" on ${repo}? This will start planning immediately.`,
    );
  };

  const triggerItem = async (id: string, options?: { skipConfirm?: boolean }) => {
    const item = items.find((i) => i.id === id);
    if (!item || (!options?.skipConfirm && !confirmTrigger(item))) {
      return;
    }
    setTriggeringId(id);
    setBannerError(null);
    try {
      const res = await fetch(`/api/backlog/${id}/trigger`, { method: "POST" });
      if (res.status === 401) {
        router.push("/login");
        return;
      }
      const body = (await res.json().catch(() => ({}))) as { error?: string };
      if (!res.ok) {
        throw new Error(body.error || `Trigger failed (${res.status})`);
      }
      setItems((prev) => prev.filter((i) => i.id !== id));
    } catch (err: unknown) {
      setBannerError(err instanceof Error ? err.message : "Trigger failed");
    } finally {
      setTriggeringId(null);
    }
  };

  const handleTriggerNext = async () => {
    if (selectedProjectId === "all") {
      return;
    }
    const first = sortedForProject[0];
    if (!first) {
      setBannerError("No backlog items for this project.");
      return;
    }
    if (!confirmTrigger(first)) {
      return;
    }
    setTriggerNextLoading(true);
    setBannerError(null);
    try {
      await triggerItem(first.id, { skipConfirm: true });
    } finally {
      setTriggerNextLoading(false);
    }
  };

  const handleQuickAdd = async (e: React.FormEvent) => {
    e.preventDefault();
    const projectId = Number.parseInt(addProjectId, 10);
    if (!Number.isFinite(projectId) || !addTitle.trim() || !addDescription.trim()) {
      setBannerError("Project, title, and description are required.");
      return;
    }
    setAdding(true);
    setBannerError(null);
    try {
      const res = await fetch("/api/backlog", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          projectId,
          title: addTitle.trim(),
          description: addDescription.trim(),
          ...(addPriority ? { priority: addPriority } : {}),
        }),
      });
      if (res.status === 401) {
        router.push("/login");
        return;
      }
      const body = (await res.json().catch(() => ({}))) as {
        error?: string;
        item?: BacklogListItem;
      };
      if (!res.ok) {
        throw new Error(body.error || `Create failed (${res.status})`);
      }
      setAddTitle("");
      setAddDescription("");
      setAddPriority("");
      await fetchBacklog(selectedProjectId);
    } catch (err: unknown) {
      setBannerError(err instanceof Error ? err.message : "Failed to add item");
    } finally {
      setAdding(false);
    }
  };

  const startEdit = (item: BacklogListItem) => {
    setEditingId(item.id);
    setEditTitle(item.title);
    setEditDescription(item.description);
    setEditPriority(item.priority ?? "");
  };

  const cancelEdit = () => {
    setEditingId(null);
  };

  const saveEdit = async (id: string) => {
    setSavingId(id);
    setBannerError(null);
    try {
      const res = await fetch(`/api/backlog/${id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          title: editTitle.trim(),
          description: editDescription.trim(),
          priority: editPriority === "" ? null : editPriority,
        }),
      });
      if (res.status === 401) {
        router.push("/login");
        return;
      }
      const body = (await res.json().catch(() => ({}))) as { error?: string };
      if (!res.ok) {
        throw new Error(body.error || `Save failed (${res.status})`);
      }
      setEditingId(null);
      await fetchBacklog(selectedProjectId);
    } catch (err: unknown) {
      setBannerError(err instanceof Error ? err.message : "Save failed");
    } finally {
      setSavingId(null);
    }
  };

  const deleteItem = async (id: string) => {
    const item = items.find((i) => i.id === id);
    if (!item || !window.confirm(`Delete "${item.title}" from the backlog?`)) {
      return;
    }
    setDeletingId(id);
    setBannerError(null);
    try {
      const res = await fetch(`/api/backlog/${id}`, { method: "DELETE" });
      if (res.status === 401) {
        router.push("/login");
        return;
      }
      const body = (await res.json().catch(() => ({}))) as { error?: string };
      if (!res.ok) {
        throw new Error(body.error || `Delete failed (${res.status})`);
      }
      setItems((prev) => prev.filter((i) => i.id !== id));
    } catch (err: unknown) {
      setBannerError(err instanceof Error ? err.message : "Delete failed");
    } finally {
      setDeletingId(null);
    }
  };

  return (
    <div className="min-h-screen bg-slate-50">
      <header className="border-b border-slate-800 bg-slate-950 text-white">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-4 px-4 py-4 sm:px-6">
          <div className="flex items-center gap-3">
            <Link
              href="/"
              className="inline-flex h-8 w-8 items-center justify-center rounded-lg bg-sky-500 font-mono text-sm font-bold text-slate-950"
            >
              AF
            </Link>
            <div>
              <h1 className="text-base font-semibold tracking-tight">Backlog Queue</h1>
              <p className="text-xs text-slate-400">Stage requirements before planning</p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-3">
            <Link
              href="/"
              className="rounded-lg border border-slate-700 px-3 py-1.5 text-sm text-slate-200 hover:bg-slate-800"
            >
              Dashboard
            </Link>

            <select
              value={selectedProjectId}
              onChange={(e) => handleProjectChange(e.target.value)}
              aria-label="Filter by project"
              className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-sm text-slate-100 focus:border-sky-400 focus:outline-none"
            >
              <option value="all">All Projects</option>
              {projects.map((p) => (
                <option key={p.id} value={String(p.id)}>
                  {p.repoOwner}/{p.repoName}
                </option>
              ))}
            </select>

            <span className="rounded-full bg-violet-500/20 px-3 py-1 text-xs font-semibold text-violet-200 ring-1 ring-violet-400/40">
              {queueCount} queued
            </span>

            <button
              type="button"
              disabled={selectedProjectId === "all" || triggerNextLoading || queueCount === 0}
              title={
                selectedProjectId === "all"
                  ? "Select a project to trigger next"
                  : "Trigger the highest-priority backlog item"
              }
              onClick={() => void handleTriggerNext()}
              className="rounded-lg bg-emerald-500 px-3.5 py-1.5 text-sm font-semibold text-slate-950 hover:bg-emerald-400 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {triggerNextLoading ? "Triggering..." : "Trigger Next ▶"}
            </button>

            <button
              type="button"
              onClick={handleLogout}
              className="rounded-lg border border-slate-700 px-3 py-1.5 text-sm text-slate-300 hover:bg-slate-800 hover:text-white"
            >
              Logout
            </button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-7xl space-y-6 px-4 py-6 sm:px-6">
        {bannerError && (
          <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">
            {bannerError}
          </div>
        )}

        {!hasProjects && <EmptyProjectsOnboarding />}

        {hasProjects && selectedProjectId === "all" && (
          <p className="text-sm text-slate-600">
            Select a project to use <strong>Trigger Next</strong>.
          </p>
        )}

        {hasProjects && (
        <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <h2 className="text-sm font-semibold text-slate-900">Quick add</h2>
          <form className="mt-3 grid gap-3 sm:grid-cols-2" onSubmit={(e) => void handleQuickAdd(e)}>
            <label className="block text-xs font-medium text-slate-600 sm:col-span-2">
              Project
              <select
                value={addProjectId}
                onChange={(e) => setAddProjectId(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              >
                {projects.map((p) => (
                  <option key={p.id} value={String(p.id)}>
                    {p.repoOwner}/{p.repoName}
                  </option>
                ))}
              </select>
            </label>
            <label className="block text-xs font-medium text-slate-600">
              Title
              <input
                value={addTitle}
                onChange={(e) => setAddTitle(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                maxLength={160}
                required
              />
            </label>
            <label className="block text-xs font-medium text-slate-600">
              Priority
              <select
                value={addPriority}
                onChange={(e) => setAddPriority(e.target.value as BacklogPriority | "")}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              >
                <option value="">None</option>
                {BACKLOG_PRIORITIES.map((p) => (
                  <option key={p} value={p}>
                    {p}
                  </option>
                ))}
              </select>
            </label>
            <label className="block text-xs font-medium text-slate-600 sm:col-span-2">
              Description
              <textarea
                value={addDescription}
                onChange={(e) => setAddDescription(e.target.value)}
                rows={3}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                required
              />
            </label>
            <button
              type="submit"
              disabled={adding}
              className="rounded-lg bg-sky-500 px-4 py-2 text-sm font-semibold text-white hover:bg-sky-600 disabled:opacity-50 sm:col-span-2 sm:w-fit"
            >
              {adding ? "Adding..." : "Add to backlog"}
            </button>
          </form>
        </section>
        )}

        <section className="rounded-xl border border-slate-200 bg-white shadow-sm">
          <div className="border-b border-slate-200 px-4 py-3">
            <h2 className="text-sm font-semibold text-slate-900">Queue</h2>
          </div>
          {loading ? (
            <p className="px-4 py-6 text-sm text-slate-500">Loading backlog...</p>
          ) : sortedForProject.length === 0 ? (
            <p className="px-4 py-6 text-sm text-slate-500">No backlog items yet.</p>
          ) : (
            <ul className="divide-y divide-slate-100">
              {sortedForProject.map((item) => {
                const isEditing = editingId === item.id;
                const isExpanded = expandedId === item.id || isEditing;
                return (
                  <li key={item.id} className="px-4 py-4">
                    <div className="flex flex-wrap items-start justify-between gap-3">
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-2">
                          {item.priority && (
                            <span className="rounded bg-violet-100 px-1.5 py-0.5 font-mono text-xs text-violet-800">
                              [{item.priority}]
                            </span>
                          )}
                          <StatusBadge status="BACKLOG" />
                          <h3 className="truncate text-sm font-semibold text-slate-900">
                            {isEditing ? (
                              <input
                                value={editTitle}
                                onChange={(e) => setEditTitle(e.target.value)}
                                className="w-full rounded border border-slate-300 px-2 py-1"
                              />
                            ) : (
                              item.title
                            )}
                          </h3>
                        </div>
                        <p className="mt-1 text-xs text-slate-500">
                          {item.project
                            ? `${item.project.repoOwner}/${item.project.repoName}`
                            : "—"}{" "}
                          · <span className="font-mono">{item.slug}</span>
                        </p>
                        {item.failureReason && (
                          <p className="mt-1 text-xs text-rose-600">{item.failureReason}</p>
                        )}
                      </div>
                      <div className="flex flex-wrap gap-2">
                        <button
                          type="button"
                          onClick={() =>
                            setExpandedId(isExpanded && !isEditing ? null : item.id)
                          }
                          className="rounded-lg border border-slate-200 px-2.5 py-1 text-xs text-slate-700 hover:bg-slate-50"
                        >
                          {isExpanded ? "Collapse" : "Expand"}
                        </button>
                        {!isEditing ? (
                          <>
                            <button
                              type="button"
                              onClick={() => startEdit(item)}
                              className="rounded-lg border border-slate-200 px-2.5 py-1 text-xs text-slate-700 hover:bg-slate-50"
                            >
                              Edit
                            </button>
                            <button
                              type="button"
                              disabled={deletingId === item.id}
                              onClick={() => void deleteItem(item.id)}
                              className="rounded-lg border border-rose-200 px-2.5 py-1 text-xs text-rose-700 hover:bg-rose-50 disabled:opacity-50"
                            >
                              Delete
                            </button>
                            <button
                              type="button"
                              disabled={triggeringId === item.id}
                              onClick={() => void triggerItem(item.id)}
                              className="rounded-lg bg-emerald-500 px-2.5 py-1 text-xs font-semibold text-slate-950 hover:bg-emerald-400 disabled:opacity-50"
                            >
                              {triggeringId === item.id ? "..." : "Trigger Plan ▶"}
                            </button>
                          </>
                        ) : (
                          <>
                            <button
                              type="button"
                              disabled={savingId === item.id}
                              onClick={() => void saveEdit(item.id)}
                              className="rounded-lg bg-sky-500 px-2.5 py-1 text-xs font-semibold text-white disabled:opacity-50"
                            >
                              Save
                            </button>
                            <button
                              type="button"
                              onClick={cancelEdit}
                              className="rounded-lg border border-slate-200 px-2.5 py-1 text-xs"
                            >
                              Cancel
                            </button>
                          </>
                        )}
                      </div>
                    </div>
                    {isExpanded && (
                      <div className="mt-3 rounded-lg bg-slate-50 p-3 text-sm text-slate-700">
                        {isEditing ? (
                          <>
                            <label className="block text-xs font-medium text-slate-600">
                              Priority
                              <select
                                value={editPriority}
                                onChange={(e) =>
                                  setEditPriority(e.target.value as BacklogPriority | "")
                                }
                                className="mt-1 w-full max-w-xs rounded border border-slate-300 px-2 py-1 text-sm"
                              >
                                <option value="">None</option>
                                {BACKLOG_PRIORITIES.map((p) => (
                                  <option key={p} value={p}>
                                    {p}
                                  </option>
                                ))}
                              </select>
                            </label>
                            <textarea
                              value={editDescription}
                              onChange={(e) => setEditDescription(e.target.value)}
                              rows={4}
                              className="mt-2 w-full rounded border border-slate-300 px-2 py-1 text-sm"
                            />
                          </>
                        ) : (
                          <p className="whitespace-pre-wrap">{item.description}</p>
                        )}
                      </div>
                    )}
                  </li>
                );
              })}
            </ul>
          )}
        </section>
      </main>
    </div>
  );
}