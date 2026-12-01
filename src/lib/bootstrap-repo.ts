import {
  type BootstrapPreset,
  getBootstrapTemplates,
} from "@/lib/bootstrap-templates";
import {
  type GitHubContentEntry,
  type GitHubHttpResponse,
  githubHttpRequest,
} from "@/lib/bootstrap-github";

const BOOTSTRAP_BRANCH = "main";

export interface BootstrapFileFailure {
  path: string;
  error: string;
}

export interface BootstrapOkResult {
  status: "ok";
  created: string[];
  skipped: string[];
  failed: BootstrapFileFailure[];
  branch: typeof BOOTSTRAP_BRANCH;
}

export interface BootstrapAbortError {
  httpStatus: number;
  status: "error";
  message: string;
  details?: string;
}

export type GitHubClient = {
  getRepository: (owner: string, repo: string) => Promise<GitHubHttpResponse>;
  getContent: (
    owner: string,
    repo: string,
    path: string,
    ref: string,
  ) => Promise<GitHubHttpResponse>;
  putContent: (
    owner: string,
    repo: string,
    path: string,
    body: Record<string, unknown>,
  ) => Promise<GitHubHttpResponse>;
};

export const defaultGitHubClient: GitHubClient = {
  getRepository(owner, repo) {
    return githubHttpRequest(
      `/repos/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}`,
      { method: "GET" },
    );
  },
  getContent(owner, repo, path, ref) {
    return githubHttpRequest(
      `/repos/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}/contents/${encodePath(path)}?ref=${encodeURIComponent(ref)}`,
      { method: "GET" },
    );
  },
  putContent(owner, repo, path, body) {
    return githubHttpRequest(
      `/repos/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}/contents/${encodePath(path)}`,
      {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      },
    );
  },
};

function encodePath(path: string): string {
  return path
    .split("/")
    .map((segment) => encodeURIComponent(segment))
    .join("/");
}

function messageFromResponse(res: GitHubHttpResponse): string {
  const json = res.json as { message?: string } | null;
  return (json?.message ?? res.bodyText).slice(0, 400);
}

function isMissingContentResponse(res: GitHubHttpResponse): boolean {
  if (res.status === 404) {
    return true;
  }
  if (res.status === 409) {
    const msg = messageFromResponse(res).toLowerCase();
    return msg.includes("empty") || msg.includes("git repository is empty");
  }
  return false;
}

function parseContentSha(res: GitHubHttpResponse): string | null {
  const json = res.json as GitHubContentEntry | null;
  return typeof json?.sha === "string" && json.sha.length > 0 ? json.sha : null;
}

function isWorkflowPath(path: string): boolean {
  return path.startsWith(".github/workflows/");
}

function isWorkflowPermissionError(
  res: GitHubHttpResponse,
  contentPath?: string,
): boolean {
  if (res.status !== 403) {
    return false;
  }
  if (contentPath && isWorkflowPath(contentPath)) {
    return true;
  }
  const msg = messageFromResponse(res).toLowerCase();
  return msg.includes("workflow") || msg.includes("workflows");
}

export async function bootstrapRepositoryFiles(options: {
  owner: string;
  repo: string;
  preset: BootstrapPreset;
  overwrite: boolean;
  client?: GitHubClient;
}): Promise<BootstrapOkResult | BootstrapAbortError> {
  const client = options.client ?? defaultGitHubClient;
  const { owner, repo, preset, overwrite } = options;

  const repoRes = await client.getRepository(owner, repo);
  if (repoRes.status === 404) {
    return {
      httpStatus: 404,
      status: "error",
      message: `GitHub repository ${owner}/${repo} was not found.`,
      details: messageFromResponse(repoRes),
    };
  }
  if (repoRes.status === 401 || repoRes.status === 403) {
    return permissionAbort(repoRes);
  }
  if (repoRes.status !== 200) {
    return {
      httpStatus: 502,
      status: "error",
      message: `Unable to access GitHub repository ${owner}/${repo}.`,
      details: messageFromResponse(repoRes),
    };
  }

  const templates = getBootstrapTemplates(preset);
  const paths = Object.keys(templates).sort((a, b) => a.localeCompare(b));

  const created: string[] = [];
  const skipped: string[] = [];
  const failed: BootstrapFileFailure[] = [];

  for (const path of paths) {
    const content = templates[path];
    const getRes = await client.getContent(owner, repo, path, BOOTSTRAP_BRANCH);

    if (getRes.status === 401) {
      return permissionAbort(getRes, path);
    }
    if (getRes.status === 403) {
      return permissionAbort(getRes, path);
    }

    const exists = getRes.status === 200;
    const missing = isMissingContentResponse(getRes);

    if (!exists && !missing) {
      failed.push({ path, error: messageFromResponse(getRes) });
      continue;
    }

    if (exists && !overwrite) {
      skipped.push(path);
      continue;
    }

    const sha = exists ? parseContentSha(getRes) : undefined;
    if (exists && overwrite && !sha) {
      failed.push({ path, error: "Existing file found but SHA was missing from GitHub response." });
      continue;
    }

    const putBody: Record<string, unknown> = {
      message: "Add via Agent Factory bootstrap",
      content: Buffer.from(content, "utf8").toString("base64"),
      branch: BOOTSTRAP_BRANCH,
      ...(sha ? { sha } : {}),
    };

    const putRes = await client.putContent(owner, repo, path, putBody);

    if (putRes.status === 401 || putRes.status === 403) {
      return permissionAbort(putRes, path);
    }

    if (putRes.status === 409) {
      skipped.push(path);
      continue;
    }

    if (putRes.status >= 200 && putRes.status < 300) {
      created.push(path);
      continue;
    }

    failed.push({ path, error: messageFromResponse(putRes) });
  }

  return {
    status: "ok",
    created,
    skipped,
    failed,
    branch: BOOTSTRAP_BRANCH,
  };
}

function permissionAbort(
  res: GitHubHttpResponse,
  contentPath?: string,
): BootstrapAbortError {
  const details = messageFromResponse(res);
  if (res.status === 401) {
    return {
      httpStatus: 401,
      status: "error",
      message:
        "GitHub rejected the request because the token is invalid or expired.",
      details,
    };
  }
  const workflowHint =
    "Your GitHub token does not have the `workflows: write` permission. Please update the token scopes in the project settings.";
  return {
    httpStatus: 403,
    status: "error",
    message: isWorkflowPermissionError(res, contentPath)
      ? workflowHint
      : "GitHub rejected the request due to insufficient permissions.",
    details,
  };
}