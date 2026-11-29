const GITHUB_API_BASE = "https://api.github.com";
const GITHUB_API_VERSION = "2022-11-28";
export const GITHUB_FETCH_TIMEOUT_MS = 10_000;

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