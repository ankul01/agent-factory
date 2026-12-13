import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import test from "node:test";
import { getProviderRegistry, listProviderSlugs } from "@/lib/providers";

const guidePath = join(process.cwd(), "docs/guides/tier1-github-only.md");

test("tier1 guide lists every provider slug from providers.json", () => {
  const guide = readFileSync(guidePath, "utf8");
  const registry = getProviderRegistry();
  for (const slug of listProviderSlugs()) {
    assert.match(guide, new RegExp(`\`${slug}\``), `missing slug ${slug} in tier1 guide`);
    const provider = registry.providers.find((p) => p.slug === slug);
    assert.ok(provider);
    assert.match(guide, new RegExp(provider.secretEnv));
    assert.match(guide, new RegExp(provider.defaultModel.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")));
  }
  assert.match(guide, /0004-no-fail-install-without-api-key/);
});
