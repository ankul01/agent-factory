---
plan_id: 20261214-083456-replace-vercel-app-hardcoded-install-url
status: draft
created_at: 2026-12-14T08:34:56Z
revised_at: "2026-12-14T11:01:22Z"
model: grok-4.7-medium
route_name: cursor
workflow_run_url: https://github.com/ankul01/agent-factory/actions/runs/49245425838
requirement: >-
  Dashboard backlog item replace-vercel-app-hardcoded-install-url.
  This repository implements this item itself.
  Replace the Tier 1 install URL with a GitHub Release of install.sh at tag v1.0.1,
  together with six Tier 1 templates and SHA256SUMS.
  Upload the config template as agent-factory.yml with no leading dot.
  The script verifies those checksums and writes only tag v1.0.1 into caller workflows.
  Other --ref values and --allow-unpinned stay, warn once, and are ignored.
  Keep GET /install and /install.sh as an alias. Pause Vercel production
  promotion before merge, create release v1.0.1 with --target set to the merge
  commit SHA, and promote only after gh release view v1.0.1 succeeds.
  Do not add engine-factory.app DNS from this work.
---

> **Human Review Required:** Merging this Pull Request to the default branch marks this exact file and commit SHA as approved for implementation.

# Draft Plan: 20261214-083456-replace-vercel-app-hardcoded-install-url

Slug: `replace-vercel-app-hardcoded-install-url` · Single Wave-1 task (`depends_on: []`)

Replace the Tier 1 install command that points at `https://agent-factory-weld.vercel.app/install.sh` with a GitHub Releases asset. The repo has no committed `install.sh` today: `generateInstallScript` in `src/lib/generate-install-script.ts` builds it, and `GET` in `src/app/install/route.ts` serves it (`/install.sh` rewrites to `/install` in `next.config.ts`). GitHub release assets cannot answer the script's current `$ORIGIN/install?path=...` calls. This change commits the generated script, publishes the six Tier 1 templates plus `SHA256SUMS` as release assets, and makes the script verify those bytes and fill provider, model, ref, and runtime locally. The pinned release tag is **`v1.0.1`**. Tags `v1` (`9feb89faf0d83cc9d6b77f3323a819847faa662f`) and `v1.0.0` (`c47d96f31dd31d59266fa6fd2385899c9ced4c20`) already exist and must not be moved or reused.

The source of truth is the dashboard backlog item `replace-vercel-app-hardcoded-install-url`. **ankul01/agent-factory implements that item itself** (dogfooding): the committed script, the release assets, and the `/install` alias all land in this repository. Do not reopen or comment on issue #84 from the implementation pull request.

Resolved decisions are in `### Assumptions`. Implement them unless this file is revised again before merge.

## 1. Clarifying Questions and Assumptions

### Clarifying Questions
- None

### Assumptions
- **Alias (resolved).** `GET /install` with no `path` and no `format=json` returns `generateInstallScript()` with no request host interpolated, so the body matches the committed `install.sh` byte for byte. `?path=` and `?format=json` stay as they are. `/install` and `/install.sh` stay public. Do not edit `src/proxy.ts`.
- **Committed assets (resolved).** Commit `install.sh` at the repo root and commit the six unfilled templates plus `SHA256SUMS` under `release/tier1/`. The operator `gh release create` uploads those exact files. Do not write them over the root config file or factory workflow files.
- **Release asset name (resolved).** GitHub may rename an uploaded asset whose name starts with a dot, which would 404 the download. The config template is committed and uploaded as `agent-factory.yml` (no leading dot). `SHA256SUMS` lists that name. After checksum verification, `install.sh` writes it to the target repository config path (a leading dot plus `agent-factory.yml`). The five workflow assets keep their basenames and are written under the target repository workflows directory.
- **Pinned install, deprecated flags (resolved).** The script always installs tag `v1.0.1`. `SHA256SUMS` and the six templates are the bytes for that tag only, so a caller cannot point `uses:` at a different ref. `--ref v1.0.1` is the default and prints no warning. Any other `--ref` that passes today's safety checks (`v1`, `v1.0.0`, `v2`, `main`, and the same class of value) is accepted, then ignored. `--allow-unpinned` is accepted, then ignored. Each deprecated option prints exactly one warning on stderr before any stage line, for example `Warning: --ref 'v1' is deprecated and ignored; this installer always installs v1.0.1.` and `Warning: --allow-unpinned is deprecated and ignored; this installer always installs v1.0.1.` The install then writes `@v1.0.1` and exits 0. `--help` still lists both options and marks them deprecated. Removing the flags is a later release and is out of scope. Unsafe `--ref` values still exit 1 before download: longer than 100 characters, `..`, whitespace, control characters, or any character outside letters, digits, and `.` `_` `/` `-`, plus a missing value. Unknown options still exit 1. The old "any `v*`" check is no longer what chooses the pin.
- **Template API ref (resolved).** `GET /install?path=` without `ref` keeps rendering `@v1`. Leave `templateQuerySchema`'s `ref` default `"v1"` and `pinWorkflowRef`'s `ref === "v1"` short-circuit unchanged. The shell script's filled pin is always `v1.0.1`. Do not pass the shell sentinels through `GET /install`.
- **Guide samples (resolved).** On `main`, `docs/guides/tier1-github-only.md` contains the lowercase substring `vercel` only on lines 19, 23, and 26 (the three `curl` commands). Change those three lines. Line 15 does not contain `vercel`; it tells the reader to replace the host with a deployment. Rewrite line 15 so the install URL is the GitHub Releases asset and is not a per-deployment host. Add one sentence that the installer pins `uses:` lines to `@v1.0.1`, not `@v1`. Leave the hand-pasted YAML samples on `@v1`. Leave line 3, which says Tier 1 does not need Vercel, unchanged.
- **Spec letters (resolved).** Section 3 quotes the dashboard backlog letters. Numbered criteria and implementation commit subjects cite those letters. They do not renumber them. The previous draft's remapped test letters are withdrawn: the checksum gate is not TEST (c), `npm test` is not TEST (d), and the sums file is not TEST (e).
- **Release target and production hold (resolved).** Vercel promotes `main` automatically, so a `gh release view` after that promotion can only roll back an alias that already points at a missing release. Before the implementation pull request is merged, pause production builds for the project that serves `https://agent-factory-weld.vercel.app`: in the Vercel project Git settings, set Ignored Build Step to `exit 0` (exit 0 skips the build; do not commit `vercel.json` or any workflow). Record the previous value. Do not merge if that setting cannot be saved. Merge, then set `MERGE_SHA` to that merge commit (the SHA `git rev-parse origin/main` prints after fetching `main`). Production must still be the previous deployment. Create a non-draft release with `gh release create v1.0.1 --target "$MERGE_SHA"` (not `--target main`). Require `gh release view v1.0.1` to exit 0 and each asset URL to return HTTP 200. Only then restore the previous Ignored Build Step and redeploy `MERGE_SHA` to production. Restoring the setting does not rebuild the commit that was skipped: use the dashboard Redeploy on that SHA, or `vercel deploy --prod` from a clean checkout of `MERGE_SHA`. Do not push an extra commit to force the build. If the release cannot be created, leave the skip in place and do not redeploy `MERGE_SHA`. The implementation pull request does not create the tag, does not add a workflow, and does not push `main`.
- **End-to-end install (resolved).** `curl` plus `cmp` does not prove an install. After the release exists, download `install.sh` from `releases/download/v1.0.1/install.sh` and run that file, not the git working tree, against a scratch GitHub repository. The required run is a real install with `--yes` and the existing zero-key secret-slot flag (do not rename `--placeholder-secret`). `--dry-run` is not this gate: it skips `curl`, checksum, `gh`, and git writes, logs the pinned asset URLs, writes empty scaffold files, and must not print a checksum-passed line. Deleting that scratch repository is part of the gate. `gh repo delete` needs the classic `delete_repo` scope, which is separate from `repo`. Before creating the scratch repository, `gh auth status` must be checked (it prints scopes, not the token). This revision does not read a token value. If `delete_repo` is listed, the gate ends with `gh repo delete`. If it is not listed, the operator deletes the scratch repository in the GitHub UI before the gate is done, and a 403 from `gh repo delete` is not success. One of those two delete paths is chosen before the scratch repository is created.
- **Alias curl gate (resolved).** This gate runs only after the production hold is lifted and the deployment of `MERGE_SHA` is the one serving production. `curl -fsSL` of `https://agent-factory-weld.vercel.app/install.sh` must return HTTP 200, a `#!` body, and bytes that `cmp` equal the committed `install.sh`. Failure rolls that deployment back and is not an informational note about deploy lag.
- **Dogfood (resolved).** This repository is the factory and the first consumer. The backlog item is implemented here, not in a downstream target repo.
- `package.json` already provides `tsx`, `typescript`, `zod`, and `node:test` via `npm test`. Hashing uses `node:crypto` `createHash("sha256")`. No new dependency.
- One tag constant lives in `src/lib/install-origin.ts`: `RELEASE_TAG = "v1.0.1"`. `generateInstallScript` bakes that value into the shell script. The shell does not read the environment to choose the tag.
- Release download URLs, both built in TypeScript and baked into the script:
  - latest script: `https://github.com/ankul01/agent-factory/releases/latest/download/install.sh`
  - pinned asset: `https://github.com/ankul01/agent-factory/releases/download/v1.0.1/<asset>`
  The documented install command uses `/latest/download/install.sh` only. Template and `SHA256SUMS` downloads inside that script use the pinned tag, so a newer release cannot mix checksums with an older script.
