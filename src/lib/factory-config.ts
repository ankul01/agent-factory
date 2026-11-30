import { z } from "zod";
import { fetchRepositoryFileText } from "@/lib/github";

export const DEPLOY_MODES = ["cloud", "local"] as const;
export type DeployMode = (typeof DEPLOY_MODES)[number];

const deployModeSchema = z.enum(DEPLOY_MODES);

export function parseDeployModeFromAgentFactoryYaml(yamlText: string): DeployMode {
  const lineMatch =
    /^\s*deploy_mode:\s*["']?(local|cloud)["']?(?:\s+#.*)?\s*$/im.exec(yamlText);
  if (!lineMatch) {
    return "cloud";
  }
  const parsed = deployModeSchema.safeParse(lineMatch[1].toLowerCase());
  return parsed.success ? parsed.data : "cloud";
}

export function mergeRequirementStatusForDeployMode(deployMode: DeployMode): "DEPLOYING" | "READY_FOR_LOCAL" {
  return deployMode === "local" ? "READY_FOR_LOCAL" : "DEPLOYING";
}

export function buildLocalTestCommand(
  branchName: string | null | undefined,
  merged: boolean,
  defaultBranch = "main",
): string {
  const base = defaultBranch.trim() || "main";
  if (merged) {
    return `git pull origin ${base}`;
  }
  const branch = branchName?.trim();
  if (!branch) {
    return "git fetch && git checkout <branch>";
  }
  return `git fetch && git checkout ${branch}`;
}

export type DeployModeResolver = (
  owner: string,
  repo: string,
  defaultBranch: string,
) => Promise<DeployMode>;

const DEPLOY_MODE_CACHE_TTL_MS = 5 * 60 * 1000;

type DeployModeCacheEntry = { mode: DeployMode; expiresAt: number };

const deployModeCache = new Map<string, DeployModeCacheEntry>();

function deployModeCacheKey(owner: string, repo: string): string {
  return `${owner}/${repo}`.toLowerCase();
}

function getCachedDeployMode(owner: string, repo: string, allowStale: boolean): DeployMode | null {
  const entry = deployModeCache.get(deployModeCacheKey(owner, repo));
  if (!entry) {
    return null;
  }
  if (allowStale || entry.expiresAt > Date.now()) {
    return entry.mode;
  }
  return null;
}

function setCachedDeployMode(owner: string, repo: string, mode: DeployMode): void {
  deployModeCache.set(deployModeCacheKey(owner, repo), {
    mode,
    expiresAt: Date.now() + DEPLOY_MODE_CACHE_TTL_MS,
  });
}

/** Test-only: clear deploy_mode resolution cache. */
export function clearDeployModeCacheForTests(): void {
  deployModeCache.clear();
}

async function defaultDeployModeResolver(
  owner: string,
  repo: string,
  defaultBranch: string,
): Promise<DeployMode> {
  const cachedFresh = getCachedDeployMode(owner, repo, false);
  if (cachedFresh) {
    return cachedFresh;
  }

  const yamlText = await fetchRepositoryFileText(owner, repo, ".agent-factory.yml", defaultBranch);
  if (!yamlText) {
    const cachedStale = getCachedDeployMode(owner, repo, true);
    return cachedStale ?? "cloud";
  }
  const mode = parseDeployModeFromAgentFactoryYaml(yamlText);
  setCachedDeployMode(owner, repo, mode);
  return mode;
}

let deployModeResolver: DeployModeResolver = defaultDeployModeResolver;

/** Test-only override for deploy mode resolution (restored when passed `null`). */
export function setDeployModeResolverForTests(resolver: DeployModeResolver | null): void {
  deployModeResolver = resolver ?? defaultDeployModeResolver;
}

export async function resolveDeployMode(
  owner: string,
  repo: string,
  defaultBranch: string,
): Promise<DeployMode> {
  return deployModeResolver(owner, repo, defaultBranch);
}