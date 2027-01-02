import { createHash } from "node:crypto";
import { chmodSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { getTier1ReleaseTemplates } from "@/lib/bootstrap-templates";
import { generateInstallScript } from "@/lib/generate-install-script";
import { githubReleaseAssetUrl } from "@/lib/install-origin";

const ROOT = process.cwd();
const TIER1_DIR = join(ROOT, "release", "tier1");

const SUM_FILENAMES = [
  "agent-factory.yml",
  "code-fix.yml",
  "install.sh",
  "plan-review.yml",
  "planner-revise.yml",
  "planner.yml",
  "pr-review.yml",
  "qa-test.yml",
  "trigger-coder.yml",
] as const;

function sha256Hex(content: string): string {
  return createHash("sha256").update(content, "utf8").digest("hex");
}

function writeExecutable(path: string, content: string): void {
  writeFileSync(path, content, { encoding: "utf8", mode: 0o755 });
  try {
    chmodSync(path, 0o755);
  } catch {
    // best-effort on platforms that ignore mode in writeFileSync
  }
}

for (const name of SUM_FILENAMES) {
  githubReleaseAssetUrl(name);
}

const installScript = generateInstallScript();
writeExecutable(join(ROOT, "install.sh"), installScript);

mkdirSync(TIER1_DIR, { recursive: true });
const templates = getTier1ReleaseTemplates();
for (const [name, body] of Object.entries(templates)) {
  githubReleaseAssetUrl(name);
  writeFileSync(join(TIER1_DIR, name), body, "utf8");
}

const sumsLines: string[] = [];
for (const name of SUM_FILENAMES) {
  const filePath = name === "install.sh" ? join(ROOT, "install.sh") : join(TIER1_DIR, name);
  const digest = sha256Hex(readFileSync(filePath, "utf8"));
  sumsLines.push(`${digest}  ${name}`);
}
writeFileSync(join(TIER1_DIR, "SHA256SUMS"), `${sumsLines.join("\n")}\n`, "utf8");