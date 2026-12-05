---
plan_id: 20261205-081627-os-03-pr-templates-secret-guards
status: draft
created_at: 2026-12-05T08:16:27Z
revised_at: 2026-12-05T11:46:49Z
---

> **Human Review Required:** Merging this Pull Request to the default branch marks this exact file and commit SHA as approved for implementation.

# Draft Plan: 20261205-081627-os-03-pr-templates-secret-guards

Slug: `os-03-pr-templates-secret-guards` · Single Wave-1 task (`depends_on: []`)

Deterministic secret-leak scanning on PR diffs, scrubbed `stages.plan` failure callbacks in the planner and revise stages, and a PR template plus security policy for this repo and for greenfield bootstrap.

## 1. Clarifying Questions and Assumptions

### Clarifying Questions
- None

### Assumptions
- **Skip the LLM on any secret hit.** When `scan_added_diff_lines` returns a non-empty list, `run_pr_review` does not call `build_review_prompts`, `run_configured_llm_stage`, or `llm.generate`. The raw diff is never sent to a provider. The existing local protected-path check still runs on the same diff.
- **Secret findings force `needs_fix = False`.** Whenever `secret_findings` is non-empty, set `needs_fix = False`, including a secret-only diff and including `test_status="FAILED"`. This matches protected-path violations: `code-fix` must not dispatch an external coding agent on a branch that contains a live secret, and must not leave that key in further git history. Protected-path violations still set `needs_fix = False` on their own. Only when there are no secret findings and no protected-path violations does the existing rule apply: `needs_fix` is true when `test_status` normalizes to `FAILED` or `p0_count > 0`.
- **Placeholder suppression is path-and-marker.** A high-confidence token on an added line is still a finding when the file is under a `tests/` path segment or its basename is `.env.example` and that line has no placeholder marker. Suppress a match only when the path is under a `tests/` segment or the basename is `.env.example` AND the same added line contains a case-insensitive placeholder marker: `REDACTED`, `example`, `test_key`, `placeholder`, or `changeme`. The same unmarked token anywhere else (including `src/`) is a finding.
- **Cursor key shapes.** Pattern name `cursor_api_key` matches both `crsr_` followed by at least 20 alphanumeric characters (`crsr_[A-Za-z0-9]{20,}`) and `key_` followed by exactly 64 hexadecimal characters (`key_[0-9a-fA-F]{64}`). Do not match generic `cursor_` identifiers such as `cursor_agent_id`. Do not match short `key_` strings that are not exactly 64 hex characters.
- **Bootstrap adds both documents to both presets.** `getBootstrapTemplates("python-local")` returns 12 files and `getBootstrapTemplates("generic-local")` returns 9. Both include `SECURITY.md` and `.github/PULL_REQUEST_TEMPLATE.md`. `bootstrapRepositoryFiles` already skips paths that exist, so already-bootstrapped repos are left untouched. The bootstrapped `PULL_REQUEST_TEMPLATE_MD` is generic for target repos: it references `test_command` from `.agent-factory.yml`, `.github/workflows/**`, and `.agent-factory.yml`. It does not name this repo's internal `engine/`, `src/proxy.ts`, or `src/db/schema.ts`. The repo-root `.github/PULL_REQUEST_TEMPLATE.md` stays specific to agent-factory.
- **Path correction.** Bootstrap templates are `src/lib/bootstrap-templates.ts` and `src/lib/bootstrap-templates.test.ts`. There is no `src/lib/github/bootstrap-templates.ts`. Do not create `src/lib/github/`. `npm test` is `tsx --test src/lib/*.test.ts` (non-recursive).
- **No new dependencies.** The scanner uses the stdlib `re` module only. Python stays on the existing `httpx` / `pydantic` / `pyyaml` set. TypeScript keeps Zod where request bodies already use it; this change adds no API route.
- **`_scrub_secrets` stays an exact-value replace.** Its signature `(text: str, *secrets: str) -> str` and the `[REDACTED]` replacement stay as they are. `planner_revise.py` already imports it. A new wrapper adds known env values and pattern redaction; it does not replace the existing function.
- **Known env names to pass into the wrapper** (all already named in `AGENTS.md` or the planner workflow header in `bootstrap-templates.ts`, plus the two names added by this revision): `CURSOR_API_KEY`, `GH_TOKEN`, `GITHUB_TOKEN`, `GEMINI_API_KEY`, `NVIDIA_API_KEY`, `GROQ_API_KEY`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `OPENROUTER_API_KEY`, `OPENAI_COMPATIBLE_API_KEY`, `ORCHESTRATOR_CALLBACK_SECRET`, `FACTORY_WEBHOOK_SECRET`, `RENDER_DEPLOY_HOOK_URL`, `CUSTOM_CODER_CMD`. Also pass the live `cursor_key` and `gh.token` arguments already in scope at each call site. `_scrubbed_failure_reason` types those extras as `*extra_secrets: str | None` and drops `None` and blank values before replacement.
- **Scan the full diff before truncation.** `truncate_diff` (`MAX_DIFF_CHARS = 100_000`) still applies only to the LLM prompt. Secret detection runs on the untruncated `diff_text`.
- **Line numbers come from hunk headers.** Track the current file from `diff --git` (`b/` path, falling back to `a/`) using the same path-normalization idea as `extract_changed_files_from_diff` (strip `./`, normalize backslashes). Track the new-file line from `@@ -old +new @@` hunks. If a hunk header is missing, `line_number` is `None`. Only lines whose first character is `+` and that do not start with `+++` are scanned.
- **One `[P0]` per finding.** `p0_count` increases by `len(findings)`. Each finding contributes one bullet that contains the literal tag `[P0]`.
- **Review callback status mapping stays as it is.** `_send_review_callback` still sends `status="FAILED"` only when `test_status == "FAILED"`, otherwise `status="IN_REVIEW"`, with `verdict` and `p0Count` taken from `ReviewMetrics`. No `CallbackPayload` field is added or renamed. A secret finding changes `needs_fix` only; it does not change this status mapping.
- **Failure-reason slice stays 500 characters, applied after redaction.** Redacting first prevents a cut from leaving a raw suffix of a secret.
- **Postgres userinfo is bounded.** The `postgres_url_with_password` user and password groups are `[^\s:@/]+:[^\s@]+@` so the matcher cannot catastrophically backtrack.
- **Disclosure contact is GitHub private vulnerability reporting** on the affected repository (Security tab / security advisories). No email address is invented. Reporters are told not to include live secrets in public issues.
- **PR template and `SECURITY.md` text is static Markdown.** No `dangerouslySetInnerHTML`, no workflow `run:` steps, no `${{ }}` interpolation.
- **Existing lexical ordering of bootstrap keys is preserved** (`Object.fromEntries` + `localeCompare`). New keys sort into that order.
- **Workspace isolation.** `secret_scan.py` is a pure function of a string. It does not read the environment, the network, or the filesystem, and it does not write under `target_dir` or `factory_dir`.

