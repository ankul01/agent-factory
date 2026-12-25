---
plan_id: 20261225-124537-stop-silent-gemini-default-warn-non-gemi
status: draft
created_at: 2026-12-25T12:45:37Z
requirement: "Stop the silent Gemini installer default, warn non-Gemini users about coder keys before Stage 3, write explicit gemini_cli code/fix stages, and pin a new release tag that contains qa-test.yml and reusable-qa-test.yml."
---

> **Human Review Required:** This plan is a draft. Review the Markdown, then merge only when you approve this exact version for implementation. Reply with `/revise` to change a recommended default below.

# Stop silent Gemini default, warn non-Gemini installs, and pin a QA-capable release

Sequence: **3 of 4**. Sequence #2 has landed on `main` (PR #102). Implement only after that merge, and do not run this change in parallel with any other work that regenerates `release/tier1/SHA256SUMS`.

Current installer behavior, verified on this tree:

- `src/lib/install-origin.ts` exports `RELEASE_TAG = "v1.0.1"`. `generateInstallScript()` bakes that value into `PINNED_REF` and `RELEASE_DOWNLOAD_BASE`.
- Generated `install.sh` sets `DEFAULT_PROVIDER='gemini'` and initializes `PROVIDER="$DEFAULT_PROVIDER"` before flags, so `curl | sh` without `--provider` silently configures Gemini.
- `fill_templates` writes the `gemini_cli` code/fix block only when `PROVIDER` is `gemini`. Other providers leave `AF_CODE_FIX_STAGES` empty, so the engine later uses `DEFAULT_ORDER = ["cursor", "gemini_cli"]` from `engine/factory_engine/coders/router.py`.
- `stage8_coder_secret_hint` prints the `GEMINI_API_KEY` or `CURSOR_API_KEY` note only at Stage 8.
- `release/tier1/qa-test.yml` is downloaded and filled, and `release/tier1/SHA256SUMS` already lists `qa-test.yml` in this repo. Published GitHub Release `v1.0.1` assets are `agent-factory.yml`, `code-fix.yml`, `install.sh`, `planner-revise.yml`, `planner.yml`, `pr-review.yml`, `SHA256SUMS`, and `trigger-coder.yml`. There is no `qa-test.yml` asset. Tags `v1.0.1` and `v1` omit the QA reusable workflow that `main` already ships.
- `release/tier1/agent-factory.yml` ends with the bare fill-token line `  __AF_CODE_FIX_STAGES__`. That unfilled template is intentionally not valid YAML until `fill_templates` runs.

## 1. Clarifying Questions and Assumptions

### Clarifying Questions

- When a TTY is available and `--provider` is omitted, how should the prompt accept input, and what happens on empty or invalid input? *(Recommended default: print the six slugs from `providers.json`, read one line from `/dev/tty`, accept only an exact valid slug, and exit non-zero on empty or invalid input. Do not fall back to `gemini`. `--yes` still skips the prompt and fails without `--provider`.)*
- Non-Gemini installs currently omit `stages.code` / `stages.fix`, so the engine uses `DEFAULT_ORDER` (`cursor` then `gemini_cli`). Writing `provider: gemini_cli` makes `resolve_coder_routes` use only that provider. Should this PR keep Cursor-first routing for non-Gemini installs? *(Recommended default: follow the requirement and write the same explicit `gemini_cli` code/fix block for every provider, matching today’s Gemini scaffold. Do not change `engine/`. Document that Cursor remains available by editing the target repo factory config.)*
- Should `GET /install?format=json` / `?path=` and `getTier1Templates()` also stop defaulting to Gemini and start writing explicit `gemini_cli` stages for non-Gemini providers? *(Recommended default: no. Leave `src/app/install/route.ts`, `getTier1Templates()`, dashboard bootstrap, and `providers.json` `defaultProvider` unchanged. Change only the shell installer path. Tier 2 dashboard behavior stays the same.)*
- After this PR merges, Vercel will serve an `install.sh` that pins `v1.1.0` before that GitHub Release exists. Should the maintainer pause production promotion until `v1.1.0` is published and `v1` is moved? *(Recommended default: yes. Document that as a manual maintainer step after merge. The PR itself must not create the release or move tags. Until publish, the new installer guard fails closed with a clear missing-`qa-test.yml` message.)*

### Assumptions