- `getTier1Templates`, `listTier1TemplatePaths`, `tier1AgentFactoryYaml`, `getBootstrapTemplates`, `INSTALL_KEY_ENV_RE`, `validateInstallKeyEnvFlag`, and `validateInstallProviderFlag` stay exported with their current signatures. `pinWorkflowRef` stays. `FACTORY_REF` and `FACTORY_WORKFLOW_REF` stay the strings already in the module (`v1` for the workflow ref). Do not change either constant.
- New export `getTier1ReleaseTemplates(): Record<string, string>` calls `getTier1Templates({ ref: "__AF_WORKFLOW_REF__", provider: "gemini", model: "__AF_MODEL__", runtime: "none" })`, then, in this order: replace the gemini code and fix block produced by `tier1AgentFactoryYaml` with a single line `  __AF_CODE_FIX_STAGES__`; replace remaining `provider: gemini` with `provider: __AF_PROVIDER__`; replace `runtime: none` in `pr-review.yml` only with `runtime: __AF_RUNTIME__`. Rename the returned keys to flat asset names. The config key is `agent-factory.yml`, not a dotted name. `pinWorkflowRef` already turns `@v1` into `@__AF_WORKFLOW_REF__` when `ref !== "v1"`.
- Flat release asset names (GitHub release assets have no directories): `agent-factory.yml`, `planner.yml`, `planner-revise.yml`, `trigger-coder.yml`, `pr-review.yml`, `code-fix.yml`, `SHA256SUMS`, `install.sh`. Destination map, applied only after `verify_assets` returns 0:

```text
agent-factory.yml -> .agent-factory.yml
planner.yml -> .github/workflows/planner.yml
planner-revise.yml -> .github/workflows/planner-revise.yml
trigger-coder.yml -> .github/workflows/trigger-coder.yml
pr-review.yml -> .github/workflows/pr-review.yml
code-fix.yml -> .github/workflows/code-fix.yml
FACTORY_REF stays ankul01/agent-factory/.github/workflows
groq default model is openai/gpt-oss-120b
```