## 2. Scope and Non-Goals

- **In Scope:**
  1. New pure helper package `engine/factory_engine/security/secret_scan.py` (plus `engine/factory_engine/security/__init__.py`) and its use inside `run_pr_review` so a leaked credential forces `[P0]` and `verdict="CHANGES_REQUESTED"`, skips the LLM, still runs the protected-path check, sets `needs_fix = False`, and does not echo the secret.
  2. Every `failure_reason` passed to `_send_plan_callback` / `_send_revise_callback`, and the existing callback-failure `print` in those two modules, routed through a scrubber so known secret values (including `ANTHROPIC_API_KEY` and `CUSTOM_CODER_CMD`) and high-confidence patterns cannot appear in callback payloads or those log lines.
  3. New `.github/PULL_REQUEST_TEMPLATE.md` and root `SECURITY.md` in this repo, and the same two documents added to `getBootstrapTemplates` for both presets. The bootstrapped PR template is generic for target repos. Tests updated for the new file counts.
  4. Offline unit tests in `engine/tests/test_secret_scan.py` (scanner, `run_pr_review` `needs_fix`, and behavioral `run_plan` / `run_revise` callback scrubbing) and the bootstrap count/content assertions in `src/lib/bootstrap-templates.test.ts`.
- **Non-Goals:**
  - No edits to `.github/workflows/**`, `src/db/schema.ts`, `src/proxy.ts`, or root `.agent-factory.yml`.
  - No new dashboard UI, no Drizzle migration, no webhook/auth middleware changes, no new env vars.
  - No changes to `code_fix.py`, `trigger_coder.py`, or any stage other than `pr_review.py`, `planner.py`, and `planner_revise.py`.
  - No scanning of removed lines, PR titles, PR bodies, commit messages, or lockfile-only context beyond what the diff parser already walks. No entropy-only or base64 blob detection.
  - No automatic revocation of leaked credentials and no push to GitHub secret scanning APIs.
  - No change to reusable `workflow_call` inputs, secrets, or permissions.
  - Do not rewrite bootstrap files on repositories that already have them (`bootstrap-repo.ts` skip-if-present stays as it is; do not edit that file).

## 3. Acceptance Criteria

1. **Given** a PR diff whose added lines (lines starting with `+`, excluding `+++`) contain any high-confidence pattern below, **when** `run_pr_review` runs with a mocked `GitHubClient` and `LLMClient`, **then** `verdict == "CHANGES_REQUESTED"`, `p0_count >= 1`, the comment body contains `[P0]`, the pattern name, the file path, and a masked prefix, and the raw secret string is absent from `comment_body`, from `summary_out` if it is written, and from the raised assertion text if a test fails.
   - GitHub classic PAT: `ghp_` plus exactly 36 alphanumeric characters.
   - GitHub fine-grained PAT: `github_pat_` plus at least 20 alphanumeric or `_` characters.
   - Anthropic: `sk-ant-` plus at least 20 alphanumeric, `_`, or `-` characters. This pattern is applied before the OpenAI pattern so `sk-ant-` is not labeled OpenAI.
   - OpenAI: `sk-` not followed by `ant-`, plus at least 20 alphanumeric, `_`, or `-` characters.
   - Cursor: `crsr_[A-Za-z0-9]{20,}` and `key_[0-9a-fA-F]{64}`, both under pattern name `cursor_api_key`. Generic `cursor_` identifiers and short `key_` strings are not matches.
   - AWS access key id: `AKIA` plus exactly 16 uppercase letters or digits.
   - Google API key: `AIza[0-9A-Za-z_-]{35}` (`google_api_key`).
   - Groq API key: `gsk_[0-9A-Za-z]{40,}` (`groq_api_key`).
   - NVIDIA API key: `nvapi-[0-9A-Za-z_-]{20,}` (`nvidia_api_key`).
   - Private key header: `-----BEGIN` optional algorithm token, `PRIVATE KEY-----`.
   - Postgres URI with a password: `postgres://` or `postgresql://`, then `[^\s:@/]+:[^\s@]+@`, then a host. Match case-insensitively on the scheme.
