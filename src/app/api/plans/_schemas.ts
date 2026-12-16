import { z } from "zod";
import type { ZodIssue } from "zod";

const RF_REQUIREMENT_RE = /^RF-\d+$/;
const KNOWN_TOP_LEVEL_KEYS = new Set([
  "plan_id",
  "slug",
  "requirement",
  "tasks",
  "waves",
  "requirement_ref",
]);

export const GITHUB_IDENTIFIER_REGEX = /^[A-Za-z0-9._-]+$/;

const githubOwnerSchema = z
  .string()
  .min(1)
  .regex(GITHUB_IDENTIFIER_REGEX, "Invalid owner");

const githubRepoSchema = z
  .string()
  .min(1)
  .regex(GITHUB_IDENTIFIER_REGEX, "Invalid repo");

const refSchema = z
  .string()
  .min(1)
  .refine(
    (ref) =>
      !/[\u0000-\u001f\u007f]/.test(ref) &&
      !ref.includes("?") &&
      !ref.includes("#") &&
      !ref.includes(".."),
    { message: "Invalid ref" },
  );

const planPathSchema = z
  .string()
  .min(1)
  .refine(
    (planPath) => !/[\u0000-\u001f\u007f]/.test(planPath),
    { message: "planPath contains invalid characters" },
  )
  .refine(
    (planPath) => {
      const normalized = planPath.replace(/\\/g, "/");
      if (normalized.startsWith("/") || normalized.startsWith("~")) {
        return false;
      }
      if (/^[A-Za-z]:/.test(normalized)) {
        return false;
      }
      const segments = normalized.split("/");
      return !segments.some((segment) => segment === "..");
    },
    { message: "Invalid planPath" },
  );

export const manifestQuerySchema = z.object({
  owner: githubOwnerSchema,
  repo: githubRepoSchema,
  planPath: planPathSchema,
  ref: refSchema,
});

export const planTaskTypeSchema = z.enum([
  "ui",
  "api",
  "db",
  "engine",
  "infra",
  "general",
]);

export const planTaskSchema = z.object({
  id: z.string().min(1),
  title: z.string().min(1),
  type: planTaskTypeSchema,
  description: z.string(),
  depends_on: z.array(z.string()),
  owned_paths: z.array(z.string()),
  skills: z.array(z.string()),
  acceptance_criteria: z.array(z.string()),
});

export const planManifestSchema = z.object({
  plan_id: z.string().min(1),
  slug: z.string().min(1),
  requirement: z.string().min(1),
  tasks: z.array(planTaskSchema),
});

export type PlanManifest = z.infer<typeof planManifestSchema>;

export const planActionSchema = z
  .object({
    owner: githubOwnerSchema,
    repo: githubRepoSchema,
    prNumber: z.number().int().positive(),
    action: z.enum(["revise", "fix", "approve-merge"]),
    feedback: z.string().optional(),
  })
  .superRefine((data, ctx) => {
    if (data.action === "revise" || data.action === "fix") {
      const trimmed = data.feedback?.trim() ?? "";
      if (trimmed.length === 0) {
        ctx.addIssue({
          code: z.ZodIssueCode.custom,
          message: "feedback is required for revise and fix actions",
          path: ["feedback"],
        });
        return;
      }
      if (trimmed.length > 4000) {
        ctx.addIssue({
          code: z.ZodIssueCode.custom,
          message: "feedback must be at most 4000 characters",
          path: ["feedback"],
        });
      }
    }
  });

/**
 * Maps a plan markdown or manifest path to its companion `.plan.json` path.
 */
function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function taskIdOrIndex(task: Record<string, unknown>, index: number): string {
  const rawId = task.id;
  if (typeof rawId === "string" && rawId.trim() !== "") {
    return rawId.trim();
  }
  return String(index);
}

function normalizeTaskEntries(
  tasks: Record<string, unknown>[],
  warnings: string[],
): Record<string, unknown>[] {
  const normalized: Record<string, unknown>[] = [];
  for (let index = 0; index < tasks.length; index += 1) {
    let task = { ...tasks[index] };
    if ("protected_paths" in task) {
      const taskId = taskIdOrIndex(task, index);
      warnings.push(`task '${taskId}' protected_paths ignored`);
      const rest = { ...task };
      delete rest.protected_paths;
      task = rest;
    }
    const owned = task.owned_paths;
    if (owned === undefined || !Array.isArray(owned)) {
      const taskId = taskIdOrIndex(task, index);
      warnings.push(`task '${taskId}' owned_paths missing; left empty`);
      task = { ...task, owned_paths: [] };
    }
    normalized.push(task);
  }
  return normalized;
}

