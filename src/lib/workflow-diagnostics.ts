import { githubHttpRequest, type GitHubHttpResponse } from "@/lib/bootstrap-github";

export type WorkflowDiagnostic = {
  failedJob: string | null;
  failedStep: string | null;
  hint: string | null;
  htmlUrl: string | null;
  annotationSnippet: string | null;
};

export const EMPTY_WORKFLOW_DIAGNOSTIC: WorkflowDiagnostic = {
  failedJob: null,
  failedStep: null,
  hint: null,
  htmlUrl: null,
  annotationSnippet: null,
};

const DIAGNOSTICS_TIMEOUT_MS = 10_000;
const LOG_TAIL_MAX_BYTES = 4096;

type GitHubRequestFn = (
  path: string,
  init?: RequestInit,
  timeoutMs?: number,
) => Promise<GitHubHttpResponse>;

interface GitHubJobStep {
  name?: string;
  conclusion?: string | null;
}

interface GitHubJob {
  id: number;
  name: string | null;
  conclusion: string | null;
  html_url: string;
  steps?: GitHubJobStep[];
}

interface GitHubJobsResponse {
  jobs?: GitHubJob[];
}

interface GitHubAnnotation {
  message?: string;
  annotation_level?: string;
}

const cache = new Map<string, { expiresAt: number; value: WorkflowDiagnostic }>();
const CACHE_TTL_MS = 30_000;

function cacheKey(owner: string, repo: string, runId: number): string {
  return `${owner}/${repo}/${runId}`;
}

function isFailureConclusion(conclusion: string | null | undefined): boolean {
  return (
    conclusion === "failure" ||
    conclusion === "timed_out" ||
    conclusion === "cancelled" ||
    conclusion === "startup_failure"
  );
}

export function extractHintFromText(text: string): string | null {
  const normalized = text.toLowerCase();
  if (/secret|not configured/.test(normalized)) {
    return "Check that required GitHub Actions secrets are configured in the target repository.";
  }
  if (/pull[\s-]?requests:\s*write/.test(normalized)) {
    return "Ensure the workflow has pull-requests: write permission (GITHUB_TOKEN or a PAT with repo scope).";
  }
  if (/llmerror|llm\s+route|model\s+unavailable/.test(normalized)) {
    return "LLM route failed; verify API keys, quotas, and model availability in the workflow environment.";
  }
  if (/resource not accessible|permission denied|403/.test(normalized)) {
    return "GitHub denied access; verify the token has actions and contents permissions for this repository.";
  }
  if (/workflow file|invalid workflow|yaml/.test(normalized)) {
    return "The workflow file may be invalid; open the run logs and fix the YAML or reusable workflow reference.";
  }
  return null;
}

export function parseWorkflowJobsPayload(
  payload: unknown,
  annotationText: string | null,
  logTail: string | null,
): WorkflowDiagnostic | null {
  if (!payload || typeof payload !== "object") {
    return null;
  }
  const jobs = (payload as GitHubJobsResponse).jobs;
  if (!Array.isArray(jobs) || jobs.length === 0) {
    return null;
  }

  const failedJob =
    jobs.find((job) => isFailureConclusion(job.conclusion)) ??
    jobs.find((job) => job.steps?.some((step) => isFailureConclusion(step.conclusion)));

  if (!failedJob) {
    return null;
  }

  const failedStep =
    failedJob.steps?.find((step) => isFailureConclusion(step.conclusion))?.name ?? null;

  const combinedText = [annotationText, logTail, failedStep, failedJob.name]
    .filter((part): part is string => Boolean(part && part.trim()))
    .join("\n");

  return {
    failedJob: failedJob.name ?? "unknown",
    failedStep,
    hint: extractHintFromText(combinedText),
    htmlUrl: failedJob.html_url,
    annotationSnippet: annotationText,
  };
}