2. **Given** the same shapes on a removed line (first character `-`) or on a `+++ b/...` header, **when** the diff is scanned, **then** there is no finding and `run_pr_review` does not force `CHANGES_REQUESTED` for secrets.
3. **Given** an added line under `tests/` or in a file named `.env.example` that contains a placeholder marker (`REDACTED`, `example`, `test_key`, `placeholder`, or `changeme`, case-insensitive) together with a token that would otherwise match, **when** the diff is scanned, **then** that match is suppressed. **Given** a high-confidence token on a line in those paths with no marker, **then** it is still a finding.
4. **Given** a secret match, **when** `run_pr_review` runs, **then** `build_review_prompts`, `LLMClient.generate`, and `run_configured_llm_stage` are not called, `model_used` is `None`, and the comment is the deterministic secret block plus the workflow-run link. The local protected-path check still runs. It must not be the "AI service unavailability" notice from `format_review_comment`.
5. **Given** a diff longer than 100,000 characters whose only secret sits past that limit, **when** `run_pr_review` runs, **then** the verdict is still `CHANGES_REQUESTED` with `[P0]`.
6. **Given** a clean diff, **when** `run_pr_review` runs, **then** behavior is unchanged: the LLM is called, truncation downgrade of `APPROVED` to `PENDING` still happens, a `CHANGES_REQUESTED` review with zero `[P0]`/`[P1]` is still downgraded to `PENDING`, and protected-path violations still force `CHANGES_REQUESTED`, increase `p0_count` by the violation count, and set `needs_fix = False`. Existing `engine/tests/test_pr_review.py` tests pass without fixture changes.
7. **Given** any non-empty secret finding list, **when** `run_pr_review` runs, **then** `needs_fix is False` for both `test_status="PASSED"` and `test_status="FAILED"`, including a secret-only diff with no protected-path violation, so `code-fix` is not dispatched. **Given** both a secret finding and a protected-path violation, **then** the comment contains both blocks, `verdict == "CHANGES_REQUESTED"`, `p0_count` equals the number of secret findings plus the number of protected paths, and `needs_fix is False`.
8. **Given** `dry_run=True` and a secret finding, **when** `run_pr_review` runs, **then** `comment_on_pr` is not called, no callback is posted, and the returned `comment_body` still blocks and still omits the raw secret.
9. **Given** an empty or whitespace diff, **when** `run_pr_review` runs, **then** the existing early return is unchanged (`has_diff is False`, `verdict == "PENDING"`, no comment).
10. **Given** `run_plan` or `run_revise` hits any failure callback (configured `stages.plan` `LLMError`, configured-stage auth-fatal exception, Cursor `dispatch` failure that does not fall back, and the unconfigured `llm.generate` exception), **when** the callback is sent, **then** `failureReason` is `_scrubbed_failure_reason(...)` truncated to 500 characters after redaction. Non-empty values of `CURSOR_API_KEY`, `ANTHROPIC_API_KEY`, `CUSTOM_CODER_CMD`, `gh.token`, and any other known env secret listed above are replaced with `[REDACTED]`. `None` and blank `extra_secrets` are ignored. A high-confidence pattern that is not one of those exact values is replaced with `[REDACTED:<pattern_name>]`. The raw secret is absent from the payload.
11. **Given** a successful plan or revise callback (`status="PR_OPEN"` and the final success callback), **when** it is sent, **then** `failure_reason` is still omitted (`None`). `dry_run=True` still skips failure callbacks. Callback payload field names stay camelCase `failureReason` on `CallbackPayload`.
12. **Given** `post_workflow_callback` raises, **when** the existing warning is printed in `planner.py` or `planner_revise.py`, **then** the printed exception text has been passed through `_scrubbed_failure_reason` and does not contain known secret values.
13. `.github/PULL_REQUEST_TEMPLATE.md` exists and contains sections: Summary, Linked plan or issue, Verification checklist (engine command and control-plane command), and Security / protected-path check naming `.github/workflows/**`, `src/proxy.ts`, `src/db/schema.ts`, and `.agent-factory.yml`, plus a checkbox that the diff contains no secrets.
14. `SECURITY.md` exists and contains a responsible-disclosure section (GitHub private vulnerability reporting; do not put live secrets in public issues) and a self-hosted threat-model section covering webhook HMAC, callback bearer, LLM and GitHub tokens, PR diff secret scanning as a backstop, read-only factory checkout, and not committing `.env` files.
15. `getBootstrapTemplates("python-local")` returns 12 files and `getBootstrapTemplates("generic-local")` returns 9. Both include `.github/PULL_REQUEST_TEMPLATE.md` and `SECURITY.md`. `SECURITY.md` uses the same section headings as the repo copy and does not hardcode `ankul01/agent-factory` as the only place to report. The bootstrapped PR template uses the same section headings and is generic: it references `test_command` from `.agent-factory.yml`, `.github/workflows/**`, and `.agent-factory.yml`, and it does not name `engine/`, `src/proxy.ts`, or `src/db/schema.ts`. Every previously returned path is still present with its existing workflow behavior (`secrets: inherit`, reusable `uses:` refs, header comments, `ci-main.yml` guards). Keys remain lexicographically sorted.
16. No raw secret string is embedded as a contiguous literal in `engine/tests/test_secret_scan.py` added lines. Fixtures are built by concatenation (or include a placeholder marker) so this PR's own diff is not a secret finding.
17. `cd engine && uv run ruff check . && uv run pytest -v` and `npm run lint && npx tsc --noEmit && npm run build && npm test` pass with zero errors.
18. `git diff --name-only` against `main` does not include `.github/workflows/**`, `src/db/schema.ts`, `src/proxy.ts`, or root `.agent-factory.yml`.

