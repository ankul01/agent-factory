---
plan_id: 20261216-045512-fixed-plan-contract-for-insta-automation
status: draft
created_at: 2026-12-16T04:55:12Z
revised_at: 2026-12-16T10:22:34Z
---

> **Human Review Required:** This plan is a draft. Review the scope, acceptance criteria, and implementation steps, then approve or request another `/revise` before coding starts.

# Fixed plan contract for coding agents

Root cause: a coding run failed because a companion `.plan.json` did not match `PlanManifest` (`engine/factory_engine/planning/dag.py`). `trigger_coder._load_plan_manifest_if_multi_task` calls `PlanManifest.model_validate_json` directly, and `plan_review._collect_owned_paths` calls `PlanManifest.model_validate` on the same file and swallows the error. A prompt-and-reject change (PR #90) failed the RF-01–RF-06 shapes. This plan replaces that approach with one read-time normalizer shared by every Python reader and by `GET /api/plans/manifest`. Legacy shapes load with warnings. A companion that is still invalid after normalization blocks plan review. The RF shapes used in tests are six sanitized fixtures written in this repo. This plan does not fetch another repository and does not commit downstream private filenames.

Flow this plan locks in: an issue becomes a requirement filed in this repo, `factory-engine plan` writes one plan from that requirement, the coder receives that plan as its instruction set, and a mid-flight change is a new requirement (a new plan PR), not an edit pasted into a review comment.

## 1. Clarifying Questions and Assumptions

### Clarifying Questions

- None

### Assumptions

- Human answers on 2026-12-16 are in force. Multi-wave legacy manifests flatten in wave order. Every task in wave N+1 gains `depends_on` edges to every task id in wave N, preserving existing ids first. Each category emits its own warning line (flatten, the dropped-key list, each ignored `protected_paths`, each RF substitution). Plan review aggregates those lines into one `[P1]`. Raise when a wave is missing, empty, or not an object, when any element of `tasks` or `waves[].tasks` is not an object, when top-level `waves` is `[]` or not a list, when the normalized `tasks` array is empty, or when a task lacks `id`, `title`, or `description`. Those cases are errors. They are not skipped. Legacy shapes load with warnings. They are not rejected for using `waves`.
- Plan review on every push must not edit workflow files. The existing plan-review workflow already runs on `pull_request` types `opened`, `synchronize`, `reopened`, and `ready_for_review` for `plan/*` heads when the plans directory changes, and that filter already includes companion manifests. This PR closes the engine gap so a sidecar-only diff is reviewed, and the implementation PR body says that in one sentence. Invalid planner output blocks in `run_plan_review`, not in `trigger-coder`. `scan_added_diff_lines` stays ahead of companion validation. When more than one `.plan.json` sits under `plan_dir`, every file is validated in sorted path order.
- `launch_feature_agent` stays unable to set a branch. Its payload stays `name`, `prompt`, `env`, `repos`, `autoCreatePR`, and optional `model`. The Cursor prompt keeps the pre-checked-out branch sentence and `do NOT run git checkout -b`. It does not add the sentence `Create a new feature branch`. It names `feature/<plan_id>` or `feature/<plan_id>-task-<task_id>`, the line `Plan: <plan_id>`, and the plans-directory markdown path for that plan id. `test_build_coder_prompt_preserves_prebound_branch` is updated in the same change. A non-empty returned `branchName` that does not contain `plan_id` fails the coding callback with `FAILED` and raises `CoderTriggerError` before any `RUNNING` callback. An empty or missing `branchName` logs a warning and continues. When a coding PR is later linked, the head ref must contain `plan_id` or the body must pass the existing `matchPlanReferenceInBody`. If neither holds, the coding task is `FAILED` with a clear reason, unless that row is already `MERGED` or `COMPLETED`. Fix mode still checks out `pr_head_ref` and does not rename it. `prepare_branch` adds keyword-only `plan_id: str = ""` so a direct `mode="fix"` call does not raise `TypeError`. Feature mode still raises `RuntimeError` when `not plan_id.strip()`, before `fetch` or `checkout`.
- `matchFeatureBranch` in `src/lib/status.ts` already accepts both branch forms for this plan id. Checked against the current function: slug `fixed-plan-contract-for-insta-automation` (40 characters, `SLUG_REGEX` passes) and plan id `20261216-045512-fixed-plan-contract-for-insta-automation`. `feature/<plan_id>` matches that slug and plan id and does not match slug `auth`. `feature/<plan_id>-task-task-plan-contract` matches. The same branch does not match a shorter slug `fixed-plan-contract`. `feature/<plan_id>-task-TaskUI` does not match, because the task suffix class is `[a-z0-9_-]`. `prepare_branch` therefore keeps the literal prefix `feature/` (the prefix already used by `feature/ai-…`) and appends `-task-<task_id>` only when `task_id` matches `^[a-z0-9_-]+$`. Do not edit `matchFeatureBranch`.
- `matchPlanReferenceInBody` looks for a plan markdown file whose name is the plan id, or a timestamp plus the slug, under the plans directory. The line `Plan: <plan_id>` does not pass it. The Cursor prompt and `open_feature_pr` include both `Plan: <plan_id>` and that plan markdown path. The link-time check calls the existing function and does not change it.
- Requirement text for criterion 6, in order: a non-empty frontmatter `requirement` string; otherwise `extract_requirement_text(plan_markdown, pr_body)`, which returns that frontmatter string when present and otherwise the PR body. `trigger_coder` passes the `pr_body` argument already on `run_trigger_coder`. When that result is empty, keep the JSON value and warn. This draft's frontmatter has no `requirement` key. The companion sidecar's `requirement` is the full sentence in `.plan.json`, so that sentence is kept. The `^RF-\d+$` override runs inside `normalize_legacy_plan_manifest(payload, *, requirement_override="")` and inside `normalizePlanManifestPayload`. `load_plan_manifest_dict` does not apply a second override. `extract_plan_manifest` logs the normalizer warnings, then overwrites `plan_id`, `slug`, and `requirement` with its function arguments.
- The six legacy fixtures have no `requirement` key. They have `requirement_ref` set to `RF-01` … `RF-06`. The normalizer copies `requirement_ref` into `requirement` when `requirement` is missing or blank and `requirement_ref` matches `^RF-\d+$`, then drops `requirement_ref`. A non-empty non-RF override still replaces that token. That is what lets `GET /api/plans/manifest` return 200 for `engine/tests/fixtures/legacy-rf/rf-03.plan.json`. `planManifestSchema` requires `requirement` with `min(1)`. The files are authored in this repo. Tests do not download them. They do not use downstream product filenames. They omit `plan_id` and `slug`. `planManifestSchema` requires both with `min(1)`, so `GET /api/plans/manifest` fills a missing or blank `plan_id` from the `planPath` stem and a missing or blank `slug` with the `extract_slug_from_plan_id` rule (`^\d{8}-\d{6}-(.+)$`, then at most 40 characters) after normalization and before `safeParse`. A non-empty JSON `plan_id` or `slug` is kept.
- Python 3.12, `pydantic` v2, and `pyyaml` stay the engine stack (`engine/pyproject.toml`). TypeScript validation stays on `zod` (`package.json`). Tests stay offline (`pytest`, `respx` only if HTTP is stubbed, `node:test` via `npm test`). Fixture files are written into the repo. Tests do not fetch GitHub.
- Deprecation output is `logging.getLogger("factory_engine.planning.dag").warning` in Python and `console.warn` in the manifest route. One line per warning. Do not `print` secrets. Do not add response fields.
- An RF reference is the full string match `^RF-\d+$` (examples: `RF-03`, `RF-06`).
- Known top-level manifest keys are `plan_id`, `slug`, `requirement`, `tasks`, `waves`, and `requirement_ref`. `waves` is consumed when it is the task source and is not also listed as a dropped key. `requirement_ref` is consumed by the rule above. Any other top-level key is dropped. Unknown task keys other than `protected_paths` (the fixtures use `verification_commands`) stay ignored by the current models: pydantic's default ignore, and Zod's default strip. They are not copied into `owned_paths`.
- `PlanTask` required fields stay `id`, `title`, and `description`. `type` still defaults to `"general"`. `depends_on`, `owned_paths`, `skills`, and `acceptance_criteria` still default to empty lists. The TypeScript normalizer fills those same defaults before `planManifestSchema.safeParse`, because `planTaskSchema` has no defaults of its own. This plan's own task `type` is `general` because the change touches both `engine/` and `src/`.
- Python and TypeScript normalizers stay aligned: lexicographic dropped-key order, wave order, previous-wave dependency append, `protected_paths` dropped with no copy into `owned_paths`, `requirement_ref` handling, RF regex `^RF-\d+$`, and the same `ValueError` / `Error` message strings for a non-object task, an empty or non-list `waves` value, and an empty normalized `tasks` array. Both suites load `engine/tests/fixtures/legacy-rf/rf-03.plan.json` from disk and assert the same task count, the same dropped-key names, and that `protected_paths` is absent. A mismatch fails the test. There is no shared runtime artifact. The fixtures are the contract. The RF override lives in the normalizer in both languages.
- Read-time normalization does not rewrite the file on disk.
- No new environment variables, no Drizzle columns, no new `CallbackPayload` fields, no change to the bodies of `matchFeatureBranch`, `matchPlanBranch`, `matchPlanReferenceInBody`, `nextRequirementStatus`, or `transitionRequirementStatus`. `COMPLETED` is not added to `CODING_TASK_STATUSES`. A stored status string `COMPLETED` is still left untouched by the link-time `FAILED` write. `src/app/api/plans/manifest/route.ts` exports only `GET`. `src/app/api/requirements/[id]/sync/route.ts` exports only `POST`. Test hooks live in `src/lib/plan-manifest-route-deps.ts` and `src/lib/sync-route-deps.ts`.
- Human review at 2026-12-16T10:22:34Z is in force for the fixture directory, the route-deps split, the non-object and empty-task raises, the single RF-override owner, the `plan_id=""` default, secret-scan precedence, sorted companion validation, and the `MERGED` / `COMPLETED` link-time guard. The fenced `json plan-manifest` block in this file is the same JSON text as `docs/plans/20261216-045512-fixed-plan-contract-for-insta-automation.plan.json`, including top-level `plan_id`, `slug`, and `requirement`.

## 2. Scope and Non-Goals

- **In Scope:**
  - One normalizer used by `extract_plan_manifest`, companion `.plan.json` loads in `trigger_coder` and `plan_review`, and `planManifestSchema` parsing in `GET /api/plans/manifest`. The `^RF-\d+$` override is applied inside that normalizer in Python and TypeScript.
  - Legacy `waves[].tasks` flattening with synthesized cross-wave `depends_on`.
  - Hard failures, with no skipped elements, when a task element is not an object, when `waves` is `[]` or not a list, or when the normalized `tasks` array is empty.
  - Missing `owned_paths` becomes `[]` with a warning. `protected_paths` is discarded and never copied into `owned_paths`.
  - Unknown top-level keys dropped, every dropped key named in the warning.
  - `requirement_ref` of the form `RF-NN` fills a missing `requirement`, then the key is dropped. A non-RF frontmatter or `extract_requirement_text` result replaces an RF token.
  - Feature-branch names `feature/<plan_id>` and `feature/<plan_id>-task-<task_id>` that `matchFeatureBranch` already accepts, a fail-closed check when a coder returns a non-empty branch name without that id, and a link-time check when the returned branch name was empty. `prepare_branch`'s keyword-only `plan_id` defaults to `""`.
  - Cursor prompt text that names that branch and includes the Plan line plus the plan markdown path, while keeping the pre-checked-out branch rule.
  - `run_plan_review` reviews a `plan/*` PR whose diff includes a companion `.plan.json` under `plan_dir` even when the markdown file is not in that diff. `scan_added_diff_lines` runs before companion parsing. Every companion under `plan_dir` is validated in sorted path order.
  - Plan review records one `[P1]` finding whose message lists every normalization warning, and a `[P0]` `CHANGES_REQUESTED` short-circuit with no LLM call when a companion is still invalid or is malformed JSON.
  - Link-time `FAILED` upserts that leave an existing `MERGED` or `COMPLETED` `coding_tasks` row unchanged.
  - Offline unit tests for each acceptance criterion, including the six sanitized legacy fixtures under `engine/tests/fixtures/legacy-rf/`.
  - Route test hooks in `src/lib/plan-manifest-route-deps.ts` and `src/lib/sync-route-deps.ts`, so the manifest route exports only `GET` and the sync route exports only `POST`.
  - Filling a missing manifest `plan_id` and `slug` from `planPath` on `GET /api/plans/manifest` before `planManifestSchema.safeParse`.
- **Non-Goals:**
  - Editing `.github/workflows/**`, `src/db/schema.ts`, `src/proxy.ts`, or root `.agent-factory.yml`.
  - Rewriting historical `.plan.json` files in `docs/plans/`.
  - Changing planner prompt text to reject legacy manifests.
  - Auto-merge, auto-approve, `/fix`, or `/revise` from plan review.
  - New `coding_tasks` columns or callback payload keys. `CallbackPayload` field names stay as they are. `COMPLETED` is not added to the coding-task status union.
  - Inventing a Cursor API branch field on `launch_feature_agent`.
  - Changing `matchFeatureBranch`, `matchPlanBranch`, `matchPlanReferenceInBody`, `nextRequirementStatus`, or `transitionRequirementStatus`.
  - Parsing `Plan: <plan_id>` as a new matcher.
  - Fetching git blobs from `ankul01/insta-automations`, or committing downstream private filenames.
  - Exporting test hooks, setters, or resolvers from a Next.js `route.ts` file.

## 3. Acceptance Criteria

1. **Given** a feature-mode coder dispatch with plan id `20261216-045512-fixed-plan-contract-for-insta-automation` and no task id, **when** `prepare_branch` runs, **then** the branch is `feature/20261216-045512-fixed-plan-contract-for-insta-automation`. **Given** task id `task-plan-contract`, **then** the branch is `feature/20261216-045512-fixed-plan-contract-for-insta-automation-task-task-plan-contract`. **Given** a task id that fails `^[a-z0-9_-]+$`, **then** the branch stays `feature/<plan_id>` and the suffix is not appended. **Given** feature mode with a blank `plan_id`, including a call that omits `plan_id` so the default `""` applies, **then** the call raises `RuntimeError` before any `fetch` or `checkout`. **Given** fix mode with `plan_id` omitted, **then** the call does not raise `TypeError` and the branch remains `pr_head_ref`. **Given** a non-empty returned branch that does not contain the plan id, **then** the stage sends coding status `FAILED` and raises `CoderTriggerError`, and does not send `RUNNING`. **Given** an empty or missing returned branch, **then** the stage logs a warning, sends `RUNNING`, and does not raise. The string `implementation` is never substituted for a missing plan id. The Cursor prompt from `build_coder_prompt` contains the branch name, the line `Plan: <plan_id>`, and the plan markdown path. It still contains the pre-checked-out branch sentence and `do NOT run git checkout -b`, and it does not contain `Create a new feature branch`. `matchFeatureBranch` returns true for both branch forms with slug `fixed-plan-contract-for-insta-automation` and that plan id, and false for slug `auth` and for slug `fixed-plan-contract`. `codingPrCarriesPlanId` is true when the head contains the plan id, true when the body contains that plan markdown path, and false when the head is `feature/ai-abc` and the body is only `Plan: <plan_id>`. **Given** a link-time failure, **when** the existing `coding_tasks` row on the conflict target is `MERGED` or `COMPLETED`, **then** `status` and `failureReason` stay as they are and `requirements.status` is not written. **Given** a row that is `RUNNING` or `PR_OPEN`, **then** the same failure upserts `FAILED` with the existing reason string.
2. **Given** a legacy companion document or fenced `json plan-manifest` that uses `waves` and extra keys, **when** any shared reader loads it, **then** the result is a `PlanManifest` (Python) or a successful `planManifestSchema` parse (TypeScript), and the log contains a deprecation warning. The reader does not raise for that legacy shape. **Given** `GET /api/plans/manifest` with a session, `planPath` `docs/plans/20261216-030000-legacy-rf-03.md`, and the bytes of `engine/tests/fixtures/legacy-rf/rf-03.plan.json` (`requirement_ref`, `waves`, `depends_on_plan`, task `protected_paths`, task `verification_commands`, no top-level `tasks`, no top-level `requirement`, no top-level `plan_id` or `slug`), **then** the route fills `plan_id` `20261216-030000-legacy-rf-03` and `slug` `legacy-rf-03`, the status is 200, `available` is true, `manifest.tasks` has length 1, and `owned_paths` must not contain the workflows glob. A non-empty `plan_id` or `slug` already in the JSON is kept. **Given** a body that is still invalid after normalization, **then** the status is 422 and `details` is a list of `{ loc, msg }` with no `input` and no copy of the raw document. **Given** `src/app/api/plans/manifest/route.ts`, **then** the only export is the `GET` handler.
3. **Given** a task whose `protected_paths` list holds the workflows glob and whose `owned_paths` key is absent, **when** the manifest is normalized, **then** `owned_paths` is `[]` and the warning says `protected_paths` was ignored. The normalizer must not copy that glob into `owned_paths`. **Given** a task that already has `owned_paths` set to `engine/factory_engine/planning/dag.py` plus `protected_paths`, **then** `owned_paths` stays that single path.
4. **Given** two waves, wave 0 tasks `task-a` then `task-b`, wave 1 task `task-c` with `depends_on: []`, **when** flattened, **then** task order is `task-a`, `task-b`, `task-c`, and `task-c.depends_on` is `["task-a", "task-b"]`. **Given** one wave whose tasks already have `depends_on`, **then** those lists are unchanged. **Given** a wave object with no `tasks` array, a `tasks` or `waves[].tasks` element that is not an object, top-level `waves` set to `[]` or to a non-list, or a normalized `tasks` array that is empty, **then** the Python normalizer raises `ValueError` and the TypeScript normalizer throws `Error` before `planManifestSchema.safeParse`. A later Zod error is not the signal. The message strings match across both languages. **Given** markdown whose fenced `json plan-manifest` block is a legacy two-wave document, **when** `extract_plan_manifest` runs, **then** it returns a `PlanManifest`, logs a deprecation warning, and the later task's `depends_on` lists the earlier task ids. The returned `plan_id`, `slug`, and `requirement` equal the function arguments.
5. **Given** top-level keys `depends_on_plan` and `integration_prerequisite` plus any other unknown key, **when** normalized, **then** the manifest object has none of those keys, and one warning lists every dropped key in lexicographic order (`depends_on_plan`, `integration_prerequisite`, and the other key).
6. **Given** companion JSON `requirement` `RF-03` and frontmatter or `extract_requirement_text` text `Ship the normalizer`, **when** loaded through the normalizer, **then** `requirement` is `Ship the normalizer` and the warning names `RF-03`. **Given** JSON `requirement` `Ship the normalizer`, **then** that string is kept. **Given** both the JSON field and the override match `^RF-\d+$`, **then** the JSON field is kept. **Given** no frontmatter `requirement` and `extract_requirement_text` returning `""`, **then** the JSON value is kept and the warning says no frontmatter or body text was available. **Given** no `requirement` key and `requirement_ref` `RF-03` with an empty override, **then** `requirement` is `RF-03`, `requirement_ref` is absent, and the warning names `RF-03`. **Given** that same `requirement_ref` and override `Ship the normalizer`, **then** `requirement` is `Ship the normalizer`. The override is applied inside `normalize_legacy_plan_manifest` and `normalizePlanManifestPayload`. `extract_plan_manifest` still overwrites `plan_id`, `slug`, and `requirement` after those warnings are logged.
7. **Given** `run_plan_review` on a head that starts with the plan branch prefix, whose diff changes only the companion manifest under `plan_dir` and not the markdown, and the sibling markdown on disk is not the seed stub (`PLAN_STUB_MARKER`), **then** the stage does not return the skip reason `no markdown files under`. **Given** a diff with neither a plan markdown nor a companion manifest under `plan_dir`, **then** the existing skip reason remains. **Given** the seed stub, **then** the stage still skips with no LLM call. **Given** a diff that `scan_added_diff_lines` flags, **then** the stage returns the existing secret `CHANGES_REQUESTED` short-circuit and does not parse companion JSON and does not call the LLM. **Given** two companion files under `plan_dir`, **then** both are validated in sorted path order, including a failure that sorts after a valid file. This criterion is the engine behavior for a plan-contract diff. The existing workflow path filter stays as it is. The implementation PR body states that the plan-review workflow file is unchanged and that the plans-directory filter already covers companion manifests.
8. **Given** one or more companion `.plan.json` files under `plan_dir` on the PR head (in the diff or already beside the markdown under review), validated in sorted path order after `scan_added_diff_lines`:
   - **Warnings only** (legacy shape that validates): one `[P1]` deterministic finding whose message lists every warning (flattened waves, dropped keys, ignored `protected_paths`, RF requirement substitution) in path order. The LLM is still called. The warning alone does not force `CHANGES_REQUESTED`.
   - **Malformed JSON:** one `[P0]` finding, verdict `CHANGES_REQUESTED`, no LLM call. The comment has the parser message and does not contain the raw document. Every companion is still parsed in sorted path order, and each malformed file is named in that finding.
   - **Still fails after normalization**, including a `ValidationError` and a normalizer `ValueError` (duplicate ids, a cycle, an empty wave, a non-object task, an empty task list, or a task missing `id`, `title`, or `description`): one `[P0]` finding whose errors are `loc` and `msg` only, verdict `CHANGES_REQUESTED`, no LLM call. The comment does not contain the pydantic `input` value. The `ValueError` does not escape the stage.
   - **No sidecar on the head:** no manifest finding. A markdown-only review of a plan that has no companion continues. `_collect_owned_paths` does not swallow companion JSON or validation errors; it uses the manifest already produced for this check.

### Preserved invariants

- `extract_plan_manifest` still returns `None` when the markdown has no `json plan-manifest` fence, and still raises `ValueError` on invalid JSON. It calls `normalize_legacy_plan_manifest` with `requirement_override` set to its `requirement` argument, logs the returned warnings, and then overwrites `plan_id`, `slug`, and `requirement` with its function arguments.
- `PlanManifest` still rejects duplicate ids, self-dependencies, unknown `depends_on` targets, and cycles (`test_plan_manifest_rejects_cycles_and_missing_dependencies` stays valid).
- `_load_plan_manifest_if_multi_task` still returns `None` when the file is absent or the normalized task count is `<= 1`. Each `rf-01` … `rf-06` fixture normalizes to one task, so the loader returns `None` for those files.
- `_check_parallel_eligibility` is unchanged. A flattened multi-wave manifest has cross-wave `depends_on`, so `ready_tasks` is not the full task list, the stage logs the existing single-agent fallback (`manifest contains dependent Wave-2+ tasks`), and one coder receives the full plan prompt. Wave-2 tasks are not dropped.
- `run_plan`, `run_revise`, the plan branch prefix, `CallbackPayload.stage` values, and `dry_run` short-circuits stay as they are.
- `GET /api/plans/manifest` status codes stay: `401` without a session, `400` on `manifestQuerySchema` failure, `404` body `{ manifest: null, available: false }`, `422` on invalid JSON or a manifest that still fails schema after normalization, `504` on timeout, `502` on other GitHub failures. Success body stays `{ manifest, available: true }`. `requireAuthSession` stays first. The route does not log `GITHUB_PAT`. The route module exports only `GET`. After normalization, a missing or blank `plan_id` is the `planPath` stem and a missing or blank `slug` follows `extract_slug_from_plan_id`. A non-empty JSON value for either field is kept.
- Plan review verdicts stay `PENDING`, `APPROVED`, `CHANGES_REQUESTED`. Secret findings still skip the LLM and force `CHANGES_REQUESTED`, and that return happens before companion JSON is parsed. The invalid-companion path uses that same short-circuit shape after the secret scan. Human merge remains the approval gate.
- `requirements.status` is written only through `updateRequirementStatus` / `nextRequirementStatus`. `BACKLOG` is not marked `FAILED`. `DEPLOYED` and `READY_FOR_LOCAL` stay terminal. `smokeTestStatus` / `deployStatus` casing is untouched. A link-time coding failure does not write `requirements.status`.
- `git_ops.enforce_protected_paths` stays fail-closed. It must not treat the immutable workflow glob or the root factory config file as editable. Rename coverage stays on both sides of a rename through `porcelain_paths`.
- `matchFeatureBranch`, `matchPlanBranch`, and `matchPlanReferenceInBody` keep their current bodies.

### Negative / out-of-order cases

- Unknown top-level keys and missing `owned_paths` warn and continue. They do not raise.
- `protected_paths` never becomes an ownership grant.
- A non-object element inside `tasks` or `waves[].tasks` raises. It is not dropped. Top-level `waves: []` and a non-list `waves` value raise. A normalized `tasks` array of `[]` raises. A manifest with neither `tasks` nor `waves` fails the same way. Malformed `waves`, invalid JSON, duplicate ids, and cycles still fail validation. `run_plan` / `run_revise` keep the current behavior of logging `ignoring invalid plan-manifest block` and committing the markdown without a sidecar when `extract_plan_manifest` raises. `run_plan_review` does not ignore those failures on a companion file (criterion 8).
- A second identical read produces the same manifest and may log the same warning (pure function, no dedupe store).
- Stale or duplicate plan-review deliveries only add another PR comment. They do not merge, approve, or write `coding_tasks`.
- Upstream GitHub `401` / `403` / `404` / `422` on the manifest route stay on the paths above. The route does not parse the body before `manifestQuerySchema` succeeds.
- A missing Cursor `branchName` does not fail the launch. A later PR whose head omits the plan id and whose body fails `matchPlanReferenceInBody` fails the coding task, except when the existing row is `MERGED` or `COMPLETED`. A body that only contains `Plan: <plan_id>` does not satisfy that function.
- Normalization warnings do not skip the LLM. Validation failures do. Secret findings skip both the companion parse and the LLM.
- A fix-mode `prepare_branch` call that does not pass `plan_id` checks out `pr_head_ref`. It does not raise `TypeError`.

## 4. Proposed Implementation Steps

Protected paths that this PR must not modify: `.github/workflows/**` (including `plan-review.yml` and `reusable-plan-review.yml`), `src/db/schema.ts`, `src/proxy.ts`, root `.agent-factory.yml`.

Existing exports that stay intact: `PlanTask`, `PlanManifest`, `TaskType`, `extract_plan_manifest`, `PlanManifest.ready_tasks`, `PlanManifest.find_overlapping_paths`, `_normalize_owned_prefix`, `resolve_approved_plan`, `build_coder_prompt`, `run_trigger_coder`, `TriggerCoderResult`, `CoderTriggerError`, `extract_requirement_text`, `run_plan_review`, `PLAN_STUB_MARKER`, `compute_deterministic_findings`, `prepare_branch` (signature gains keyword-only `plan_id: str = ""` and `task_id: str | None = None`; fix mode behavior unchanged), `planManifestSchema`, `planTaskSchema`, `companionPlanJsonPath`, `manifestQuerySchema`, `planActionSchema`, `GITHUB_IDENTIFIER_REGEX`, `matchFeatureBranch`, `matchPlanBranch`, `matchPlanReferenceInBody`, `nextRequirementStatus`, `transitionRequirementStatus`. `GET` remains the only export of `src/app/api/plans/manifest/route.ts`. `POST` remains the only export of `src/app/api/requirements/[id]/sync/route.ts`.

| Step | File | Change | Covers |
|---|---|---|---|
| 1 | `engine/factory_engine/planning/dag.py` | Add `normalize_legacy_plan_manifest(payload: dict, *, requirement_override: str = "") -> tuple[dict, list[str]]` and call it from `extract_plan_manifest` after the list-or-object split and **before** the `plan_id` / `slug` / `requirement` overwrite and `PlanManifest.model_validate`. The `^RF-\d+$` override from step 4 runs inside this function, so `dag.py` and `_schemas.ts` share one owner. Add `load_plan_manifest_dict(raw: dict, *, plan_id: str, slug: str, requirement: str) -> PlanManifest` that calls the normalizer with `requirement_override=requirement`, logs warnings, fills an empty `plan_id` or `slug` from the arguments, and validates. It does not overwrite a non-empty JSON `plan_id` or `slug`, and it does not apply the RF override a second time. `extract_plan_manifest` passes its `requirement` argument as `requirement_override`, logs the warning list, and then assigns `payload["plan_id"]`, `payload["slug"]`, and `payload["requirement"]` from its arguments so the fence cannot replace the planner's requirement text. Both callers emit the same `logger.warning` lines from the returned warning list, one line per message. | AC 2, 3, 4, 5, 6 |
| 2 | `engine/factory_engine/planning/dag.py` | Flatten rules inside the normalizer. If `waves` is present and is not a list, or is `[]`, raise `ValueError` with message `waves: value is empty or not a list`. If `tasks` is present and is not a list, raise `tasks: value is not a list`. If `tasks` is a non-empty list, every element must be a dict; otherwise raise `tasks: element <i> is not an object`. Then keep that list and append `waves` to the dropped-key list when `waves` is present. If `tasks` is missing or `[]` and `waves` is present, flatten in order and do not also list `waves` as a dropped key. A wave that is not an object, or whose `tasks` is not a non-empty list, raises `waves[<i>]: tasks is missing or empty`. A `waves[].tasks` element that is not a dict raises `waves[<i>].tasks: element <j> is not an object`. Do not skip that element. For wave index `i > 0`, append each previous-wave task id that is not already in that task's `depends_on`, preserving existing ids first. Record `added dependencies: <later>-><earlier>` in wave order. If the normalized `tasks` array is empty, raise `tasks: normalized task list is empty`. A task missing `id`, `title`, or `description` raises `tasks[<i>]: missing id, title, or description`. | AC 4 |
| 3 | `engine/factory_engine/planning/dag.py` | Per task, copy the dict. If `protected_paths` is present, append a warning `task '<id>' protected_paths ignored` and delete the key. Do not read its contents into `owned_paths`. If `owned_paths` is absent or not a list, set `owned_paths` to `[]` and warn `task '<id>' owned_paths missing; left empty`. Leave other unknown task keys for the model to ignore. | AC 3 |
| 4 | `engine/factory_engine/planning/dag.py` | Drop every top-level key outside `plan_id`, `slug`, `requirement`, `tasks`. Sort dropped names lexicographically into one warning: `dropped top-level keys: a, b, c`. Before the drop, if `requirement` is missing or blank and `requirement_ref` matches `^RF-\d+$`, set `requirement` to that token. Requirement override, applied only inside `normalize_legacy_plan_manifest` (default `requirement_override=""`): if the candidate matches `^RF-\d+$` and `requirement_override` is non-empty and does not match `^RF-\d+$`, set `requirement` to the override and warn `requirement '<RF-id>' replaced from frontmatter`. If the candidate matches `^RF-\d+$` and the override is empty, keep the token and warn `requirement '<RF-id>' kept; no frontmatter or body text`. If the candidate is a non-empty non-RF string, keep it. If the candidate is empty and the override is non-empty, use the override. `load_plan_manifest_dict` and `extract_plan_manifest` must not run this replacement again. `extract_plan_manifest` still performs its argument overwrite of `plan_id`, `slug`, and `requirement` after logging. Log only when the warning list is non-empty, one `logger.warning` per message, logger name `factory_engine.planning.dag`. | AC 2, 5, 6 |
| 5 | `engine/factory_engine/planning/__init__.py` | Export `normalize_legacy_plan_manifest` and `load_plan_manifest_dict`. Keep the current `__all__` entries. | AC 2 |
| 6 | `engine/factory_engine/stages/trigger_coder.py` | Replace `PlanManifest.model_validate_json` in `_load_plan_manifest_if_multi_task`. Read the sibling markdown with `Path.read_text`. Override source: non-empty frontmatter `requirement` when that key is a string; otherwise `extract_requirement_text(markdown, pr_body)` using the `pr_body` argument already on `run_trigger_coder`. Pass that string into `_load_plan_manifest_if_multi_task` and from there into `load_plan_manifest_dict` as `requirement`, which forwards it as `requirement_override`. Parse JSON, call `load_plan_manifest_dict` with `plan_id` from `full_plan_path.stem` and `slug` from `extract_slug_from_plan_id`. Keep the `len(tasks) <= 1` return of `None`. Let `ValueError` and `ValidationError` propagate so cyclic manifests still fail the stage. | AC 2, 3, 4, 5, 6 |
| 7 | `engine/factory_engine/stages/plan_review.py` | Replace the early "no markdown files" return. The gate is: at least one markdown file or one companion manifest under `plan_dir`. A diff with neither still returns the existing skip reason. When the diff has only a companion, read the sibling markdown from the PR head by replacing a trailing `.plan.json` with `.md` (the inverse of `companionPlanJsonPath`). That text is `combined_plan_text`, so `requirement_text` and the LLM prompt are defined. If the sibling is missing, keep the current skip. If it contains `PLAN_STUB_MARKER`, keep the stub skip. Keep the existing `scan_added_diff_lines(diff_text)` call, and keep its secret short-circuit, **before** any companion read or `load_plan_manifest_dict` call. A secret finding returns `CHANGES_REQUESTED` with no companion parse and no LLM call. Delete the silent `except` around companion parsing in `_collect_owned_paths`. Replace every `plan_id.rsplit("-", 1)[-1]` slug recovery in this file, including the main `run_plan_review` path, with `extract_slug_from_plan_id(plan_id)`. Add a helper that reads one companion and runs `load_plan_manifest_dict` with that slug. A non-empty JSON `slug` is kept. The requirement override is `extract_requirement_text(combined_plan_text, resolved_body)`. Collect every companion under `plan_dir` that is in the diff or already beside a markdown file under review, and validate that set in sorted path order. Return each manifest plus warnings, or a scrubbed failure. Scrub a `ValidationError` to `{loc, msg}` from `errors()` and drop `input`, `ctx`, and `url`. Scrub `JSONDecodeError` to the parser message without the document. Scrub a normalizer `ValueError` to `{loc, msg}` by splitting the message on the first colon (the step 2 prefixes). All three are the same `[P0]` short-circuit. The stage must not let `ValueError` escape. If any file fails, append one `[P0]` `DeterministicFinding` whose message lists each failing path in sorted order, post `CHANGES_REQUESTED`, and return before `build_plan_review_prompts` / `run_configured_llm_stage` / `llm.generate`, same shape as the secret-finding return. If every file validates and any warning list is non-empty, append one `[P1]` whose message lists every warning in path order, and pass those manifests' `owned_paths` into the rest of the review. Do not parse a companion a second time. Pass the manifests already loaded into `_collect_owned_paths`. If no companion file exists on the head, add no manifest finding. | AC 2, 6, 7, 8 |
| 8 | `engine/factory_engine/coders/git_ops.py` | Add keyword-only `plan_id: str = ""` and `task_id: str \| None = None` to `prepare_branch`. Fix mode (`mode == "fix"`) ignores both and still checks out `pr_head_ref`, including when the caller omits `plan_id`. Feature mode: if `not plan_id.strip()`, raise `RuntimeError` before `fetch` or `checkout`. The branch name is `feature/` plus `plan_id`. When `task_id` matches `^[a-z0-9_-]+$`, append `-task-` and `task_id`. Otherwise do not append a suffix. Add `branch_references_plan(branch_name: str \| None, plan_id: str) -> bool`: `True` when `branch_name` is `None` or blank, which is intentional and matches the empty `branchName` rule in criterion 1; `True` when `plan_id` is a substring; `False` otherwise. In `open_feature_pr`, add a body line `Plan: <plan_id>` beside the existing Implements line. Callers keep passing the plans-directory markdown path as `plan_path`, so that existing line still satisfies the body matcher. | AC 1 |
| 9 | `engine/factory_engine/coders/gemini_cli.py`, `engine/factory_engine/coders/custom_cli.py`, `engine/factory_engine/stages/trigger_coder.py` | Pass `plan_id` and optional `task_id` from `task_context` into `prepare_branch`. Delete the `or "implementation"` fallback in both CLI coders. A missing plan id stays empty and feature mode raises from `prepare_branch`. Add optional `task_id` on `_dispatch_coder` and set `task_context["task_id"]` from the wave loop's `task.id`. Single-agent dispatch passes `task_id=None`. In `build_coder_prompt`, for `coder_provider == "cursor"` only, keep the pre-checked-out branch sentence and `do NOT run git checkout -b`. Do not add the sentence `Create a new feature branch`. Name the step 8 branch, the `Plan:` line, and the plans-directory markdown path. Update `test_build_coder_prompt_preserves_prebound_branch`: keep the checkout prohibition, the pre-checked-out sentence, and the absence of `Create a new feature branch`; replace the assertion that `feat/20261201-120000-sample` is absent with an assertion that the six-letter feature spelling of plan id `20261201-120000-sample` is present, plus the `Plan:` line and the plan markdown path. Leave the gemini/local rules that forbid `git checkout` in place. After each launch, if `branch_references_plan(launch.branch_name, plan_id)` is `False`, call the existing `_send_coding_callback` with status `FAILED` and raise `CoderTriggerError` before the `RUNNING` callback on both the wave loop and the single-agent path. If the branch name is missing, log a warning and continue into the existing `RUNNING` callback. Do not change `launch_feature_agent`'s payload. | AC 1 |
| 10 | `src/lib/status.ts`, `src/lib/webhook.ts`, `src/app/api/requirements/[id]/sync/route.ts`, `src/lib/sync-route-deps.ts` | Add `codingPrCarriesPlanId(headRef, prBody, slug, planId)` next to the matchers. Return true when `planId` is null or blank. That true result is intentional for a row with no stored plan id. Return true when `headRef` contains `planId`. Return true when `matchPlanReferenceInBody(prBody, slug, planId)` is true. Otherwise false. `matchFeatureBranch` alone is not enough: `feature/<slug>` can match the slug and still omit the plan id. Do not edit the three matchers. In `handlePullRequestWebhook` (`applyCodingPr`) and in the sync route's coding-PR loop, when `latestPlan.planId` is non-empty and `codingPrCarriesPlanId` is false, write coding status `FAILED` and `failureReason` `Coding PR head does not contain plan id '<id>' and the body does not reference docs/plans/<id>.md` on the existing `coding_tasks` conflict target. Before that write, read the row. If its `status` is `MERGED` or `COMPLETED`, do not change `status` or `failureReason`. `COMPLETED` is a stored string check only. Do not add it to `CODING_TASK_STATUSES` and do not edit `src/db/schema.ts`. If no row exists, or the row is any other status, upsert `FAILED`. Do not write `requirements.status` and do not move the requirement to `IN_REVIEW`. When the check passes, keep the current link behavior. Move any test-only db or handler overrides for the sync route into new file `src/lib/sync-route-deps.ts`, following `src/lib/github-webhook-route-deps.ts`. `sync/route.ts` exports only `POST`. | AC 1 |
| 11 | `src/app/api/plans/_schemas.ts` | Add `normalizePlanManifestPayload(raw: unknown, requirementOverride: string = ""): { value: unknown; warnings: string[] }` with the same rules as steps 2–4, including the RF override inside this function. Use the same `Error` message strings as the Python `ValueError` messages in step 2. An empty or missing wave, a non-object task element, a non-list or empty `waves` value, and an empty normalized `tasks` array throw `Error` before any caller reaches `planManifestSchema.safeParse`. Before a successful return, fill omitted task fields so strict Zod accepts the legacy shape: `type` `general`, and empty arrays for `depends_on`, `owned_paths`, `skills`, and `acceptance_criteria`. Export the function. It does not invent `plan_id` or `slug`. Add `planIdFromPlanPath` and `slugFromPlanId` beside it: the stem of `planPath` after dropping a trailing `.md` or `.plan.json`, and the `extract_slug_from_plan_id` rule (`^\d{8}-\d{6}-(.+)$`, then at most 40 characters). `planManifestSchema` stays strict about the normalized shape (`tasks` required, task `type` in `planTaskTypeSchema`). Add `scrubZodIssues` that maps issues to `{ loc: path, msg: message }` and copies no other fields. | AC 2, 3, 4, 5, 6 |
| 12 | `src/app/api/plans/manifest/route.ts`, `src/lib/plan-manifest-route-deps.ts` | After `JSON.parse`, call `normalizePlanManifestPayload(json, "")` (this route has no markdown; an RF `requirement_ref` therefore becomes `requirement` and stays, matching criterion 6). Before `safeParse`, if `plan_id` is missing or blank set it with `planIdFromPlanPath(planPath)`, and if `slug` is missing or blank set it with `slugFromPlanId` of that plan id. Do not overwrite a non-empty JSON `plan_id` or `slug`. That fill is what lets `rf-03.plan.json` return 200. A thrown normalizer `Error` returns 422 with one scrubbed `{ loc, msg }` from the step 2 message prefix and no raw body. `console.warn` each warning. `planManifestSchema.safeParse` the normalized value. On schema failure, return 422 with `details` from `scrubZodIssues`, not `flatten()`. A `JSON.parse` failure keeps today's body `{ error: "Plan manifest is not valid JSON" }` with status 422, no `details`, and no copy of the raw text. Leave every other HTTP status and the success JSON shape unchanged. `requireAuthSession` stays first. Add new file `src/lib/plan-manifest-route-deps.ts` in the same style as `src/lib/github-webhook-route-deps.ts` so a unit test can inject auth and the GitHub response without a network call. Default hooks stay `requireAuthSession` and `fetchGithub`. `route.ts` imports the resolvers and exports only `GET`. Do not export setters from `route.ts`. | AC 2, 3, 4, 5, 6 |
| 13 | `engine/tests/fixtures/legacy-rf/` | Add six new files, `rf-01.plan.json` through `rf-06.plan.json`, whose JSON bodies are exactly the documents in "Step 13 fixture bodies" below. Do not download them. Do not copy paths, titles, or blob ids from `ankul01/insta-automations`. Each file is one wave, one task object, `requirement_ref` `RF-0N`, task `protected_paths`, task `verification_commands`, no `owned_paths`, and no top-level `requirement` or `tasks`. `rf-03.plan.json` also has top-level `depends_on_plan`. `rf-06.plan.json` also has top-level `integration_prerequisite`. | AC 2, 3, 5, 6 |
| 14 | `engine/tests/test_dag.py` | Additive tests, no network. Keep `test_extract_plan_manifest_valid_and_waves`, `test_extract_plan_manifest_returns_none_when_absent`, `test_plan_manifest_rejects_cycles_and_missing_dependencies`, and `test_find_overlapping_paths`. Add the legacy cases in criteria 2–6 using `caplog` at WARNING on `factory_engine.planning.dag`. Load each file from step 13 through `load_plan_manifest_dict` with a non-empty non-RF override and with an empty override. Assert each validates, task count is 1, `owned_paths` must not include the workflows glob or the root factory config file, `protected_paths` is absent, `verification_commands` is not copied onto the task, and the empty-override requirement equals `RF-0N`. Assert the `rf-03` dropped-key names match the TypeScript suite. Assert `rf-03`'s warning names `depends_on_plan` and `rf-06`'s warning names `integration_prerequisite`. Assert `_load_plan_manifest_if_multi_task` returns `None` for each file written under a temp plan path. Keep the inline two-wave and RF-replacement cases from criteria 4 and 6, including both-sides-RF and a missing frontmatter key. Add raises for a non-dict task element, `waves: []`, `waves` set to an object, and a payload that normalizes to `tasks: []`, and assert the step 2 message strings. Add `test_extract_plan_manifest_normalizes_fenced_legacy_waves`: a markdown string with one fenced `json plan-manifest` block, two waves (`task-a` then `task-b`, then `task-c` with `depends_on: []`), plus an unknown top-level key. Assert the return value is a `PlanManifest`, task order is `task-a`, `task-b`, `task-c`, `task-c.depends_on` is `["task-a", "task-b"]`, a deprecation warning is logged, and `plan_id`, `slug`, and `requirement` equal the function arguments. | AC 2, 3, 4, 5, 6 |
| 15 | `engine/tests/test_git_ops.py` | Update `test_prepare_branch_feature_sequence` to pass plan id `20261216-045512-fixed-plan-contract-for-insta-automation` and assert the branch from criterion 1. Replace the assertion that the branch starts with a random ai suffix. Add task-id, uppercase-task-id (no suffix), blank-`plan_id`, and fix-mode cases. Add a fix-mode call that omits `plan_id` and assert it returns `pr_head_ref` without `TypeError`. Add a feature-mode call that omits `plan_id` and assert `RuntimeError` before `checkout`. Add `branch_references_plan` cases: `None` and `""` are true; a branch that is only a random feature suffix is false; the feature branch from criterion 1 is true. | AC 1 |
| 16 | `engine/tests/test_plan_review.py` | Offline, faked GitHub and LLM clients. Add the sidecar-only diff test from criterion 7. Add one case where the diff changes only the plan markdown, the sibling companion is on disk and not in the diff, and an invalid companion still returns `CHANGES_REQUESTED` with no LLM call. There is no existing sidecar-only test to keep. Add the skip test for a diff with no plan markdown and no companion. Add the four criterion 8 cases: warnings produce one `[P1]` that names each warning and the LLM is called; malformed JSON and a cyclic manifest each return `CHANGES_REQUESTED` with `[P0]`, no LLM call, and no `input` value in the comment; a markdown diff whose sibling `.plan.json` is absent adds no manifest finding. Add a two-file case: companions sort as `a.plan.json` then `b.plan.json`, `a` is valid legacy, `b` is malformed, and the `[P0]` comment names `b.plan.json` with no LLM call. Add a secret-diff case whose tree also contains an invalid companion: the result is the secret short-circuit, the comment does not contain the companion parser message, and the LLM is not called. | AC 7, 8 |
| 17 | `src/lib/plan-manifest-normalize.test.ts`, `src/lib/plan-manifest-route.test.ts`, `src/lib/plan-manifest-route-deps.ts`, `src/lib/status.test.ts`, `src/lib/webhook.test.ts`, `src/lib/sync-coding-pr-plan-ref.test.ts`, `src/lib/sync-route-deps.ts` | `npm test` already collects `src/lib/*.test.ts`. Do not edit `package.json`. Add new file `src/lib/plan-manifest-normalize.test.ts` mirroring criteria 2–6, including a legacy task that omits `type` and still `safeParse`s as `general`, the step 2 throws before `safeParse` (empty wave, non-object element, `waves: []`, empty tasks) with the same message strings as Python, and `engine/tests/fixtures/legacy-rf/rf-03.plan.json` read from disk with override `""` yielding `requirement` `RF-03` and the same dropped-key names as the Python test. Add new file `src/lib/plan-manifest-route.test.ts`: inject a session and the `rf-03` bytes through `src/lib/plan-manifest-route-deps.ts` with `planPath` `docs/plans/20261216-030000-legacy-rf-03.md`, assert 200, one task, `plan_id` `20261216-030000-legacy-rf-03`, and `slug` `legacy-rf-03`. Assert a body that already has `plan_id` and `slug` keeps those values. Assert a malformed body returns 422 with the generic error and no `details`. Do not import setters from `route.ts`. `status.test.ts` asserts both `feature/` branches match `matchFeatureBranch` for this plan's slug and plan id, a different slug does not, and `codingPrCarriesPlanId` follows criterion 1 (head contains the id; body contains the plans-directory markdown path; `Plan:` alone does not; `matchFeatureBranch` alone does not pass the helper). `webhook.test.ts` adds one case: a coding PR whose head omits the plan id and whose body fails `matchPlanReferenceInBody` stores coding status `FAILED` and does not move the requirement to `IN_REVIEW`. Add a case whose existing row is `MERGED` and a case whose existing row is `COMPLETED`: status and `failureReason` stay unchanged. Add new file `src/lib/sync-coding-pr-plan-ref.test.ts` with the same offline assertions against the sync route's coding-PR branch, using hooks from `src/lib/sync-route-deps.ts`, a fake db, and no HTTP. | AC 1, 2, 3, 4, 5, 6 |
| 18 | `engine/tests/conftest.py`, `engine/tests/test_trigger_coder.py`, `engine/tests/test_coder_model_attribution.py` | `default_task_context` in `engine/tests/conftest.py` has no `plan_id` and uses feature mode. Add `plan_id` set to `plan-fixture` so `GeminiCliCoder` and `CustomCliCoder` tests in `engine/tests/test_coder_router.py`, `engine/tests/test_custom_cli.py`, and `engine/tests/test_local_adapters.py` still reach git. Leave those three files unchanged unless `pytest` fails; their stub `CoderResult.branch_name` values are not `prepare_branch` output. In `engine/tests/test_trigger_coder.py`, every success-path mock `branchName` must contain the plan id taken from that test's head ref. Cover `test_run_trigger_coder_launches_agent_and_posts_callback`, `test_run_trigger_coder_multi_task_dispatches_wave1_with_task_slugs_and_ui_skill` (plan id `20261128-120000-multi-wave`), and any other success path that returns a branch. Add `test_run_trigger_coder_rejects_branch_without_plan_id`: the returned branch omits the plan id, the callback status is `FAILED`, `CoderTriggerError` is raised, and no `RUNNING` payload is posted. Leave `test_run_trigger_coder_omits_branch_when_not_in_cursor_response` as a success path that warns and continues. Assert the Cursor `build_coder_prompt` output contains the step 8 branch name, the `Plan:` line, and the plans-directory markdown path, and that it still contains the pre-checked-out branch sentence and does not contain `Create a new feature branch`. In `engine/tests/test_coder_model_attribution.py`, update `test_run_trigger_coder_legacy_use_router_false_includes_model_used`, the single-task router stub, and `test_run_trigger_coder_two_task_wave_model_used_per_task` (plan id `20261128-120000-multi-model`) so each returned branch contains that test's plan id. `uv run pytest -v` must exit 0 after these edits. | AC 1 |

### Step 13 fixture bodies

Write these documents byte for byte. `protected_paths` is the workflows glob plus the root factory config file. `verification_commands` is an unknown task key. `owned_paths` is absent. There is no top-level `requirement` and no top-level `tasks`.

`engine/tests/fixtures/legacy-rf/rf-01.plan.json`

```json
{
  "requirement_ref": "RF-01",
  "waves": [
    {
      "tasks": [
        {
          "id": "task-rf-01",
          "title": "Legacy single-wave task RF-01",
          "description": "Sanitized legacy fixture RF-01. One wave, one task, no owned_paths.",
          "protected_paths": [
            ".github/workflows/**",
            ".agent-factory.yml"
          ],
          "verification_commands": [
            "uv run pytest -q"
          ]
        }
      ]
    }
  ]
}
```

`engine/tests/fixtures/legacy-rf/rf-02.plan.json`

```json
{
  "requirement_ref": "RF-02",
  "waves": [
    {
      "tasks": [
        {
          "id": "task-rf-02",
          "title": "Legacy single-wave task RF-02",
          "description": "Sanitized legacy fixture RF-02. One wave, one task, no owned_paths.",
          "protected_paths": [
            ".github/workflows/**",
            ".agent-factory.yml"
          ],
          "verification_commands": [
            "uv run pytest -q"
          ]
        }
      ]
    }
  ]
}
```

`engine/tests/fixtures/legacy-rf/rf-03.plan.json`

```json
{
  "requirement_ref": "RF-03",
  "depends_on_plan": "legacy-rf-02",
  "waves": [
    {
      "tasks": [
        {
          "id": "task-rf-03",
          "title": "Legacy single-wave task RF-03",
          "description": "Sanitized legacy fixture RF-03. One wave, one task, no owned_paths.",
          "protected_paths": [
            ".github/workflows/**",
            ".agent-factory.yml"
          ],
          "verification_commands": [
            "uv run pytest -q"
          ]
        }
      ]
    }
  ]
}
```

`engine/tests/fixtures/legacy-rf/rf-04.plan.json`

```json
{
  "requirement_ref": "RF-04",
  "waves": [
    {
      "tasks": [
        {
          "id": "task-rf-04",
          "title": "Legacy single-wave task RF-04",
          "description": "Sanitized legacy fixture RF-04. One wave, one task, no owned_paths.",
          "protected_paths": [
            ".github/workflows/**",
            ".agent-factory.yml"
          ],
          "verification_commands": [
            "uv run pytest -q"
          ]
        }
      ]
    }
  ]
}
```

`engine/tests/fixtures/legacy-rf/rf-05.plan.json`

```json
{
  "requirement_ref": "RF-05",
  "waves": [
    {
      "tasks": [
        {
          "id": "task-rf-05",
          "title": "Legacy single-wave task RF-05",
          "description": "Sanitized legacy fixture RF-05. One wave, one task, no owned_paths.",
          "protected_paths": [
            ".github/workflows/**",
            ".agent-factory.yml"
          ],
          "verification_commands": [
            "uv run pytest -q"
          ]
        }
      ]
    }
  ]
}
```

`engine/tests/fixtures/legacy-rf/rf-06.plan.json`

```json
{
  "requirement_ref": "RF-06",
  "integration_prerequisite": "legacy-rf-05",
  "waves": [
    {
      "tasks": [
        {
          "id": "task-rf-06",
          "title": "Legacy single-wave task RF-06",
          "description": "Sanitized legacy fixture RF-06. One wave, one task, no owned_paths.",
          "protected_paths": [
            ".github/workflows/**",
            ".agent-factory.yml"
          ],
          "verification_commands": [
            "uv run pytest -q"
          ]
        }
      ]
    }
  ]
}
```

`planner.py` and `planner_revise.py` stay unchanged. They already call `extract_plan_manifest` and already warn-and-continue on `ValueError`. Normalization inside `extract_plan_manifest` is how newly written sidecars (`model_dump_json`) stay in the current shape while old fences still parse.

Do not add `owned_paths` entries for `.github/workflows/**`, `src/db/schema.ts`, `src/proxy.ts`, or `.agent-factory.yml`.

### Traceability

| Requirement | Step | Test |
|---|---|---|
| 1. Working branch carries a plan id, fix mode tolerates a missing plan id, and an empty Cursor branch is checked when the PR is linked without regressing MERGED or COMPLETED | 8, 9, 10, 17, 18 | `engine/tests/test_git_ops.py`, `engine/tests/test_trigger_coder.py`, `engine/tests/test_coder_model_attribution.py`, `engine/tests/conftest.py`, `src/lib/status.test.ts`, `src/lib/webhook.test.ts`, and add new file `src/lib/sync-coding-pr-plan-ref.test.ts` |
| 2. Shared read-time normalizer, warn, do not hard-reject legacy shape; manifest route fills plan_id and slug from planPath and returns the sanitized rf-03 fixture; route.ts exports only GET | 1, 5, 6, 7, 11, 12, 13 | `test_dag.py`, `plan-manifest-normalize.test.ts`, `plan-manifest-route.test.ts` |
| 3. Do not map `protected_paths` onto `owned_paths` | 3, 6, 11, 13 | `test_dag.py`, `plan-manifest-normalize.test.ts` |
| 4. Wave order via cross-wave `depends_on`; reject empty waves, non-object tasks, and an empty task list; fenced `extract_plan_manifest` normalizes waves | 2, 14 | `test_dag.py`, `plan-manifest-normalize.test.ts` |
| 5. Strip unknown top-level keys and name each one | 4, 13 | `test_dag.py` (`rf-03` `depends_on_plan`, `rf-06` `integration_prerequisite`), TS twin |
| 6. Frontmatter or `extract_requirement_text` wins for an RF `requirement` inside the normalizer; otherwise keep the JSON value and warn | 1, 4, 6, 7, 13 | `load_plan_manifest_dict` cases in `test_dag.py` |
| 7. Plan review on a plan diff that touches the companion, secret scan first, companions in sorted path order, workflow file unchanged | 7, 16 | `engine/tests/test_plan_review.py` |
| 8. Invalid-after-normalization fails plan review; warnings are `[P1]`; no sidecar means no finding | 7, 16 | `engine/tests/test_plan_review.py` |
| Supersede prompt-and-reject (PR #90) | 1, 13, non-goal on planner prompt | `rf-01` through `rf-06` fixtures parse in `test_dag.py` |

## 5. Verification, Risks & Rollback

- **Verification:** From the repo root, after the engine and `src/` edits:

```bash
cd engine && uv run ruff check . && uv run pytest -v
cd .. && npm run lint && npx tsc --noEmit && npm run build && npm test
```

  `npm test` is `tsx --test src/lib/*.test.ts src/components/layout/*.test.ts`, which includes the new `src/lib/plan-manifest-normalize.test.ts`, `src/lib/plan-manifest-route.test.ts`, and the additions to `src/lib/status.test.ts` and `src/lib/webhook.test.ts`. `npm run build` must succeed with `route.ts` exporting only `GET` and `POST`. Do not run live GitHub or Cursor calls. Workflow YAML is untouched, so the YAML load check and `actionlint` are not required for this diff.

- **Risks & Mitigations:**
  - **Auth / secrets:** The manifest route stays behind `requireAuthSession`. No new public path, no `PUBLIC_EXACT_PATHS` edit, no logging of `GITHUB_PAT`, `CURSOR_API_KEY`, or webhook secrets. Warnings contain key names, task ids, and RF tokens only. Review comments and 422 `details` carry `loc` and `msg` only.
  - **Authorization:** No role change. Plan review still comments with the existing pull-request permission and still refuses heads that do not start with `plan/`.
  - **Schema / migration:** No `src/db/schema.ts` change and no `drizzle-kit` push. `plan_runs.plan_id` and `coding_tasks` rows are unchanged. The link-time failure writes the existing `coding_tasks.status` and `failureReason` columns through the existing upsert, and skips that write when the row is `MERGED` or `COMPLETED`.
  - **State machine:** A rejected coding link writes `coding_tasks.status` and `failureReason` only, and only when the row is not `MERGED` or `COMPLETED`. It does not write `requirements.status` and does not move the requirement to `IN_REVIEW`.
  - **Backward compatibility:** Current manifests (`tasks` at the top level, explicit `owned_paths`) take the same path as today, with no warning when nothing was dropped, nothing was flattened, and no `protected_paths` was present. `extract_plan_manifest` argument overwrite of `requirement` stays, after the normalizer logs. Single-task sidecars still do not fan out. The six sanitized fixtures become one task each, so trigger-coder stays on the single-agent path.
  - **Timeouts:** No new HTTP client. Existing `httpx.Timeout` on Cursor and the manifest route's `fetchGithub` timeout stay. Normalization is in-process and bounded by the size of one plan file already loaded into memory.
  - **Parallel fan-out:** Synthesized cross-wave edges make multi-wave plans ineligible for parallel dispatch, which is the current `_check_parallel_eligibility` behavior. The fallback is one agent and the full plan, so later-wave tasks are still in the prompt. A non-object task is a hard error, not a silent drop.
  - **Cursor branch gap:** A returned branch without the plan id fails at launch. A missing `branchName` does not. The PR-link check is the later gate, and it does not regress `MERGED` or `COMPLETED`. A head that contains the plan id passes. A body that only says `Plan: <plan_id>` does not pass `matchPlanReferenceInBody`; the prompt also requires `docs/plans/<plan_id>.md` so a correct Cursor PR passes without a matcher change.
  - **Branch charset:** An uppercase task id does not get a `-task-` suffix, because `matchFeatureBranch` would reject it. The branch is still `feature/<plan_id>`, which matches the owning requirement. Existing fix-mode callers that omit `plan_id` keep working because the new argument defaults to `""`.
  - **Plan review noise:** Sidecar-only pushes and legacy sidecars gain a review comment. Warnings are `[P1]` and still call the LLM. Invalid JSON and invalid DAGs block with `CHANGES_REQUESTED` and no LLM call. Secret findings still return before companion parsing. They still do not auto-merge.
  - **Next.js route exports:** Next.js 16 fails `npm run build` when `route.ts` exports a non-handler. Test hooks stay in `src/lib/plan-manifest-route-deps.ts` and `src/lib/sync-route-deps.ts`.
  - **Fixture privacy:** The legacy shapes are synthetic files under `engine/tests/fixtures/legacy-rf/`. The implementation does not clone `ankul01/insta-automations` and does not commit downstream filenames.

- **Rollback:** Revert the commit. No database migration, no workflow pin change, no on-disk rewrite of existing plans. The previous Vercel deployment and the previous `factory-engine` checkout resume the prior reader. In-flight plan PRs keep their files.

```json plan-manifest
{
  "plan_id": "20261216-045512-fixed-plan-contract-for-insta-automation",
  "slug": "fixed-plan-contract-for-insta-automation",
  "requirement": "Every coding task executes against one approved plan document. Read legacy .plan.json at load time with deprecation warnings: do not map protected_paths to owned_paths, preserve wave order by adding cross-wave depends_on, raise when a task element is not an object, when waves is empty or not a list, or when the normalized tasks array is empty, strip unknown top-level keys such as depends_on_plan and integration_prerequisite and name each dropped key, copy requirement_ref into a missing requirement, and apply the RF requirement override inside the shared normalizer. When that text is missing, keep the JSON value and warn. extract_plan_manifest still overwrites plan_id, slug, and requirement after it logs warnings. A companion that is still invalid after normalization blocks plan review with a scrubbed P0 and no LLM call, and scan_added_diff_lines runs before that validation; warnings are one P1; every companion under plan_dir is validated in sorted path order; a missing sidecar adds no finding. Feature branches use feature/<plan_id> and feature/<plan_id>-task-<task_id> for a lowercase task id, which matchFeatureBranch already accepts. prepare_branch defaults plan_id to an empty string so fix mode does not raise TypeError, and feature mode still raises when plan_id is blank. A non-empty returned branch without the plan id fails at launch. An empty branchName waits until the PR is linked, then fails unless the head contains the plan id or matchPlanReferenceInBody passes, and that failure does not overwrite a MERGED or COMPLETED coding task. Sanitized fixtures rf-01.plan.json through rf-06.plan.json under engine/tests/fixtures/legacy-rf normalize to one task. Those fixtures omit plan_id and slug, so GET /api/plans/manifest fills a missing plan_id from the planPath stem and a missing slug with the extract_slug_from_plan_id rule before schema parse. Manifest and sync route modules export only their HTTP handlers, with test hooks in src/lib. This supersedes the PR #90 prompt-and-reject approach.",
  "tasks": [
    {
      "id": "task-plan-contract",
      "title": "Normalize legacy plan manifests at read time",
      "type": "general",
      "description": "Add normalize_legacy_plan_manifest(payload, *, requirement_override=\"\") and load_plan_manifest_dict in engine/factory_engine/planning/dag.py and use them from extract_plan_manifest, trigger_coder._load_plan_manifest_if_multi_task, and plan_review. The RF override runs only inside the normalizer. extract_plan_manifest logs those warnings, then overwrites plan_id, slug, and requirement with its function arguments. Flatten waves[].tasks by appending cross-wave depends_on. Raise ValueError when a tasks or waves[].tasks element is not a dict, when waves is [] or not a list, or when the normalized tasks array is empty. Leave missing owned_paths empty, drop protected_paths without copying it, drop unknown top-level keys and list them, and copy an RF requirement_ref into a missing requirement. In run_plan_review, call scan_added_diff_lines before any companion parse. Validate every companion .plan.json under plan_dir in sorted path order. A companion that still fails validation or is malformed JSON is a scrubbed [P0] CHANGES_REQUESTED with no LLM call; warnings are one [P1] that lists each warning; a missing sidecar adds no finding. Remove the silent except in _collect_owned_paths. Mirror the normalizer in src/app/api/plans/_schemas.ts, including the same raises, and call it from GET src/app/api/plans/manifest/route.ts so engine/tests/fixtures/legacy-rf/rf-03.plan.json returns 200. Before safeParse, fill a missing plan_id from the planPath stem and a missing slug with the extract_slug_from_plan_id rule. A still-invalid body returns 422 with loc and msg only. Put route test hooks in src/lib/plan-manifest-route-deps.ts and src/lib/sync-route-deps.ts so those route modules export only GET and POST. Name feature branches feature/<plan_id> and feature/<plan_id>-task-<task_id> only for a lowercase task id. prepare_branch takes keyword-only plan_id: str = \"\" so fix mode does not TypeError, and feature mode raises RuntimeError when plan_id is blank. Remove the implementation fallback. Fail a non-empty returned branch that omits the plan id. On an empty branchName, warn and continue, then mark the coding task FAILED at PR link time unless the head contains the plan id or matchPlanReferenceInBody passes. Do not overwrite a coding task whose status is MERGED or COMPLETED. Tell the Cursor prompt to name that feature branch, keep the pre-checked-out branch rule, and include the Plan line plus the plan markdown path. Write six sanitized legacy fixtures under engine/tests/fixtures/legacy-rf and assert each loads as one task. Add an offline test that extract_plan_manifest normalizes a fenced legacy waves block, logs deprecation warnings, and builds cross-wave depends_on. Do not edit .github/workflows/**, src/db/schema.ts, src/proxy.ts, .agent-factory.yml, or the matcher functions. Do not fetch ankul01/insta-automations. Keep the Cursor prompt sentences pre-checked-out branch and do NOT run git checkout -b. Do not add the sentence Create a new feature branch.",
      "depends_on": [],
      "owned_paths": [
        "engine/factory_engine/planning/dag.py",
        "engine/factory_engine/planning/__init__.py",
        "engine/factory_engine/stages/trigger_coder.py",
        "engine/factory_engine/stages/plan_review.py",
        "engine/factory_engine/coders/git_ops.py",
        "engine/factory_engine/coders/gemini_cli.py",
        "engine/factory_engine/coders/custom_cli.py",
        "engine/tests/conftest.py",
        "engine/tests/fixtures/legacy-rf/rf-01.plan.json",
        "engine/tests/fixtures/legacy-rf/rf-02.plan.json",
        "engine/tests/fixtures/legacy-rf/rf-03.plan.json",
        "engine/tests/fixtures/legacy-rf/rf-04.plan.json",
        "engine/tests/fixtures/legacy-rf/rf-05.plan.json",
        "engine/tests/fixtures/legacy-rf/rf-06.plan.json",
        "engine/tests/test_dag.py",
        "engine/tests/test_git_ops.py",
        "engine/tests/test_plan_review.py",
        "engine/tests/test_trigger_coder.py",
        "engine/tests/test_coder_model_attribution.py",
        "src/app/api/plans/_schemas.ts",
        "src/app/api/plans/manifest/route.ts",
        "src/app/api/requirements/[id]/sync/route.ts",
        "src/lib/plan-manifest-normalize.test.ts",
        "src/lib/plan-manifest-route-deps.ts",
        "src/lib/plan-manifest-route.test.ts",
        "src/lib/sync-coding-pr-plan-ref.test.ts",
        "src/lib/sync-route-deps.ts",
        "src/lib/status.ts",
        "src/lib/status.test.ts",
        "src/lib/webhook.ts",
        "src/lib/webhook.test.ts"
      ],
      "skills": [
        "fullstack-next"
      ],
      "acceptance_criteria": [
        "Feature branches from prepare_branch are feature/<plan_id> or feature/<plan_id>-task-<task_id> for a lowercase task id; plan_id defaults to empty so fix mode does not TypeError and feature mode raises when plan_id is blank; both branch forms match matchFeatureBranch for that requirement; a non-empty coder branch without the plan id records FAILED and raises CoderTriggerError; an empty branchName warns and continues; a later PR link fails the coding task unless the head contains the plan id or matchPlanReferenceInBody passes, and that FAILED write does not overwrite MERGED or COMPLETED; fix mode still uses pr_head_ref",
        "Legacy waves, missing owned_paths, protected_paths, and unknown top-level keys normalize with deprecation warnings and do not raise; a non-object task, an empty or non-list waves value, and an empty tasks result raise; GET /api/plans/manifest fills a missing plan_id and slug from planPath, returns 200 for legacy-rf/rf-03.plan.json, and returns 422 with loc and msg only when the body is still invalid; route.ts exports only GET",
        "protected_paths is never copied into owned_paths",
        "Flattened waves keep order and add cross-wave depends_on; an empty wave, a non-object task, and an empty tasks result raise; extract_plan_manifest normalizes a fenced legacy waves block and logs the deprecation warning",
        "depends_on_plan and integration_prerequisite are stripped and named in the warning",
        "The RF override runs inside normalize_legacy_plan_manifest; an RF-only requirement is replaced when the override is non-empty and not an RF token; otherwise the JSON value is kept and a warning is logged; extract_plan_manifest still overwrites plan_id, slug, and requirement after warnings",
        "run_plan_review reviews a plan/* diff that only changes the companion .plan.json, runs scan_added_diff_lines before companion validation, validates every companion in sorted path order, and still skips diffs outside plan_dir and seed stubs",
        "A companion that fails after normalization or is malformed JSON is a scrubbed [P0] CHANGES_REQUESTED with no LLM call; normalization warnings are one [P1] listing every warning; a missing sidecar adds no finding"
      ]
    }
  ]
}
```
