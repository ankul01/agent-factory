import registry from "../../providers.json";

export type ProviderSlug =
  | "gemini"
  | "openai"
  | "groq"
  | "nvidia"
  | "xai"
  | "openrouter";

export interface ProviderDefinition {
  slug: ProviderSlug;
  label: string;
  defaultModel: string;
  baseUrl: string;
  adapter: string;
  secretEnv: string;
}

export interface ProviderRegistry {
  version: number;
  defaultProvider: ProviderSlug;
  providers: ProviderDefinition[];
}

const parsed = registry as ProviderRegistry;

export function getProviderRegistry(): ProviderRegistry {
  return parsed;
}

export function listProviderSlugs(): ProviderSlug[] {
  return parsed.providers.map((p) => p.slug);
}

export function getProvider(slug: string): ProviderDefinition | undefined {
  return parsed.providers.find((p) => p.slug === slug);
}

export function providerSlugError(slug: string): string | null {
  if (getProvider(slug)) {
    return null;
  }
  return `Unknown provider "${slug}". Valid providers: ${listProviderSlugs().join(", ")}`;
}

export function assertProviderSlug(slug: string): ProviderSlug {
  const message = providerSlugError(slug);
  if (message) {
    throw new Error(message);
  }
  return slug as ProviderSlug;
}

const INSTALL_REF_RE = /^[A-Za-z0-9._/-]+$/;
const INSTALL_MODEL_RE = /^[A-Za-z0-9._:/-]+$/;
const INSTALL_REF_MAX_LEN = 100;
const INSTALL_MODEL_MAX_LEN = 128;

export function installRefError(ref: string): string | null {
  const trimmed = ref.trim();
  if (!trimmed) {
    return "Invalid ref: empty";
  }
  if (trimmed.length > INSTALL_REF_MAX_LEN) {
    return `Invalid ref: exceeds ${INSTALL_REF_MAX_LEN} characters`;
  }
  if (trimmed.includes("..")) {
    return "Invalid ref: path traversal (..) is not allowed";
  }
  if (/[\s\r\n\0]/.test(trimmed) || /[\u0000-\u001F\u007F]/.test(trimmed)) {
    return "Invalid ref: whitespace or control characters are not allowed";
  }
  if (!INSTALL_REF_RE.test(trimmed)) {
    return "Invalid ref: use only letters, digits, and . _ / -";
  }
  return null;
}

export function installModelError(model: string): string | null {
  const trimmed = model.trim();
  if (!trimmed) {
    return "Invalid model: empty";
  }
  if (trimmed.length > INSTALL_MODEL_MAX_LEN) {
    return `Invalid model: exceeds ${INSTALL_MODEL_MAX_LEN} characters`;
  }
  if (/[\s\r\n\0]/.test(trimmed) || /[\u0000-\u001F\u007F]/.test(trimmed)) {
    return "Invalid model: whitespace or control characters are not allowed";
  }
  if (!INSTALL_MODEL_RE.test(trimmed)) {
    return "Invalid model: use only letters, digits, and . _ : / -";
  }
  return null;
}

export function resolveModelForProvider(slug: string, modelOverride?: string): string {
  const provider = getProvider(slug);
  if (!provider) {
    throw new Error(`Unknown provider "${slug}"`);
  }
  const trimmed = modelOverride?.trim();
  if (trimmed) {
    const modelError = installModelError(trimmed);
    if (modelError) {
      throw new Error(modelError);
    }
    const slashIdx = trimmed.indexOf("/");
    if (slashIdx !== -1) {
      const prefix = trimmed.slice(0, slashIdx);
      const rest = trimmed.slice(slashIdx + 1);
      if (prefix === slug && rest) {
        const restError = installModelError(rest);
        if (restError) {
          throw new Error(restError);
        }
        return rest;
      }
    }
    return trimmed;
  }
  return provider.defaultModel;
}