## 4. Proposed Implementation Steps

Protected paths that must not be modified: `.github/workflows/**`, `src/db/schema.ts`, `src/proxy.ts`, root `.agent-factory.yml`. Adding `.github/PULL_REQUEST_TEMPLATE.md` is outside `.github/workflows/**` and is allowed. Do not edit `src/proxy.ts` public routes, do not add columns, and do not log secrets.

### Preserved Invariants
- `ReviewVerdict` remains `"PENDING" | "APPROVED" | "CHANGES_REQUESTED"`. `TestStatus` remains `"PENDING" | "PASSED" | "FAILED"`. Empty-diff result, truncation downgrade, incomplete-`CHANGES_REQUESTED` downgrade, and protected-path `needs_fix = False` stay in that order for diffs with no secret findings. When secret findings are non-empty, `needs_fix` is forced `False` after the protected-path check, including when `test_status` is `FAILED` and there is no protected-path violation.
- Public signatures that must keep working: `run_pr_review`, `extract_changed_files_from_diff`, `find_protected_path_violations`, `extract_plan_reference`, `strip_lockfile_diffs`, `truncate_diff`, `extract_review_metrics`, `build_review_prompts`, `format_review_comment`, `ReviewMetrics`, `PRReviewResult`, `MAX_DIFF_CHARS`.
- `run_plan` / `run_revise` success paths, branch names (`plan/<plan_id>`), slug trimming (`slug[:40]`), `CallbackPayload.stage="plan"`, and `dry_run` short-circuits stay as they are.
- `BootstrapPreset`, `getBootstrapTemplates`, and every existing template key stay exported and present.
- `_scrub_secrets` remains importable as `from factory_engine.stages.planner import _scrub_secrets`.

### Negative / Out-of-Order Cases
- Whitespace diff: early return, scanner not required, no comment, `PENDING`.
- Secret only on a deleted line, a context line, or a `+++` / `---` header: no secret finding.
- Malformed diff with no `diff --git` header: scanner returns `[]` and does not raise.
- Placeholder-marked line in `tests/` or `.env.example`: no finding. Unmarked high-confidence token in those paths: finding. Same token in `src/`: finding.
- Generic `cursor_` identifiers and `key_` strings that are not exactly 64 hex characters: no finding. `crsr_` plus at least 20 alphanumeric characters, or `key_` plus exactly 64 hex characters: one `cursor_api_key` finding.
- Overlapping `sk-ant-` and `sk-`: one finding, pattern name `anthropic_api_key`.
- Secret plus LLM-unavailable is not a combined state. The LLM is not called. The protected-path check still runs on the same diff. The comment is the secret block, not the unavailability notice.
- Secret-only, `test_status="PASSED"` or `test_status="FAILED"`: `verdict="CHANGES_REQUESTED"`, `needs_fix is False`. Callback status stays `IN_REVIEW` unless `test_status == "FAILED"`, in which case callback `status="FAILED"`.
- Secret plus protected path: both blocks, `p0_count` is findings plus violations, `needs_fix is False`, callback still `IN_REVIEW` unless tests failed.
- Re-running review posts another comment (existing `comment_on_pr` behavior). The block is deterministic for the same diff.
- `gh.repo` without `/`: `_send_review_callback` still returns without posting. Secret verdict is still returned to the caller.
- Failure callback when `dry_run=True`: not sent (unchanged).
- Exception text with no secret: `failureReason` is the exception text sliced to 500 characters, status remains `FAILED`.
- Exception text containing `cursor_key`, `gh.token`, `ANTHROPIC_API_KEY`, or `CUSTOM_CODER_CMD`: those substrings become `[REDACTED]` before the slice. A `None` or blank extra is skipped and does not erase text.
- Postgres userinfo uses `[^\s:@/]+:[^\s@]+@`. A long non-matching userinfo does not catastrophically backtrack.
- Cursor `plan_provider == "auto"` fallback (`_is_fallback_error`) still logs only `type(exc).__name__` and does not send a failure callback. Do not start logging `str(exc)` there.
- Unknown extra keys in a diff do not raise.

### Traceability

| Requirement | Implementation step | Unit test |
|---|---|---|
| D1 scanner + force `CHANGES_REQUESTED`, skip LLM, `needs_fix is False`, never echo the secret | Steps 1–2 | AC 1–9; `test_scan_*`, `test_run_pr_review_blocks_leaked_credential`, `test_secret_only_sets_needs_fix_false` |
| D2 scrub `planner.py` and `planner_revise.py` failure callbacks | Step 3 | AC 10–12; `test_scrubbed_failure_reason_*`, `test_failure_callbacks_use_scrubber`, `test_run_plan_and_run_revise_scrub_failure_callback` |
| D3 PR template, `SECURITY.md`, generic bootstrap generation | Steps 4–5 | AC 13–15; bootstrap template tests |
| D4 `engine/tests/test_secret_scan.py` | Step 6 | AC 1–12, 16 |
| Constraints: protected paths, no raw secrets in output | Steps 1–6 | AC 16–18 |

