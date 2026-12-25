---
plan_id: 20261225-105942-fix-plan-review-false-positive-path-find
status: draft
created_at: 2026-12-25T10:59:42Z
requirement: "Fix deterministic plan-review path parsing so slash-separated prose is not treated as a missing repository path, and record skipped plan-review telemetry as skipped with the skip reason instead of a successful empty LLM run."
---

> **Human Review Required:** This plan is a draft. Review the Markdown, then merge only when you approve this exact version for implementation. Reply with `/revise` to change a recommended default below.

# Fix plan-review false-positive path findings and skipped telemetry

Root cause on `main` @ `7da8fb4`: `_looks_like_repo_path` in `engine/factory_engine/stages/plan_review.py` returns true for any token matching `^[a-zA-Z0-9._-]+/` once a slash is present. `_extract_paths_from_line` therefore treats prose such as `plan/code/review` and `read/write` as repository paths. `compute_deterministic_findings` then emits `[P1] Proposed edit path '…' is absent from the trusted base tree.`, which can push a good plan to `CHANGES_REQUESTED`. Separately, `_skip_result` builds telemetry with `status_override="success"` and an empty attempts list, so `format_pr_telemetry_footer` renders `⚡ none · 0.0s · 0 fallbacks`.

## 1. Clarifying Questions and Assumptions

### Clarifying Questions

- Should a denylist token wrapped in backticks, for example `` `and/or` `` or `` `CI/CD` ``, still be rejected as prose? *(Recommended default: yes. The denylist is a backstop and applies to both backtick and inline matches.)*
- Should an unbackticked, extensionless token whose first segment is absent from the trusted base tree, for example `vendor/foo`, be ignored by the missing-path check? *(Recommended default: yes. Unbackticked tokens need a known file extension, a trailing `/`, a `/**` or `/*` suffix, or a first segment that exists in the trusted base tree. Backticks still mark a path.)*
- Should a skipped plan review start posting a pull-request comment so the new footer is visible on the PR? *(Recommended default: no. Keep the current skip contract: `skipped=True`, `verdict="PENDING"`, empty `comment_body`, and no `comment_on_pr`. Change only telemetry status, skip reason, footer text, and step-summary text.)*
- Should denylist matching be case-insensitive so `ci/cd` is treated like `CI/CD`? *(Recommended default: yes, case-insensitive exact match after path normalization.)*

### Assumptions

- `_looks_like_repo_path`, `_extract_paths_from_line`, `_normalize_repo_path_candidate`, `compute_deterministic_findings`, `_skip_result`, `build_stage_telemetry`, `format_pr_telemetry_footer`, `format_step_summary_markdown`, and `append_pr_telemetry_footer` keep their current public roles. New parameters, if added, are keyword-only with defaults so existing call sites remain valid.
- A “known file extension” means the final path segment contains a `.` followed by a non-empty alphanumeric suffix, which covers the required examples `src/lib/status.ts` and `docs/plans/x.md` without a language-specific extension list.
- Top-level names are derived only from `base_tree_files` already passed into `compute_deterministic_findings`: for each trusted path, take the first POSIX segment after stripping `./` and normalizing `\\` to `/`.
- `.agent-factory.yml` remains a special-case path even without a slash, matching the current `_looks_like_repo_path` branch.
- `StageStatus` may add `"skipped"`. `StageTelemetry` may add optional `skip_reason: str | None = None`. Existing `success` / `failed` payloads remain valid. `src/` does not parse engine telemetry models.
- Secret-scan and companion-manifest short-circuits in `run_plan_review` keep `status_override="success"` because those runs are not skips.
- Tests stay offline under `engine/tests/` with `pytest`. No new packages.

## 2. Scope and Non-Goals

- **In Scope:**
  - Tighten `_looks_like_repo_path` / `_extract_paths_from_line` so slash-separated prose is not extracted as a repository path.
  - Keep genuine paths, including missing ones, detectable: `src/lib/status.ts`, `docs/plans/x.md`, backtick paths, trailing `/`, and `/**` / `/*`.
  - Add the denylist backstop: `and/or`, `read/write`, `input/output`, `plan/code/review`, `CI/CD`, `on/off`, `yes/no`, `client/server`.
  - Record skipped plan reviews with status `skipped` and the existing `skip_reason`.
  - Render skipped footers as `skipped · <reason>` and skipped step summaries as skipped with that reason.
  - Add offline tests in `engine/tests/test_plan_review.py`, plus telemetry formatter coverage in `engine/tests/test_telemetry.py` if the shared formatters change.
