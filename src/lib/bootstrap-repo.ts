import {
  type BootstrapPreset,
  getBootstrapTemplates,
} from "@/lib/bootstrap-templates";
import {
  type GitHubHttpResponse,
  githubHttpRequest,
} from "@/lib/bootstrap-github";

const BOOTSTRAP_BRANCH = "main";
const BOOTSTRAP_COMMIT_MESSAGE =
  "chore: bootstrap Agent Factory workflows and config";
const SEED_CONFIG_PATH = ".agent-factory.yml";

export interface BootstrapFileFailure {
  path: string;
  error: string;
}

export interface WorkflowPermissionsStatus {
  status: "enabled" | "failed";
  warning?: string;
}

export interface BootstrapOkResult {
  status: "ok";
  created: string[];
  skipped: string[];
  failed: BootstrapFileFailure[];
  branch: typeof BOOTSTRAP_BRANCH;
  commitSha?: string;
  workflowPermissions?: WorkflowPermissionsStatus;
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
  getRef: (
    owner: string,
    repo: string,
    ref: string,
  ) => Promise<GitHubHttpResponse>;
  getCommit: (
    owner: string,
    repo: string,
    sha: string,
  ) => Promise<GitHubHttpResponse>;
  getTree: (
    owner: string,
    repo: string,
    treeSha: string,
  ) => Promise<GitHubHttpResponse>;
  createTree: (
    owner: string,
    repo: string,
    body: Record<string, unknown>,
  ) => Promise<GitHubHttpResponse>;
  createCommit: (
    owner: string,
    repo: string,
    body: Record<string, unknown>,
  ) => Promise<GitHubHttpResponse>;
  updateRef: (
    owner: string,
    repo: string,
    ref: string,
    body: Record<string, unknown>,
  ) => Promise<GitHubHttpResponse>;
  setWorkflowPermissions: (
    owner: string,
    repo: string,
    body: {
      default_workflow_permissions: "write" | "read";
      can_approve_pull_request_reviews: boolean;
    },
  ) => Promise<GitHubHttpResponse>;
};

function repoPath(owner: string, repo: string): string {
  return `/repos/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}`;
}