1. **Add `engine/factory_engine/security/secret_scan.py` and `engine/factory_engine/security/__init__.py`.**
   - `__init__.py` exports `SecretFinding`, `scan_added_diff_lines`, `redact_secret_patterns`, and `format_secret_findings_block` via `__all__` (same style as `factory_engine/prompts/__init__.py`).
   - Frozen dataclass `SecretFinding` with fields `path: str`, `line_number: int | None`, `pattern_name: str`, `masked_prefix: str`. Do not store the raw match on the dataclass.
   - `scan_added_diff_lines(diff_text: str) -> list[SecretFinding]` walks the diff as specified in Assumptions. For each match, `masked_prefix` is the first 4 characters of the match plus `…` (example shape `ghp_…`, `sk-a…`, `AKIA…`, `crsr…`, `key_…`, `AIza…`, `gsk_…`, `nvap…`). Private-key findings use pattern name `private_key_header` and masked prefix `-----BEGIN … PRIVATE KEY-----` (the algorithm word may appear; no bytes after the header). Postgres findings use pattern name `postgres_url_with_password` and masked prefix `postgres://…` or `postgresql://…` with userinfo removed.
   - Pattern names: `github_pat`, `github_fine_grained_pat`, `anthropic_api_key`, `openai_api_key`, `cursor_api_key`, `aws_access_key_id`, `google_api_key`, `groq_api_key`, `nvidia_api_key`, `private_key_header`, `postgres_url_with_password`. Apply `anthropic_api_key` before `openai_api_key`. `cursor_api_key` is one pattern name backed by both `crsr_[A-Za-z0-9]{20,}` and `key_[0-9a-fA-F]{64}`. On one line, emit at most one finding per pattern name (leftmost match).
   - `google_api_key` is `AIza[0-9A-Za-z_-]{35}`. `groq_api_key` is `gsk_[0-9A-Za-z]{40,}`. `nvidia_api_key` is `nvapi-[0-9A-Za-z_-]{20,}`.
   - `postgres_url_with_password` uses the bounded user/password groups `[^\s:@/]+:[^\s@]+@` after a case-insensitive `postgres://` or `postgresql://` scheme. Do not use an unbounded `.*` or nested overlapping quantifiers between the scheme and `@`.
   - Placeholder suppression is the resolved rule in Assumptions. `redact_secret_patterns` does not apply that suppression.
   - `redact_secret_patterns(text: str) -> str` replaces each high-confidence match, ignoring placeholder suppression (callbacks are not test fixtures), with `[REDACTED:<pattern_name>]`. It must not leave the matched substring in the result. It uses the same pattern set, including the three provider keys and both Cursor shapes.
   - `format_secret_findings_block(findings: list[SecretFinding]) -> str` returns a Markdown section headed `### Secret Leak ([P0] — Remove Before Merge)` and one bullet per finding: file path, line number or `unknown`, pattern name, masked prefix. The function must not accept or interpolate the raw secret.

2. **Edit `engine/factory_engine/stages/pr_review.py` only by adding the scan to `run_pr_review`.** Keep every existing export listed under Preserved Invariants.
   - Import `scan_added_diff_lines` and `format_secret_findings_block` from `factory_engine.security.secret_scan`.
   - After the empty-diff early return, call `scan_added_diff_lines(diff_text)` on the full diff.
   - If the finding list is non-empty: do not call `build_review_prompts`, `run_configured_llm_stage`, or `llm.generate`. Set `review_text = None`, `model_used = None`, `route_name = None`. Build `comment_body` from `format_secret_findings_block` plus the existing workflow-run link (`effective_run_url` / `_default_run_url()`). Set `metrics` to `ReviewMetrics(verdict="CHANGES_REQUESTED", p0_count=len(findings), p1_count=0)`. Do not use the unavailability notice.
   - If the finding list is empty: keep the current LLM, `format_review_comment`, `extract_review_metrics`, incomplete-review downgrade, and truncation downgrade exactly as they are.
   - In both branches, keep the existing protected-path block after metrics are known. Prepend it, add `len(violations)` to `p0_count`, and force `CHANGES_REQUESTED` when there are violations.
   - Set `needs_fix = False` when `secret_findings` is non-empty or when there are protected-path violations. Either condition is sufficient, including a secret-only diff and including `test_status="FAILED"`. Otherwise keep `needs_fix = normalized_test_status == "FAILED" or metrics.p0_count > 0`.
   - Then keep `append_pr_telemetry_footer`, the `summary_out` write (any written text is the already-masked comment), `comment_on_pr` unless `dry_run`, and `_send_review_callback` unchanged. Because `needs_fix` is false, `code-fix` is not dispatched.
   - For the skipped-LLM telemetry object, call the existing `build_stage_telemetry("pr_review", [], wall_clock_ms=0, status_override="success")` already used by the empty-diff return. Do not invent a new status literal.