- **Non-Goals:**
  - Changing LLM prompts, verdict thresholds, or `_PLAN_REVIEW_PROTECTED` / `find_protected_path_violations` rules.
  - Editing `.github/workflows/**`, `src/db/schema.ts`, `src/proxy.ts`, or root `.agent-factory.yml`.
  - Changing companion `.plan.json` validation, `_load_companion_manifest`, or sidecar-only review behavior.
  - Changing skip reasons, skip control flow, or posting comments for skipped reviews.
  - Changing `pr_review.py` skip telemetry (`status_override="success"` on that stage).
  - Auto-merge, auto-approve, `/fix`, or `/revise` from plan review.

## 3. Acceptance Criteria

1. **Given** an otherwise valid plan whose in-scope lines include `- Update the plan/code/review pipeline`, `- Support read/write access for the token`, `and/or`, `input/output`, and `CI/CD`, **when** `compute_deterministic_findings` runs against a trusted base tree that does not contain those tokens, **then** the findings contain zero messages matching `absent from the trusted base tree` for `plan/code/review`, `read/write`, `and/or`, `input/output`, or `CI/CD`.
2. **Given** the same denylist tokens wrapped in backticks, **when** findings are computed, **then** those tokens still produce zero missing-path findings.
3. **Given** an in-scope affirmative line `Update \`src/lib/status.ts\`` or `Update \`docs/plans/x.md\``, **when** that path is absent from `base_tree_files`, **then** findings include exactly one `[P1]` `Proposed edit path \`<path>\` is absent from the trusted base tree.` for that path. **Given** the same path is present in `base_tree_files`, **then** that missing-path finding is absent.
4. **Given** an unbackticked in-scope line that cites `src/lib/github.ts` and `src/lib/github.ts` is absent from the trusted base tree, **when** findings are computed, **then** the existing missing-path `[P1]` still fires because the token has a file extension.
5. **Given** `_looks_like_repo_path` / `_extract_paths_from_line`, **when** the candidate is `.agent-factory.yml`, a trailing `/` directory, or a `/**` / `/*` glob, **then** the current path classification still holds. Protected-path `[P0]` behavior for `src/db/schema.ts`, `.github/workflows/**`, and `.agent-factory.yml` is unchanged.
6. **Given** `_skip_result` for any existing skip reason, **when** the result is returned, **then** `skipped is True`, `verdict == "PENDING"`, `comment_body == ""`, `stage_telemetry.status == "skipped"`, `stage_telemetry.skip_reason` equals `PlanReviewResult.skip_reason`, and `stage_telemetry.attempts == []`.
7. **Given** skipped plan-review telemetry, **when** `format_pr_telemetry_footer` runs, **then** the summary line is `skipped · <reason>` and the footer does not contain `none · 0.0s · 0 fallbacks`. **When** `format_step_summary_markdown` runs on the same telemetry, **then** the Markdown shows status `skipped` and the skip reason, and does not present the run as a successful empty model call.
8. **Given** a successful LLM stage telemetry object with a winning model, **when** `format_pr_telemetry_footer` runs, **then** the existing `⚡ <model> · <seconds>s · <fallbacks>` summary is unchanged. **Given** failed telemetry with `winning_model is None`, **then** `⚡ none ·` remains.
9. **Given** existing plan-review tests for protected paths, missing `src/lib/github.ts`, fenced-manifest paths, companion `.plan.json` validation, secret-scan short-circuit, and skip-without-comment, **when** `cd engine && uv run pytest -v` runs, **then** those tests still pass.
10. **Given** the implementation diff, **when** inspected, **then** it does not modify `.github/workflows/**`, `src/db/schema.ts`, `src/proxy.ts`, LLM prompt strings in `plan_review.py`, `_apply_verdict_rules`, or companion-manifest loaders.

## 4. Proposed Implementation Steps

