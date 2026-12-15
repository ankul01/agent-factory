/** GitHub Release URLs for the Tier 1 `install.sh` installer (tag-pinned assets). */

export const RELEASE_TAG = "v1.0.1";

/** GitHub Releases API path prefix for this repository. */
export const GITHUB_RELEASES_BASE = "https://github.com/ankul01/agent-factory/releases/";

/** Latest-release download base without trailing slash (script entrypoint only). */
export const GITHUB_RELEASES_LATEST_DOWNLOAD = `${GITHUB_RELEASES_BASE}latest/download`;

export function githubReleaseAssetUrl(
  filename: string,
  tag: string = RELEASE_TAG,
): string {
  if (filename.includes("/") || filename.includes("..") || filename.startsWith(".")) {
    throw new Error(`Invalid release asset filename: ${filename}`);
  }
  return `${GITHUB_RELEASES_BASE}download/${tag}/${filename}`;
}