3. **Edit failure-reason construction in `engine/factory_engine/stages/planner.py` and `engine/factory_engine/stages/planner_revise.py`.**
   - Add `_scrubbed_failure_reason(text: str, *extra_secrets: str | None) -> str` next to `_scrub_secrets` in `planner.py`. It collects non-empty `os.getenv` values for the env names in Assumptions (including `ANTHROPIC_API_KEY` and `CUSTOM_CODER_CMD`), drops `None` and blank entries from `extra_secrets`, calls `_scrub_secrets(text, *kept_extras, *env_values)`, then `redact_secret_patterns`, then returns `[:500]`.
   - Import `_scrubbed_failure_reason` in `planner_revise.py` beside the existing `_scrub_secrets` import. Leave `_scrub_secrets` in that import list.
   - Replace every failure `failure_reason=` argument with `_scrubbed_failure_reason(str(exc), cursor_key, gh.token)` at these sites only:
     - `run_plan`: `except LLMError` inside the `stages.plan` block; `except Exception` after `_auth_fatal_status` is true; the Cursor `dispatch` `else` branch that today assigns `safe_err = _scrub_secrets(...)`; the `llm.generate` `except Exception` when `stages.plan` is unset.
     - `run_revise`: the four analogous sites (`LLMError`, auth-fatal, Cursor dispatch non-fallback, `llm.generate`).
   - Do not change success `_send_plan_callback` / `_send_revise_callback` calls (no `failure_reason`).
   - Wrap `str(exc)` in the existing `print` of `[planner] Warning: callback failed` and `[planner-revise] Warning: callback failed` with `_scrubbed_failure_reason`.
   - Do not log `str(exc)` on the Cursor auto-fallback warning; it already logs `type(exc).__name__` only.

4. **Add `.github/PULL_REQUEST_TEMPLATE.md` and `SECURITY.md` at the repo root.**
   - This repo's PR template is specific to agent-factory. Sections, in order: `## Summary` (short paragraph placeholder), `## Linked plan / issue` (plan path or issue link), `## Verification` (checkboxes for `cd engine && uv run ruff check . && uv run pytest -v` when `engine/` changes, and `npm run lint && npx tsc --noEmit && npm run build && npm test` when `src/` changes), `## Security / protected paths` (checkboxes that the PR does not modify `.github/workflows/**`, `src/proxy.ts`, `src/db/schema.ts`, or root `.agent-factory.yml` unless the linked plan explicitly allows it, and that the diff contains no secrets or `.env` values).
   - `SECURITY.md` sections: `# Security Policy`, `## Reporting a vulnerability` (use GitHub private vulnerability reporting on the repository that holds the deployment; do not open a public issue that contains a live token; say what to include: affected repo, version or commit, impact, and a masked indicator of the secret), `## Threat model (self-hosted)` covering: forged webhooks if HMAC on the raw body is skipped; forged callbacks if `ORCHESTRATOR_CALLBACK_SECRET` is weak or compared non-constantly; theft of `GEMINI_API_KEY`, `NVIDIA_API_KEY`, `ANTHROPIC_API_KEY`, `GROQ_API_KEY`, `GH_TOKEN` / `GITHUB_TOKEN`, `CURSOR_API_KEY`, and `RENDER_DEPLOY_HOOK_URL`; secrets committed in PR diffs (the engine scanner is a backstop and does not replace GitHub secret scanning or rotation); factory checkout is read-only and target writes stay in the target repo; do not commit `.env` or real keys in `.env.example`. No email address, no `NEXT_PUBLIC_` secret, no live token examples.

5. **Edit `src/lib/bootstrap-templates.ts` additively.**
   - Keep `export type BootstrapPreset` and `export function getBootstrapTemplates` with the same signature.
   - Add two string constants, `PULL_REQUEST_TEMPLATE_MD` and `SECURITY_MD`. Do not copy the repo PR template into `PULL_REQUEST_TEMPLATE_MD`. The bootstrapped template keeps the same section headings (`## Summary`, `## Linked plan / issue`, `## Verification`, `## Security / protected paths`) and is generic for a target repo: `## Verification` tells the author to run the `test_command` declared in `.agent-factory.yml`; `## Security / protected paths` names `.github/workflows/**` and `.agent-factory.yml` plus a checkbox that the diff contains no secrets or `.env` values. It must not mention `engine/`, `src/proxy.ts`, or `src/db/schema.ts`.
   - `SECURITY_MD` uses the same section headings as step 4. The security text must be generic for a target repo (same sections; do not hardcode `ankul01/agent-factory` as the only place to report).
   - Put both into the `shared` record inside `getBootstrapTemplates` so both presets receive `.github/PULL_REQUEST_TEMPLATE.md` and `SECURITY.md`. Do not change existing workflow string constants (`PLANNER_YML`, `PLANNER_REVISE_YML`, `CODE_FIX_YML`, `TRIGGER_CODER_YML`, `prReviewYml`, `CI_YML`, `ciMainYml`, `agentFactoryYaml`, `PYPROJECT_TOML`, `TEST_SMOKE_PY`).
   - Do not edit `src/lib/bootstrap-repo.ts`. Existing skip-if-present behavior is what makes generation non-destructive.