| Step | File | Change | Invariants |
| --- | --- | --- | --- |
| 1 | `engine/factory_engine/stages/plan_review.py` | Add a module-level denylist frozenset of the eight prose tokens. Compare after `_normalize_repo_path_candidate` and case-folding. | Existing constants `_PLAN_REVIEW_PROTECTED`, `_BACKTICK_PATH_RE`, `_INLINE_PATH_RE` stay. |
| 2 | `engine/factory_engine/stages/plan_review.py` | Extend `_looks_like_repo_path` with keyword-only `from_backticks: bool = False` and `top_level_names: set[str] \| None = None`. Keep URL / leading-`*` / `.agent-factory.yml` guards. After the slash check, accept a candidate only when it is denylist-negative **and** at least one of: `from_backticks`, known file extension, trailing `/`, suffix `/**` or `/*`, or first segment in `top_level_names`. | `.agent-factory.yml` still returns true. Globs still return true. Denylist wins even when backticks are present. |
| 3 | `engine/factory_engine/stages/plan_review.py` | Thread `top_level_names` through `_extract_paths_from_line`. Pass `from_backticks=True` for `_BACKTICK_PATH_RE` matches and `from_backticks=False` for `_INLINE_PATH_RE` matches. | Dedup/`seen` behavior stays. Returned paths stay POSIX with `./` stripped. |
| 4 | `engine/factory_engine/stages/plan_review.py` | In `compute_deterministic_findings`, derive `top_level_names` from `base_tree_files` and pass it into `_extract_paths_from_line`. Keep missing-path `[P1]` for extracted paths absent from `base_set`, skipping `_NEW_FILE_RE` lines, globs, and protected-path hits. Do not re-apply a stricter `_looks_like_repo_path` that would drop a backtick-only extracted path. | Public signature of `compute_deterministic_findings` stays `(plan_text, changed_files, plan_dir, owned_paths, base_tree_files, requirement_text)`. Non-Goals / Verification / negation skipping stays. Companion owned-path `[P0]` loop stays. |
| 5 | `engine/factory_engine/llm/telemetry.py` | Add `"skipped"` to `StageStatus`. Add optional `skip_reason: str | None = None` on `StageTelemetry`. Add keyword-only `skip_reason` to `build_stage_telemetry` and copy it onto the model. When `status_override="skipped"`, keep `winning_model` unset unless attempts already succeeded. | `success` / `failed` aggregation stays. `schema_valid is False` still forces `failed`. Existing JSON round-trip without `skip_reason` still validates. |
| 6 | `engine/factory_engine/llm/telemetry.py` | In `format_pr_telemetry_footer`, if `telemetry.status == "skipped"`, set the summary line to `skipped · {reason}` where `reason` is `skip_reason` or `"plan review skipped"` when blank. In `format_step_summary_markdown`, if skipped, render `**Status:** \`skipped\`` and a `**Reason:**` line, and omit a fake model/latency success reading. Update `_TELEMETRY_FOOTER_MARKER` / `append_pr_telemetry_footer` so a skipped footer is still detected as already appended. | Non-skipped footers keep `⚡ {model} · {seconds:.1f}s · {fb}`. `append_pr_telemetry_footer(body, None)` still returns `body`. |
| 7 | `engine/factory_engine/stages/plan_review.py` | Change `_skip_result` to call `build_stage_telemetry("plan_review", [], wall_clock_ms=0, status_override="skipped", skip_reason=reason)`. Keep print, `skipped=True`, `verdict="PENDING"`, empty comment fields. | All current `_skip_result(...)` call sites keep the same skip reasons. Secret-scan and companion-failure telemetry stay `status_override="success"`. |
| 8 | `engine/factory_engine/llm/client.py` | Widen `LLMClient.build_stage_telemetry(..., status_override: Literal["success", "failed", "skipped"] \| None = None)` so the client type matches `StageStatus`. No skip-path behavior change is required in the client. | `generate` / waterfall / timeout behavior stays. |
| 9 | `engine/tests/test_plan_review.py` | Add tests for AC 1–7 and 9: prose lines produce no missing-path finding; denylist backticks produce none; missing `src/lib/status.ts` and `docs/plans/x.md` still `[P1]`; present copies do not; skip result telemetry/footer/step summary show skipped with the reason; existing skip tests still assert no comment. Import `format_pr_telemetry_footer` and `format_step_summary_markdown` as needed. | Existing helpers `_plan_markdown`, `_mock_gh`, `_diff_for_paths` stay. Tests remain offline. |
| 10 | `engine/tests/test_telemetry.py` | Add formatter tests for skipped vs success vs failed so shared telemetry contracts stay locked. Keep `test_format_pr_telemetry_footer_labels` assertions for `⚡ gemini-3.8-flash` and `⚡ none ·`. | JSON round-trip test still passes with default `skip_reason is None`. |

**Protected paths:** do not modify `.github/workflows/**`, `src/db/schema.ts`, `src/proxy.ts`, or root `.agent-factory.yml`. Do not edit `engine/factory_engine/stages/pr_review.py` protected-path helpers except by calling the existing `find_protected_path_violations`.

**Preserved Invariants**

- Plan-review skip still returns exit-success behavior at the CLI (`review-plan` complete with `skipped=True`) and still does not write `needs_fix`.
- Missing genuine paths remain `[P1]`. Protected paths remain `[P0]` and still force `CHANGES_REQUESTED`.
- `_apply_verdict_rules` thresholds stay: any `[P0]` → `CHANGES_REQUESTED`; truncated plan or missing requirement can downgrade `APPROVED` to `PENDING`.
- Companion `.plan.json` validation, sidecar-only diffs, and secret-scan short-circuit stay unchanged.
- Successful and failed LLM telemetry footers keep the current `⚡` summary format.
- `compute_deterministic_findings` remains a pure offline function.

**Negative / Out-of-Order Cases**

