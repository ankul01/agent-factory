import { z } from "zod";
import { fetchRepositoryFileText } from "@/lib/github";

export const DEPLOY_MODES = ["cloud", "local"] as const;
export type DeployMode = (typeof DEPLOY_MODES)[number];

const deployModeSchema = z.enum(DEPLOY_MODES);

export function parseDeployModeFromAgentFactoryYaml(yamlText: string): DeployMode {
  const lineMatch = /^\s*deploy_mode:\s*["']?(local|cloud)["']?\s*$/im.exec(yamlText);
  if (!lineMatch) {
    return "cloud";
  }
  const parsed = deployModeSchema.safeParse(lineMatch[1].toLowerCase());
  return parsed.success ? parsed.data : "cloud";
}

export function mergeRequirementStatusForDeployMode(deployMode: DeployMode): "DEPLOYING" | "READY_FOR_LOCAL" {
  return deployMode === "local" ? "READY_FOR_LOCAL" : "DEPLOYING";
}

export function buildLocalTestCommand(branchName: string | null | undefined, merged: boolean): string {
  if (merged) {
    return "git pull origin main";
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

async function defaultDeployModeResolver(
  owner: string,
  repo: string,
  defaultBranch: string,
): Promise<DeployMode> {
  const yamlText = await fetchRepositoryFileText(owner, repo, ".agent-factory.yml", defaultBranch);
  if (!yamlText) {
    return "cloud";
  }
  return parseDeployModeFromAgentFactoryYaml(yamlText);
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