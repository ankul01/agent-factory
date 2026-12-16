---
plan_id: 20261216-045512-fixed-plan-contract-for-insta-automation
status: draft
created_at: 2026-12-16T04:55:12Z
---

# Fixed plan contract for coding agents

Root cause: a coding run failed because a companion `.plan.json` did not match `PlanManifest` (`engine/factory_engine/planning/dag.py`). `trigger_coder._load_plan_manifest_if_multi_task` calls `PlanManifest.model_validate_json` directly, and `plan_review._collect_owned_paths` calls `PlanManifest.model_validate` on the same file. A prompt-and-reject change (PR #90) failed the RF-01–RF-06 fixtures. This plan replaces that approach with one read-time normalizer shared by every Python reader, plus the same rules on `GET /api/plans/manifest`.

Flow this plan locks in: an issue becomes a requirement filed in this repo, `factory-engine plan` writes one plan from that requirement, the coder receives that plan as its instruction set, and a mid-flight change is a new requirement (a new plan PR), not an edit pasted into a review comment.

## 1. Clarifying Questions and Assumptions

### Clarifying Questions

- None. The `/revise` comment on PR #91 answered the three open decisions. Those answers are locked in Assumptions.

### Assumptions

- Locked by `/revise`: flatten multi-wave manifests in order and add `depends_on` from every task in wave N+1 to every task id in wave N. One deprecation warning. Raise only when a wave is missing or empty, or a task lacks `id`, `title`, or `description`. Legacy shapes load with warnings.
- Locked by `/revise`: do not edit workflow files. The existing plans-directory path filter already includes companion manifests. This change makes `run_plan_review` review a sidecar-only diff. An invalid manifest blocks at plan review, before `trigger-coder`.
- Locked by `/revise`: `prepare_branch` uses the feature prefix, one slash, and the plan id, plus a task suffix when a task id is present. A returned branch name that omits the plan id fails the coding callback with `FAILED` and raises `CoderTriggerError` before `RUNNING`. An empty returned branch name logs a warning and still sends `RUNNING`. Fix mode keeps `pr_head_ref`.
- The Cursor prompt in `build_coder_prompt` tells the cloud agent to create that same branch name and to put a `Plan:` line containing the plan id in the PR body. `launch_feature_agent` gains no new fields.
- When a feature PR is later linked, `planReferenceSatisfied` in `src/lib/status.ts` is true when the head ref contains the plan id, or `matchFeatureBranch` is true, or `matchPlanReferenceInBody` is true. If a linked coding PR fails that check, the coding task status becomes `FAILED` with a fixed `failureReason`. The three existing matchers stay byte-for-byte the same.
- Python 3.12, `pydantic` v2, and `pyyaml` stay the engine stack (`engine/pyproject.toml`). TypeScript validation stays on `zod` (`package.json`). Tests stay offline (`pytest`, `respx` only if HTTP is stubbed, `node:test` via `npm test`).
- Deprecation output is `logging.getLogger("factory_engine.planning.dag").warning` in Python and `console.warn` in the manifest route. One line per category. Do not `print` secrets. Do not add response fields.
- An RF reference is the full string match `^RF-\d+$` (examples: `RF-03`, `RF-06`).
- Known top-level manifest keys are `plan_id`, `slug`, `requirement`, `tasks`, and `waves`. `waves` is consumed when it is the task source. Any other top-level key is dropped.
- `PlanTask` required fields stay `id`, `title`, and `description`. `type` still defaults to `"general"`. `depends_on`, `owned_paths`, `skills`, and `acceptance_criteria` still default to empty lists. The TypeScript normalizer fills those same defaults before `planManifestSchema.safeParse`, because `planTaskSchema` has no defaults of its own.
- Python and TypeScript normalizers stay aligned: lexicographic dropped-key order, wave order, previous-wave dependency append, `protected_paths` dropped with no copy into `owned_paths`, and RF regex `^RF-\d+$`.
- A plan markdown file often has no `requirement` key. This draft's frontmatter has `plan_id`, `status`, and `created_at` only. A missing or blank key means the override string is empty, and an RF token in the JSON is kept.
- Read-time normalization does not rewrite the file on disk.
- No new environment variables, no Drizzle columns, no change to `requirements.status`.

## 2. Scope and Non-Goals

- **In Scope:**
  - One normalizer used by `extract_plan_manifest`, companion `.plan.json` loads in `trigger_coder` and `plan_review`, and `planManifestSchema` parsing in `GET /api/plans/manifest`.
  - Legacy `waves[].tasks` flattening with synthesized cross-wave `depends_on`.
  - Missing `owned_paths` becomes `[]` with a warning. `protected_paths` is discarded and never copied into `owned_paths`.
  - Unknown top-level keys dropped, every dropped key named in the warning.
  - Companion JSON `requirement` equal to an RF reference replaced by frontmatter / caller requirement text.
  - Feature-branch names that contain the plan id, and a fail-closed check when a coder returns a branch name without that id.
  - `run_plan_review` reviews a `plan/*` PR whose diff includes a companion `.plan.json` under `plan_dir` even when the markdown file is not in that diff.
  - Offline unit tests for each acceptance criterion.
- **Non-Goals:**
  - Editing `.github/workflows/**`, `src/db/schema.ts`, `src/proxy.ts`, or root `.agent-factory.yml`.
  - Rewriting historical `.plan.json` files in `docs/plans/`.
  - Changing planner prompt text to reject legacy manifests.
  - Auto-merge, auto-approve, `/fix`, or `/revise` from plan review.
  - New `coding_tasks` columns or callback payload keys. `CallbackPayload` field names stay as they are.
  - Inventing a Cursor API branch field on `launch_feature_agent`. The payload stays `name`, `prompt`, `env`, `repos`, `autoCreatePR`, and optional `model`.
  - Changing `matchFeatureBranch`, `matchPlanBranch`, `matchPlanReferenceInBody`, `nextRequirementStatus`, or `transitionRequirementStatus`.

## 3. Acceptance Criteria

1. **Given** a feature-mode coder dispatch with plan id `20261216-045512-fixed-plan-contract-for-insta-automation` and no task id, **when** `prepare_branch` runs, **then** the branch is the feature prefix, one slash, and that plan id. **Given** task id `task-plan-contract`, **then** the branch adds a hyphen, the word task, a hyphen, and that task id. **Given** feature mode with a blank `plan_id`, **then** the call raises before any `checkout`. **Given** a non-empty returned branch that does not contain the plan id, **then** the stage sends coding status `FAILED` and raises `CoderTriggerError`, and does not send `RUNNING`. **Given** an empty returned branch name, **then** the stage logs a warning and still sends `RUNNING`. **Given** fix mode, **then** the branch remains `pr_head_ref`. The string `implementation` is never substituted for a missing plan id. The Cursor branch of `build_coder_prompt` tells the agent to create that branch and to include a `Plan:` line with the plan id in the PR body.
2. **Given** a legacy companion document or fenced `json plan-manifest` that uses `waves` and extra keys, **when** any shared reader loads it, **then** the result is a `PlanManifest` (Python) or a successful `planManifestSchema` parse (TypeScript), and the log contains a deprecation warning. The reader does not raise for that legacy shape.
3. **Given** a task with `protected_paths` set to `.github/workflows/**` and no `owned_paths`, **when** the manifest is normalized, **then** `owned_paths` is `[]` and the warning says `protected_paths` was ignored. The normalizer must not copy `protected_paths` into `owned_paths`. **Given** a task that already has `owned_paths` set to `engine/factory_engine/planning/dag.py` plus `protected_paths`, **then** `owned_paths` stays that single path.
4. **Given** two waves, wave 0 tasks `task-a` then `task-b`, wave 1 task `task-c` with `depends_on: []`, **when** flattened, **then** task order is `task-a`, `task-b`, `task-c`, and `task-c.depends_on` is `["task-a", "task-b"]`. **Given** one wave whose tasks already have `depends_on`, **then** those lists are unchanged. **Given** a wave object with no `tasks` array, **then** normalization raises `ValueError` (Python) or a Zod failure (TypeScript).
5. **Given** top-level keys `depends_on_plan` and `integration_prerequisite` plus any other unknown key, **when** normalized, **then** the manifest object has none of those keys, and one warning lists every dropped key in lexicographic order (`depends_on_plan`, `integration_prerequisite`, and the other key).
6. **Requirement text source:** use frontmatter `requirement` when that key is a non-empty string. Otherwise use `extract_requirement_text` on the plan markdown, which already falls back to the PR body. **Given** JSON `requirement` or `requirement_ref` equal to `RF-03` and that source text is `Ship the normalizer`, **when** loaded, **then** `requirement` is `Ship the normalizer` and the warning names `RF-03`. **Given** the JSON `requirement` is already `Ship the normalizer`, **then** that string is kept. **Given** both the JSON token and the source text match `^RF-\d+$`, **then** the JSON token is kept. **Given** the markdown has no `requirement` key and `extract_requirement_text` is empty, **then** the JSON value is kept and the warning says no requirement text was available.
7. **Given** `run_plan_review` on a head that starts with the plan branch prefix, whose diff changes only the companion manifest under `plan_dir` and not the markdown, and the sibling markdown on disk is not the seed stub (`PLAN_STUB_MARKER`), **then** the stage does not return the skip reason `no markdown files under`. **Given** a diff with neither a plan markdown nor a companion manifest under `plan_dir`, **then** the existing skip reason remains. **Given** the seed stub, **then** the stage still skips with no LLM call. This is the engine behavior for a plan-contract diff. Workflow files stay untouched. The existing plans-directory path filter already selects those pushes.
8. **Given** a companion manifest on the plan branch that normalizes with warnings, **when** `run_plan_review` runs, **then** the deterministic block contains one `[P1]` whose text lists every warning, and the LLM may still run. **Given** malformed JSON, **or** JSON that still fails `PlanManifest` after normalization, **then** the deterministic block contains a `[P0]` whose text has `loc` and `msg` only, the verdict is `CHANGES_REQUESTED`, and the LLM is not called, matching the secret-finding short-circuit. The error text must not include the raw document or a pydantic `input` value. **Given** no companion manifest on disk beside the plan markdown, **then** there is no sidecar finding. **Given** `_collect_owned_paths`, **then** it uses the normalized manifest and does not swallow validation errors.
9. **Given** slug `fixed-plan-contract-for-insta-automation` and plan id `20261216-045512-fixed-plan-contract-for-insta-automation`, **when** `matchFeatureBranch` is called with the feature-prefix branch and again with the task-suffix branch, **then** both return true. **Given** a branch that is only a random suffix, **then** it returns false. `matchFeatureBranch`, `matchPlanBranch`, and `matchPlanReferenceInBody` are not edited. If either constructed name returns false, change `prepare_branch` until this test passes.
10. **Given** the six vendored sidecars listed in step 19, **when** each is normalized, **then** `PlanManifest` validates, warnings are non-empty, the task count is 1, and `_load_plan_manifest_if_multi_task` returns `None`. The RF-03 file passes `planManifestSchema` after `normalizePlanManifestPayload`. A still-invalid document produces scrubbed path and message details and HTTP 422.

### Preserved invariants

- `extract_plan_manifest` still returns `None` when the markdown has no `json plan-manifest` fence, and still raises `ValueError` on invalid JSON. It still overwrites `plan_id`, `slug`, and `requirement` with its function arguments after normalization.
- `PlanManifest` still rejects duplicate ids, self-dependencies, unknown `depends_on` targets, and cycles (`test_plan_manifest_rejects_cycles_and_missing_dependencies` stays valid).
- `_load_plan_manifest_if_multi_task` still returns `None` when the file is absent or the normalized task count is `<= 1`.
- `_check_parallel_eligibility` is unchanged. A flattened multi-wave manifest has cross-wave `depends_on`, so `ready_tasks` is not the full task list, the stage logs the existing single-agent fallback (`manifest contains dependent Wave-2+ tasks`), and one coder receives the full plan prompt. Wave-2 tasks are not dropped.
- `run_plan`, `run_revise`, the plan branch prefix, `CallbackPayload.stage` values, and `dry_run` short-circuits stay as they are.
- `GET /api/plans/manifest` status codes stay: `401` without a session, `400` on `manifestQuerySchema` failure, `404` body `{ manifest: null, available: false }`, `422` on invalid JSON or a manifest that still fails schema after normalization, `504` on timeout, `502` on other GitHub failures. Success body stays `{ manifest, available: true }`.
- Plan review verdicts stay `PENDING`, `APPROVED`, `CHANGES_REQUESTED`. Secret findings still skip the LLM and force `CHANGES_REQUESTED`. Human merge remains the approval gate.
- `requirements.status` is not written. `smokeTestStatus` / `deployStatus` casing is untouched.
- `git_ops.enforce_protected_paths` stays fail-closed. It must not treat the immutable workflow glob or the root factory config file as editable. Rename coverage stays on both sides of a rename through `porcelain_paths`.

### Negative / out-of-order cases

- Unknown top-level keys and missing `owned_paths` warn and continue. They do not raise.
- `protected_paths` never becomes an ownership grant.
- Malformed `waves`, invalid JSON, duplicate ids, and cycles still fail validation. `run_plan` / `run_revise` keep the current behavior of logging `ignoring invalid plan-manifest block` and committing the markdown without a sidecar when `extract_plan_manifest` raises.
- A second identical read produces the same manifest and may log the same warning (pure function, no dedupe store).
- Stale or duplicate plan-review deliveries only add another PR comment. They do not merge, approve, or write `coding_tasks`.
- Upstream GitHub `401` / `403` / `404` / `422` on the manifest route stay on the paths above. The route does not parse the body before `manifestQuerySchema` succeeds, and it does not log `GITHUB_PAT`.

## 4. Proposed Implementation Steps

Protected paths that this PR must not modify: `.github/workflows/**` (including `plan-review.yml` and `reusable-plan-review.yml`), `src/db/schema.ts`, `src/proxy.ts`, root `.agent-factory.yml`.

Existing exports that stay intact: `PlanTask`, `PlanManifest`, `TaskType`, `extract_plan_manifest`, `PlanManifest.ready_tasks`, `PlanManifest.find_overlapping_paths`, `_normalize_owned_prefix`, `resolve_approved_plan`, `build_coder_prompt`, `run_trigger_coder`, `TriggerCoderResult`, `CoderTriggerError`, `extract_requirement_text`, `run_plan_review`, `PLAN_STUB_MARKER`, `compute_deterministic_findings`, `prepare_branch` (signature gains keyword-only arguments; fix mode behavior unchanged), `planManifestSchema`, `planTaskSchema`, `companionPlanJsonPath`, `manifestQuerySchema`, `planActionSchema`, `GITHUB_IDENTIFIER_REGEX`.

| Step | File | Change | Covers |
|---|---|---|---|
| 1 | `engine/factory_engine/planning/dag.py` | Add `normalize_legacy_plan_manifest(payload: dict, *, requirement_override: str) -> tuple[dict, list[str]]` and call it from `extract_plan_manifest` after the list-or-object split and **before** `payload["plan_id"]` / `slug` / `requirement` assignment and `PlanManifest.model_validate`. Add `load_plan_manifest_dict(raw: dict, *, plan_id: str, slug: str, requirement: str) -> PlanManifest` that normalizes, then fills empty `plan_id` / `slug` / `requirement` from the arguments, applies the RF override, logs warnings, and validates. `extract_plan_manifest` keeps the argument overwrite of `plan_id`, `slug`, and `requirement` after normalization so the fence cannot replace the planner's requirement text. | AC 2, 3, 4, 5, 6 |
| 2 | `engine/factory_engine/planning/dag.py` | Flatten rules inside the normalizer. If `tasks` is a non-empty list, keep it and append `waves` to the dropped-key list when present. If `tasks` is missing or `[]` and `waves` is present, flatten in order. For wave index `i > 0`, append each previous-wave task id that is not already in that task's `depends_on`, preserving existing ids first. Record `added dependencies: <later>-><earlier>` in wave order. A wave that is not an object, or whose `tasks` is not a non-empty list, raises `ValueError`. A task missing `id`, `title`, or `description` raises `ValueError`. | AC 4 |
| 3 | `engine/factory_engine/planning/dag.py` | Per task, copy the dict. If `protected_paths` is present, append a warning `task '<id>' protected_paths ignored` and delete the key. Do not read its contents into `owned_paths`. If `owned_paths` is absent or not a list, set `owned_paths` to `[]` and warn `task '<id>' owned_paths missing; left empty`. | AC 3 |
| 4 | `engine/factory_engine/planning/dag.py` | Drop every top-level key outside `plan_id`, `slug`, `requirement`, `tasks`. Sort dropped names lexicographically into one warning: `dropped top-level keys: a, b, c`. Real sidecars use `requirement_ref` instead of `requirement`. If `requirement` is missing and `requirement_ref` is a string, copy it into `requirement` before the key is dropped. RF rule for the companion path (`load_plan_manifest_dict` only): if `requirement` matches `^RF-\d+$` and `requirement_override` is non-empty and does not match `^RF-\d+$`, set `requirement` to the override and warn that the RF token was replaced from the requirement source in criterion 6. If the override is empty, keep the JSON token and warn that no requirement text was available. Task-level keys other than `protected_paths`, including `verification_commands`, are ignored by `PlanTask` and do not fail validation. Log only when the warning list is non-empty, one `logger.warning` per message, logger name `factory_engine.planning.dag`. | AC 2, 5, 6, 10 |
| 5 | `engine/factory_engine/planning/__init__.py` | Export `normalize_legacy_plan_manifest` and `load_plan_manifest_dict`. Keep the current `__all__` entries. | AC 2 |
| 6 | `engine/factory_engine/stages/trigger_coder.py` | Replace `PlanManifest.model_validate_json` in `_load_plan_manifest_if_multi_task`. Read the sibling markdown with `Path.read_text`. If the file starts with `---` and the parsed mapping has a non-empty string `requirement`, pass that string as `requirement_override`. If the key is missing or blank, pass `""`. Do not copy the slug into the requirement. Parse JSON, call `load_plan_manifest_dict` with `plan_id` from `full_plan_path.stem`, `slug` from `extract_slug_from_plan_id`, and that override. Keep the `len(tasks) <= 1` return of `None`. Let `ValueError` propagate so cyclic manifests still fail the stage. | AC 2, 3, 4, 5, 6 |
| 7 | `engine/factory_engine/stages/plan_review.py` | Add `inspect_companion_manifest` that reads a sibling manifest when the file exists. Warnings become one `[P1]` `DeterministicFinding` listing every warning. `json.JSONDecodeError` or `ValueError` after normalization becomes one `[P0]` whose message is `loc` and `msg` only. Do not include the file body or a pydantic `input` value. No sibling file means no finding. Delete the silent exception handler in `_collect_owned_paths`; it calls `inspect_companion_manifest` and uses the normalized task `owned_paths` only when validation succeeds. `run_plan_review` appends those findings before the LLM call. A `[P0]` sidecar finding uses the same short-circuit as `scan_added_diff_lines`: verdict `CHANGES_REQUESTED`, no LLM call. In `run_plan_review`, when `plan_md_files` is empty and the diff contains a companion manifest, derive the sibling markdown by replacing a trailing `.plan.json` with `.md` (the inverse of `companionPlanJsonPath`). `_safe_read_plan_file` that path. If the file is missing, keep the current skip. If it contains `PLAN_STUB_MARKER`, keep the stub skip. Otherwise review that markdown plus the companion. | AC 2, 6, 7, 8 |
| 8 | `engine/factory_engine/coders/git_ops.py` | Add keyword-only `plan_id: str` and `task_id: str | None = None` to `prepare_branch`. Fix mode (`mode == "fix"`) ignores both and still checks out `pr_head_ref`. Feature mode: if `plan_id.strip()` is empty, raise `RuntimeError` before `fetch` or `checkout`. The branch name is the feature prefix, one slash, and `plan_id` when `task_id` is missing or fails `^[A-Za-z0-9_-]+$`. Otherwise append a hyphen, the word task, a hyphen, and `task_id`. Add `branch_references_plan(branch_name: str | None, plan_id: str) -> bool`: `True` when `branch_name` is `None` or blank; `True` when `plan_id` is a substring; `False` otherwise. | AC 1 |
| 9 | `engine/factory_engine/coders/gemini_cli.py`, `engine/factory_engine/coders/custom_cli.py`, `engine/factory_engine/stages/trigger_coder.py` | Pass `plan_id` and optional `task_id` from `task_context` into `prepare_branch`. Delete the `or "implementation"` fallback in both CLI coders. A missing plan id stays empty and feature mode raises from `prepare_branch`. Add optional `task_id` on `_dispatch_coder` and set `task_context["task_id"]` from the wave loop's `task.id`. Single-agent dispatch passes `task_id=None`. After each launch, if the returned branch name is non-empty and `branch_references_plan` is false, call `_send_coding_callback` with status `FAILED` and raise `CoderTriggerError` before any `RUNNING` callback. If the returned branch name is empty, log a warning and still send `RUNNING`. In the Cursor section of `build_coder_prompt`, add a rule that the agent creates the same branch name `prepare_branch` would create and includes a `Plan:` line with the plan id in the PR body. Do not change `launch_feature_agent`'s payload. | AC 1 |
| 10 | `src/app/api/plans/_schemas.ts` | Add `normalizePlanManifestPayload(raw: unknown, requirementOverride: string): { value: unknown; warnings: string[] }` with the same rules as steps 2–4 (unknown keys, waves, `protected_paths`, empty `owned_paths`, RF requirement). Before returning, fill omitted task fields so strict Zod accepts the legacy shape: `type` `general`, and empty arrays for `depends_on`, `owned_paths`, `skills`, and `acceptance_criteria`. Export the function. `planManifestSchema` stays strict about the normalized shape (`tasks` required, task `type` in `planTaskTypeSchema`). | AC 2, 3, 4, 5, 6 |
| 11 | `src/app/api/plans/manifest/route.ts` | After `JSON.parse`, call `normalizePlanManifestPayload(json, "")`. This route has no markdown body, so an RF token stays as the JSON value and a warning is logged. `console.warn` each warning. `planManifestSchema.safeParse` the normalized value. On failure, return 422 with `details` limited to `{ path, message }` entries from a new exported `scrubManifestIssues` in `src/app/api/plans/_schemas.ts`. Do not return received values. Leave 401, 400, 404, 504, and 502 behavior and the success body unchanged. `requireAuthSession` stays first. | AC 2, 6, 10 |
| 12 | `engine/tests/test_dag.py` | Additive tests, no network. Keep `test_extract_plan_manifest_valid_and_waves`, `test_extract_plan_manifest_returns_none_when_absent`, `test_plan_manifest_rejects_cycles_and_missing_dependencies`, and `test_find_overlapping_paths`. Add the legacy cases in criteria 2–6 using `caplog` at WARNING on `factory_engine.planning.dag`. Pin two inline dicts, because the RF-01–RF-06 files are not in this repo: one labeled RF-03 whose extra top-level key is `depends_on_plan`, and one labeled RF-06 whose extra top-level key is `integration_prerequisite`. Both use `waves` and a task `protected_paths` list with no `owned_paths`. Assert they validate, warn, and do not raise. Include a fenced block whose `requirement` is `RF-03` and assert `extract_plan_manifest` with requirement argument `Ship the normalizer` still yields that argument. Include a direct `load_plan_manifest_dict` case where the JSON field `RF-03` becomes the override, a case where both sides are RF tokens and the JSON token remains, and a case with no frontmatter `requirement` key where the RF token remains. | AC 2, 3, 4, 5, 6 |
| 13 | `engine/tests/test_git_ops.py` | Update `test_prepare_branch_feature_sequence` to pass plan id `20261216-045512-fixed-plan-contract-for-insta-automation` and assert the branch from criterion 1. Replace the assertion that the branch starts with a random ai suffix. Add task-id, blank-`plan_id`, and fix-mode cases. Add `branch_references_plan` cases: `None` and `""` are true; a branch that is only a random feature suffix is false; the feature branch from criterion 1 is true. | AC 1 |
| 14 | `engine/tests/test_plan_review.py` | Add one offline test: the diff contains only the companion manifest under the plans directory, the head ref starts with the plan branch prefix, and the sibling markdown on disk has no `PLAN_STUB_MARKER`. GitHub client and LLM client are fakes. Assert `skipped` is false and `skip_reason` does not contain `no markdown files under`. Add one test that a diff with no plan markdown and no companion manifest still skips with that reason. Do not call the network. | AC 7 |
| 15 | `src/lib/plan-manifest-normalize.test.ts` | Add new file `src/lib/plan-manifest-normalize.test.ts` using `node:test`. The existing `npm test` script already collects tests under `src/lib`, so do not edit `package.json`. Import `normalizePlanManifestPayload` and `planManifestSchema`. Mirror criteria 2–6, including a legacy task that omits `type` and still `safeParse`s as `general`. Assert `safeParse` fails on an empty wave. No HTTP. | AC 2, 3, 4, 5, 6 |
| 16 | `engine/tests/conftest.py`, `engine/tests/test_trigger_coder.py`, `engine/tests/test_coder_model_attribution.py` | `default_task_context` in `engine/tests/conftest.py` has no `plan_id` and uses feature mode. Add `plan_id` set to `plan-fixture` so `GeminiCliCoder` and `CustomCliCoder` tests in `engine/tests/test_coder_router.py`, `engine/tests/test_custom_cli.py`, and `engine/tests/test_local_adapters.py` still reach git. Leave those three files unchanged unless `pytest` fails. In `engine/tests/test_trigger_coder.py`, every success-path mock `branchName` must contain the plan id taken from that test's head ref. Cover `test_run_trigger_coder_launches_agent_and_posts_callback`, `test_run_trigger_coder_multi_task_dispatches_wave1_with_task_slugs_and_ui_skill` (plan id `20261128-120000-multi-wave`), and any other success path that returns a branch. Add `test_run_trigger_coder_rejects_branch_without_plan_id`: the returned branch omits the plan id, the callback status is `FAILED`, `CoderTriggerError` is raised, and no `RUNNING` payload is posted. Leave `test_run_trigger_coder_omits_branch_when_not_in_cursor_response` as a success path that warns and sends `RUNNING`. In `engine/tests/test_coder_model_attribution.py`, update the legacy router-off test, the single-task router stub, and `test_run_trigger_coder_two_task_wave_model_used_per_task` (plan id `20261128-120000-multi-model`) so each returned branch contains that test's plan id. `uv run pytest -v` must exit 0 after these edits. | AC 1 |
| 17 | `engine/tests/test_plan_review.py` | Add four offline cases for criterion 8. A legacy sidecar with warnings yields a `[P1]` that names each warning and still allows the LLM fake to be called. Malformed JSON yields `[P0]`, verdict `CHANGES_REQUESTED`, and zero LLM calls. A manifest that stays invalid after normalization (empty wave) does the same, and the comment text does not contain a planted secret placed only in a dropped field. A plan markdown with no sibling manifest yields no sidecar finding. | AC 8 |
| 18 | `src/lib/status.ts`, `src/lib/status.test.ts`, `src/app/api/requirements/[id]/sync/route.ts` | Add `planReferenceSatisfied(headRef, prBody, slug, planId)` next to the existing matchers. It returns true when `headRef` contains `planId`, or `matchFeatureBranch(headRef, slug, planId)` is true, or `matchPlanReferenceInBody(prBody, slug, planId)` is true. Do not change the bodies of `matchFeatureBranch`, `matchPlanBranch`, or `matchPlanReferenceInBody`. Extend `src/lib/status.test.ts` with criterion 9: both branch shapes for plan id `20261216-045512-fixed-plan-contract-for-insta-automation` and slug `fixed-plan-contract-for-insta-automation` return true, and a random suffix returns false. In the sync route, when a coding task is already linked to a pull request and `planReferenceSatisfied` is false, set that coding task to status `FAILED` with `failureReason` `Branch and pull request body omit the plan id.` Use the existing `coding_tasks` conflict target `coding_tasks_req_feature_idx`. Do not write `requirements.status` outside `nextRequirementStatus`. | AC 1, 9 |
| 19 | `engine/tests/fixtures/legacy-plans/` | Add new file copies of the six sidecars, byte-for-byte, offline. RF-01 is `docs/plans/20261216-025015-python-package-scaffold-reelmanifest-v3.plan.json` on `main` of the insta-automations repo, blob `a988733cb2845dfbcadf7785bd831958d72994cf`. RF-02 blob `42350444c65ef7f189ea208b1ca169697ec3fbad` on branch `plan/20261216-030549-rf-02-media-proxy-normalizer-voice-first`. RF-03 blob `8174deb2d56be30908e4cc7881823137e9f0d070` on branch `plan/20261216-030916-rf-03-local-analyzer-hinglish-word-sync` (top-level `depends_on_plan`). RF-04 blob `4bf0272cc7571ade7db6ee88d923317cc2015461` on branch `plan/20261216-030929-rf-04-pure-python-motion-renderer-pycaps`. RF-05 blob `2dc7b609a6ddb552f9783c97b36cf1c86e2350e0` on branch `plan/20261216-030925-rf-05-automated-visual-qa-strip-instagra`. RF-06 blob `bff5c7a65e3b2ed04145b983207eed6fa57d1a93` on branch `plan/20261216-030931-rf-06-antigravity-make-reel-skill-creato` (top-level `integration_prerequisite`). Each inspected file has `requirement_ref`, one wave, one task, and task-level `protected_paths`. `engine/tests/test_dag.py` loads all six. `src/lib/plan-manifest-normalize.test.ts` loads the RF-03 fixture from this directory and asserts `safeParse` success plus scrubbed 422 details for an empty wave. | AC 3, 5, 6, 10 |

`planner.py` and `planner_revise.py` stay unchanged. They already call `extract_plan_manifest` and already warn-and-continue on `ValueError`. Normalization inside `extract_plan_manifest` is how newly written sidecars (`model_dump_json`) stay in the current shape while old fences still parse.

Do not add `owned_paths` entries for `.github/workflows/**`, `src/db/schema.ts`, `src/proxy.ts`, or `.agent-factory.yml`.

### Traceability

| Requirement | Step | Test |
|---|---|---|
| 1. Working branch carries a plan id | 8, 9, 16 | `engine/tests/test_git_ops.py`, `engine/tests/test_trigger_coder.py`, `engine/tests/test_coder_model_attribution.py`, `engine/tests/conftest.py` |
| 2. Shared read-time normalizer, warn, do not hard-reject legacy shape | 1, 5, 6, 7, 10, 11 | `test_dag.py`, `plan-manifest-normalize.test.ts` |
| 3. Do not map `protected_paths` onto `owned_paths` | 3, 6, 10 | `test_dag.py`, `plan-manifest-normalize.test.ts` |
| 4. Wave order via cross-wave `depends_on`; reject empty waves | 2 | `test_dag.py`, `plan-manifest-normalize.test.ts` |
| 5. Strip unknown top-level keys and name each one | 4 | `test_dag.py` (`depends_on_plan`, `integration_prerequisite`), TS twin |
| 6. Frontmatter text wins for an RF `requirement` | 4, 6, 7 | `load_plan_manifest_dict` case in `test_dag.py` |
| 7. Sidecar-only plan diffs are reviewed; workflow files stay untouched | 7, 14 | `engine/tests/test_plan_review.py` |
| 8. Warnings are `[P1]`; invalid manifests are `[P0]` with no LLM call; a missing sidecar is silent | 7, 17 | `engine/tests/test_plan_review.py` |
| 9. Feature branch names match `matchFeatureBranch` | 8, 18 | `src/lib/status.test.ts` |
| 10. RF-01 through RF-06 fixtures normalize to one task | 12, 19 | `engine/tests/test_dag.py`, and add new file `src/lib/plan-manifest-normalize.test.ts` |
| Supersede prompt-and-reject (PR #90) | 1, non-goal on planner prompt | Legacy fixtures parse in `test_dag.py` |

## 5. Verification, Risks & Rollback

- **Verification:** From the repo root, after the engine and `src/` edits:

```bash
cd engine && uv run ruff check . && uv run pytest -v
cd .. && npm run lint && npx tsc --noEmit && npm run build && npm test
```

  `npm test` is `tsx --test src/lib/*.test.ts src/components/layout/*.test.ts`, which includes the new `src/lib/plan-manifest-normalize.test.ts`. Do not run live GitHub or Cursor calls. Workflow YAML is untouched, so the YAML load check and `actionlint` are not required for this diff.

- **Risks & Mitigations:**
  - **Auth / secrets:** The manifest route stays behind `requireAuthSession`. No new public path, no `PUBLIC_EXACT_PATHS` edit, no logging of `GITHUB_PAT`, `CURSOR_API_KEY`, or webhook secrets. Warnings contain key names, task ids, and RF tokens only.
  - **Authorization:** No role change. Plan review still comments with the existing pull-request permission and still refuses heads that do not start with `plan/`.
  - **Schema / migration:** No `src/db/schema.ts` change and no `drizzle-kit` push. `plan_runs.plan_id` and `coding_tasks` rows are unchanged.
  - **Backward compatibility:** Current manifests (`tasks` at the top level, explicit `owned_paths`) take the same path as today, with no warning when nothing was dropped, nothing was flattened, and no `protected_paths` was present. `extract_plan_manifest` argument overwrite of `requirement` stays. Single-task sidecars still do not fan out.
  - **Timeouts:** No new HTTP client. Existing `httpx.Timeout` on Cursor and the manifest route's `fetchGithub` timeout stay. Normalization is in-process and bounded by the size of one plan file already loaded into memory.
  - **Parallel fan-out:** Synthesized cross-wave edges make multi-wave plans ineligible for parallel dispatch, which is the current `_check_parallel_eligibility` behavior. The fallback is one agent and the full plan, so later-wave tasks are still in the prompt.
  - **False fail-closed on Cursor:** A returned branch without the plan id fails the coding task. A missing `branchName` does not, because the client cannot observe the branch. That split is the recommended default in section 1.
  - **Plan review noise:** Sidecar-only pushes gain a review comment. They still do not auto-merge.

- **Rollback:** Revert the commit. No database migration, no workflow pin change, no on-disk rewrite of existing plans. The previous Vercel deployment and the previous `factory-engine` checkout resume the prior reader. In-flight plan PRs keep their files.

```json plan-manifest
{
  "tasks": [
    {
      "id": "task-plan-contract",
      "title": "Normalize legacy plan manifests at read time",
      "type": "engine",
      "description": "Add normalize_legacy_plan_manifest and load_plan_manifest_dict in engine/factory_engine/planning/dag.py and use them from extract_plan_manifest, trigger_coder._load_plan_manifest_if_multi_task, and plan_review._collect_owned_paths. Flatten waves[].tasks by appending cross-wave depends_on, leave missing owned_paths empty, drop protected_paths without copying it, drop unknown top-level keys and list them in a warning, and replace an RF-only requirement only when frontmatter or caller text is a non-empty non-RF string. Fill omitted TypeScript task fields (type general and empty arrays) before planManifestSchema. Mirror that normalizer in src/app/api/plans/_schemas.ts and call it from GET src/app/api/plans/manifest/route.ts without changing HTTP status codes or the success body. Name feature branches with the feature prefix plus the plan id in prepare_branch, remove the implementation fallback in gemini_cli.py and custom_cli.py, and fail the coding callback when a non-empty returned branch omits the plan id. Update engine/tests/conftest.py, engine/tests/test_trigger_coder.py, and engine/tests/test_coder_model_attribution.py so existing success paths keep a branch name that contains the plan id, and add the fail-closed trigger test. Teach run_plan_review to review sidecar-only plan diffs. Warnings on a present sidecar are a P1. Invalid JSON or a manifest that still fails after normalization is a P0 with loc and msg only, verdict CHANGES_REQUESTED, and no LLM call. A missing sidecar is not a finding. Vendor the six insta-automations RF sidecars named in step 19 and assert each becomes one task. Add planReferenceSatisfied without changing matchFeatureBranch, matchPlanBranch, or matchPlanReferenceInBody, and fail a linked coding task when the head ref and PR body both omit the plan id. Do not edit .github/workflows/**, src/db/schema.ts, src/proxy.ts, or .agent-factory.yml.",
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
        "engine/tests/test_dag.py",
        "engine/tests/test_git_ops.py",
        "engine/tests/test_plan_review.py",
        "engine/tests/test_trigger_coder.py",
        "engine/tests/test_coder_model_attribution.py",
        "engine/tests/fixtures/legacy-plans/rf-01.plan.json",
        "engine/tests/fixtures/legacy-plans/rf-02.plan.json",
        "engine/tests/fixtures/legacy-plans/rf-03.plan.json",
        "engine/tests/fixtures/legacy-plans/rf-04.plan.json",
        "engine/tests/fixtures/legacy-plans/rf-05.plan.json",
        "engine/tests/fixtures/legacy-plans/rf-06.plan.json",
        "src/app/api/plans/_schemas.ts",
        "src/app/api/plans/manifest/route.ts",
        "src/app/api/requirements/[id]/sync/route.ts",
        "src/lib/plan-manifest-normalize.test.ts",
        "src/lib/status.ts",
        "src/lib/status.test.ts"
      ],
      "skills": ["fullstack-next"],
      "acceptance_criteria": [
        "Feature branches from prepare_branch contain the plan id; a non-empty coder branch without that id records FAILED and raises CoderTriggerError; fix mode still uses pr_head_ref; existing trigger-coder success tests keep a branch name that contains their plan id",
        "Legacy waves, missing owned_paths, protected_paths, and unknown top-level keys normalize with deprecation warnings and do not raise",
        "protected_paths is never copied into owned_paths",
        "Flattened waves keep order and add cross-wave depends_on; an empty wave raises",
        "depends_on_plan and integration_prerequisite are stripped and named in the warning",
        "An RF-only requirement is replaced by frontmatter text; a full requirement string is kept",
        "run_plan_review reviews a sidecar-only plan diff, records warnings as P1, and blocks invalid manifests as P0 with no LLM call",
        "feature-prefix branch names match matchFeatureBranch for the plan id and the task suffix",
        "The six insta-automations RF sidecars each normalize to one task"
      ]
    }
  ]
}
```