function flattenWavesToTasks(
  waves: unknown[],
  warnings: string[],
): Record<string, unknown>[] {
  if (!Array.isArray(waves) || waves.length === 0) {
    throw new Error("waves: value is empty or not a list");
  }

  const flattened: Record<string, unknown>[] = [];
  let previousWaveIds: string[] = [];
  let flattenedFromWaves = false;

  for (let waveIndex = 0; waveIndex < waves.length; waveIndex += 1) {
    const wave = waves[waveIndex];
    if (!isRecord(wave)) {
      throw new Error(`waves[${waveIndex}]: tasks is missing or empty`);
    }
    const waveTasks = wave.tasks;
    if (!Array.isArray(waveTasks) || waveTasks.length === 0) {
      throw new Error(`waves[${waveIndex}]: tasks is missing or empty`);
    }

    const currentWaveIds: string[] = [];
    for (let taskIndex = 0; taskIndex < waveTasks.length; taskIndex += 1) {
      const task = waveTasks[taskIndex];
      if (!isRecord(task)) {
        throw new Error(
          `waves[${waveIndex}].tasks: element ${taskIndex} is not an object`,
        );
      }
      const taskCopy: Record<string, unknown> = { ...task };
      const rawTaskId = taskCopy.id;
      if (typeof rawTaskId !== "string" || !rawTaskId.trim()) {
        throw new Error(
          `tasks[${flattened.length}]: missing id, title, or description`,
        );
      }
      const taskId = rawTaskId.trim();
      currentWaveIds.push(taskId);

      if (waveIndex > 0) {
        const dependsOn = taskCopy.depends_on;
        let dependsOnList: string[];
        if (dependsOn === undefined) {
          dependsOnList = [];
        } else if (Array.isArray(dependsOn)) {
          dependsOnList = dependsOn.map((d) => String(d));
        } else {
          dependsOnList = [];
        }
        for (const prevId of previousWaveIds) {
          if (!dependsOnList.includes(prevId)) {
            dependsOnList.push(prevId);
            warnings.push(`added dependencies: ${taskId}->${prevId}`);
          }
        }
        taskCopy.depends_on = dependsOnList;
      }

      const title = taskCopy.title;
      const description = taskCopy.description;
      if (typeof title !== "string" || !title.trim()) {
        throw new Error(
          `tasks[${flattened.length}]: missing id, title, or description`,
        );
      }
      if (typeof description !== "string" || !description.trim()) {
        throw new Error(
          `tasks[${flattened.length}]: missing id, title, or description`,
        );
      }
      flattened.push(taskCopy);
    }

    previousWaveIds = currentWaveIds;
    flattenedFromWaves = true;
  }

  if (flattenedFromWaves) {
    warnings.push("flattened legacy waves into tasks");
  }
  return flattened;
}

function fillTaskSchemaDefaults(
  tasks: Record<string, unknown>[],
): Record<string, unknown>[] {
  return tasks.map((task) => ({
    ...task,
    type: task.type ?? "general",
    depends_on: Array.isArray(task.depends_on) ? task.depends_on : [],
    owned_paths: Array.isArray(task.owned_paths) ? task.owned_paths : [],
    skills: Array.isArray(task.skills) ? task.skills : [],
    acceptance_criteria: Array.isArray(task.acceptance_criteria)
      ? task.acceptance_criteria
      : [],
  }));
}

/**
 * Read-time legacy plan manifest normalizer (mirrors `normalize_legacy_plan_manifest`).
 */