- `RELEASE_TAG` in `src/lib/install-origin.ts` remains the single source of truth. Set it to `"v1.1.0"`. `generateInstallScript()` continues to bake `options.releaseTag ?? RELEASE_TAG`. Do not add a second hardcoded tag in the shell generator.
- Valid provider slugs stay exactly `gemini`, `openai`, `groq`, `nvidia`, `xai`, `openrouter` from `providers.json` via `listProviderSlugs()`. Secret names stay `GEMINI_API_KEY`, `OPENAI_API_KEY`, `GROQ_API_KEY`, `NVIDIA_API_KEY`, `XAI_API_KEY`, `OPENROUTER_API_KEY`.
- Existing exports stay intact: `generateInstallScript`, `InstallScriptOptions`, `INSTALL_KEY_ENV_RE`, `validateInstallKeyEnvFlag`, `validateInstallProviderFlag`, `RELEASE_TAG`, `GITHUB_RELEASES_LATEST_DOWNLOAD`, `githubReleaseAssetUrl`, `getProviderRegistry`, `listProviderSlugs`, `getProvider`.
- `npx tsx scripts/render-tier1-release.ts` remains the only writer of committed `install.sh`, `release/tier1/agent-factory.yml`, `release/tier1/qa-test.yml`, and `release/tier1/SHA256SUMS`. `SUM_FILENAMES` already includes `qa-test.yml` and `install.sh`.
- `npm test` runs the existing `tsx --test` globs from `package.json`. New installer tests belong in `src/lib/install.test.ts` and `src/lib/install-legacy.test.ts`.
- ADR-0004 still holds: a missing API key never fails install. This change fails only when the provider is missing or invalid, or when the pinned release cannot supply `qa-test.yml`.
- Download timeouts stay `curl -fsSL --connect-timeout 15 --max-time 60`. Tests stay offline: dry-run skips `curl`, and `AF_INSTALL_SOURCE_ONLY=1` continues to skip flag parsing so fill/verify tests can set `PROVIDER` directly.
- `--ref` and `--allow-unpinned` stay deprecated and ignored. After the pin bump, `--ref v1.1.0` is the no-warning value; `--ref v1.0.1` warns and is ignored.
- Unfilled `release/tier1/agent-factory.yml` may keep the `__AF_CODE_FIX_STAGES__` fill token. Filled output for every provider must be valid YAML with the explicit `gemini_cli` block.

## 2. Scope and Non-Goals

- **In Scope:**
  - Stop silent Gemini selection in generated `install.sh`: TTY prompt when `--provider` is omitted; non-interactive (`--yes` or no TTY) fails unless `--provider` is passed, including explicit `--provider gemini`.
  - Keep `--dry-run` testable: with `--provider`, dry-run still exits 0 without network or GitHub mutation; without `--provider` in the non-TTY `npm test` harness, dry-run exits non-zero with slug guidance.
  - For every non-Gemini provider, print the coder-key requirement (`GEMINI_API_KEY` or `CURSOR_API_KEY` for code/fix) before Stage 3, and keep the Stage 8 reminder.
  - Write explicit `code`/`fix` `gemini_cli` stages for every provider, including non-Gemini.
  - Bump `RELEASE_TAG` to `v1.1.0`, regenerate callers so `__AF_WORKFLOW_REF__` becomes `v1.1.0`, and fail early with a clear message if the pinned release lacks `qa-test.yml`.
  - Regenerate `install.sh`, `release/tier1/agent-factory.yml`, `release/tier1/qa-test.yml`, and `release/tier1/SHA256SUMS` via `scripts/render-tier1-release.ts`.
  - Update installer tests: six-slug dry-run matrix, non-interactive no-provider failure, pinned-ref consistency, and existing `@v1.0.1` / silent-default assertions.
  - Update operator docs that currently advertise a Gemini default or `@v1.0.1` pin (`docs/guides/tier1-github-only.md`, and README Tier 1 curl examples that omit `--provider` on `--yes`).
  - Document the post-merge maintainer steps: publish `v1.1.0` with `qa-test.yml` assets, move `v1` to that commit, then promote production.

- **Non-Goals:**
  - Creating GitHub releases, pushing tags, or moving `v1` / `v1.0.1` from the PR.
  - Storing, printing, or accepting API keys on argv.
  - Changing Tier 2 dashboard behavior, webhook routes, Drizzle schema, `src/proxy.ts`, or `GET /install` JSON/path defaults.
  - Editing `.github/workflows/**` (including `reusable-qa-test.yml`) or `engine/`.
  - Changing `providers.json` `defaultProvider`.
  - Making a missing API key fail install.
  - Sequence #4 work.