- `SHA256SUMS` lists exactly those seven files (not itself), lowercase hex, two spaces, filename, newline, sorted by filename byte order: `agent-factory.yml`, `code-fix.yml`, `install.sh`, `planner-revise.yml`, `planner.yml`, `pr-review.yml`, `trigger-coder.yml`. The script checks the six templates only, using those asset names, before the destination map. A missing line, a non-64-hex digest, or a mismatch exits 1 before any clone, commit, or `gh` mutation. `install.sh`'s own line is for the operator `cmp`; the running script does not self-check.
- Checksum tool: `sha256sum` when `command -v sha256sum` succeeds, otherwise `shasum -a 256`. If neither exists, `die` before download. Compare digests as lowercase hex strings. No network retry. Every download uses `curl -fsSL --connect-timeout 15 --max-time 60`.
- Local fill runs only after a successful verify, on the mapped copies. Substitution is a fixed-token replace via `awk` and `ENVIRON` (not `sed` and not `eval`), so model ids that contain `/` (for example `openai/gpt-oss-120b` from `providers.json`) stay intact. Tokens and validated values: `__AF_PROVIDER__` ← `PROVIDER`; `__AF_MODEL__` ← `--model` after `validate_model_or_exit`, otherwise the provider default from a `provider_default_model` `case` generated from `providers.json` `defaultModel` the same way `provider_secret_env` is generated; `__AF_WORKFLOW_REF__` ← `REF` (only `v1.0.1`); `__AF_RUNTIME__` ← `RUNTIME`; `__AF_CODE_FIX_STAGES__` ← the four-line `code:` / `fix:` `gemini_cli` block when `PROVIDER` is `gemini`, otherwise the token line is deleted. Reject `RUNTIME` other than `none` or `python312` before any download. Existing provider, model, and `--key-env` checks stay. A deprecated `--ref` or `--allow-unpinned` does not change `REF`; fill always uses `v1.0.1`. The warning is printed after argument parsing and before `Stage 1/8`.
- `InstallScriptOptions.origin` is removed. `generateInstallScript()` takes no required fields (`releaseTag` optional, default `RELEASE_TAG`). Usage text and the `--key-stdin` example print the GitHub `/latest/download/install.sh` URL, not `$ORIGIN` and not a `vercel.app` host. `shellEscapeSingleQuoted` remains for baked constants.
- `src/lib/install-origin.ts` no longer exports `normalizeInstallHostname`, `buildTrustedInstallHostnames`, `canonicalInstallScriptOrigin`, `resolveInstallScriptOrigin`, `InstallOriginEnv`, or `InstallOriginInput`. Those exist only to embed a host in the script. Hostile `Host` / `x-forwarded-host` values cannot change the body once the body is constant. New exports: `RELEASE_TAG`, `GITHUB_RELEASES_LATEST_DOWNLOAD`, `githubReleaseAssetUrl(filename: string, tag?: string): string`. The file must contain no substring `vercel` (case-insensitive), including env field names `VERCEL_PROJECT_PRODUCTION_URL` and `VERCEL_URL`.
- `GET` in `src/app/install/route.ts` stays. Delete the local `resolveOrigin` helper when nothing else in the file uses it. Response headers stay: shell script content type with charset utf-8 and `Cache-Control: private, no-store`; template and JSON responses keep `Cache-Control: public, s-maxage=300`. Status codes stay 200, 400, and 404 with the same `{ error }` JSON shape.
- Tests that assert `https://agent-factory-weld.vercel.app`, `curl ... -G`, or `--help` printing `$ORIGIN/install.sh` are updated in `src/lib/install.test.ts`. Do not delete the other cases in that file, `src/lib/tier1-docs-parity.test.ts`, `src/lib/bootstrap-templates.test.ts`, or `engine/tests/test_tier1_github_only.py`. `npm test` must finish with zero failures and zero new skips. Do not edit `engine/tests/test_tier1_github_only.py`. TEST (e) still runs that one file: `cd engine && uv run pytest tests/test_tier1_github_only.py -v`. Do not run the rest of the engine suite.
- Regeneration entrypoint, new file `scripts/render-tier1-release.ts`, runnable with `npx tsx scripts/render-tier1-release.ts`. It writes `install.sh` (LF, mode `0755`), the six files under `release/tier1/`, and `release/tier1/SHA256SUMS`. A test fails if those bytes differ from a fresh render. Do not add a `package.json` script.
- Shell test seam: if `AF_INSTALL_SOURCE_ONLY=1`, the script defines functions and does not call `main`. Tests source it and call `verify_assets` and `fill_templates`. Unset, `main` runs as it does today. Do not add a download-base override.
- ADR-0004 stays: a missing API key does not fail the install after templates have verified. A checksum or download failure is not that case; it exits 1 and the `trap` removes temp dirs.
- No database, webhook, or status-machine change.

## 2. Scope and Non-Goals

- **In Scope:**
  1. Rewrite `src/lib/install-origin.ts` so its only job is the `v1.0.1` release URL constants, with no `vercel` substring. `githubReleaseAssetUrl` rejects `/`, `..`, and a leading dot.
  2. Change `generateInstallScript` so the script downloads the six templates and `SHA256SUMS` from `releases/download/v1.0.1/`, verifies the six templates under their asset names, maps `agent-factory.yml` onto the target config path, fills tokens locally, and writes `@v1.0.1` only. Keep `--ref` and `--allow-unpinned`. A `--ref` other than `v1.0.1`, and `--allow-unpinned`, each warn once and are ignored. Usage text is the GitHub `/latest/download/install.sh` command. The file name stays `install.sh`.
  3. Add `getTier1ReleaseTemplates` without changing `getTier1Templates` defaults. Returned keys are flat asset names, with the config key `agent-factory.yml`.
  4. Serve that script from `GET /install` with no host interpolation. Keep `?path=` and `?format=json`.
  5. Commit `install.sh` at the repo root and the six templates plus `SHA256SUMS` under `release/tier1/`, generated by `scripts/render-tier1-release.ts`. The config file in that directory is `agent-factory.yml`.
  6. Point guide lines 19, 23, and 26, rewrite guide line 15, and point the README Tier 1 table cell (line 16) at `https://github.com/ankul01/agent-factory/releases/latest/download/install.sh`.
  7. Extend `src/lib/install.test.ts` for byte equality, checksum rejection, exact tag substitution, the asset-to-target-config map, and absence of `vercel.app` in the script. Add `src/lib/install-legacy.test.ts` for the older command forms and the deprecated pin flags.
- **Non-Goals:**
  - No edits to `.github/workflows/**`, `src/proxy.ts`, `src/db/schema.ts`, root `.agent-factory.yml`, or `next.config.ts` (the `/install.sh` rewrite already exists).
  - No DNS or TLS for `engine-factory.app`.
  - No new GitHub Actions release workflow and no `gh release create` inside the implementation pull request. The production hold is a Vercel project Git setting, not a committed config file.
  - No moving or re-tagging `v1` or `v1.0.0`.
  - No change to Tier 2 README webhook examples, `src/lib/webhook.ts` `.vercel.app` host checks, or existing `*.test.ts` files other than `src/lib/install.test.ts`. The new file is `src/lib/install-legacy.test.ts`.
  - No engine changes and no new public route.
  - No change to the hand-pasted `@v1` YAML samples.
  - No removal of `--ref` or `--allow-unpinned`. That deletion is a later release.
  - No edit to `engine/factory_engine/stages/plan_review.py` or `.github/workflows/reusable-plan-review.yml` in this backlog item. The plan-review crash in run 49246570792 is recorded under Verification. The job that failed checks out factory code from `main`, so this plan branch cannot change the process that exits 1.

## 3. Acceptance Criteria

Dashboard letters below are the backlog letters. They stay **planned** until the implementation pull request and the operator gates run. Numbered criteria cite these letters. A criterion that prepares bytes for a later operator gate says so; it does not take over that gate's letter.

