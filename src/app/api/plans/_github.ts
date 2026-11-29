const GITHUB_API_BASE = "https://api.github.com";
const GITHUB_API_VERSION = "2022-11-28";
export const GITHUB_FETCH_TIMEOUT_MS = 10_000;
const PAT_LOGIN_CACHE_TTL_MS = 5 * 60 * 1000;

function getGithubPat(): string | null {
  const pat = process.env.GITHUB_PAT;
  if (!pat || pat.trim() === "") {
    return null;
  }
  return pat.trim();
}

export function buildGithubHeaders(accept: string): Record<string, string> {
  const pat = getGithubPat();
  if (!pat) {
    throw new Error("GITHUB_PAT is not configured");
  }
  return {
    Authorization: `Bearer ${pat}`,
    Accept: accept,
    "X-GitHub-Api-Version": GITHUB_API_VERSION,
    "User-Agent": "agent-factory-orchestrator",
  };
}

export interface GithubFetchResult {
  response: Response;
  timedOut: boolean;
}

/**
 * Performs a bounded GitHub API fetch; always clears the abort timer in `finally`.
 */
export async function fetchGithub(
  pathOrUrl: string,
  init: RequestInit & { accept?: string },
): Promise<GithubFetchResult> {
  const url = pathOrUrl.startsWith("https://")
    ? pathOrUrl
    : `${GITHUB_API_BASE}${pathOrUrl}`;

  const accept = init.accept ?? "application/vnd.github+json";
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), GITHUB_FETCH_TIMEOUT_MS);

  try {
    const response = await fetch(url, {
      ...init,
      headers: {
        ...buildGithubHeaders(accept),
        ...(init.headers ?? {}),
      },
      signal: controller.signal,
      cache: "no-store",
    });
    return { response, timedOut: false };
  } catch (err: unknown) {
    if (err instanceof Error && err.name === "AbortError") {
      return {
        response: new Response(null, { status: 504, statusText: "Gateway Timeout" }),
        timedOut: true,
      };
    }
    throw err;
  } finally {
    clearTimeout(timeoutId);
  }
}

interface GithubUserResponse {
  login?: string;
}

export interface GithubPatLoginResult {
  login: string | null;
  timedOut: boolean;
  upstreamError?: boolean;
}

let patLoginCache: { login: string | null; expiresAt: number } | null = null;

/**
 * Resolves the GitHub login for the configured PAT (used as issue-comment author).
 * Result is cached briefly because the PAT does not change at runtime.
 */
export async function fetchGithubPatLogin(): Promise<GithubPatLoginResult> {
  const now = Date.now();
  if (patLoginCache && patLoginCache.expiresAt > now) {
    return { login: patLoginCache.login, timedOut: false };
  }

  const { response, timedOut } = await fetchGithub("/user", { method: "GET" });
  if (timedOut) {
    return { login: null, timedOut: true };
  }
  if (!response.ok) {
    return { login: null, timedOut: false, upstreamError: true };
  }
  try {
    const data = (await response.json()) as GithubUserResponse;
    const login =
      typeof data.login === "string" && data.login.trim() !== ""
        ? data.login
        : null;
    patLoginCache = { login, expiresAt: now + PAT_LOGIN_CACHE_TTL_MS };
    return { login, timedOut: false };
  } catch {
    return { login: null, timedOut: false, upstreamError: true };
  }
}

/**
 * Target workflow issue_comment handlers require github.actor == github.repository_owner.
 */
export function patLoginTriggersPlanCommentWorkflows(
  patLogin: string,
  repositoryOwner: string,
): boolean {
  return patLogin.toLowerCase() === repositoryOwner.toLowerCase();
}