6. **Tests.**
   - Add `engine/tests/test_secret_scan.py`. Tests stay offline (`tmp_path`, `unittest.mock.MagicMock`, no live HTTP). Build every fixture secret by concatenation in memory so the test source has no contiguous high-confidence literal. Assertion helper raises `AssertionError("raw secret appeared in scanner or review output")` without interpolating the secret or the comment body.
   - Cases: one positive detection per pattern name, including `google_api_key`, `groq_api_key`, and `nvidia_api_key`, plus both Cursor shapes (`crsr_` and 64-hex `key_`) under `cursor_api_key`; `sk-ant-` is not also counted as OpenAI; a `cursor_` identifier and a short `key_` string are not findings; deleted-line and `+++` header negatives; placeholder suppression in `tests/test_fixture.py` and `.env.example`; an unmarked token in those paths is a finding; the same placeholder line under `src/app.ts` still flags; masked prefix present and raw secret absent; `run_pr_review` with a secret diff does not call `build_review_prompts`, the LLM, or `run_configured_llm_stage`, returns `CHANGES_REQUESTED`, `p0_count == 1`, `[P0]` in the body, and does not call `comment_on_pr` when `dry_run=True`; secret past 100_000 characters still blocks; clean diff still invokes the provided LLM client (spy); secret plus a protected path (`diff --git` touching `.github/workflows/ci.yml` and `.agent-factory.yml`, matching the existing protected-path test style) yields `needs_fix is False` and both blocks.
   - `test_secret_only_sets_needs_fix_false`: a secret-only diff (no protected path) with `test_status="PASSED"` and again with `test_status="FAILED"` both return `needs_fix is False` and `verdict == "CHANGES_REQUESTED"`.
   - `test_scrubbed_failure_reason_redacts_known_values_and_patterns`: call `_scrubbed_failure_reason` with a `cursor_key`, a `None` extra, and a concatenated `ghp_` token, assert `[REDACTED]` and `[REDACTED:github_pat]`, assert the raw values are absent, assert length `<= 500`, and assert a `None` extra does not raise or wipe the message.
   - `test_failure_callbacks_use_scrubber`: read the stage modules via `Path(__file__).resolve().parents[1] / "factory_engine" / "stages" / "planner.py"` and the sibling `planner_revise.py` (the engine root; not a process-cwd relative path). Assert no `failure_reason=str(exc)` and no `failure_reason=safe_err` remain; every `failure_reason=` uses `_scrubbed_failure_reason`.
   - `test_run_plan_and_run_revise_scrub_failure_callback`: offline behavioral test. Invoke `run_plan` and `run_revise` with a mocked failing LLM or Cursor exception whose message contains a sentinel key and a concatenated `ghp_` token. Assert the posted callback payload's `failureReason` contains `[REDACTED]` and `[REDACTED:github_pat]`, does not contain the raw sentinel or token, and has length `<= 500`. No live HTTP.
   - Update `src/lib/bootstrap-templates.test.ts` counts from 10 to 12 (`python-local`) and from 7 to 9 (`generic-local`). Assert both new paths exist. Assert `SECURITY.md` contains `## Reporting a vulnerability` and `## Threat model (self-hosted)`. Assert the bootstrapped PR template contains `## Summary` and `## Security / protected paths`, references `test_command` and `.agent-factory.yml`, and does not contain `src/proxy.ts`, `src/db/schema.ts`, or `engine/`. Leave the existing workflow, `secrets: inherit`, and secret-name header assertions in place.

## 5. Verification, Risks & Rollback

**Verification:**

```bash
cd engine && uv run ruff check . && uv run pytest -v
cd .. && npm run lint && npx tsc --noEmit && npm run build && npm test
git diff --name-only origin/main -- .github/workflows src/db/schema.ts src/proxy.ts .agent-factory.yml
```

The last command must print nothing. `npm test` already runs `src/lib/bootstrap-templates.test.ts`. Engine tests must stay offline (no `respx` route left unmocked, no real `git` push).

**Risks & Mitigations:**
- **Secret echo (auth / data exposure).** A finding dataclass that kept the raw match, an LLM prompt that included the diff, a callback `failureReason`, a `print` of `exc`, or a pytest assertion message could republish the credential. Mitigation: the dataclass stores only the masked prefix; a secret hit skips the LLM; redaction happens before the 500-character slice; `None` and blank extras are dropped; tests fail with a fixed string that does not contain the secret; fixture secrets are concatenated so this PR's diff is not itself a leak.
- **Live secret handed to code-fix.** Dispatching an external coder on a branch that already contains a credential can echo the key into a model prompt and into later commits. Mitigation: any non-empty `secret_findings` list sets `needs_fix = False` for both passing and failing tests, the same as a protected-path violation. The review comment still blocks merge with `[P0]`.
- **False positives blocking merge.** Short samples (`ghp_example`, `sk-test`, a short `key_` string, a bare `cursor_` identifier) do not meet the length or hex floors. Placeholder lines in `tests/` and `.env.example` are suppressed only when the marker is on that same added line. Humans still see path, line, pattern name, and four-character prefix so they can dismiss a bad match. No auto-merge is added.
- **False negatives.** Secrets on removed lines, split across lines, or encoded (base64) are out of scope. The PR template checklist is the human backstop. This scanner does not replace provider-side revocation.
- **Catastrophic backtracking.** An unbounded postgres userinfo pattern can stall a runner on a hostile diff. Mitigation: user and password groups are `[^\s:@/]+` and `[^\s@]+` joined by `:`, then `@`.
- **Backward compatibility.** No schema, webhook, or `workflow_call` change. `review_runs.verdict` and `p0_count` already exist. Callback JSON keys are unchanged. Clean PRs keep today's LLM review. Bootstrap only adds files; existing paths are not rewritten because `bootstrap-repo.ts` skips them. The bootstrapped PR template does not tell a Java or generic target repo to run agent-factory's `engine/` or `src/` commands.
- **Self-hosted timeout / quota.** The scanner is local regex on a diff GitHub already returned. Skipping the LLM on a hit reduces free-tier calls. No new retry loop and no new `fetch`. The added `AIza`, `gsk_`, and `nvapi-` patterns cover the free-tier providers this factory already calls.
- **Authorization.** No route is added to `PUBLIC_EXACT_PATHS`. No token is written to `NEXT_PUBLIC_*`. `SECURITY.md` does not contain a live inbox or a token.
- **Bootstrap count drift.** Current tests lock `python-local` at 10 and `generic-local` at 7. Those assertions must move to 12 and 9 in the same change or `npm test` fails. The bootstrapped PR template must stay generic or the new content assertions fail.
- **Protected-path and secret interaction.** Secret findings are folded in before the protected-path check. `needs_fix` stays `False` when workflows or `.agent-factory.yml` change, and also when the only problem is a secret. Auto-fix stays disabled in both cases.

