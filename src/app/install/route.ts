import { getTier1Templates, listTier1TemplatePaths } from "@/lib/bootstrap-templates";
import { generateInstallScript } from "@/lib/generate-install-script";
import {
  getProvider,
  installModelError,
  installRefError,
  listProviderSlugs,
  providerSlugError,
  resolveModelForProvider,
  type ProviderSlug,
} from "@/lib/providers";
import { resolveInstallScriptOrigin } from "@/lib/install-origin";
import { NextRequest, NextResponse } from "next/server";
import { z } from "zod";

const SHELL_CONTENT_TYPE = "text/x-shellscript; charset=utf-8";

function resolveOrigin(request: NextRequest): string {
  return resolveInstallScriptOrigin({
    env: {
      INSTALL_SCRIPT_ORIGIN: process.env.INSTALL_SCRIPT_ORIGIN,
      VERCEL_PROJECT_PRODUCTION_URL: process.env.VERCEL_PROJECT_PRODUCTION_URL,
      VERCEL_URL: process.env.VERCEL_URL,
    },
    forwardedHost: request.headers.get("x-forwarded-host"),
    host: request.headers.get("host"),
    forwardedProto: request.headers.get("x-forwarded-proto"),
  });
}

type TemplateQuery =
  | { ok: true; ref: string; provider: ProviderSlug; model: string; runtime: "python312" | "none" }
  | { ok: false; error: string };

const RUNTIME_VALUES = ["none", "python312"] as const;

function blankToUndefined(value: unknown): unknown {
  if (typeof value !== "string") {
    return value;
  }
  const trimmed = value.trim();
  return trimmed === "" ? undefined : trimmed;
}

const templateQuerySchema = z.object({
  ref: z.preprocess(blankToUndefined, z.string().default("v1")),
  provider: z.preprocess(blankToUndefined, z.string().default("gemini")),
  model: z.preprocess(blankToUndefined, z.string().optional()),
  runtime: z.preprocess(blankToUndefined, z.enum(RUNTIME_VALUES).default("none")),
});

function parseTemplateQuery(request: NextRequest): TemplateQuery {
  const { searchParams } = request.nextUrl;
  const parsed = templateQuerySchema.safeParse({
    ref: searchParams.get("ref") ?? undefined,
    provider: searchParams.get("provider") ?? undefined,
    model: searchParams.get("model") ?? undefined,
    runtime: searchParams.get("runtime") ?? undefined,
  });
  if (!parsed.success) {
    const issue = parsed.error.issues[0];
    if (issue?.path[0] === "runtime") {
      const received = (searchParams.get("runtime") ?? "").trim();
      return {
        ok: false,
        error: `Invalid runtime "${received}". Valid values: none, python312`,
      };
    }
    if (issue?.path[0] === "provider") {
      return {
        ok: false,
        error: providerSlugError((searchParams.get("provider") ?? "").trim())
          ?? `Unknown provider. Valid providers: ${listProviderSlugs().join(", ")}`,
      };
    }
    return { ok: false, error: issue?.message ?? "Invalid query" };
  }

  const refRaw = parsed.data.ref;
  const refError = installRefError(refRaw);
  if (refError) {
    return { ok: false, error: refError };
  }

  const providerRaw = parsed.data.provider;
  const providerError = providerSlugError(providerRaw);
  if (providerError) {
    return { ok: false, error: providerError };
  }
  const provider = getProvider(providerRaw)!.slug;

  const modelParam = parsed.data.model;
  if (modelParam) {
    const modelError = installModelError(modelParam);
    if (modelError) {
      return { ok: false, error: modelError };
    }
  }

  let model: string;
  try {
    model = resolveModelForProvider(provider, modelParam);
  } catch (err) {
    const message = err instanceof Error ? err.message : "Invalid model";
    return { ok: false, error: message };
  }
  const resolvedModelError = installModelError(model);
  if (resolvedModelError) {
    return { ok: false, error: resolvedModelError };
  }

  return { ref: refRaw, provider, model, runtime: parsed.data.runtime, ok: true };
}

export async function GET(request: NextRequest): Promise<NextResponse> {
  const origin = resolveOrigin(request);
  const { searchParams } = request.nextUrl;
  const format = searchParams.get("format");
  const path = searchParams.get("path");

  if (format === "json") {
    const parsed = parseTemplateQuery(request);
    if (!parsed.ok) {
      return NextResponse.json({ error: parsed.error }, { status: 400 });
    }
    const templates = getTier1Templates({
      ref: parsed.ref,
      provider: parsed.provider,
      model: parsed.model,
      runtime: parsed.runtime,
    });
    return NextResponse.json(templates, {
      headers: { "Cache-Control": "public, s-maxage=300" },
    });
  }

  if (path) {
    const relPath = path.replace(/^\/+/, "");
    const allowed = listTier1TemplatePaths();
    if (!allowed.includes(relPath as (typeof allowed)[number])) {
      return NextResponse.json({ error: "Unknown template path" }, { status: 404 });
    }
    const parsed = parseTemplateQuery(request);
    if (!parsed.ok) {
      return NextResponse.json({ error: parsed.error }, { status: 400 });
    }
    const templates = getTier1Templates({
      ref: parsed.ref,
      provider: parsed.provider,
      model: parsed.model,
      runtime: parsed.runtime,
    });
    const content = templates[relPath];
    if (!content) {
      return NextResponse.json({ error: "Template not found" }, { status: 404 });
    }
    return new NextResponse(content, {
      headers: {
        "Content-Type": "text/plain; charset=utf-8",
        "Cache-Control": "public, s-maxage=300",
      },
    });
  }

  const body = generateInstallScript({ origin });
  return new NextResponse(body, {
    headers: {
      "Content-Type": SHELL_CONTENT_TYPE,
      "Cache-Control": "private, no-store",
    },
  });
}