export const defaultGitHubClient: GitHubClient = {
  getRepository(owner, repo) {
    return githubHttpRequest(`${repoPath(owner, repo)}`, { method: "GET" });
  },
  getContent(owner, repo, path, ref) {
    return githubHttpRequest(
      `${repoPath(owner, repo)}/contents/${encodePath(path)}?ref=${encodeURIComponent(ref)}`,
      { method: "GET" },
    );
  },
  putContent(owner, repo, path, body) {
    return githubHttpRequest(
      `${repoPath(owner, repo)}/contents/${encodePath(path)}`,
      {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      },
    );
  },
  getRef(owner, repo, ref) {
    return githubHttpRequest(
      `${repoPath(owner, repo)}/git/ref/heads/${encodeURIComponent(ref)}`,
      { method: "GET" },
    );
  },
  getCommit(owner, repo, sha) {
    return githubHttpRequest(
      `${repoPath(owner, repo)}/git/commits/${encodeURIComponent(sha)}`,
      { method: "GET" },
    );
  },
  getTree(owner, repo, treeSha) {
    return githubHttpRequest(
      `${repoPath(owner, repo)}/git/trees/${encodeURIComponent(treeSha)}?recursive=1`,
      { method: "GET" },
    );
  },
  createTree(owner, repo, body) {
    return githubHttpRequest(`${repoPath(owner, repo)}/git/trees`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
  },
  createCommit(owner, repo, body) {
    return githubHttpRequest(`${repoPath(owner, repo)}/git/commits`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
  },
  updateRef(owner, repo, ref, body) {
    return githubHttpRequest(
      `${repoPath(owner, repo)}/git/refs/heads/${encodeURIComponent(ref)}`,
      {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      },
    );
  },
  setWorkflowPermissions(owner, repo, body) {
    return githubHttpRequest(
      `${repoPath(owner, repo)}/actions/permissions/workflow`,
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

function isWorkflowPath(path: string): boolean {
  return path.startsWith(".github/workflows/");
}

function isEmptyRepositoryRef(res: GitHubHttpResponse): boolean {
  if (res.status === 404) {
    return true;
  }
  if (res.status === 409) {
    const msg = messageFromResponse(res).toLowerCase();
    return msg.includes("empty") || msg.includes("git repository is empty");
  }
  return false;
}

function parseRefSha(res: GitHubHttpResponse): string | null {
  const json = res.json as { object?: { sha?: string } } | null;
  const sha = json?.object?.sha;
  return typeof sha === "string" && sha.length > 0 ? sha : null;
}

function parseCommitTreeSha(res: GitHubHttpResponse): string | null {
  const json = res.json as { tree?: { sha?: string } } | null;
  const sha = json?.tree?.sha;
  return typeof sha === "string" && sha.length > 0 ? sha : null;
}

function parseTreeSha(res: GitHubHttpResponse): string | null {
  const json = res.json as { sha?: string } | null;
  return typeof json?.sha === "string" && json.sha.length > 0 ? json.sha : null;
}

function parseCommitSha(res: GitHubHttpResponse): string | null {
  const json = res.json as { sha?: string } | null;
  return typeof json?.sha === "string" && json.sha.length > 0 ? json.sha : null;
}

function parsePutCommitSha(res: GitHubHttpResponse): string | null {
  const json = res.json as { commit?: { sha?: string } } | null;
  const sha = json?.commit?.sha;
  return typeof sha === "string" && sha.length > 0 ? sha : null;
}

function existingBlobPaths(treeRes: GitHubHttpResponse): Set<string> {
  const paths = new Set<string>();
  if (treeRes.status !== 200) {
    return paths;
  }
  const json = treeRes.json as {
    tree?: Array<{ path?: string; type?: string }>;
  } | null;
  for (const entry of json?.tree ?? []) {
    if (entry.type === "blob" && typeof entry.path === "string") {
      paths.add(entry.path);
    }
  }
  return paths;
}

function isWorkflowPermissionError(
  res: GitHubHttpResponse,
  workflowPathsInWrite: boolean,
): boolean {
  if (res.status !== 403) {
    return false;
  }
  if (workflowPathsInWrite) {
    return true;
  }
  const msg = messageFromResponse(res).toLowerCase();
  return msg.includes("workflow") || msg.includes("workflows");
}

const WORKFLOW_PERMISSION_MESSAGE = "Missing permission: workflows: write";

function permissionAbort(
  res: GitHubHttpResponse,
  workflowPathsInWrite: boolean,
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
  return {
    httpStatus: 403,
    status: "error",
    message: isWorkflowPermissionError(res, workflowPathsInWrite)
      ? WORKFLOW_PERMISSION_MESSAGE
      : "GitHub rejected the request due to insufficient permissions.",
    details,
  };
}

function treeItemsForPaths(
  templates: Record<string, string>,
  paths: string[],
): Array<Record<string, string>> {
  return paths.map((path) => ({
    path,
    mode: "100644",
    type: "blob",
    content: templates[path] ?? "",
  }));
}

function partitionPaths(
  allPaths: string[],
  existing: Set<string>,
  overwrite: boolean,
): { toWrite: string[]; skipped: string[] } {
  const toWrite: string[] = [];
  const skipped: string[] = [];
  for (const path of allPaths) {
    if (existing.has(path) && !overwrite) {
      skipped.push(path);
    } else {
      toWrite.push(path);
    }
  }
  return { toWrite, skipped };
}

async function enableWorkflowPermissions(
  client: GitHubClient,
  owner: string,
  repo: string,
): Promise<WorkflowPermissionsStatus> {
  try {
    const res = await client.setWorkflowPermissions(owner, repo, {
      default_workflow_permissions: "write",
      can_approve_pull_request_reviews: true,
    });
    if (res.status >= 200 && res.status < 300) {
      return { status: "enabled" };
    }
    if (res.status === 403) {
      return {
        status: "failed",
        warning:
          "Missing permission: administration: write — enable 'Allow GitHub Actions to create and approve pull requests' manually in repo Settings > Actions > General.",
      };
    }
    return {
      status: "failed",
      warning: `Could not enable Actions PR permissions automatically (HTTP ${res.status}).`,
    };
  } catch {
    return {
      status: "failed",
      warning: "Could not enable Actions PR permissions automatically (HTTP error).",
    };
  }
}

export async function isProjectBootstrapped(
  owner: string,
  repo: string,
  branch: string,
  client: GitHubClient = defaultGitHubClient,
): Promise<boolean> {
  try {
    const res = await client.getContent(owner, repo, SEED_CONFIG_PATH, branch);
    return res.status === 200;
  } catch {
    return false;
  }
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
  if (repoRes.status === 401) {
    return permissionAbort(repoRes, false);
  }
  if (repoRes.status === 403) {
    return permissionAbort(repoRes, false);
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

  const refRes = await client.getRef(owner, repo, BOOTSTRAP_BRANCH);

  if (refRes.status === 401) {
    return permissionAbort(refRes, false);
  }
  if (refRes.status === 403) {
    return permissionAbort(refRes, false);
  }

  if (isEmptyRepositoryRef(refRes)) {
    return bootstrapEmptyRepository(client, owner, repo, templates, paths);
  }

  if (refRes.status !== 200) {
    return {
      httpStatus: 502,
      status: "error",
      message: `Unable to read ${BOOTSTRAP_BRANCH} ref for ${owner}/${repo}.`,
      details: messageFromResponse(refRes),
    };
  }

  const headCommitSha = parseRefSha(refRes);
  if (!headCommitSha) {
    return {
      httpStatus: 502,
      status: "error",
      message: "GitHub did not return a commit SHA for the default branch.",
    };
  }

  const commitRes = await client.getCommit(owner, repo, headCommitSha);
  if (commitRes.status === 401) {
    return permissionAbort(commitRes, false);
  }
  if (commitRes.status === 403) {
    return permissionAbort(commitRes, false);
  }
  if (commitRes.status !== 200) {
    return {
      httpStatus: 502,
      status: "error",
      message: "Unable to read HEAD commit for bootstrap.",
      details: messageFromResponse(commitRes),
    };
  }

  const baseTreeSha = parseCommitTreeSha(commitRes);
  if (!baseTreeSha) {
    return {
      httpStatus: 502,
      status: "error",
      message: "GitHub did not return a tree SHA for HEAD commit.",
    };
  }

  const treeRes = await client.getTree(owner, repo, baseTreeSha);
  if (treeRes.status === 401) {
    return permissionAbort(treeRes, false);
  }
  if (treeRes.status === 403) {
    return permissionAbort(treeRes, false);
  }
  if (treeRes.status !== 200) {
    return {
      httpStatus: 502,
      status: "error",
      message: "Unable to list repository tree for bootstrap.",
      details: messageFromResponse(treeRes),
    };
  }

  const treeData = treeRes.json as { truncated?: boolean } | undefined;
  if (treeData?.truncated === true) {
    return {
      httpStatus: 502,
      status: "error",
      message: "Repository tree was truncated by GitHub; aborting to avoid overwriting existing files.",
    };
  }

  const existing = existingBlobPaths(treeRes);
  const { toWrite, skipped } = partitionPaths(paths, existing, overwrite);

  if (toWrite.length === 0) {
    const workflowPermissions = await enableWorkflowPermissions(client, owner, repo);
    return {
      status: "ok",
      created: [],
      skipped,
      failed: [],
      branch: BOOTSTRAP_BRANCH,
      workflowPermissions,
    };
  }

  const workflowInWrite = toWrite.some(isWorkflowPath);

  const treeBody = {
    base_tree: baseTreeSha,
    tree: treeItemsForPaths(templates, toWrite),
  };
  const newTreeRes = await client.createTree(owner, repo, treeBody);
  if (newTreeRes.status === 401) {
    return permissionAbort(newTreeRes, workflowInWrite);
  }
  if (newTreeRes.status === 403) {
    return permissionAbort(newTreeRes, workflowInWrite);
  }
  if (newTreeRes.status < 200 || newTreeRes.status >= 300) {
    return {
      httpStatus: 502,
      status: "error",
      message: "Failed to create Git tree for bootstrap commit.",
      details: messageFromResponse(newTreeRes),
    };
  }
  const newTreeSha = parseTreeSha(newTreeRes);
  if (!newTreeSha) {
    return {
      httpStatus: 502,
      status: "error",
      message: "GitHub did not return a tree SHA for bootstrap commit.",
    };
  }

  const newCommitRes = await client.createCommit(owner, repo, {
    message: BOOTSTRAP_COMMIT_MESSAGE,
    tree: newTreeSha,
    parents: [headCommitSha],
  });
  if (newCommitRes.status === 401) {
    return permissionAbort(newCommitRes, workflowInWrite);
  }
  if (newCommitRes.status === 403) {
    return permissionAbort(newCommitRes, workflowInWrite);
  }
  if (newCommitRes.status < 200 || newCommitRes.status >= 300) {
    return {
      httpStatus: 502,
      status: "error",
      message: "Failed to create bootstrap commit.",
      details: messageFromResponse(newCommitRes),
    };
  }
  const newCommitSha = parseCommitSha(newCommitRes);
  if (!newCommitSha) {
    return {
      httpStatus: 502,
      status: "error",
      message: "GitHub did not return a commit SHA for bootstrap.",
    };
  }

  const refUpdateRes = await client.updateRef(owner, repo, BOOTSTRAP_BRANCH, {
    sha: newCommitSha,
  });
  if (refUpdateRes.status === 401) {
    return permissionAbort(refUpdateRes, workflowInWrite);
  }
  if (refUpdateRes.status === 403) {
    return permissionAbort(refUpdateRes, workflowInWrite);
  }
  if (refUpdateRes.status < 200 || refUpdateRes.status >= 300) {
    return {
      httpStatus: 502,
      status: "error",
      message: "Failed to update branch ref after bootstrap commit.",
      details: messageFromResponse(refUpdateRes),
    };
  }

  const workflowPermissions = await enableWorkflowPermissions(client, owner, repo);

  return {
    status: "ok",
    created: toWrite,
    skipped,
    failed: [],
    branch: BOOTSTRAP_BRANCH,
    commitSha: newCommitSha,
    workflowPermissions,
  };
}

async function bootstrapEmptyRepository(
  client: GitHubClient,
  owner: string,
  repo: string,
  templates: Record<string, string>,
  paths: string[],
): Promise<BootstrapOkResult | BootstrapAbortError> {
  const seedContent = templates[SEED_CONFIG_PATH];
  if (!seedContent) {
    return {
      httpStatus: 500,
      status: "error",
      message: "Bootstrap templates are missing required .agent-factory.yml.",
    };
  }

  const putRes = await client.putContent(owner, repo, SEED_CONFIG_PATH, {
    message: "chore: seed Agent Factory config",
    content: Buffer.from(seedContent, "utf8").toString("base64"),
    branch: BOOTSTRAP_BRANCH,
  });

  if (putRes.status === 401) {
    return permissionAbort(putRes, false);
  }
  if (putRes.status === 403) {
    return permissionAbort(putRes, false);
  }
  if (putRes.status < 200 || putRes.status >= 300) {
    return {
      httpStatus: 502,
      status: "error",
      message: "Failed to seed empty repository with .agent-factory.yml.",
      details: messageFromResponse(putRes),
    };
  }

  const seedCommitSha = parsePutCommitSha(putRes);
  const seedRefRes = await client.getRef(owner, repo, BOOTSTRAP_BRANCH);
  if (seedRefRes.status === 401 || seedRefRes.status === 403) {
    return permissionAbort(seedRefRes, false);
  }
  const parentSha = parseRefSha(seedRefRes) ?? seedCommitSha;
  if (!parentSha) {
    return {
      httpStatus: 502,
      status: "error",
      message: "Unable to resolve seeded branch tip for bootstrap commit.",
    };
  }

  const parentCommitRes = await client.getCommit(owner, repo, parentSha);
  if (parentCommitRes.status === 401 || parentCommitRes.status === 403) {
    return permissionAbort(parentCommitRes, false);
  }
  const parentTreeSha = parseCommitTreeSha(parentCommitRes);

  const workflowInWrite = paths.some(isWorkflowPath);

  const treeRes = await client.createTree(owner, repo, {
    ...(parentTreeSha ? { base_tree: parentTreeSha } : {}),
    tree: treeItemsForPaths(templates, paths),
  });
  if (treeRes.status === 401) {
    return permissionAbort(treeRes, workflowInWrite);
  }
  if (treeRes.status === 403) {
    return permissionAbort(treeRes, workflowInWrite);
  }
  if (treeRes.status < 200 || treeRes.status >= 300) {
    return {
      httpStatus: 502,
      status: "error",
      message: "Failed to create Git tree for bootstrap commit.",
      details: messageFromResponse(treeRes),
    };
  }
  const newTreeSha = parseTreeSha(treeRes);
  if (!newTreeSha) {
    return {
      httpStatus: 502,
      status: "error",
      message: "GitHub did not return a tree SHA for bootstrap commit.",
    };
  }

  const commitRes = await client.createCommit(owner, repo, {
    message: BOOTSTRAP_COMMIT_MESSAGE,
    tree: newTreeSha,
    parents: [parentSha],
  });
  if (commitRes.status === 401) {
    return permissionAbort(commitRes, workflowInWrite);
  }
  if (commitRes.status === 403) {
    return permissionAbort(commitRes, workflowInWrite);
  }
  if (commitRes.status < 200 || commitRes.status >= 300) {
    return {
      httpStatus: 502,
      status: "error",
      message: "Failed to create bootstrap commit.",
      details: messageFromResponse(commitRes),
    };
  }
  const newCommitSha = parseCommitSha(commitRes);
  if (!newCommitSha) {
    return {
      httpStatus: 502,
      status: "error",
      message: "GitHub did not return a commit SHA for bootstrap.",
    };
  }

  const refUpdateRes = await client.updateRef(owner, repo, BOOTSTRAP_BRANCH, {
    sha: newCommitSha,
    force: false,
  });

  if (refUpdateRes.status === 401) {
    return permissionAbort(refUpdateRes, workflowInWrite);
  }
  if (refUpdateRes.status === 403) {
    return permissionAbort(refUpdateRes, workflowInWrite);
  }
  if (refUpdateRes.status < 200 || refUpdateRes.status >= 300) {
    return {
      httpStatus: 502,
      status: "error",
      message: "Failed to update branch ref after bootstrap commit.",
      details: messageFromResponse(refUpdateRes),
    };
  }

  const workflowPermissions = await enableWorkflowPermissions(client, owner, repo);

  return {
    status: "ok",
    created: paths,
    skipped: [],
    failed: [],
    branch: BOOTSTRAP_BRANCH,
    commitSha: newCommitSha,
    workflowPermissions,
  };
}