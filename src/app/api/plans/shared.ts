import { z } from "zod";

export const GITHUB_FETCH_TIMEOUT_MS = 10_000;
export const GITHUB_API_BASE = "https://api.github.com";
export const GITHUB_API_VERSION = "2026-03-10";

const GITHUB_SLUG_REGEX = /^[A-Za-z0-9._-]+$/;

const planTaskTypeSchema = z.enum([
  "ui",
  "api",
  "db",
  "engine",
  "infra",
  "general",
]);

export const planTaskSchema = z.object({
  id: z.string().min(1),
  title: z.string(),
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

export const githubOwnerSchema = z
  .string()
  .trim()
  .min(1)
  .regex(GITHUB_SLUG_REGEX, "Invalid GitHub owner identifier.");

export const githubRepoSchema = z
  .string()
  .trim()
  .min(1)
  .regex(GITHUB_SLUG_REGEX, "Invalid GitHub repository identifier.");

function hasControlCharacters(value: string): boolean {
  for (let i = 0; i < value.length; i += 1) {
    const code = value.charCodeAt(i);
    if (code < 32 || code === 127) {
      return true;
    }
  }
  return false;
}

export function isValidGitRef(ref: string): boolean {
  if (ref.includes("..") || ref.includes("?") || ref.includes("#")) {
    return false;
  }
  return !hasControlCharacters(ref);
}

export function isValidPlanPath(planPath: string): boolean {
  if (planPath.startsWith("/") || planPath.startsWith("\\")) {
    return false;
  }
  const segments = planPath.split(/[/\\]/);
  return !segments.some((segment) => segment === "..");
}

export const gitRefSchema = z
  .string()
  .trim()
  .min(1)
  .refine(isValidGitRef, "Invalid git ref.");

export const planPathSchema = z
  .string()
  .trim()
  .min(1)
  .refine(isValidPlanPath, "Invalid plan path.");

export function deriveCompanionPlanJsonPath(planPath: string): string {
  if (planPath.endsWith(".plan.json")) {
    return planPath;
  }
  if (planPath.endsWith(".md")) {
    return `${planPath.slice(0, -3)}.plan.json`;
  }
  return `${planPath}.plan.json`;
}

export function encodeRepoContentPath(path: string): string {
  return path
    .split("/")
    .map((segment) => encodeURIComponent(segment))
    .join("/");
}

export function getGitHubPat(): string | null {
  const pat = process.env.GITHUB_PAT;
  if (!pat || pat.trim() === "") {
    return null;
  }
  return pat.trim();
}

export function githubRequestHeaders(extra?: Record<string, string>): Record<string, string> {
  const pat = getGitHubPat();
  if (!pat) {
    throw new Error("GITHUB_PAT_MISSING");
  }
  return {
    Authorization: `Bearer ${pat}`,
    Accept: "application/vnd.github+json",
    "X-GitHub-Api-Version": GITHUB_API_VERSION,
    "User-Agent": "agent-factory-orchestrator",
    ...extra,
  };
}

export async function fetchGitHubWithTimeout(
  url: string,
  init: RequestInit,
): Promise<Response> {
  const abortController = new AbortController();
  const timeoutId = setTimeout(() => {
    abortController.abort();
  }, GITHUB_FETCH_TIMEOUT_MS);

  try {
    return await fetch(url, {
      ...init,
      signal: abortController.signal,
      cache: "no-store",
    });
  } finally {
    clearTimeout(timeoutId);
  }
}