async function fetchAnnotationSnippet(
  owner: string,
  repo: string,
  jobId: number,
  request: GitHubRequestFn,
): Promise<string | null> {
  const path = `/repos/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}/check-runs/${jobId}/annotations`;
  const response = await request(path, { method: "GET" }, DIAGNOSTICS_TIMEOUT_MS);
  if (response.status !== 200 || !response.json) {
    return null;
  }
  const raw = response.json;
  const annotations = Array.isArray(raw)
    ? (raw as GitHubAnnotation[])
    : null;
  if (!annotations || annotations.length === 0) {
    return null;
  }
  const failureLines = annotations
    .filter((a) => a.annotation_level === "failure" && a.message)
    .map((a) => a.message as string);
  const lines = failureLines.length > 0 ? failureLines : annotations.map((a) => a.message).filter(Boolean);
  const snippet = lines.join(" ").trim();
  return snippet.length > 0 ? snippet.slice(0, 500) : null;
}

async function fetchLogTail(
  owner: string,
  repo: string,
  jobId: number,
  request: GitHubRequestFn,
): Promise<string | null> {
  const path = `/repos/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}/actions/jobs/${jobId}/logs`;
  const response = await request(path, { method: "GET" }, DIAGNOSTICS_TIMEOUT_MS);
  if (response.status !== 200 || !response.bodyText) {
    return null;
  }
  return response.bodyText.slice(-LOG_TAIL_MAX_BYTES);
}

export async function getWorkflowDiagnostics(params: {
  owner: string;
  repo: string;
  runId: number;
  githubRequest?: GitHubRequestFn;
  skipCache?: boolean;
}): Promise<WorkflowDiagnostic> {
  const { owner, repo, runId, skipCache = false } = params;
  const request = params.githubRequest ?? githubHttpRequest;
  const key = cacheKey(owner, repo, runId);

  if (!skipCache) {
    const cached = cache.get(key);
    if (cached && cached.expiresAt > Date.now()) {
      return cached.value;
    }
  }

  const jobsPath = `/repos/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}/actions/runs/${runId}/jobs`;
  let jobsResponse: GitHubHttpResponse;
  try {
    jobsResponse = await request(jobsPath, { method: "GET" }, DIAGNOSTICS_TIMEOUT_MS);
  } catch (err: unknown) {
    const message = err instanceof Error ? err.message : "unknown error";
    console.warn(`workflow diagnostics jobs request failed for run ${runId}: ${message}`);
    return { ...EMPTY_WORKFLOW_DIAGNOSTIC };
  }

  if (jobsResponse.status === 404 || jobsResponse.status >= 500) {
    console.warn(
      `workflow diagnostics jobs API returned ${jobsResponse.status} for run ${runId}`,
    );
    return { ...EMPTY_WORKFLOW_DIAGNOSTIC };
  }

  if (jobsResponse.status !== 200) {
    console.warn(
      `workflow diagnostics unexpected jobs status ${jobsResponse.status} for run ${runId}`,
    );
    return { ...EMPTY_WORKFLOW_DIAGNOSTIC };
  }

  const jobs = (jobsResponse.json as GitHubJobsResponse | null)?.jobs;
  const failedJob = Array.isArray(jobs)
    ? jobs.find((job) => isFailureConclusion(job.conclusion))
    : undefined;

  let annotationText: string | null = null;
  let logTail: string | null = null;
  if (failedJob) {
    try {
      annotationText = await fetchAnnotationSnippet(owner, repo, failedJob.id, request);
    } catch {
      annotationText = null;
    }
    const hintFromAnnotation = annotationText
      ? extractHintFromText(annotationText)
      : null;
    if (!annotationText || hintFromAnnotation === null) {
      try {
        logTail = await fetchLogTail(owner, repo, failedJob.id, request);
      } catch {
        logTail = null;
      }
    }
  }

  const parsed = parseWorkflowJobsPayload(jobsResponse.json, annotationText, logTail);
  const result = parsed ?? { ...EMPTY_WORKFLOW_DIAGNOSTIC };
  cache.set(key, { expiresAt: Date.now() + CACHE_TTL_MS, value: result });
  return result;
}