- **WHAT TO DO.**
  - (a) Produce `install.sh` with `generateInstallScript` and commit it at the repo root.
  - (b) Create GitHub Release `v1.0.1` (next unused tag; never reuse or move `v1` or `v1.0.0`). Attach `install.sh`, the six Tier 1 templates, and `SHA256SUMS` of every attached asset. The config asset name is `agent-factory.yml` (no leading dot).
  - (c) Replace the `vercel.app` string in `src/lib/install-origin.ts` with the GitHub Releases URL pattern (`/releases/latest/download` and `/releases/download/<tag>`). Change `fetch_template` so it downloads `<releases-url>/<template-file>`, checks it against `SHA256SUMS`, and fills provider, model, ref, and runtime locally. The script writes its own exact release tag `@v1.0.1`, not `@v1`.
  - (d) Keep the file name `install.sh` unchanged.
- **SUCCESS CRITERIA.**
  - (a) Zero occurrences of `vercel.app` or `vercel` in the install command and in `src/lib/install-origin.ts`. `grep -in vercel src/lib/install-origin.ts` prints nothing. A grep of the Tier 1 install command in `docs/guides/tier1-github-only.md` shows the same.
  - (b) The install command resolves to a GitHub Releases asset URL (`github.com/ankul01/agent-factory/releases/...`).
  - (c) An end-to-end run of the install command on a clean machine against a fresh test repo produces a working install: the scaffold is on the default branch; all five workflows are registered; the provider secret slot exists; the workflow-permission step still runs (its warning text stays).
  - (d) `npm test` passes with zero failures and zero new skips.
  - (e) The six templates are assets in the release and are generated into the target repo by the install.
- **TEST CASES.**
  - (a) **Unit:** `src/lib/install-origin.ts` contains no `vercel.app` string.
  - (b) **Unit:** `src/lib/install-origin.ts` contains the GitHub Releases URL pattern `https://github.com/ankul01/agent-factory/releases/`.
  - (c) **Integration:** `curl -fsSL -o /dev/null -w '%{http_code}'` of the install URL returns `200` after redirects, and the body starts with a `#!` shebang.
  - (d) **Integration:** the downloaded script is byte-identical to the committed `install.sh` (`cmp` or SHA-256).
  - (e) **Regression:** the existing Tier 1 suite still passes. That covers `src/lib/install.test.ts` (extended, not gutted), `src/lib/tier1-docs-parity.test.ts` (not edited), and `engine/tests/test_tier1_github_only.py` (not edited). `npm test` covers `src/lib/install.test.ts`, `src/lib/install-legacy.test.ts`, and `src/lib/tier1-docs-parity.test.ts`. The implementation pull request also runs that one engine file and does not run the rest of the engine suite.

1. **Install command (SUCCESS a, b; TEST a, b).** `docs/guides/tier1-github-only.md` contains exactly three install `curl` lines, on lines 19, 23, and 26, each starting with `curl -fsSL` and `https://github.com/ankul01/agent-factory/releases/latest/download/install.sh`, then the existing `--repo` argument, preserving the suffixes already on lines 23 and 26. Line 15 no longer tells the reader to replace the host. The README Tier 1 table cell on line 16 contains that same URL and does not contain `vercel.app`. A case-insensitive search of `src/lib/install-origin.ts` finds no `vercel`, which covers TEST (a)'s `vercel.app` check and the stronger no-`vercel` rule in Assumptions.
2. **Committed script matches the generator (WHAT TO DO a, d).** `install.sh` at the repo root is byte-identical to `generateInstallScript()` (LF, shebang `#!/bin/sh`, mode `100755`). The file name is `install.sh`. It contains `https://github.com/ankul01/agent-factory/releases/download/v1.0.1/` and `https://github.com/ankul01/agent-factory/releases/latest/download/install.sh`. It does not contain `vercel.app`, `$ORIGIN/install`, or `curl` with `-G`. It does not contain a leading-dot asset name in a download URL. The operator `cmp` in TEST (d) compares the downloaded release asset to this file.
3. **Checksum gate (WHAT TO DO b sums, WHAT TO DO c check; not TEST c).** Sourcing `install.sh` with `AF_INSTALL_SOURCE_ONLY=1` and calling `verify_assets` on a temp dir returns 0 when the six template digests match `SHA256SUMS`, including the line for `agent-factory.yml`. Flipping one byte of `planner.yml` makes `verify_assets` exit non-zero. A sums file missing `planner.yml` exits non-zero. Do not accept a dotted config filename in `SHA256SUMS`; the listed name is `agent-factory.yml`. No git remote is contacted.
4. **Exact version pin (WHAT TO DO c).** After `fill_templates` with default flags, each of the five workflow files contains the factory reusable-workflow reference and `@v1.0.1`, and does not contain the token `__AF_WORKFLOW_REF__` or a `uses:` pin of `@v1` that is not `@v1.0.1`. The config file written in the target repo came from asset `agent-factory.yml`. `--provider groq` writes `provider: groq` and the groq default model from `providers.json` into that config file and does not write the `gemini_cli` code and fix block. `--provider gemini` writes that block. `--runtime python312` writes `runtime: python312`. `--runtime node22` exits non-zero before any file write. `--ref v1.0.1` writes `@v1.0.1` and prints no deprecation warning. Other refs and `--allow-unpinned` are criterion 10 and the legacy test, not failures.
5. **Alias route, in-PR stand-in for TEST (c) and TEST (d).** `GET /install` and the rewritten `/install.sh` path return 200, the shell script content type with charset utf-8, and `Cache-Control: private, no-store`, and a body equal to `generateInstallScript()` even when `Host` and `x-forwarded-host` are `evil.example.com`. The body does not contain `evil.example.com`. `GET /install?format=json` and `GET /install?path=.github/workflows/planner.yml` still return 200 and `Cache-Control: public, s-maxage=300`. Unknown `path`, `path=%`, bad `runtime`, bad `ref`, bad `model`, and bad `provider` still return 404 or 400 with the current error substrings (`Unknown template path`, `Invalid runtime`, `Invalid ref`, `Invalid model`, `Unknown provider`). The live TEST (c) and TEST (d) curls stay in criterion 8.
6. **Release asset bytes on disk (WHAT TO DO a, b, prepared; not TEST e).** Create `release/tier1/` with the six tokenized templates and `SHA256SUMS`. The config template path is `release/tier1/agent-factory.yml`. Re-running `npx tsx scripts/render-tier1-release.ts` changes nothing. `SHA256SUMS` digests match those files and the root `install.sh`. Tokens `__AF_PROVIDER__`, `__AF_MODEL__`, `__AF_WORKFLOW_REF__`, `__AF_RUNTIME__`, and `__AF_CODE_FIX_STAGES__` are present in the unfilled templates. `getTier1Templates({ ref: "v2", provider: "groq" })` still pins `@v2`, and `getBootstrapTemplates("python-local")` still pins `@v1`. Uploading these bytes is WHAT TO DO (b), criterion 7. Generating them into a target repo is SUCCESS (e), criterion 9.
7. **Release on the merge commit, before production promotion (WHAT TO DO b; operator gate).** Production builds of `main` are paused before merge (Ignored Build Step `exit 0`). `MERGE_SHA` is the merge commit. `gh release create v1.0.1 --target "$MERGE_SHA"` creates a non-draft release. `gh release view v1.0.1` exits 0. Each of the eight asset URLs returns HTTP 200, and the config asset URL path ends in `/agent-factory.yml`. Do not pass `--target main`. If the view fails, do not promote `MERGE_SHA`. This criterion is not an `npm test` gate.
8. **Live install URLs (TEST c, TEST d; operator gate).** TEST (c) and TEST (d) apply to the documented install asset and to the alias. `curl -fsSL` of `https://github.com/ankul01/agent-factory/releases/download/v1.0.1/install.sh` returns HTTP 200 after redirects, the body starts with `#!`, and `cmp` matches the committed `install.sh`. The same three checks pass for `https://agent-factory-weld.vercel.app/install.sh` only after `MERGE_SHA` is the production deployment. Alias failure rolls that deployment back. This criterion is not an `npm test` gate.
9. **End-to-end install (SUCCESS c, SUCCESS e; operator gate).** Prerequisite: `gh auth status` is checked for `delete_repo` before the scratch repository is created. If the scope is present, `gh repo delete` removes it. If the scope is absent, the operator deletes it in the GitHub UI before this criterion is done. Download `https://github.com/ankul01/agent-factory/releases/download/v1.0.1/install.sh` and run that file against a scratch repository the operator creates, with `--yes` and the zero-key secret-slot flag pointed at the scratch repository. Exit code is 0. The scaffold is on the scratch repo's default branch. The target config file exists and its bytes match the filled `agent-factory.yml` asset. The five workflow files exist in the target workflows directory. Each contains `@v1.0.1` and does not contain a `uses:` pin of `@v1` that is not `@v1.0.1`. `gh workflow list` shows those five caller workflows. `gh secret list` shows the provider secret name. The workflow-permission step ran (warning text unchanged). Then the scratch repository is deleted with `gh repo delete` when `delete_repo` is present, otherwise in the GitHub UI. `--dry-run` does not satisfy this criterion. TEST (c) is criterion 8, not this run.

