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

export function resolveModelForProvider(slug: string, modelOverride?: string): string {
  const provider = getProvider(slug);
  if (!provider) {
    throw new Error(`Unknown provider "${slug}"`);
  }
  const trimmed = modelOverride?.trim();
  if (trimmed) {
    if (trimmed.includes("/")) {
      const [prefix, rest] = trimmed.split("/", 2);
      if (prefix === slug && rest) {
        return rest;
      }
    }
    return trimmed;
  }
  return provider.defaultModel;
}