## 3. Acceptance Criteria

1. **Given** committed `install.sh`, **when** compared to `generateInstallScript()`, **then** the files are byte-identical, `sh -n install.sh` exits 0, and the script contains `PINNED_REF='v1.1.0'` and `https://github.com/ankul01/agent-factory/releases/download/v1.1.0`.
2. **Given** `RELEASE_TAG`, **when** `src/lib/install-origin.ts` is read, **then** it equals `"v1.1.0"` and `githubReleaseAssetUrl("planner.yml")` is `https://github.com/ankul01/agent-factory/releases/download/v1.1.0/planner.yml`. `src/lib/install-origin.ts` still contains no `vercel` substring.
3. **Given** `--dry-run --yes --repo octo/demo --provider <slug>` for each of `gemini`, `openai`, `groq`, `nvidia`, `xai`, `openrouter`, **when** `install.sh` runs in the non-TTY test harness, **then** exit status is 0, stdout includes the matching secret name (`GEMINI_API_KEY`, `OPENAI_API_KEY`, `GROQ_API_KEY`, `NVIDIA_API_KEY`, `XAI_API_KEY`, `OPENROUTER_API_KEY`), and dry-run logs a download of `https://github.com/ankul01/agent-factory/releases/download/v1.1.0/qa-test.yml`.
4. **Given** `--dry-run --yes --repo octo/demo` with no `--provider`, **when** `install.sh` runs, **then** exit status is non-zero, stderr lists every valid slug, and stdout does not contain `Stage 3/8`. The same failure occurs for `--dry-run --repo octo/demo` without `--yes` in the non-TTY harness.
5. **Given** `--help`, **when** `install.sh` runs, **then** exit status is 0, usage no longer says `--provider` defaults to `gemini`, and the GitHub latest install URL is still printed.
6. **Given** source-only `fill_templates` with `PROVIDER` set to each of `openai`, `groq`, `nvidia`, `xai`, and `openrouter`, **when** the filled agent-factory config is written, **then** it contains that slug as plan/review provider, `code:` / `fix:` with `provider: gemini_cli`, and no leftover `__AF_CODE_FIX_STAGES__`. Gemini fill still writes the same `gemini_cli` block. Dry-run alone does not prove this fill behavior.
7. **Given** a non-Gemini dry-run such as `--provider openai --dry-run --yes --repo octo/demo`, **when** stdout is captured, **then** the coder-key note naming `GEMINI_API_KEY` or `CURSOR_API_KEY` appears before the `Stage 3/8` line. Gemini dry-run does not need that extra pre-Stage-3 note.
8. **Given** filled caller workflows from `fill_templates`, **when** `planner.yml`, `planner-revise.yml`, `trigger-coder.yml`, `pr-review.yml`, `qa-test.yml`, and `code-fix.yml` are read, **then** each pins `@v1.1.0`, the filled QA caller contains `reusable-qa-test.yml@v1.1.0`, and none still contain `__AF_WORKFLOW_REF__`. The QA reusable workflow already present on this tree is the file `v1.1.0` is planned to tag.
9. **Given** `release/tier1/SHA256SUMS`, **when** inspected, **then** it lists `qa-test.yml` and `install.sh`, digests match on-disk files, and `npx tsx scripts/render-tier1-release.ts` leaves no diff in `install.sh` or `release/tier1/SHA256SUMS`.
10. **Given** generated `install.sh`, **when** the Stage 3 download path is inspected, **then** a failed `qa-test.yml` download dies with a message that names `PINNED_REF` and `qa-test.yml`. Dry-run still skips live `curl`.
11. **Given** existing installer contracts, **when** `npm test` runs, **then** missing API key still does not fail dry-run when `--provider` is present; unknown `--provider`, unsafe `--key-env`, and unsafe `--ref` still fail; `--ref` / `--allow-unpinned` still warn and pin `v1.1.0`; `GET /install` still returns the generated script; no test prints or stores a real API key.
12. **Given** the implementation diff, **when** inspected, **then** it does not create releases, move tags, edit factory workflow files, database schema, auth proxy, `engine/`, or Tier 2 dashboard routes.
13. **Given** `--dry-run --yes --repo octo/demo --key-env not-safe` with no `--provider`, **when** `install.sh` runs, **then** it still exits non-zero with `Invalid --key-env` rather than a missing-provider error. The same preservation applies to unsafe `--ref` cases in `src/lib/install-legacy.test.ts`. Every remaining success or failure invocation that today omits `--provider` is updated so the asserted error or success path still holds.
14. **Given** a PTY-backed run of `install.sh` with no `--provider` and no `--yes`, **when** the prompt receives `groq`, **then** install continues with `PROVIDER=groq`. **When** the prompt receives an empty line or `grok`, **then** the process exits non-zero and does not configure `gemini`.
15. **Given** `docs/guides/tier1-github-only.md`, **when** read after this change, **then** newly installed repos are documented as writing explicit `gemini_cli` code/fix stages. The older cursor-then-`gemini_cli` order remains described only for configs that omit those stages.

