import { z } from "zod";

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