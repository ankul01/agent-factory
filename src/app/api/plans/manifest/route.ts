import { NextResponse } from "next/server";
import { requireAuthSession } from "@/lib/auth";
import { fetchGithub as defaultFetchGithub } from "../_github";
import {
  companionPlanJsonPath,
  manifestQuerySchema,
  normalizePlanManifestPayload,
  planIdFromPlanPath,
  planManifestSchema,
  scrubNormalizerErrorMessage,
  scrubZodIssues,
  slugFromPlanId,
} from "../_schemas";
import {
  resolveFetchGithub,
  resolveRequireAuthSession,
} from "@/lib/plan-manifest-route-deps";

export async function GET(request: Request) {
  const session = await resolveRequireAuthSession(requireAuthSession);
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

  const fetchGithub = resolveFetchGithub(defaultFetchGithub);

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

    let normalized: Record<string, unknown>;
    try {
      const normalizedResult = normalizePlanManifestPayload(json, "");
      normalized = normalizedResult.value;
      for (const warning of normalizedResult.warnings) {
        console.warn(warning);
      }
    } catch (err: unknown) {
      const message = err instanceof Error ? err.message : "Invalid plan manifest";
      return NextResponse.json(
        {
          error: "Plan manifest failed validation",
          details: [scrubNormalizerErrorMessage(message)],
        },
        { status: 422 },
      );
    }

    const pathPlanId = planIdFromPlanPath(planPath);
    const jsonPlanId = normalized.plan_id;
    if (typeof jsonPlanId !== "string" || !jsonPlanId.trim()) {
      normalized.plan_id = pathPlanId;
    }
    const jsonSlug = normalized.slug;
    const effectivePlanId =
      typeof normalized.plan_id === "string" ? normalized.plan_id : pathPlanId;
    if (typeof jsonSlug !== "string" || !jsonSlug.trim()) {
      normalized.slug = slugFromPlanId(effectivePlanId);
    }

    const validated = planManifestSchema.safeParse(normalized);
    if (!validated.success) {
      return NextResponse.json(
        {
          error: "Plan manifest failed validation",
          details: scrubZodIssues(validated.error.issues),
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