import { getTier1Templates, listTier1TemplatePaths } from "@/lib/bootstrap-templates";
import { generateInstallScript } from "@/lib/generate-install-script";
import {
  getProvider,
  installModelError,
  installRefError,
  providerSlugError,
  resolveModelForProvider,
  type ProviderSlug,
} from "@/lib/providers";
import { resolveInstallScriptOrigin } from "@/lib/install-origin";
import { NextRequest, NextResponse } from "next/server";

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

function parseTemplateQuery(request: NextRequest): TemplateQuery {
  const { searchParams } = request.nextUrl;
  const refRaw = (searchParams.get("ref") ?? "v1").trim() || "v1";
  const refError = installRefError(refRaw);
  if (refError) {
    return { ok: false, error: refError };
  }

  const providerRaw = (searchParams.get("provider") ?? "gemini").trim() || "gemini";
  const providerError = providerSlugError(providerRaw);
  if (providerError) {
    return { ok: false, error: providerError };
  }
  const provider = getProvider(providerRaw)!.slug;

  const modelParam = searchParams.get("model");
  if (modelParam !== null && modelParam.trim() !== "") {
    const modelError = installModelError(modelParam);
    if (modelError) {
      return { ok: false, error: modelError };
    }
  }

  let model: string;
  try {
    model = resolveModelForProvider(provider, modelParam ?? undefined);
  } catch (err) {
    const message = err instanceof Error ? err.message : "Invalid model";
    return { ok: false, error: message };
  }
  const resolvedModelError = installModelError(model);
  if (resolvedModelError) {
    return { ok: false, error: resolvedModelError };
  }

  const runtimeRaw = (searchParams.get("runtime") ?? "none").trim();
  const runtime = runtimeRaw === "python312" ? "python312" : "none";
  return { ref: refRaw, provider, model, runtime, ok: true };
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
    const relPath = decodeURIComponent(path).replace(/^\/+/, "");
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
      "Cache-Control": "public, s-maxage=300",
    },
  });
}
