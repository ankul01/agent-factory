---
plan_id: 20261214-083456-replace-vercel-app-hardcoded-install-url
status: draft
created_at: 2026-12-14T08:34:56Z
---

# Draft Plan: 20261214-083456-replace-vercel-app-hardcoded-install-url

Slug: `replace-vercel-app-hardcoded-install-url` · Single Wave-1 task (`depends_on: []`)

> **Human Review Required:** Merging this Pull Request to the default branch marks this exact file and commit SHA as approved for implementation.

Replace the Tier 1 install command that points at `https://agent-factory-weld.vercel.app/install.sh` with a GitHub Releases asset. The repo has no committed `install.sh` today: `generateInstallScript` in `src/lib/generate-install-script.ts` builds it, and `GET` in `src/app/install/route.ts` serves it (`/install.sh` rewrites to `/install` in `next.config.ts`). GitHub release assets cannot answer the script's current `$ORIGIN/install?path=...` calls. This change commits the generated script, publishes the six Tier 1 templates plus `SHA256SUMS` as release assets, and makes the script verify those bytes and fill provider, model, ref, and runtime locally. The pinned release tag is **`v1.0.1`**. Tags `v1` (`9feb89faf0d83cc9d6b77f3323a819847faa662f`) and `v1.0.0` (`c47d96f31dd31d59266fa6fd2385899c9ced4c20`) already exist and must not be moved or reused. Mirrors [issue #84](https://github.com/ankul01/agent-factory/issues/84).

Implement the recommended defaults below unless this file is revised before merge.

## 1. Clarifying Questions and Assumptions

