/** Trusted origin resolution for served `install.sh` (blocks hostile Host headers). */

const CANONICAL_PRODUCTION_HOST = "agent-factory-weld.vercel.app";

export interface InstallOriginEnv {
  INSTALL_SCRIPT_ORIGIN?: string;
  VERCEL_PROJECT_PRODUCTION_URL?: string;
  VERCEL_URL?: string;
}

export interface InstallOriginInput {
  env?: InstallOriginEnv;
  forwardedHost?: string | null;
  host?: string | null;
  forwardedProto?: string | null;
}

function stripTrailingSlashes(value: string): string {
  return value.replace(/\/+$/, "");
}

/** Hostname only, lowercased, without port. */
export function normalizeInstallHostname(host: string): string {
  const trimmed = host.trim().toLowerCase();
  if (!trimmed) {
    return "";
  }
  if (trimmed.startsWith("[")) {
    const end = trimmed.indexOf("]");
    if (end !== -1) {
      return trimmed.slice(1, end);
    }
  }
  const withoutPort = trimmed.replace(/:\d+$/, "");
  return withoutPort;
}

function addTrustedHostname(set: Set<string>, raw: string | undefined): void {
  const host = normalizeInstallHostname(raw ?? "");
  if (host) {
    set.add(host);
  }
}

export function buildTrustedInstallHostnames(env: InstallOriginEnv = {}): Set<string> {
  const trusted = new Set<string>([
    CANONICAL_PRODUCTION_HOST,
    "localhost",
    "127.0.0.1",
  ]);
  addTrustedHostname(trusted, env.VERCEL_PROJECT_PRODUCTION_URL);
  addTrustedHostname(trusted, env.VERCEL_URL);
  return trusted;
}

export function canonicalInstallScriptOrigin(env: InstallOriginEnv = {}): string {
  const override = env.INSTALL_SCRIPT_ORIGIN?.trim();
  if (override) {
    return stripTrailingSlashes(override);
  }
  const production = env.VERCEL_PROJECT_PRODUCTION_URL?.trim();
  if (production) {
    const host = normalizeInstallHostname(production);
    if (host) {
      return `https://${host}`;
    }
  }
  const vercelUrl = env.VERCEL_URL?.trim();
  if (vercelUrl) {
    const host = normalizeInstallHostname(vercelUrl);
    if (host) {
      return `https://${host}`;
    }
  }
  return `https://${CANONICAL_PRODUCTION_HOST}`;
}

function primaryHostHeader(input: InstallOriginInput): string {
  const raw = (input.forwardedHost ?? input.host ?? "").split(",")[0]?.trim() ?? "";
  return raw;
}

function originFromTrustedHostHeader(
  hostHeader: string,
  trusted: Set<string>,
  forwardedProto: string | null | undefined,
): string | null {
  const hostname = normalizeInstallHostname(hostHeader);
  if (!hostname || !trusted.has(hostname)) {
    return null;
  }
  if (hostname === "localhost" || hostname === "127.0.0.1") {
    const scheme = forwardedProto === "https" ? "https" : "http";
    return stripTrailingSlashes(`${scheme}://${hostHeader}`);
  }
  return `https://${hostname}`;
}

export function resolveInstallScriptOrigin(input: InstallOriginInput = {}): string {
  const env = input.env ?? {};
  const override = env.INSTALL_SCRIPT_ORIGIN?.trim();
  if (override) {
    return stripTrailingSlashes(override);
  }

  const fallback = canonicalInstallScriptOrigin(env);
  const hostHeader = primaryHostHeader(input);
  if (!hostHeader) {
    return fallback;
  }

  const trusted = buildTrustedInstallHostnames(env);
  const fromHeader = originFromTrustedHostHeader(hostHeader, trusted, input.forwardedProto);
  return fromHeader ?? fallback;
}