**Rollback:** Revert the PR commit. The engine is sparse-checked-out from `main` on the next workflow run, so review behavior returns to LLM-only and plan failure callbacks return to today's strings without a database migration or a Vercel config change. Reverting the control plane stops new bootstraps from receiving the two Markdown files. Repositories that already received them keep harmless Markdown; deleting those files is optional and is not required for rollback. No column, index, or workflow input is introduced, so a revert cannot strand a live row or a caller workflow.

```json plan-manifest
{
  "plan_id": "20261205-081627-os-03-pr-templates-secret-guards",
  "slug": "os-03-pr-templates-secret-guards",
  "requirement": "Add deterministic secret-leak scanning to PR review, scrub planner and planner-revise failure callbacks, and add PR template plus SECURITY.md for this repo and greenfield bootstrap.",
  "tasks": [
    {
      "id": "task-os-03-pr-templates-secret-guards",
      "title": "Secret-leak scan, scrubbed plan failure callbacks, PR template and SECURITY.md",
      "type": "general",
      "description": "Add engine/factory_engine/security/secret_scan.py and call it from run_pr_review so added-line credential patterns (including google_api_key, groq_api_key, nvidia_api_key, crsr_ and 64-hex key_ cursor keys) force [P0] and CHANGES_REQUESTED, skip the LLM, still run the protected-path check, set needs_fix false whenever any secret finding is present, and never echo the secret. Route every planner.py and planner_revise.py failure_reason and callback-failure print through _scrubbed_failure_reason (ANTHROPIC_API_KEY and CUSTOM_CODER_CMD included; None and blank extras filtered). Add .github/PULL_REQUEST_TEMPLATE.md and SECURITY.md, and add both files to getBootstrapTemplates for python-local (12) and generic-local (9), with the bootstrapped PR template generic for target repos. Do not modify .github/workflows/**, src/db/schema.ts, src/proxy.ts, or root .agent-factory.yml.",
      "depends_on": [],
      "owned_paths": [
        "engine/factory_engine/security/__init__.py",
        "engine/factory_engine/security/secret_scan.py",
        "engine/factory_engine/stages/pr_review.py",
        "engine/factory_engine/stages/planner.py",
        "engine/factory_engine/stages/planner_revise.py",
        "engine/tests/test_secret_scan.py",
        ".github/PULL_REQUEST_TEMPLATE.md",
        "SECURITY.md",
        "src/lib/bootstrap-templates.ts",
        "src/lib/bootstrap-templates.test.ts"
      ],
      "skills": ["fullstack-next"],
      "acceptance_criteria": [
        "run_pr_review forces CHANGES_REQUESTED and [P0] on high-confidence added-line secrets (including google_api_key, groq_api_key, nvidia_api_key, crsr_ and key_ 64-hex cursor keys), skips build_review_prompts, run_configured_llm_stage, and llm.generate, still runs the protected-path check, sets needs_fix false whenever secret findings are non-empty (PASSED or FAILED), and never includes the raw secret in the comment, summary, or callback",
        "Placeholder-marked lines under tests/ or in .env.example are ignored; unmarked high-confidence tokens in those paths are findings; the same token elsewhere is a finding; deleted lines and +++ headers are not findings; generic cursor_ identifiers and short key_ strings are not findings",
        "Clean diffs keep today's LLM review, truncation downgrade, incomplete-review downgrade, and protected-path needs_fix=False behavior",
        "Every planner.py and planner_revise.py failure_reason and callback-failure print goes through _scrubbed_failure_reason (known env values include ANTHROPIC_API_KEY and CUSTOM_CODER_CMD; None and blank extra secrets are filtered); success callbacks still omit failure_reason; posted failureReason is at most 500 characters",
        ".github/PULL_REQUEST_TEMPLATE.md and SECURITY.md exist with the specified sections; both presets include them; the bootstrapped PR template is generic (test_command, .github/workflows/**, .agent-factory.yml) and does not name engine/, src/proxy.ts, or src/db/schema.ts; template counts are 12 and 9",
        "No changes to .github/workflows/**, src/db/schema.ts, src/proxy.ts, or root .agent-factory.yml",
        "cd engine && uv run ruff check . && uv run pytest -v and npm run lint && npx tsc --noEmit && npm run build && npm test pass with zero errors"
      ]
    }
  ]
}
```