## 4. Proposed Implementation Steps

| Step | Files | Change | Invariants / notes |
| --- | --- | --- | --- |
| 1 | `src/lib/install-origin.ts` | Change `RELEASE_TAG` from `"v1.0.1"` to `"v1.1.0"`. Keep `GITHUB_RELEASES_BASE`, `GITHUB_RELEASES_LATEST_DOWNLOAD`, and `githubReleaseAssetUrl`. | Single source of truth for the pin. No `vercel` substring. |
| 2 | `src/lib/generate-install-script.ts` | Stop initializing `PROVIDER` to `DEFAULT_PROVIDER`. Track whether `--provider` was passed. After flag parse, keep the current validation order: if `--provider` was passed, `validate_provider_or_exit`; then `validate_ref_or_exit`, `validate_model_or_exit`, `validate_key_env_or_exit`, `validate_runtime_or_exit`, and `print_deprecated_pin_warnings`. Only after those checks, if provider is still unset and (`YES=true` or `have_tty` is false), `die` with a message listing `$VALID_PROVIDERS` and an example `--provider gemini`. If provider is unset and TTY is available and `YES` is false, prompt on `/dev/tty` per the clarifying-question default, then `validate_provider_or_exit`. `--help` still exits before this resolution. Update usage: `--provider SLUG` is required unless the TTY prompt supplies it; remove `(default: gemini)`. Keep `DEFAULT_PROVIDER` baked only if still needed as a prompt hint; it must not silently assign `PROVIDER`. | `--dry-run` remains offline. `AF_INSTALL_SOURCE_ONLY=1` still skips parse/resolution. Unknown slugs still die via `validate_provider_or_exit`. Unsafe `--ref` and `--key-env` still fail before any provider prompt. |
| 3 | `src/lib/generate-install-script.ts` | In `fill_templates`, always set `AF_CODE_FIX_STAGES` to the existing four-line `gemini_cli` block, for Gemini and non-Gemini. Keep `awk` / `ENVIRON` substitution. | Filled agent-factory config is valid YAML. Unfilled `release/tier1/agent-factory.yml` may keep the `__AF_CODE_FIX_STAGES__` fill token. |
| 4 | `src/lib/generate-install-script.ts` | After `PROVIDER` is resolved and validated, and before `Stage 3/8`, if `PROVIDER` is not `gemini`, print the same coder-key sentence currently used by `stage8_coder_secret_hint`. Keep the Stage 8 call. Print this note on dry-run as well so tests can assert order. | Do not print secret values. Gemini installs stay quiet on this extra note. |
| 5 | `src/lib/generate-install-script.ts` | Wrap `download_release_asset` so a failed download of `qa-test.yml` dies with a clear message naming `$PINNED_REF` and `qa-test.yml`, instructing the operator that the pinned release must publish that asset. Keep existing `verify_assets` failure `SHA256SUMS missing entry for $asset`. Dry-run continues to log downloads and skip `curl`. | Timeouts stay `--connect-timeout 15 --max-time 60`. Fail closed; do not continue to fill. |
| 6 | `src/lib/install.test.ts`, `src/lib/install-legacy.test.ts` | Replace every `@v1.0.1` / `RELEASE_TAG === "v1.0.1"` assertion with `v1.1.0`. Add `--provider gemini` (or the slug under test) to every remaining `install.sh` invocation that today relies on the silent Gemini default, including success dry-runs and failure paths such as `--key-env not-safe` and the legacy deprecated-`--ref` / unsafe-`--ref` cases. `--help` and missing-`--repo`-value cases may stay without `--provider` because they exit during flag parse. Change the groq fill assertion from `doesNotMatch(/gemini_cli/)` to `match(/gemini_cli/)`, and add source-only `fill_templates` assertions for `openai`, `groq`, `nvidia`, `xai`, and `openrouter`. Add: six-slug dry-run matrix; non-interactive no-provider failure; pre-Stage-3 coder-key note; PTY prompt success and empty/invalid rejection; pinned-ref consistency (`RELEASE_TAG`, `PINNED_REF`, filled `@v1.1.0`, filled QA caller `reusable-qa-test.yml@v1.1.0`, on-disk QA reusable workflow present on this tree, `release/tier1/SHA256SUMS` lists `qa-test.yml`); generated script contains the missing-`qa-test.yml` die text. Keep checksum, tamper, `--help`, `GET /install`, and association-allowlist tests. | Tests stay offline. Non-TTY `runInstallSh` remains the default harness. The PTY case may use Python `pty` or `script` and must stay offline. Do not live-fetch GitHub tags in `npm test`. |
| 7 | `docs/guides/tier1-github-only.md`, `README.md` | Update the pin sentence to `@v1.1.0`. Change interactive copy so the installer prompts for provider. Add `--provider gemini` to non-interactive `--yes` examples. Rewrite the coder-key caveat so newly installed repos are documented as writing explicit `gemini_cli` code/fix stages; keep the cursor-then-`gemini_cli` order only for configs that omit those stages. Keep `tier1-docs-parity` required slugs/secrets/models. Leave hand-pasted YAML samples on `@v1`. Keep `engine/tests/test_tier1_github_only.py` required phrases (`GEMINI_API_KEY`, `GROQ_API_KEY`, `gemini_cli`, `CURSOR_API_KEY`, `GROQ alone`). | Docs-only. Do not claim `v1.1.0` is already published. |
| 8 | `scripts/render-tier1-release.ts` (run only), `install.sh`, `release/tier1/agent-factory.yml`, `release/tier1/qa-test.yml`, `release/tier1/SHA256SUMS` | From repo root run `npx tsx scripts/render-tier1-release.ts`. Commit regenerated `install.sh` (mode `100755`), the Tier 1 YAML assets, and `release/tier1/SHA256SUMS`. Do not hand-edit sums. | `getTier1ReleaseTemplates()` still emits `__AF_WORKFLOW_REF__` in unfilled callers. Filled pin comes from `PINNED_REF`. |
| 9 | Maintainer notes in the PR body / guide | Document post-merge steps: pause Vercel production promotion if the recommended default is accepted; `gh release create v1.1.0 --target <merge-sha>` with assets `install.sh`, the seven templates including `qa-test.yml`, and `SHA256SUMS`; confirm `qa-test.yml` and `SHA256SUMS` URLs return HTTP 200; confirm `v1.1.0` contains the QA reusable workflow; move tag `v1` to the same commit; then promote production. | The implementation PR must not run those `gh release` / tag commands. |