### Clarifying Questions
- Should `curl -fsSL https://agent-factory-weld.vercel.app/install.sh | sh -s -- --repo OWNER/REPO` keep fetching templates from `GET /install?path=...`, or should that URL become a public alias that returns the same release-based script as the committed `install.sh`? *(Recommended default: alias. `GET /install` with no `path` and no `format=json` returns `generateInstallScript()` with no request host interpolated, so the body matches the committed file byte for byte. `?path=` and `?format=json` stay as they are, including default `ref` `v1`, so existing template API callers do not change.)*
- Should the six unfilled templates and `SHA256SUMS` be committed for review, or produced only when a person runs `gh release create`? *(Recommended default: commit them under `release/tier1/` and commit `install.sh` at the repo root. The post-merge `gh release create` uploads those exact files. Do not write them over root `.agent-factory.yml` or `.github/workflows/**`.)*
- Should `GET /install?path=` without `ref` keep rendering `@v1`, while the release installer writes `@v1.0.1` unless `--ref` is passed? *(Recommended default: yes. Leave `templateQuerySchema`'s `ref` default `"v1"` and `pinWorkflowRef`'s `ref === "v1"` short-circuit unchanged. Only the shell script's default `REF` becomes `v1.0.1`.)*
- Should the hand-pasted workflow samples in `docs/guides/tier1-github-only.md` and the README Tier 1 quickstart move from `@v1` to `@v1.0.1`? *(Recommended default: no. Change only the three `curl` commands in the guide and the Tier 1 table cell in `README.md`. Leave the manual YAML samples on `@v1`. Add one sentence to the guide that the installer pins `uses:` lines to the script's own tag, `@v1.0.1`, not `@v1`.)*

### Assumptions
- `package.json` already provides `tsx`, `typescript`, `zod`, and `node:test` via `npm test` (`tsx --test src/lib/*.test.ts src/components/layout/*.test.ts`). Hashing uses `node:crypto` `createHash("sha256")`. No new dependency.
- One tag constant lives in `src/lib/install-origin.ts`: `RELEASE_TAG = "v1.0.1"`. `generateInstallScript` bakes that value into the shell script. The shell does not read the environment to choose the tag.
- Release download URLs, both built in TypeScript and baked into the script:
  - latest script: `https://github.com/ankul01/agent-factory/releases/latest/download/install.sh`
  - pinned asset: `https://github.com/ankul01/agent-factory/releases/download/v1.0.1/<asset>`
  The documented install command uses `/latest/download/install.sh` only. Template and `SHA256SUMS` downloads inside that script use the pinned tag, so a newer release cannot mix checksums with an older script.
- `getTier1Templates`, `listTier1TemplatePaths`, `tier1AgentFactoryYaml`, `getBootstrapTemplates`, `INSTALL_KEY_ENV_RE`, `validateInstallKeyEnvFlag`, and `validateInstallProviderFlag` stay exported with their current signatures. `pinWorkflowRef` stays. `FACTORY_REF` stays `ankul01/agent-factory/.github/workflows`. `FACTORY_WORKFLOW_REF` stays `"v1"`.
- New export `getTier1ReleaseTemplates(): Record<string, string>` calls `getTier1Templates({ ref: "__AF_WORKFLOW_REF__", provider: "gemini", model: "__AF_MODEL__", runtime: "none" })`, then, in this order: replace the gemini code/fix block produced by `tier1AgentFactoryYaml` with a single line `  __AF_CODE_FIX_STAGES__`; replace remaining `provider: gemini` with `provider: __AF_PROVIDER__`; replace `runtime: none` in `pr-review.yml` only with `runtime: __AF_RUNTIME__`. `pinWorkflowRef` already turns `@v1` into `@__AF_WORKFLOW_REF__` when `ref !== "v1"`. Do not pass that sentinel through `GET /install`.
- Flat release asset names (GitHub release assets have no directories): `.agent-factory.yml`, `planner.yml`, `planner-revise.yml`, `trigger-coder.yml`, `pr-review.yml`, `code-fix.yml`, `SHA256SUMS`, `install.sh`. The script maps the five workflow basenames back to `.github/workflows/<basename>` after verification and before fill.
- `SHA256SUMS` lists exactly those seven files (not itself), lowercase hex, two spaces, filename, newline, sorted by filename byte order: `.agent-factory.yml`, `code-fix.yml`, `install.sh`, `planner-revise.yml`, `planner.yml`, `pr-review.yml`, `trigger-coder.yml`. The script checks the six templates only. A missing line, a non-64-hex digest, or a mismatch exits 1 before any clone, commit, or `gh` mutation. `install.sh`'s own line is for the operator `cmp`; the running script does not self-check.
- Checksum tool: `sha256sum` when `command -v sha256sum` succeeds, otherwise `shasum -a 256`. If neither exists, `die` before download. Compare digests as lowercase hex strings. No network retry. Every download uses `curl -fsSL --connect-timeout 15 --max-time 60`.
- Local fill runs only after a successful verify, on copies. Substitution is a fixed-token replace via `awk` and `ENVIRON` (not `sed` and not `eval`), so model ids that contain `/` (for example `openai/gpt-oss-120b` from `providers.json`) stay intact. Tokens and validated values: `__AF_PROVIDER__` ← `PROVIDER`; `__AF_MODEL__` ← `--model` after `validate_model_or_exit`, otherwise the provider default from a `provider_default_model` `case` generated from `providers.json` `defaultModel` the same way `provider_secret_env` is generated; `__AF_WORKFLOW_REF__` ← `REF` (default `v1.0.1`); `__AF_RUNTIME__` ← `RUNTIME`; `__AF_CODE_FIX_STAGES__` ← the four-line `code:` / `fix:` `gemini_cli` block when `PROVIDER` is `gemini`, otherwise the token line is deleted. Reject `RUNTIME` other than `none` or `python312` before any download. Existing ref, provider, model, and `--key-env` checks stay.
- `InstallScriptOptions.origin` is removed. `generateInstallScript()` takes no required fields (`releaseTag` optional, default `RELEASE_TAG`). Usage text and the `--key-stdin` example print the GitHub `/latest/download/install.sh` URL, not `$ORIGIN` and not a `vercel.app` host. `shellEscapeSingleQuoted` remains for baked constants.
- `src/lib/install-origin.ts` no longer exports `normalizeInstallHostname`, `buildTrustedInstallHostnames`, `canonicalInstallScriptOrigin`, `resolveInstallScriptOrigin`, `InstallOriginEnv`, or `InstallOriginInput`. Those exist only to embed a host in the script. Hostile `Host` / `x-forwarded-host` values cannot change the body once the body is constant. New exports: `RELEASE_TAG`, `GITHUB_RELEASES_LATEST_DOWNLOAD`, `githubReleaseAssetUrl(filename: string, tag?: string): string`. The file must contain no substring `vercel` (case-insensitive), including env field names `VERCEL_PROJECT_PRODUCTION_URL` and `VERCEL_URL`.
- `GET` in `src/app/install/route.ts` stays. Delete the local `resolveOrigin` helper when nothing else in the file uses it. Response headers stay: shell `text/x-shellscript; charset=utf-8` and `Cache-Control: private, no-store`; template and JSON `public, s-maxage=300`. Status codes stay 200, 400, and 404 with the same `{ error }` JSON shape. `/install` and `/install.sh` stay public. Do not edit `src/proxy.ts`.
- Tests that assert `https://agent-factory-weld.vercel.app`, `curl ... -G`, or `--help` printing `$ORIGIN/install.sh` are updated in `src/lib/install.test.ts`. Do not delete the other cases in that file, `src/lib/tier1-docs-parity.test.ts`, `src/lib/bootstrap-templates.test.ts`, or `engine/tests/test_tier1_github_only.py`. `npm test` must finish with zero failures and zero new skips. Engine tests are not edited and are not required to re-run for this PR.
- Regeneration entrypoint, new file `scripts/render-tier1-release.ts`, runnable with `npx tsx scripts/render-tier1-release.ts`. It writes `install.sh` (LF, mode `0755`), the six files under `release/tier1/`, and `release/tier1/SHA256SUMS`. A test fails if those bytes differ from a fresh render. Do not add a `package.json` script.
- Shell test seam: if `AF_INSTALL_SOURCE_ONLY=1`, the script defines functions and does not call `main`. Tests source it and call `verify_assets` and `fill_templates`. Unset, `main` runs as it does today. Do not add a download-base override.
- `--dry-run` still skips `curl`, checksum, `gh`, and git writes. It logs the pinned asset URLs and writes empty scaffold files, matching today's dry-run branch. It must not print a checksum-passed line.
- ADR-0004 stays: a missing API key does not fail the install after templates have verified. A checksum or download failure is not that case; it exits 1 and the `trap` removes temp dirs.
- `gh release create` is a post-merge operator step on `main`. This PR does not create a tag, does not add a workflow, and does not push `main`.
- No database, webhook, or status-machine change.

## 2. Scope and Non-Goals

- **In Scope:**
  1. Rewrite `src/lib/install-origin.ts` so its only job is the `v1.0.1` release URL constants, with no `vercel` substring.
  2. Change `generateInstallScript` so the script downloads the six templates and `SHA256SUMS` from `releases/download/v1.0.1/`, verifies the six templates, fills tokens locally, and writes `@v1.0.1` (or `--ref`) into caller workflows. Usage text is the GitHub `/latest/download/install.sh` command.
  3. Add `getTier1ReleaseTemplates` without changing `getTier1Templates` defaults.
  4. Serve that script from `GET /install` with no host interpolation. Keep `?path=` and `?format=json`.
  5. Commit `install.sh` at the repo root and the six templates plus `SHA256SUMS` under `release/tier1/`, generated by `scripts/render-tier1-release.ts`.
  6. Point the three Tier 1 `curl` lines in `docs/guides/tier1-github-only.md` and the Tier 1 table cell in `README.md` at `https://github.com/ankul01/agent-factory/releases/latest/download/install.sh`.
  7. Extend `src/lib/install.test.ts` for byte equality, checksum rejection, exact tag substitution, and absence of `vercel.app` in the script.
- **Non-Goals:**
  - No edits to `.github/workflows/**`, `src/proxy.ts`, `src/db/schema.ts`, root `.agent-factory.yml`, or `next.config.ts` (the `/install.sh` rewrite already exists).
  - No DNS or TLS for `engine-factory.app`.
  - No new GitHub Actions release workflow and no `gh release create` inside the PR.
  - No moving or re-tagging `v1` or `v1.0.0`.
  - No change to Tier 2 README webhook examples, `src/lib/webhook.ts` `.vercel.app` host checks, or `*.test.ts` fixtures outside `src/lib/install.test.ts`.
  - No engine changes and no new public route.
  - No change to the hand-pasted `@v1` YAML samples.

## 3. Acceptance Criteria

1. **Install command.** `docs/guides/tier1-github-only.md` contains exactly three install `curl` lines, each starting `curl -fsSL https://github.com/ankul01/agent-factory/releases/latest/download/install.sh | sh -s -- --repo OWNER/REPO`, preserving the existing `--yes --key-env GEMINI_API_KEY` and `--yes --placeholder-secret` suffixes. The README Tier 1 table cell contains that same URL and does not contain `vercel.app`. A case-insensitive search of `src/lib/install-origin.ts` finds no `vercel`.
2. **Committed script matches the generator.** `install.sh` at the repo root is byte-identical to `generateInstallScript()` (LF, shebang `#!/bin/sh`, mode `100755`). It contains `https://github.com/ankul01/agent-factory/releases/download/v1.0.1/` and `https://github.com/ankul01/agent-factory/releases/latest/download/install.sh`. It does not contain `vercel.app`, `$ORIGIN/install`, or `curl` with `-G`.
3. **Checksum gate.** Sourcing `install.sh` with `AF_INSTALL_SOURCE_ONLY=1` and calling `verify_assets` on a temp dir returns 0 when the six template digests match `SHA256SUMS`. Flipping one byte of `planner.yml` makes `verify_assets` exit non-zero. A sums file missing `planner.yml` exits non-zero. No git remote is contacted.
4. **Exact version pin.** After `fill_templates` with default flags, each of the five workflow files contains `ankul01/agent-factory/.github/workflows/reusable-` and `@v1.0.1`, and does not contain the token `__AF_WORKFLOW_REF__` or a `uses:` pin of `@v1` that is not `@v1.0.1`. `--ref v1.0.2` with the same function writes `@v1.0.2`. `--provider groq` writes `provider: groq` and `model: openai/gpt-oss-120b` into `.agent-factory.yml` and does not write the `gemini_cli` code/fix block. `--provider gemini` writes that block. `--runtime python312` writes `runtime: python312`. `--runtime node22` exits non-zero before any file write.
5. **Old URL still serves a script.** `GET /install` and the rewritten `/install.sh` path return 200, `text/x-shellscript; charset=utf-8`, `Cache-Control: private, no-store`, and a body equal to `generateInstallScript()` even when `Host` and `x-forwarded-host` are `evil.example.com`. The body does not contain `evil.example.com`. `GET /install?format=json` and `GET /install?path=.github/workflows/planner.yml` still return 200 and `Cache-Control: public, s-maxage=300`. Unknown `path`, `path=%`, bad `runtime`, bad `ref`, bad `model`, and bad `provider` still return 404 or 400 with the current error substrings (`Unknown template path`, `Invalid runtime`, `Invalid ref`, `Invalid model`, `Unknown provider`).
6. **Release assets on disk.** `release/tier1/` contains the six tokenized templates and `SHA256SUMS`. Re-running `npx tsx scripts/render-tier1-release.ts` changes nothing. `SHA256SUMS` digests match the files and the root `install.sh`. Tokens `__AF_PROVIDER__`, `__AF_MODEL__`, `__AF_WORKFLOW_REF__`, `__AF_RUNTIME__`, and `__AF_CODE_FIX_STAGES__` are present in the unfilled templates. `getTier1Templates({ ref: "v2", provider: "groq" })` still pins `@v2`, and `getBootstrapTemplates("python-local")` still pins `@v1`.
7. **Post-merge release (operator, not the PR).** After merge to `main`, `gh release view v1.0.1` is still a missing release. The operator creates tag `v1.0.1` on that merge commit only, uploads the eight assets, and then `curl -fsSL` of `.../releases/latest/download/install.sh` returns 200, a `#!` body, and bytes that `cmp` equal to the committed `install.sh`. `curl` of `.../releases/download/v1.0.1/SHA256SUMS` returns 200. This criterion is not a CI gate on the implementation PR.

## 4. Proposed Implementation Steps

Protected paths that must not be modified: `.github/workflows/**`, `src/proxy.ts`, `src/db/schema.ts`, root `.agent-factory.yml`. Also leave `next.config.ts`, `engine/**`, and `src/db/**` untouched.

| Step | File | Change | Traces to |
| --- | --- | --- | --- |
| 1 | `src/lib/install-origin.ts` | Replace the module. Remove the host allowlist and the `agent-factory-weld.vercel.app` constant. Export `RELEASE_TAG`, `GITHUB_RELEASES_LATEST_DOWNLOAD`, and `githubReleaseAssetUrl`. `githubReleaseAssetUrl` rejects a filename containing `/` or `..`, strips nothing from a leading dot (`.agent-factory.yml` is valid), and returns `https://github.com/ankul01/agent-factory/releases/download/${tag}/${filename}` with default tag `RELEASE_TAG`. `GITHUB_RELEASES_LATEST_DOWNLOAD` is `https://github.com/ankul01/agent-factory/releases/latest/download` with no trailing slash. | Deliverable (b), (c); Success (a), (b); Test (b), (c) |
| 2 | `src/lib/bootstrap-templates.ts` | Add `getTier1ReleaseTemplates` only, using the token algorithm in Assumptions. Do not change `getTier1Templates`, `listTier1TemplatePaths`, `tier1AgentFactoryYaml`, `pinWorkflowRef`, or `getBootstrapTemplates`. | Deliverable (c); Success (c); Test (d) |
| 3 | `src/lib/generate-install-script.ts` | Keep the existing exports. Drop `origin` from `InstallScriptOptions`. Bake `RELEASE_TAG` and the two GitHub URL forms. Replace `fetch_template`'s `-G "$ORIGIN/install"` query with downloads of flat assets from `githubReleaseAssetUrl`. Add `verify_assets` and `fill_templates`. Default `REF` becomes the baked tag, still overridable with `--ref` and still rejected unless it matches `v*` or `--allow-unpinned` is set. Add the `RUNTIME` enum check next to the other validators. Add the `AF_INSTALL_SOURCE_ONLY` guard around `main`. Keep stages 1–8, the API-key non-failure path, `--dry-run`, `--force`, traps, and `provider_secret_env`. Generate `provider_default_model` from `getProviderRegistry()`. Usage and `--key-stdin` help use the `/latest/download/install.sh` URL. | Deliverable (a), (c); Success (a), (c), (d); Test (a), (b), (d) |
| 4 | `src/app/install/route.ts` | In the no-`path` branch, `return new NextResponse(generateInstallScript(), { headers })` with the existing shell headers. Remove `resolveOrigin` if unused. Leave `parseTemplateQuery`, `templateQuerySchema` default `ref` `"v1"`, `getTier1Templates`, 400/404 handling, and cache headers as they are. | Success (e); Test (e); preserved HTTP invariants |
| 5 | `scripts/render-tier1-release.ts` | New. Call `generateInstallScript()` and `getTier1ReleaseTemplates()`, write `install.sh` and `release/tier1/*`, then write `SHA256SUMS` with `node:crypto`. Refuse to continue if `githubReleaseAssetUrl` would not name each file. | Deliverable (a), (d); Success (d) |
| 6 | `install.sh`, `release/tier1/**` | Generated outputs of step 5. Commit them. `git update-index --chmod=+x install.sh`. Do not hand-edit. | Deliverable (a), (d); Success (d); Test (c), (d) |
| 7 | `src/lib/install.test.ts` | Update the origin, `--help`, and `fetch_template` assertions. Add: file-vs-generator `cmp` via `readFileSync`; `release/tier1/SHA256SUMS` matches `createHash`; source-only `verify_assets` good and tampered; `fill_templates` exact tag, groq model, gemini code block, runtime reject; `GET` spoofed host body has no `vercel.app` and no `evil.example.com`. Keep every unrelated test in this file (key-env, provider slugs, JSON model slash, `path=%`, runtime 400, ref/model injection). | Test (a)–(e); Success (a), (c), (d), (e) |
| 8 | `docs/guides/tier1-github-only.md`, `README.md` | Replace the three guide `curl` hosts and the sentence that says to replace the host with a deployment. Add the one-sentence `@v1.0.1` installer pin note. In `README.md`, change only the Tier 1 table cell that currently says `` `curl …/install.sh` `` so the visible command is the GitHub Releases URL. Do not edit Tier 2, the `@v1` quickstart YAML, or the guide's pasted workflows. | Success (a), (b); issue #84 docs |

**Preserved invariants**

- `GET /install?path=` and `?format=json` status codes, `{ error }` JSON, Zod defaults (`ref` `v1`, `provider` `gemini`, `runtime` `none`), and `Cache-Control: public, s-maxage=300`.
- Shell content type and `Cache-Control: private, no-store` on the script response.
- Public paths `/install` and `/install.sh` remain public without editing `src/proxy.ts`. No new route is added to `PUBLIC_EXACT_PATHS`.
- Install still exits 0 when no API key is provided, after a successful template verify (`docs/decisions/0004-no-fail-install-without-api-key.md`). Placeholder secret, `--key-stdin`, and `--key-env` behavior stay. Keys are never taken from argv.
- `getBootstrapTemplates` and `getTier1Templates({ ref: "v1" })` still emit `@v1`. Moving tag `v1` is not part of this change.
- Existing repo branch `agent-factory/tier1`, skip-without-`--force`, empty-repo push to `main`, and workflow-permission warning text stay.

**Negative / out-of-order cases**

- Spoofed `Host` or `x-forwarded-host`: script body unchanged, no attacker host written into `uses:` or `curl` lines.
- `curl` non-zero, HTTP 404/401/403 from the asset host, or timeout: exit 1, temp dirs removed, no `git commit`.
- Tampered template, truncated download, or `SHA256SUMS` line that is not 64 hex digits: exit 1 before fill and before clone.
- Unknown `--provider`, illegal `--ref`, illegal `--model`, empty `--key-env`, or `--runtime` outside `none|python312`: exit 1 before download.
- `--dry-run`: no `curl` and no checksum success claim.
- Re-running the installer on a repo that already has the scaffold: same skip message unless `--force`.
- `GET /install?path=` with a ref, model, or runtime the route already rejects: still 400, body not written to a target repo (the route never writes files).
- Operator release mistake: if `v1.0.1` already exists at release time, stop. Do not delete or move `v1` or `v1.0.0`. Cut `v1.0.2` only as a new tag plus a new committed `RELEASE_TAG`, in a follow-up PR.

## 5. Verification, Risks & Rollback

- **Verification:**
  - Implementation PR (touches `src/` and docs, not `engine/`):
    ```bash
    npx tsx scripts/render-tier1-release.ts
    git diff --exit-code -- install.sh release/tier1
    npm run lint
    npx tsc --noEmit
    npm run build
    npm test
    ```
  - Confirm `git ls-files -s install.sh` shows mode `100755`.
  - `grep -in vercel src/lib/install-origin.ts` prints nothing.
  - `grep -n vercel.app install.sh docs/guides/tier1-github-only.md` prints nothing on the install command lines. The guide may still say the word "Vercel" in the sentence that Tier 1 does not need Vercel.
  - Do not run `cd engine && uv run pytest` for this change. Do not run `actionlint`. No workflow file changes.
  - After the operator creates the release (not on the PR):
    ```bash
    gh release view v1.0.1
    curl -fsSL -o /tmp/af-install.sh -w '%{http_code}\n' https://github.com/ankul01/agent-factory/releases/latest/download/install.sh
    cmp /tmp/af-install.sh install.sh
    curl -fsSL -o /dev/null -w '%{http_code}\n' https://agent-factory-weld.vercel.app/install.sh
    ```
    The Vercel check is meaningful only after that deployment serves this commit. Expected: HTTP 200 and a body that `cmp` matches `install.sh` once the alias is live. Until Vercel redeploys, the old host may still serve the previous generator; that is a deploy lag, not a second script to maintain.
  - Operator create command, from a clean `main` checkout of the merge commit, only if `gh release view v1.0.1` fails with not found:
    ```bash
    gh release create v1.0.1 --target main --title "v1.0.1" --notes "Tier 1 install.sh and checksummed templates." \
      install.sh \
      release/tier1/.agent-factory.yml \
      release/tier1/planner.yml \
      release/tier1/planner-revise.yml \
      release/tier1/trigger-coder.yml \
      release/tier1/pr-review.yml \
      release/tier1/code-fix.yml \
      release/tier1/SHA256SUMS
    ```
    Asset names must be the basenames. Do not mark the release as a draft if `/latest/download` must resolve.

- **Risks & Mitigations:**
  - **Auth / public script.** `/install` stays unauthenticated by the existing proxy allowlist. The new body is static and contains no API keys, webhook secrets, or `NEXT_PUBLIC_*` values. Checksums detect a corrupted asset; they do not authenticate GitHub. Users still trust `github.com` the way they trusted the Vercel host.
  - **Supply chain.** There is no `AF_RELEASE_BASE` override. Tests use `AF_INSTALL_SOURCE_ONLY` and local files only. Fill happens after verify so a checksum cannot be computed over already-substituted YAML.
  - **Tag immutability.** `v1` and `v1.0.0` stay where they are. `RELEASE_TAG` is a full semver tag, not `v1`. If `v1.0.1` appears before the operator runs `gh release create`, they must not force-move it.
  - **Backward compatibility.** Dynamic `?path=` clients keep `@v1` when they omit `ref`. New installs pin `@v1.0.1`, so they do not follow a future move of tag `v1`. That is intentional. The old curl URL keeps returning a shell script; its behavior becomes "download release assets" after the control plane deploys, which is the alias default above.
  - **Schema.** No Drizzle change and no `drizzle-kit push`.
  - **Timeouts.** Asset `curl` calls use a 15s connect timeout and a 60s total timeout, one attempt. A hung release CDN cannot stall past 60s per file.
  - **Drift.** The byte-equality test is the guard against editing `install.sh` by hand. `providers.json` edits require re-rendering so the baked provider `case` arms stay in sync.
  - **POSIX.** `awk` token replace avoids `sed` delimiter bugs. `sha256sum` or `shasum` covers Debian and macOS. Missing both fails closed.
  - **Release before merge.** Creating `v1.0.1` from the feature branch would make `/latest` point at a non-`main` commit. The PR must not create the release.

- **Rollback:**
  - If the release was not created: revert the PR. The previous Vercel deployment keeps serving the old generator at `/install.sh`. No tag moves.
  - If `v1.0.1` was created and must be abandoned: leave the tag in place. Ship a new PR that sets `RELEASE_TAG` to the next unused patch, regenerate assets, merge, and `gh release create` that new tag. `/latest/download/install.sh` follows the newest release. Do not delete or move `v1.0.1`, `v1.0.0`, or `v1`.
  - Revert does not require a database migration or a Vercel config change. Redeploying the previous commit restores the previous `/install` body.

Operator note: issue #84 is closed on GitHub as "not planned". This plan still records the requested design. Do not reopen or comment on the issue from the implementation PR unless the owner asks.