export function normalizePlanManifestPayload(
  raw: unknown,
  requirementOverride = "",
): { value: Record<string, unknown>; warnings: string[] } {
  if (!isRecord(raw)) {
    throw new Error("tasks: normalized task list is empty");
  }

  const warnings: string[] = [];
  const data = { ...raw };
  const droppedKeys: string[] = [];

  const rawWaves = data.waves;
  const rawTasks = data.tasks;

  if (rawWaves !== undefined) {
    if (!Array.isArray(rawWaves) || rawWaves.length === 0) {
      throw new Error("waves: value is empty or not a list");
    }
  }

  let normalizedTasks: Record<string, unknown>[] | null = null;

  if (rawTasks !== undefined) {
    if (!Array.isArray(rawTasks)) {
      throw new Error("tasks: value is not a list");
    }
    if (rawTasks.length > 0) {
      for (let index = 0; index < rawTasks.length; index += 1) {
        if (!isRecord(rawTasks[index])) {
          throw new Error(`tasks: element ${index} is not an object`);
        }
      }
      normalizedTasks = rawTasks.map((t) => ({ ...(t as Record<string, unknown>) }));
      if (rawWaves !== undefined) {
        droppedKeys.push("waves");
      }
    }
  }

  if (normalizedTasks === null) {
    if (rawWaves !== undefined) {
      normalizedTasks = flattenWavesToTasks(rawWaves as unknown[], warnings);
    } else {
      normalizedTasks = [];
    }
  }

  for (let index = 0; index < normalizedTasks.length; index += 1) {
    const task = normalizedTasks[index];
    const id = task.id;
    if (typeof id !== "string" || !id.trim()) {
      throw new Error(`tasks[${index}]: missing id, title, or description`);
    }
    const title = task.title;
    const description = task.description;
    if (typeof title !== "string" || !title.trim()) {
      throw new Error(`tasks[${index}]: missing id, title, or description`);
    }
    if (typeof description !== "string" || !description.trim()) {
      throw new Error(`tasks[${index}]: missing id, title, or description`);
    }
  }

  if (normalizedTasks.length === 0) {
    throw new Error("tasks: normalized task list is empty");
  }

  normalizedTasks = normalizeTaskEntries(normalizedTasks, warnings);

  let requirement = "";
  const rawRequirement = data.requirement;
  if (typeof rawRequirement !== "string" || !rawRequirement.trim()) {
    const requirementRef = data.requirement_ref;
    if (
      typeof requirementRef === "string" &&
      RF_REQUIREMENT_RE.test(requirementRef)
    ) {
      requirement = requirementRef;
    }
  } else {
    requirement = rawRequirement.trim();
  }

  const override = requirementOverride.trim();
  const candidate = requirement.trim();
  if (RF_REQUIREMENT_RE.test(candidate)) {
    if (override && !RF_REQUIREMENT_RE.test(override)) {
      warnings.push(`requirement '${candidate}' replaced from frontmatter`);
      requirement = override;
    } else {
      warnings.push(
        `requirement '${candidate}' kept; no frontmatter or body text`,
      );
      requirement = candidate;
    }
  } else if (candidate) {
    requirement = candidate;
  } else if (override) {
    requirement = override;
  }

  for (const key of Object.keys(data)) {
    if (!KNOWN_TOP_LEVEL_KEYS.has(key)) {
      droppedKeys.push(key);
    }
  }

  if (droppedKeys.length > 0) {
    droppedKeys.sort();
    warnings.push(`dropped top-level keys: ${droppedKeys.join(", ")}`);
  }

  const result: Record<string, unknown> = {
    plan_id: data.plan_id,
    slug: data.slug,
    requirement,
    tasks: fillTaskSchemaDefaults(normalizedTasks),
  };

  return { value: result, warnings };
}

/** Stem of a plan markdown or `.plan.json` path (no directory logic). */
export function planIdFromPlanPath(planPath: string): string {
  const normalized = planPath.replace(/\\/g, "/");
  const slash = normalized.lastIndexOf("/");
  const basename = slash >= 0 ? normalized.slice(slash + 1) : normalized;
  if (basename.endsWith(".md")) {
    return basename.slice(0, -3);
  }
  if (basename.endsWith(".plan.json")) {
    return basename.slice(0, -".plan.json".length);
  }
  return basename;
}

/** Strip optional `YYYYMMDD-HHMMSS-` prefix and cap at 40 characters. */
export function slugFromPlanId(planId: string): string {
  const match = /^\d{8}-\d{6}-(.+)$/.exec(planId);
  const raw = match ? match[1] : planId;
  return raw.slice(0, 40);
}

export function scrubZodIssues(
  issues: ZodIssue[],
): Array<{ loc: string; msg: string }> {
  return issues.map((issue) => ({
    loc: issue.path.length > 0 ? issue.path.map(String).join(".") : "root",
    msg: issue.message,
  }));
}

export function scrubNormalizerErrorMessage(message: string): {
  loc: string;
  msg: string;
} {
  const colon = message.indexOf(":");
  if (colon === -1) {
    return { loc: "root", msg: message };
  }
  return {
    loc: message.slice(0, colon).trim(),
    msg: message.slice(colon + 1).trim(),
  };
}

export function companionPlanJsonPath(planPath: string): string {
  const normalized = planPath.replace(/\\/g, "/");
  if (normalized.endsWith(".plan.json")) {
    return normalized;
  }
  if (normalized.endsWith(".md")) {
    return `${normalized.slice(0, -3)}.plan.json`;
  }
  return `${normalized}.plan.json`;
}