**Protected paths:** do not edit factory workflow files, database schema, auth proxy, root factory config, `engine/`, or `src/app/api/`. `src/app/install/route.ts` stays unchanged under the recommended `GET /install` default. Reading the on-disk QA reusable workflow in a test is allowed; writing it is not.

**Requirement traceability**

| Requirement | Steps | Tests / AC |
| --- | --- | --- |
| 1. TTY prompt; non-interactive fail without `--provider`; dry-run testable | 2, 6 | AC 3, 4, 5 |
| 2. Coder-key note before Stage 3; explicit `gemini_cli` stages | 3, 4, 6 | AC 6, 7 |
| 3. Single pin source; `v1.1.0`; missing `qa-test.yml` guard; document manual release | 1, 5, 8, 9 | AC 1, 2, 8, 10, 12 |
| 4. Regenerate `install.sh`, `release/tier1/agent-factory.yml`, `release/tier1/qa-test.yml`, and `release/tier1/SHA256SUMS` | 8 | AC 1, 9 |
| 5. Provider matrix, no-provider case, pinned-ref consistency | 6 | AC 3, 4, 6, 8, 13, 14 |
| Non-goal: no releases/tags from PR | 9 | AC 12 |
| Non-goal: no API keys stored/printed | 2, 4, 6 | AC 11 |
| Non-goal: no Tier 2 dashboard change | 2, protected paths | AC 11, 12 |

**Preserved invariants**

