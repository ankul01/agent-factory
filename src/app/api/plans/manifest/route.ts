import { NextResponse } from "next/server";
import { z } from "zod";
import { requireAdminSession } from "@/lib/auth";
import {
  deriveCompanionPlanJsonPath,
  encodeRepoContentPath,
  fetchGitHubWithTimeout,
  GITHUB_API_BASE,
  getGitHubPat,
  githubRequestHeaders,
  githubOwnerSchema,
  githubRepoSchema,
  gitRefSchema,
  planManifestSchema,
  planPathSchema,
} from "../shared";

const manifestQuerySchema = z.object({
  owner: githubOwnerSchema,
  repo: githubRepoSchema,
  planPath: planPathSchema,
  ref: gitRefSchema,
});

export async function GET(request: Request) {
  const session = await requireAdminSession();
  if (!session) {
    return NextResponse.json({ error: "Unauthorized" }, { status: 401 });
  }

  if (!getGitHubPat()) {
    return NextResponse.json(
      { error: "GitHub integration is not configured." },
      { status: 500 },
    );
  }

  const url = new URL(request.url);
  const parsed = manifestQuerySchema.safeParse({
    owner: url.searchParams.get("owner") ?? "",
    repo: url.searchParams.get("repo") ?? "",
    planPath: url.searchParams.get("planPath") ?? "",
    ref: url.searchParams.get("ref") ?? "",
  });

  if (!parsed.success) {
    return NextResponse.json(
      { error: "Invalid query parameters." },
      { status: 400 },
    );
  }

  const { owner, repo, planPath, ref } = parsed.data;
  const companionPath = deriveCompanionPlanJsonPath(planPath);
  const encodedPath = encodeRepoContentPath(companionPath);
  const githubUrl = `${GITHUB_API_BASE}/repos/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}/contents/${encodedPath}?ref=${encodeURIComponent(ref)}`;

  try {
    const response = await fetchGitHubWithTimeout(githubUrl, {
      method: "GET",
      headers: githubRequestHeaders({
        Accept: "application/vnd.github.raw+json",
      }),
    });

    if (response.status === 404) {
      return NextResponse.json({ manifest: null, available: false });
    }

    if (!response.ok) {
      return NextResponse.json(
        { error: "Unable to load the plan manifest from GitHub." },
        { status: 502 },
      );
    }

    const rawText = await response.text();
    let json: unknown;
    try {
      json = JSON.parse(rawText) as unknown;
    } catch {
      return NextResponse.json(
        { error: "The plan manifest file is not valid JSON." },
        { status: 422 },
      );
    }

    const manifestResult = planManifestSchema.safeParse(json);
    if (!manifestResult.success) {
      return NextResponse.json(
        { error: "The plan manifest does not match the expected schema." },
        { status: 422 },
      );
    }

    return NextResponse.json({
      manifest: manifestResult.data,
      available: true,
    });
  } catch (err: unknown) {
    if (err instanceof Error && err.message === "GITHUB_PAT_MISSING") {
      return NextResponse.json(
        { error: "GitHub integration is not configured." },
        { status: 500 },
      );
    }
    if (err instanceof Error && err.name === "AbortError") {
      return NextResponse.json(
        { error: "GitHub request timed out." },
        { status: 504 },
      );
    }
    return NextResponse.json(
      { error: "Unable to load the plan manifest from GitHub." },
      { status: 502 },
    );
  }
}