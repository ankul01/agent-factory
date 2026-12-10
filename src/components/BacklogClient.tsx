"use client";

import { useRouter } from "next/navigation";
import { useCallback, useMemo, useState } from "react";
import { toast } from "sonner";
import { PageHeading } from "./console/presentation";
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
  const [priorityFilter, setPriorityFilter] = useState<string>("all");
  const [search, setSearch] = useState("");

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
    const pid =
      selectedProjectId === "all" ? null : Number.parseInt(selectedProjectId, 10);
    const query = search.trim().toLowerCase();
    return items.filter((item) => {
      if (pid !== null && item.projectId !== pid) return false;
      if (priorityFilter !== "all" && item.priority !== priorityFilter) return false;
      if (!query) return true;
      return `${item.title} ${item.description}`.toLowerCase().includes(query);
    });
  }, [items, selectedProjectId, priorityFilter, search]);

  const queueCount = sortedForProject.length;
  const hasProjects = projects.length > 0;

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
      toast.success("Plan triggered");
    } catch (err: unknown) {
      const message = err instanceof Error ? err.message : "Trigger failed";
      setBannerError(message);
      toast.error(message);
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
    <div className="space-y-6">
      <PageHeading
        eyebrow="Queue"
        title="Backlog Queue"
        description="BACKLOG items stay queued until Trigger Plan runs. They are not marked FAILED before that."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <select
              value={selectedProjectId}
              onChange={(e) => handleProjectChange(e.target.value)}
              aria-label="Filter by project"
              className="h-8 rounded-lg border border-border bg-card px-2 text-sm"
            >
              <option value="all">All Projects</option>
              {projects.map((p) => (
                <option key={p.id} value={String(p.id)}>
                  {p.repoOwner}/{p.repoName}
                </option>
              ))}
            </select>
            <select
              value={priorityFilter}
              onChange={(e) => setPriorityFilter(e.target.value)}
              aria-label="Filter by priority"
              className="h-8 rounded-lg border border-border bg-card px-2 text-sm"
            >
              <option value="all">All priorities</option>
              {BACKLOG_PRIORITIES.map((priority) => (
                <option key={priority} value={priority}>
                  {priority}
                </option>
              ))}
            </select>
            <input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              aria-label="Search backlog"
              placeholder="Search"
              className="h-8 rounded-lg border border-border bg-card px-2 text-sm"
            />
            <span className="text-xs text-muted-foreground">{queueCount} queued</span>
            <button
              type="button"
              disabled={selectedProjectId === "all" || triggerNextLoading || queueCount === 0}
              title={
                selectedProjectId === "all"
                  ? "Select a project to trigger next"
                  : "Trigger the highest-priority backlog item"
              }
              onClick={() => void handleTriggerNext()}
              className="h-8 rounded-lg bg-primary px-3 text-sm font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-50"
            >
              {triggerNextLoading ? "Triggering..." : "Trigger Next"}
            </button>
          </div>
        }
      />
      {bannerError && (
        <div role="alert" className="af-security-banner">
          {bannerError}
        </div>
      )}

        {!hasProjects && <EmptyProjectsOnboarding />}

        {hasProjects && selectedProjectId === "all" && (
          <p className="text-sm text-muted-foreground">
            Select a project to use <strong>Trigger Next</strong>.
          </p>
        )}

        {hasProjects && (
        <section className="rounded-xl border border-border bg-card p-4 shadow-sm">
          <h2 className="text-sm font-semibold text-foreground">Quick add</h2>
          <form className="mt-3 grid gap-3 sm:grid-cols-2" onSubmit={(e) => void handleQuickAdd(e)}>
            <label className="block text-xs font-medium text-muted-foreground sm:col-span-2">
              Project
              <select
                value={addProjectId}
                onChange={(e) => setAddProjectId(e.target.value)}
                className="mt-1 w-full rounded-lg border border-border px-3 py-2 text-sm"
              >
                {projects.map((p) => (
                  <option key={p.id} value={String(p.id)}>
                    {p.repoOwner}/{p.repoName}
                  </option>
                ))}
              </select>
            </label>
            <label className="block text-xs font-medium text-muted-foreground">
              Title
              <input
                value={addTitle}
                onChange={(e) => setAddTitle(e.target.value)}
                className="mt-1 w-full rounded-lg border border-border px-3 py-2 text-sm"
                maxLength={160}
                required
              />
            </label>
            <label className="block text-xs font-medium text-muted-foreground">
              Priority
              <select
                value={addPriority}
                onChange={(e) => setAddPriority(e.target.value as BacklogPriority | "")}
                className="mt-1 w-full rounded-lg border border-border px-3 py-2 text-sm"
              >
                <option value="">None</option>
                {BACKLOG_PRIORITIES.map((p) => (
                  <option key={p} value={p}>
                    {p}
                  </option>
                ))}
              </select>
            </label>
            <label className="block text-xs font-medium text-muted-foreground sm:col-span-2">
              Description
              <textarea
                value={addDescription}
                onChange={(e) => setAddDescription(e.target.value)}
                rows={3}
                className="mt-1 w-full rounded-lg border border-border px-3 py-2 text-sm"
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

        <section className="rounded-xl border border-border bg-card shadow-sm">
          <div className="border-b border-border px-4 py-3">
            <h2 className="text-sm font-semibold text-foreground">Queue</h2>
          </div>
          {loading ? (
            <p className="px-4 py-6 text-sm text-muted-foreground">Loading backlog...</p>
          ) : sortedForProject.length === 0 ? (
            <p className="px-4 py-6 text-sm text-muted-foreground">No backlog items yet.</p>
          ) : (
            <ul className="divide-y divide-border">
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
                          <span title="BACKLOG stays queued until Trigger Plan. It is not marked FAILED before that.">
                            <StatusBadge status="BACKLOG" />
                          </span>
                          <h3 className="truncate text-sm font-semibold text-foreground">
                            {isEditing ? (
                              <input
                                value={editTitle}
                                onChange={(e) => setEditTitle(e.target.value)}
                                className="w-full rounded border border-border px-2 py-1"
                              />
                            ) : (
                              item.title
                            )}
                          </h3>
                        </div>
                        <p className="mt-1 text-xs text-muted-foreground">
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
                          className="rounded-lg border border-border px-2.5 py-1 text-xs text-foreground hover:bg-muted"
                        >
                          {isExpanded ? "Collapse" : "Expand"}
                        </button>
                        {!isEditing ? (
                          <>
                            <button
                              type="button"
                              onClick={() => startEdit(item)}
                              className="rounded-lg border border-border px-2.5 py-1 text-xs text-foreground hover:bg-muted"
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
                              className="rounded-lg bg-primary px-2.5 py-1 text-xs font-semibold text-primary-foreground hover:bg-primary/90 disabled:opacity-50"
                            >
                              {triggeringId === item.id ? "Triggering..." : "Trigger Plan →"}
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
                              className="rounded-lg border border-border px-2.5 py-1 text-xs"
                            >
                              Cancel
                            </button>
                          </>
                        )}
                      </div>
                    </div>
                    {isExpanded && (
                      <div className="mt-3 rounded-lg bg-muted p-3 text-sm text-foreground">
                        {isEditing ? (
                          <>
                            <label className="block text-xs font-medium text-muted-foreground">
                              Priority
                              <select
                                value={editPriority}
                                onChange={(e) =>
                                  setEditPriority(e.target.value as BacklogPriority | "")
                                }
                                className="mt-1 w-full max-w-xs rounded border border-border px-2 py-1 text-sm"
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
                              className="mt-2 w-full rounded border border-border px-2 py-1 text-sm"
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
    </div>
  );
}