- Missing API key still completes install and prints Stage 8 guidance (ADR-0004).
- `GET /install` without query still returns `generateInstallScript()` with `Content-Type: text/x-shellscript; charset=utf-8` and `Cache-Control: private, no-store`.
- Deprecated `--ref` / `--allow-unpinned` still warn on stderr before Stage 1 and still install the baked pin.
- Asset verification still requires a 64-hex digest for every listed template, including `qa-test.yml`.
- `--key-stdin` / `--key-env` / the zero-key secret-slot flag behavior is unchanged. Keys never appear on argv.
- Dry-run still does not call `gh`, `git push`, or release `curl`.

**Negative / out-of-order cases**

- `--provider` omitted + `--yes`: exit 1, list slugs, no Stage 3.
- `--provider` omitted + no TTY + no `--yes`: exit 1, same guidance.
- `--provider` omitted + TTY + empty/invalid prompt: exit 1, no silent Gemini.
- `--provider grok` or other unknown slug: existing `Unknown provider` die.
- `--provider` with missing value: existing `Missing value for --provider`.
- Pinned release HTTP 404 or missing `qa-test.yml` asset: die naming the pin and `qa-test.yml`.
- `SHA256SUMS` without a `qa-test.yml` line: existing `SHA256SUMS missing entry for qa-test.yml`.
- Checksum mismatch: existing `Checksum mismatch for $asset`.
- Dry-run in CI/`npm test` has no TTY: success requires `--provider`.
- `--help` and unsafe `--ref` still exit before provider prompt and before Stage 1.
- `--key-env not-safe` still reports `Invalid --key-env` even when `--provider` is omitted.
- Re-running the renderer is idempotent after the generated files are committed.

## 5. Verification, Risks & Rollback

- **Verification:**
  - `npx tsx scripts/render-tier1-release.ts`
  - Confirm regenerated `install.sh` and `release/tier1/SHA256SUMS` match the generator and on-disk digests.
  - `sha256sum -c release/tier1/SHA256SUMS` is not sufficient alone because `install.sh` lives at repo root; rely on the existing `install.test.ts` digest loop.
  - `sh -n install.sh`
  - `npm test`
  - `npx tsc --noEmit`
  - `npm run lint`
  - `npm run build`
  - Manual dry-run matrix (non-TTY): for each slug, `sh install.sh --dry-run --yes --repo octo/demo --provider <slug>` exits 0; `sh install.sh --dry-run --yes --repo octo/demo` exits non-zero.
  - Maintainer-only after publish (not an `npm test` gate): `qa-test.yml` release URL HTTP 200; confirm `v1.1.0` contains the QA reusable workflow.

- **Risks & Mitigations:**
  - **Release / pin skew (high):** merging before `v1.1.0` exists makes live installs fail at the new guard. Mitigation: fail closed with a clear message; maintainer publishes the release and moves `v1` before production promotion; PR does not create tags.
  - **Backward-compatible CLI break (high):** existing `curl \| sh -s -- --repo OWNER/REPO --yes` commands omit `--provider` and will start failing. Mitigation: usage, docs, and tests require `--provider` for non-interactive installs; TTY users get a prompt.
  - **Coder routing change:** explicit `gemini_cli` stops implicit Cursor-first `DEFAULT_ORDER` for non-Gemini scaffolds. Mitigation: recommended default matches the requirement and current Gemini scaffolds; document the target-config Cursor override.
  - **External timeouts:** keep the existing 15s connect / 60s max curl bounds; do not add unbounded retries.
  - **Auth / secrets:** installer still uses the caller’s existing `gh` session; this PR adds no new public routes and must not log keys. `GET /install` remains public and continues to serve a static script.
  - **Schema / migration:** none. Do not touch database schema files.
  - **Checksum drift:** always re-render; never hand-edit `SHA256SUMS`. Sequence #4 must wait until this PR lands if it also regenerates those files.
  - **Docs parity:** `src/lib/tier1-docs-parity.test.ts` and `engine/tests/test_tier1_github_only.py` still require provider slugs, secret names, models, and guide phrases.

- **Rollback:**
  - Revert the implementation PR on `main`. Regenerated `install.sh` and `release/tier1/SHA256SUMS` return to the previous pin and provider behavior.
  - If `v1.1.0` was already published, leave that GitHub Release in place; point production back at the previous deployment until a follow-up pin change. Do not delete or move `v1.0.1` from this rollback.
  - No database rollback. No factory workflow-file rollback, because this PR does not edit those files.