10. **Legacy commands (#84 Constraints; TEST c, TEST e; SUCCESS b).** Older commands keep using `curl -fsSL https://agent-factory-weld.vercel.app/install.sh | sh -s -- <flags>`. TEST (c) is that this alias still returns HTTP 200 and a `#!` body. Each form below exits 0, writes `@v1.0.1` into the five caller workflows, and both the script body and the script's stdout and stderr contain no `vercel.app` (SUCCESS b: the install that runs is the GitHub Releases asset, not a Vercel-hosted script). The `curl` command text itself contains the alias host; judge the script output, not that command line. TEST (e) includes `src/lib/install-legacy.test.ts` under `npm test`. The forms are: `--repo OWNER/REPO`; `--yes --key-env NAME`; `--yes --placeholder-secret`; `--provider SLUG --model ID --runtime python312` (and the default `none`); `--create`; `--force`; `--ref v1.0.1`. Those forms print no deprecation warning. `--ref v1`, `--ref v1.0.0`, `--ref v2`, `--ref main`, and `--allow-unpinned` each print their one warning and still exit 0 with `@v1.0.1`. `--help` lists `--ref` and `--allow-unpinned` and marks both deprecated. Unsafe `--ref` values and unknown options still exit non-zero before download. This live curl is an operator gate. The in-PR half is the new test file, which does not contact GitHub.

## 4. Proposed Implementation Steps

Protected paths that must not be modified: `.github/workflows/**`, `src/proxy.ts`, `src/db/schema.ts`, root `.agent-factory.yml`. Also leave `next.config.ts`, `engine/**`, and `src/db/**` untouched. Do not push `main` from the implementation pull request. Do not create tag `v1.0.1` in that pull request.

| Step | File | Change | Traces to |
| --- | --- | --- | --- |
| 1 | `src/lib/install-origin.ts` | Replace the module. Remove the host allowlist and the `agent-factory-weld.vercel.app` constant. Export `RELEASE_TAG`, `GITHUB_RELEASES_LATEST_DOWNLOAD`, and `githubReleaseAssetUrl`. `githubReleaseAssetUrl` rejects a filename containing `/`, `..`, or a leading dot, and returns `https://github.com/ankul01/agent-factory/releases/download/${tag}/${filename}` with default tag `RELEASE_TAG`. `agent-factory.yml` is a valid filename. `GITHUB_RELEASES_LATEST_DOWNLOAD` is `https://github.com/ankul01/agent-factory/releases/latest/download` with no trailing slash. | WHAT TO DO (c); SUCCESS (a), (b); TEST (a), (b) |
| 2 | `src/lib/bootstrap-templates.ts` | Add `getTier1ReleaseTemplates` only, using the token algorithm in Assumptions, and rename keys to the flat asset names. Do not change `getTier1Templates`, `listTier1TemplatePaths`, `tier1AgentFactoryYaml`, `pinWorkflowRef`, or `getBootstrapTemplates`. | WHAT TO DO (b) asset bytes, (c) local fill; SUCCESS (e) templates the install will write |
| 3 | `src/lib/generate-install-script.ts` | Keep the existing exports and the file's role as the generator of `install.sh`. Drop `origin` from `InstallScriptOptions`. Bake `RELEASE_TAG` and the two GitHub URL forms. Replace `fetch_template`'s `-G "$ORIGIN/install"` query with downloads of flat assets from `githubReleaseAssetUrl`, including `agent-factory.yml`. Add `verify_assets` and `fill_templates`. Apply the destination map only after verify. Default `REF` used for fill and download is the baked tag. Keep `--ref` and `--allow-unpinned`: a value other than `v1.0.1`, and `--allow-unpinned`, each print one stderr warning before `Stage 1/8` and do not change the pin. `--help` still lists both and marks them deprecated. Unsafe refs and unknown options still call `die`. Add the `RUNTIME` enum check next to the other validators. Add the `AF_INSTALL_SOURCE_ONLY` guard around `main`. Keep stages 1–8, the API-key non-failure path, `--dry-run`, `--force`, traps, and `provider_secret_env`. Generate `provider_default_model` from `getProviderRegistry()`. Usage and `--key-stdin` help use the `/latest/download/install.sh` URL. The file this module generates is still named `install.sh`. | WHAT TO DO (c), (d); SUCCESS (a), (b) |
| 4 | `src/app/install/route.ts` | In the no-`path` branch, `return new NextResponse(generateInstallScript(), { headers })` with the existing shell headers. Remove `resolveOrigin` if unused. Leave `parseTemplateQuery`, `templateQuerySchema` default `ref` `"v1"`, `getTier1Templates`, the existing 400 and 404 handling, and cache headers as they are. | In-PR stand-in for TEST (c), (d); preserved HTTP invariants |
| 5 | `scripts/render-tier1-release.ts` | New file. Create it by calling `generateInstallScript()` and `getTier1ReleaseTemplates()`, write `install.sh` and `release/tier1/*` (config asset `release/tier1/agent-factory.yml`), then write `SHA256SUMS` with `node:crypto`. Refuse to continue if `githubReleaseAssetUrl` would not name each file. | WHAT TO DO (a), (b) bytes |
| 6 | `install.sh`, `release/tier1/**` | Generated outputs of step 5. Commit them. `git update-index --chmod=+x install.sh`. Do not hand-edit. | WHAT TO DO (a), (d); WHAT TO DO (b) bytes |
| 7 | `src/lib/install.test.ts` | Update the origin, `--help`, and `fetch_template` assertions. Add: file-vs-generator `cmp` via `readFileSync`; `release/tier1/SHA256SUMS` matches `createHash` and lists `agent-factory.yml`; source-only `verify_assets` good and tampered; `fill_templates` exact tag, groq model, gemini code block, runtime reject; `GET` spoofed host body has no `vercel.app` and no `evil.example.com`. Do not assert that a non-`v1.0.1` `--ref` or `--allow-unpinned` exits non-zero; that coverage moves to `src/lib/install-legacy.test.ts`. Keep every unrelated test in this file (key-env, provider slugs, JSON model slash, `path=%`, runtime 400, ref/model injection). Do not edit `src/lib/tier1-docs-parity.test.ts` or `engine/tests/test_tier1_github_only.py`. | TEST (a), (b), (e); SUCCESS (d); WHAT TO DO (c) unit coverage |
| 8 | `docs/guides/tier1-github-only.md`, `README.md` | Replace the `curl` host on guide lines 19, 23, and 26 only. Rewrite line 15, which has no `vercel` substring, so it does not say to replace the host. Add the one-sentence `@v1.0.1` installer pin note. In `README.md`, change only the Tier 1 table cell on line 16 so the visible command is the GitHub Releases URL. Do not edit Tier 2, the `@v1` quickstart YAML, or the guide's pasted workflows. | SUCCESS (a), (b) |
| 9 | `src/lib/install-legacy.test.ts` | New file, picked up by `npm test`. No new `package.json` script and no network. Run the committed `install.sh` with `curl`, `gh`, and `git` replaced by stubs on `PATH` (or the source-only seam plus the flag parser and `fill_templates`) so GitHub is not contacted. Assert: the legacy forms in criterion 10 exit 0, write `@v1.0.1`, contain no `vercel.app`, and print no deprecation warning; `--ref v1`, `--ref v1.0.0`, `--ref v2`, `--ref main`, and `--allow-unpinned` each warn once on stderr before any `Stage` line and still install `@v1.0.1`; passing both deprecated options prints two warnings, one each; `--help` exits 0 and its `--ref` and `--allow-unpinned` lines say deprecated; `--ref '..'`, a ref that contains a space, a ref outside the allowed character set, and an unknown option each exit non-zero before a file write. | #84 Constraints; TEST (c), (e); SUCCESS (b) |

**Implementation commit messages**

The implementation pull request uses these subjects, in this order, one commit per step group. The parenthetical letters are the dashboard letters from section 3. Do not cite the withdrawn remapping (checksum as TEST c, `npm test` as TEST d, sums file as TEST e).

1. `feat: replace vercel host with v1.0.1 release URLs (WHAT TO DO c; SUCCESS a, b; TEST a, b)` — step 1.
2. `feat: add tokenized Tier 1 release templates (WHAT TO DO b, c; SUCCESS e)` — step 2.
3. `feat: verify SHA256SUMS and keep the install.sh name (WHAT TO DO c, d; SUCCESS a, b)` — step 3.
4. `fix: serve install.sh with no host interpolation (TEST c, d unit stand-in)` — step 4.
5. `chore: commit generated install.sh and release/tier1 assets (WHAT TO DO a, b, d)` — steps 5 and 6.
6. `test: cover release install script under the dashboard letters (SUCCESS d; TEST a, b, e)` — step 7.
7. `docs: point the Tier 1 install command at GitHub Releases (SUCCESS a, b)` — step 8.
8. `test: keep legacy install flags on the v1.0.1 pin (Constraints; TEST c, e; SUCCESS b)` — step 9.

**Preserved invariants**

- `GET /install?path=` and `?format=json` status codes, `{ error }` JSON, Zod defaults (`ref` `v1`, `provider` `gemini`, `runtime` `none`), and `Cache-Control: public, s-maxage=300`.
- Shell content type and `Cache-Control: private, no-store` on the script response.
- Public paths `/install` and `/install.sh` remain public. Do not edit `src/proxy.ts`. No new route is added to `PUBLIC_EXACT_PATHS`.
- Install still exits 0 when no API key is provided, after a successful template verify (`docs/decisions/0004-no-fail-install-without-api-key.md`). The zero-key secret-slot flag, `--key-stdin`, and `--key-env` behavior stay. Keys are never taken from argv.
- `getBootstrapTemplates` and `getTier1Templates({ ref: "v1" })` still emit `@v1`. Moving tag `v1` is not part of this change.
- The existing tier1 branch name, skip-without-`--force`, empty-repo push to `main`, and workflow-permission warning text stay.

**Negative / out-of-order cases**

- Spoofed `Host` or `x-forwarded-host`: script body unchanged, no attacker host written into `uses:` or `curl` lines.
- `curl` non-zero, HTTP 404/401/403 from the asset host, or timeout: exit 1, temp dirs removed, no `git commit`. This includes the window before tag `v1.0.1` exists, which is why the alias must not stay live until `gh release view v1.0.1` succeeds.
- Tampered template, truncated download, or `SHA256SUMS` line that is not 64 hex digits: exit 1 before fill and before clone.
- Unknown `--provider`, unsafe `--ref` (see the pinned-install assumption), illegal `--model`, empty `--key-env`, or `--runtime` outside `none|python312`: exit 1 before download. A deprecated `--ref` or `--allow-unpinned` does not take this path: one warning, then install `v1.0.1`, exit 0.
- `--dry-run`: no `curl` and no checksum success claim. Not an end-to-end pass.
- Re-running the installer on a repo that already has the scaffold: same skip message unless `--force`.
- `GET /install?path=` with a ref, model, or runtime the route already rejects: still 400, body not written to a target repo (the route never writes files).
- Operator release mistake: if `v1.0.1` already exists on a commit other than the intended merge commit, stop. Do not delete or move `v1` or `v1.0.0`. Cut `v1.0.2` only as a new tag plus a new committed `RELEASE_TAG`, in a follow-up PR.
- Alias deployed while the release is missing: this is a skipped hold, not the planned path. Roll the Vercel deployment back. Do not leave both install commands returning 404. Leave Ignored Build Step at `exit 0` until a release on `MERGE_SHA` exists.

## 5. Verification, Risks & Rollback

- **Verification:**
  - Implementation PR (touches `src/` and docs, not `engine/`). SUCCESS (d) and TEST (e) are this list. They do not create the release, do not prove SUCCESS (c), and do not run TEST (c) or TEST (d):
    ```bash
    npx tsx scripts/render-tier1-release.ts
    git diff --exit-code -- install.sh release/tier1
    npm run lint
    npx tsc --noEmit
    npm run build
    npm test
    cd engine && uv run pytest tests/test_tier1_github_only.py -v
    ```
  - Confirm `git ls-files -s install.sh` shows mode `100755`.
  - `grep -in vercel src/lib/install-origin.ts` prints nothing (TEST a).
  - `grep -n 'https://github.com/ankul01/agent-factory/releases/' src/lib/install-origin.ts` prints the URL pattern (TEST b).
  - `grep -n vercel.app install.sh` prints nothing. On `docs/guides/tier1-github-only.md`, a case-sensitive `grep -n vercel` prints nothing after lines 19, 23, and 26 are updated. Line 3 may still contain the word `Vercel`.
  - Do not run the rest of the engine suite. Do not run `actionlint`. No workflow file changes. The one pytest file above is TEST (e) and is not edited.
  - **Required operator gate (WHAT TO DO b, production hold, then release on the merge SHA).** Before merging the implementation pull request, set the Vercel project's Ignored Build Step to `exit 0` and record the previous value. Do not commit that setting. After the merge is on `origin/main`:
    ```bash
    git fetch origin main
    MERGE_SHA=$(git rev-parse origin/main)
    git checkout "$MERGE_SHA"
    gh release create v1.0.1 --target "$MERGE_SHA" --title "v1.0.1" --notes "Tier 1 install.sh and checksummed templates." \
      install.sh \
      release/tier1/agent-factory.yml \
      release/tier1/planner.yml \
      release/tier1/planner-revise.yml \
      release/tier1/trigger-coder.yml \
      release/tier1/pr-review.yml \
      release/tier1/code-fix.yml \
      release/tier1/SHA256SUMS
    gh release view v1.0.1
    ```
    Do not pass `--target main`. Asset names must be the basenames, so the config asset is `agent-factory.yml`. Do not mark the release as a draft if `/latest/download` must resolve. `gh release view v1.0.1` must exit 0, and each asset URL must return HTTP 200, while production is still the previous deployment. Only then restore the Ignored Build Step and redeploy `MERGE_SHA` to production (dashboard Redeploy, or `vercel deploy --prod` from that SHA). Restoring the setting does not by itself rebuild the skipped push. Do not push an extra commit. If the view fails, leave the skip in place and do not promote `MERGE_SHA`.
  - **Required operator gate (TEST c, TEST d, after that deploy is production):**
    ```bash
    curl -fsSL -o /tmp/af-release.sh -w '%{http_code}\n' https://github.com/ankul01/agent-factory/releases/download/v1.0.1/install.sh
    cmp /tmp/af-release.sh install.sh
    curl -fsSL -o /tmp/af-alias.sh -w '%{http_code}\n' https://agent-factory-weld.vercel.app/install.sh
    cmp /tmp/af-alias.sh install.sh
    ```
    Expected for both: HTTP 200, first line `#!`, and `cmp` success. The release-asset curl can run as soon as `gh release view v1.0.1` succeeds. The alias curl runs only after `MERGE_SHA` is production. Alias failure rolls the deployment back.
  - **Required operator gate (SUCCESS c, SUCCESS e).** Prerequisite: before creating the scratch repo, `gh auth status` is checked for `delete_repo`. Download the release asset, not the working tree, and run a real install against a scratch repo. Check the scaffold on the default branch, the target config file, the five workflows, `@v1.0.1` in each workflow, `gh workflow list`, `gh secret list`, and that the workflow-permission step ran. If `delete_repo` is present, `gh repo delete` removes the scratch repo. If it is absent, delete that repo in the GitHub UI. Either way the repo is gone before this gate is done. `--dry-run` does not meet this gate. This gate is not TEST (c).
    ```bash
    gh auth status
    curl -fsSL -o /tmp/af-install.sh https://github.com/ankul01/agent-factory/releases/download/v1.0.1/install.sh
    cmp /tmp/af-install.sh install.sh
    sh /tmp/af-install.sh --repo OWNER/SCRATCH --yes --placeholder-secret # do not rename this flag
    gh repo delete OWNER/SCRATCH --yes
    ```
    The `sh` command is the real install. Do not point it at a repository that is not the scratch repo. Do not print the token. Run `gh repo delete` only when `gh auth status` lists `delete_repo`; otherwise delete `OWNER/SCRATCH` in the GitHub UI.
  - **Required operator gate (criterion 10: #84 Constraints, TEST c, TEST e, SUCCESS b).** After the alias curl in TEST (c) and TEST (d) has passed, run the older command shape against scratch repositories. Each command must exit 0. Each target workflow must contain `@v1.0.1` and must not contain a `uses:` pin of `@v1` that is not `@v1.0.1`. The script downloaded from the alias must not contain `vercel.app`. Captured stdout and stderr from each `sh` process must not contain `vercel.app`. Do not count the `curl` command text. The forms that are not deprecated must not print `Warning:`. Use a distinct scratch repo per form, then delete it the same way as the end-to-end gate. Set `AF_LEGACY_KEY` to a placeholder in the environment and do not print it. `--key-env` reads that name; the key is not an argument.
    ```bash
    ALIAS=https://agent-factory-weld.vercel.app/install.sh
    # no deprecation warning:
    curl -fsSL "$ALIAS" | sh -s -- --repo OWNER/SCRATCH-A --yes --placeholder-secret
    curl -fsSL "$ALIAS" | sh -s -- --repo OWNER/SCRATCH-B --yes --key-env AF_LEGACY_KEY
    curl -fsSL "$ALIAS" | sh -s -- --repo OWNER/SCRATCH-C --yes --placeholder-secret --provider groq --model openai/gpt-oss-120b --runtime python312
    curl -fsSL "$ALIAS" | sh -s -- --repo OWNER/SCRATCH-D --yes --placeholder-secret --create
    curl -fsSL "$ALIAS" | sh -s -- --repo OWNER/SCRATCH-A --yes --placeholder-secret --force
    curl -fsSL "$ALIAS" | sh -s -- --repo OWNER/SCRATCH-E --yes --placeholder-secret --ref v1.0.1
    # one warning each, then the same v1.0.1 install:
    curl -fsSL "$ALIAS" | sh -s -- --repo OWNER/SCRATCH-F --yes --placeholder-secret --ref v1
    curl -fsSL "$ALIAS" | sh -s -- --repo OWNER/SCRATCH-G --yes --placeholder-secret --allow-unpinned --ref main
    ```
    `--help` on the downloaded script exits 0 and marks `--ref` and `--allow-unpinned` deprecated. That check can be local (`sh /tmp/af-alias.sh --help`) and does not need a scratch repo. `npm test` already runs `src/lib/install-legacy.test.ts` (TEST e); this operator list is the live half. Delete every scratch repo before the gate is done.

- **Plan-review run 49246570792 (cause, not fixed by this plan):**
  - `plan-review-on-pr / plan-review` exited 1 because `factory-engine review-plan` raised `subprocess.CalledProcessError`. The command was `git ls-tree -r --name-only main` in `_list_base_tree_files` (`engine/factory_engine/stages/plan_review.py`), and git exited 128.
  - The reusable workflow checks out the pull request head with `ref` set to the `plan/` branch and `fetch-depth: 0`. That checkout does not create a local `main` ref, so `git ls-tree main` is not a valid object name. The failure happens before a verdict comment.
  - The job runs `reusable-plan-review.yml` at `@main` and checks out the engine from `factory_ref` (default `main`). A commit on this plan branch does not change the process that failed. Fixing it means a change on `main`: fetch the base ref (bounded, one attempt) before `git ls-tree`, and do not treat a missing ref as an empty tree. This backlog item does not make that change. Protected workflow files stay untouched. Until that fix is on `main`, re-running plan-review on this pull request exits 1 again for the same reason.

- **Risks & Mitigations:**
  - **Auth / public script.** `/install` stays unauthenticated by the existing proxy allowlist. The new body is static and contains no API keys, webhook secrets, or `NEXT_PUBLIC_*` values. Checksums detect a corrupted asset; they do not authenticate GitHub. Users still trust `github.com` the way they trusted the Vercel host.
  - **Supply chain.** There is no `AF_RELEASE_BASE` override. Tests use `AF_INSTALL_SOURCE_ONLY` or PATH stubs and local files only. Fill happens after verify so a checksum cannot be computed over already-substituted YAML. A deprecated `--ref` cannot point the filled workflows at a tag other than `v1.0.1`; the warning says it is ignored.
  - **Dot-prefixed asset.** Uploading `.agent-factory.yml` can be renamed by GitHub and 404. The asset name is `agent-factory.yml`. The script renames it only after verify, on the target repo.
  - **Both commands 404.** The new script and the alias both download `v1.0.1` assets. Pausing production promotion until `gh release view v1.0.1` succeeds on `MERGE_SHA` keeps the live alias on the previous script. Rollback remains only if that hold was skipped.
  - **Tag immutability.** `v1` and `v1.0.0` stay where they are. `RELEASE_TAG` is a full semver tag, not `v1`. If `v1.0.1` appears on the wrong commit before the operator runs `gh release create`, they must not force-move it.
  - **Backward compatibility.** Dynamic `?path=` clients keep `@v1` when they omit `ref`. New installs pin `@v1.0.1`, so they do not follow a future move of tag `v1`. That is intentional. The old curl URL keeps returning the previous shell script while Ignored Build Step skips `main`. It returns the new script only after the release view has succeeded and `MERGE_SHA` has been promoted.
  - **Schema.** No Drizzle change and no `drizzle-kit push`.
  - **Timeouts.** Asset `curl` calls use a 15s connect timeout and a 60s total timeout, one attempt. A hung release CDN cannot stall past 60s per file.
  - **Drift.** The byte-equality test is the guard against editing `install.sh` by hand. `providers.json` edits require re-rendering so the baked provider `case` arms stay in sync.
  - **POSIX.** `awk` token replace avoids `sed` delimiter bugs. `sha256sum` or `shasum` covers Debian and macOS. Missing both fails closed.
  - **Release from the feature branch.** Creating `v1.0.1` from the plan branch or the implementation branch would make `/latest` point at a commit that is not the merge. Those pull requests must not create the release. The operator creates it with `--target "$MERGE_SHA"` while production promotion is paused, and only then promotes that SHA.
  - **Scratch-repo delete.** `repo` scope does not include `delete_repo`. Without `delete_repo`, `gh repo delete` returns 403 and the scratch repo remains. The operator checks `gh auth status` before creating the scratch repo and either uses a token that lists `delete_repo` or deletes the repo in the GitHub UI. The gate is unfinished while the scratch repo still exists.

- **Rollback:**
  - If the release was not created and production was not promoted: restore the previous Ignored Build Step only after deciding not to deploy `MERGE_SHA`, or leave the skip until a revert of the implementation pull request is what `main` points at. The previous Vercel deployment keeps serving the old generator at `/install.sh`. No tag moves.
  - If the hold was skipped and the new alias is production while `gh release view v1.0.1` fails: roll the Vercel deployment back first, so `/install.sh` serves the previous generator. Do not leave the new script live against a missing release.
  - If `v1.0.1` was created and must be abandoned: leave the tag in place. Ship a new PR that sets `RELEASE_TAG` to the next unused patch, regenerate assets, merge under the same production hold, and `gh release create` that new tag with `--target` set to that later merge SHA. `/latest/download/install.sh` follows the newest release. Do not delete or move `v1.0.1`, `v1.0.0`, or `v1`.
  - Revert does not require a database migration. Restoring the previous Ignored Build Step is an operator dashboard change, not a committed file. Redeploying the previous commit restores the previous `/install` body.
