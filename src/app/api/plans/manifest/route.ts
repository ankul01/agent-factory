import { NextResponse } from "next/server";
import { requireAdminSession } from "@/lib/auth";
import { fetchGithub } from "../_github";
import {
  companionPlanJsonPath,
  manifestQuerySchema,
  planManifestSchema,
} from "../_schemas";

export async function GET(request: Request) {
  const session = await requireAdminSession();
  if (!session) {
    return NextResponse.json({ error: "Unauthorized" }, { status: 401 });
  }

  const pat = process.env.GITHUB_PAT;
  if (!pat || pat.trim() === "") {
    return NextResponse.json(
      { error: "GitHub credentials are not configured" },
      { status: 500 },
    );
  }

  const url = new URL(request.url);
  const parsedQuery = manifestQuerySchema.safeParse({
    owner: url.searchParams.get("owner") ?? "",
    repo: url.searchParams.get("repo") ?? "",
    planPath: url.searchParams.get("planPath") ?? "",
    ref: url.searchParams.get("ref") ?? "",
  });

  if (!parsedQuery.success) {
    return NextResponse.json(
      { error: "Invalid query parameters", details: parsedQuery.error.flatten() },
      { status: 400 },
    );
  }

  const { owner, repo, planPath, ref } = parsedQuery.data;
  const manifestPath = companionPlanJsonPath(planPath);
  const encodedPath = manifestPath
    .split("/")
    .map((segment) => encodeURIComponent(segment))
    .join("/");

  try {
    const { response, timedOut } = await fetchGithub(
      `/repos/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}/contents/${encodedPath}?ref=${encodeURIComponent(ref)}`,
      { method: "GET", accept: "application/vnd.github.raw+json" },
    );

    if (timedOut) {
      return NextResponse.json(
        { error: "GitHub request timed out" },
        { status: 504 },
      );
    }

    if (response.status === 404) {
      return NextResponse.json({ manifest: null, available: false });
    }

    if (!response.ok) {
      return NextResponse.json(
        { error: "Failed to fetch plan manifest from GitHub" },
        { status: 502 },
      );
    }

    const rawText = await response.text();
    let json: unknown;
    try {
      json = JSON.parse(rawText) as unknown;
    } catch {
      return NextResponse.json(
        { error: "Plan manifest is not valid JSON" },
        { status: 422 },
      );
    }

    const validated = planManifestSchema.safeParse(json);
    if (!validated.success) {
      return NextResponse.json(
        {
          error: "Plan manifest failed validation",
          details: validated.error.flatten(),
        },
        { status: 422 },
      );
    }

    return NextResponse.json({
      manifest: validated.data,
      available: true,
    });
  } catch {
    return NextResponse.json(
      { error: "Failed to fetch plan manifest from GitHub" },
      { status: 502 },
    );
  }
}