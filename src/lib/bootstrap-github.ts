const GITHUB_API_BASE = "https://api.github.com";
const GITHUB_API_VERSION = "2026-03-10";

function getGitHubPat(): string {
  const pat = process.env.GITHUB_PAT || process.env.GITHUB_TOKEN;
  if (!pat || pat.trim() === "") {
    throw new Error(
      "GITHUB_PAT (or GITHUB_TOKEN) environment variable is not configured.",
    );
  }
  return pat.trim();
}

function githubHeaders(): Record<string, string> {
  return {
    Authorization: `Bearer ${getGitHubPat()}`,
    Accept: "application/vnd.github+json",
    "X-GitHub-Api-Version": GITHUB_API_VERSION,
    "User-Agent": "agent-factory-orchestrator",
  };
}

export interface GitHubHttpResponse {
  status: number;
  bodyText: string;
  json: unknown;
}

const DEFAULT_TIMEOUT_MS = 12_000;

export async function githubHttpRequest(
  path: string,
  init?: RequestInit,
  timeoutMs: number = DEFAULT_TIMEOUT_MS,
): Promise<GitHubHttpResponse> {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const response = await fetch(`${GITHUB_API_BASE}${path}`, {
      ...init,
      headers: {
        ...githubHeaders(),
        ...(init?.headers ?? {}),
      },
      cache: "no-store",
      signal: controller.signal,
    });
    const bodyText = await response.text().catch(() => "");
    let json: unknown = null;
    if (bodyText.trim()) {
      try {
        json = JSON.parse(bodyText) as unknown;
      } catch {
        json = null;
      }
    }
    return { status: response.status, bodyText, json };
  } finally {
    clearTimeout(timeout);
  }
}

export interface GitHubContentEntry {
  sha?: string;
}