- Unbackticked prose with slashes is ignored even when the trusted tree is empty.
- Denylist tokens remain ignored when a target repo happens to contain a top-level `plan`, `read`, or `CI` name.
- A missing path cited only under Non-Goals, Verification, a fenced block, or a negation line still produces no missing-path finding.
- `_NEW_FILE_RE` lines (`create` / `add` / `new file`) still skip the missing-path `[P1]`.
- Skip reasons with quotes or punctuation, for example `head ref 'main' does not start with plan/`, appear in the footer without looking like a model name.
- Re-running a skipped review rebuilds the same skipped telemetry; it does not emit a successful empty attempt list.
- Unknown or empty `base_tree_files` still allows extension-bearing and backtick paths to be checked; it does not resurrect prose tokens.

**Requirement traceability**

| Requirement | Implementation steps | Tests / AC |
| --- | --- | --- |
| 1. Reject prose tokens; keep real/missing paths | 1–4 | AC 1–5, 9 |
| 2. Skipped telemetry and footer/step summary | 5–8 | AC 6–8 |
| 3. Tests in `engine/tests/test_plan_review.py` | 9–10 | AC 1–9 |
| Non-goals: prompts, verdicts, protected paths, workflows, schema, proxy, companion JSON | Steps 4, 7, protected-path note | AC 5, 9, 10 |
| Verification: ruff + pytest; repro lines; skipped footer | Verification section | AC 1, 7, 10 |

## 5. Verification, Risks & Rollback

- **Verification:**
  - `cd engine && uv run ruff check . && uv run pytest -v`
  - Targeted: `cd engine && uv run pytest -v tests/test_plan_review.py tests/test_telemetry.py`
  - Confirm the reproduction strings yield zero `absent from the trusted base tree` findings.
  - Confirm skipped footer/step summary no longer shows `none · 0.0s · 0 fallbacks`.
  - No `src/` verification is required unless a TypeScript file is touched; this plan does not touch `src/`.
- **Risks & Mitigations:**
  - **False negatives on real paths:** a new top-level directory cited without backticks or extension could be missed. Mitigation: backticks, extensions, trailing `/`, globs, and existing first segments still count; tests lock `src/lib/status.ts` and `docs/plans/x.md`.
  - **False positives remaining:** a denylist miss such as `foo/bar` prose whose first segment exists would still flag. Mitigation: denylist is a backstop; first-segment matching uses the trusted base tree only.
  - **Telemetry compatibility:** adding `skipped` and optional `skip_reason` is additive. Mitigation: default `skip_reason=None`; existing success/failed formatters unchanged; `emit_telemetry` already posts `model_dump(mode="json")`.
  - **Footer idempotency:** a skipped summary without `⚡` could make `append_pr_telemetry_footer` append twice if a skip comment is added later. Mitigation: update the marker check in the same change.
  - **Auth / schema / timeouts:** no webhook, session, Drizzle, or LLM-timeout changes. Engine tests remain mocked/offline. No new network calls.
- **Rollback:** revert the implementation commit on the default branch. The change is engine-only and additive in telemetry fields, so rollback needs no database migration and no workflow rollback. Plan-review skip behavior returns to `status_override="success"` and the previous path heuristic.

```json plan-manifest
{
  "plan_id": "20261225-105942-fix-plan-review-false-positive-path-find",
  "slug": "fix-plan-review-false-positive-path-find",
  "requirement": "Fix deterministic plan-review path parsing so slash-separated prose is not treated as a missing repository path, and record skipped plan-review telemetry as skipped with the skip reason instead of a successful empty LLM run.",
  "tasks": [
    {
      "id": "task-plan-review-path-and-skip-telemetry",
      "title": "Reject prose path false positives and mark skipped plan-review telemetry",
      "type": "engine",
      "description": "Tighten plan_review path extraction so slash prose is not a missing-path P1, keep genuine missing paths as P1, record _skip_result telemetry as skipped with the skip reason, and render skipped footer/step-summary text. Do not change prompts, verdict thresholds, protected-path rules, workflows, schema, proxy, or companion .plan.json validation.",
      "depends_on": [],
      "owned_paths": [
        "engine/factory_engine/stages/plan_review.py",
        "engine/factory_engine/llm/telemetry.py",
        "engine/factory_engine/llm/client.py",
        "engine/tests/test_plan_review.py",
        "engine/tests/test_telemetry.py"
      ],
      "skills": ["fullstack-next"],
      "acceptance_criteria": [
        "Reproduction prose lines yield zero absent-from-the-trusted-base-tree findings.",
        "Missing src/lib/status.ts and docs/plans/x.md still produce P1 findings.",
        "Skipped plan review telemetry status is skipped and the footer/step summary show skipped with the reason, not none · 0.0s · 0 fallbacks.",
        "cd engine && uv run ruff check . && uv run pytest -v passes."
      ]
    }
  ]
}
```
