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

- When a legacy manifest has `waves[]` and no top-level `tasks`, should read-time flattening add `depends_on` edges from every task in wave N+1 to every task id in wave N, or should multi-wave manifests that lack those edges raise? *(Recommended default: add the cross-wave edges, keep wave order, and log one deprecation warning. Raise only when a wave is missing, empty, or has a task without `id`, `title`, or `description`.)*
- Acceptance criterion 7 says plan review runs on every push. `.github/workflows/plan-review.yml` already runs on `pull_request` types `opened`, `synchronize`, `reopened`, and `ready_for_review` for `plan/*` heads when `docs/plans/**` changes. ADR 0002 forbids this PR from editing that workflow. Should this PR only close the engine gap (a `plan/*` diff that changes a companion `.plan.json` and not the markdown still reviews), leaving the path filter as-is? *(Recommended default: yes. Do not edit `.github/workflows/**`. A push that does not touch `docs/plans/**` stays filtered out by the existing workflow.)*
- `CursorClient.launch_feature_agent` does not send a branch name, and fix mode checks out the existing PR head. How should "the working branch contains the plan id" apply when Cursor returns no `branchName`, and on `/fix`? *(Recommended default: `prepare_branch` in feature mode names the branch with the feature prefix, one slash, and the plan id, and appends a task suffix only when a task id is present. A non-empty returned `branchName` that does not contain `plan_id` fails the coding callback with `FAILED` and raises `CoderTriggerError` before any `RUNNING` callback. An empty or missing `branchName` logs a warning and continues. Fix mode still checks out `pr_head_ref` and does not rename it.)*

### Assumptions

- Implement the three recommended defaults above. A `/revise` comment is what changes them.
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

1. **Given** a feature-mode coder dispatch with plan id `20261216-045512-fixed-plan-contract-for-insta-automation` and no task id, **when** `prepare_branch` runs, **then** the branch is the feature prefix, one slash, and that plan id. **Given** task id `task-plan-contract`, **then** the branch adds a hyphen, the word task, a hyphen, and that task id. **Given** feature mode with a blank `plan_id`, **then** the call raises before any `checkout`. **Given** a non-empty returned branch that does not contain the plan id, **then** the stage sends coding status `FAILED` and raises `CoderTriggerError`, and does not send `RUNNING`. **Given** fix mode, **then** the branch remains `pr_head_ref`. The string `implementation` is never substituted for a missing plan id.
2. **Given** a legacy companion document or fenced `json plan-manifest` that uses `waves` and extra keys, **when** any shared reader loads it, **then** the result is a `PlanManifest` (Python) or a successful `planManifestSchema` parse (TypeScript), and the log contains a deprecation warning. The reader does not raise for that legacy shape.
3. **Given** a task whose `protected_paths` list holds the workflows glob and whose `owned_paths` key is absent, **when** the manifest is normalized, **then** `owned_paths` is `[]` and the warning says `protected_paths` was ignored. The normalizer must not copy that glob into `owned_paths`. **Given** a task that already has `owned_paths` set to `engine/factory_engine/planning/dag.py` plus `protected_paths`, **then** `owned_paths` stays that single path.
4. **Given** two waves, wave 0 tasks `task-a` then `task-b`, wave 1 task `task-c` with `depends_on: []`, **when** flattened, **then** task order is `task-a`, `task-b`, `task-c`, and `task-c.depends_on` is `["task-a", "task-b"]`. **Given** one wave whose tasks already have `depends_on`, **then** those lists are unchanged. **Given** a wave object with no `tasks` array, **then** normalization raises `ValueError` (Python) or a Zod failure (TypeScript).
5. **Given** top-level keys `depends_on_plan` and `integration_prerequisite` plus any other unknown key, **when** normalized, **then** the manifest object has none of those keys, and one warning lists every dropped key in lexicographic order (`depends_on_plan`, `integration_prerequisite`, and the other key).
6. **Given** companion JSON `requirement` `RF-03` and caller or frontmatter text `Ship the normalizer`, **when** loaded, **then** `requirement` is `Ship the normalizer` and the warning names `RF-03`. **Given** JSON `requirement` `Ship the normalizer`, **then** that string is kept. **Given** both the JSON field and the frontmatter text match `^RF-\d+$`, **then** the JSON field is kept. **Given** a markdown file with no `requirement` key, **then** the RF token is kept.
7. **Given** `run_plan_review` on a head that starts with the plan branch prefix, whose diff changes only the companion manifest under `plan_dir` and not the markdown, and the sibling markdown on disk is not the seed stub (`PLAN_STUB_MARKER`), **then** the stage does not return the skip reason `no markdown files under`. **Given** a diff with neither a plan markdown nor a companion manifest under `plan_dir`, **then** the existing skip reason remains. **Given** the seed stub, **then** the stage still skips with no LLM call. This criterion is the engine behavior for a plan-contract diff. The existing workflow path filter stays as it is.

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
| 4 | `engine/factory_engine/planning/dag.py` | Drop every top-level key outside `plan_id`, `slug`, `requirement`, `tasks`. Sort dropped names lexicographically into one warning: `dropped top-level keys: a, b, c`. RF rule for the **companion** path (`load_plan_manifest_dict` only): if `requirement` matches `^RF-\d+$` and `requirement_override` is non-empty and does not match `^RF-\d+$`, set `requirement` to the override and warn `requirement '<RF-id>' replaced from frontmatter`. Otherwise keep a non-empty JSON `requirement`. Log only when the warning list is non-empty, one `logger.warning` per message, logger name `factory_engine.planning.dag`. | AC 2, 5, 6 |
| 5 | `engine/factory_engine/planning/__init__.py` | Export `normalize_legacy_plan_manifest` and `load_plan_manifest_dict`. Keep the current `__all__` entries. | AC 2 |
| 6 | `engine/factory_engine/stages/trigger_coder.py` | Replace `PlanManifest.model_validate_json` in `_load_plan_manifest_if_multi_task`. Read the sibling markdown with `Path.read_text`. If the file starts with `---` and the parsed mapping has a non-empty string `requirement`, pass that string as `requirement_override`. If the key is missing or blank, pass `""`. Do not copy the slug into the requirement. Parse JSON, call `load_plan_manifest_dict` with `plan_id` from `full_plan_path.stem`, `slug` from `extract_slug_from_plan_id`, and that override. Keep the `len(tasks) <= 1` return of `None`. Let `ValueError` propagate so cyclic manifests still fail the stage. | AC 2, 3, 4, 5, 6 |
| 7 | `engine/factory_engine/stages/plan_review.py` | In `_collect_owned_paths`, replace the companion `PlanManifest.model_validate` call with `load_plan_manifest_dict` and the `requirement` argument already passed in (text from `extract_requirement_text`, which uses frontmatter when present and the PR body otherwise). Keep the handler that skips unreadable companions. In `run_plan_review`, when `plan_md_files` is empty and `companion_json` is non-empty, derive each sibling markdown path by replacing a trailing `.plan.json` with `.md` (the inverse of `companionPlanJsonPath` in `src/app/api/plans/_schemas.ts`). `_safe_read_plan_file` that path. If the file is missing, keep the current skip. If it contains `PLAN_STUB_MARKER`, keep the stub skip. Otherwise review that markdown plus the companion. | AC 2, 6, 7 |
| 8 | `engine/factory_engine/coders/git_ops.py` | Add keyword-only `plan_id: str` and `task_id: str | None = None` to `prepare_branch`. Fix mode (`mode == "fix"`) ignores both and still checks out `pr_head_ref`. Feature mode: if `plan_id.strip()` is empty, raise `RuntimeError` before `fetch` or `checkout`. The branch name is the feature prefix, one slash, and `plan_id` when `task_id` is missing or fails `^[A-Za-z0-9_-]+$`. Otherwise append a hyphen, the word task, a hyphen, and `task_id`. Add `branch_references_plan(branch_name: str | None, plan_id: str) -> bool`: `True` when `branch_name` is `None` or blank; `True` when `plan_id` is a substring; `False` otherwise. | AC 1 |
| 9 | `engine/factory_engine/coders/gemini_cli.py`, `engine/factory_engine/coders/custom_cli.py`, `engine/factory_engine/stages/trigger_coder.py` | Pass `plan_id` and optional `task_id` from `task_context` into `prepare_branch`. Delete the `or "implementation"` fallback in both CLI coders (`gemini_cli.py` near the `plan_id = str(task_context.get("plan_id") ...)` assignment, and the same pattern in `custom_cli.py`). A missing plan id stays empty and feature mode raises from `prepare_branch`. Add optional `task_id` on `_dispatch_coder` and set `task_context["task_id"]` from the wave loop's `task.id`. Single-agent dispatch passes `task_id=None`. After each launch, if `branch_references_plan(launch.branch_name, plan_id)` is `False`, call the existing `_send_coding_callback` with status `FAILED` and raise `CoderTriggerError`. Do this before the `RUNNING` callback on both the wave loop and the single-agent path. If the branch name is missing, log a warning and continue. Do not change `launch_feature_agent`'s payload. | AC 1 |
| 10 | `src/app/api/plans/_schemas.ts` | Add `normalizePlanManifestPayload(raw: unknown, requirementOverride: string): { value: unknown; warnings: string[] }` with the same rules as steps 2–4 (unknown keys, waves, `protected_paths`, empty `owned_paths`, RF requirement). Before returning, fill omitted task fields so strict Zod accepts the legacy shape: `type` `general`, and empty arrays for `depends_on`, `owned_paths`, `skills`, and `acceptance_criteria`. Export the function. `planManifestSchema` stays strict about the normalized shape (`tasks` required, task `type` in `planTaskTypeSchema`). | AC 2, 3, 4, 5, 6 |
| 11 | `src/app/api/plans/manifest/route.ts` | After `JSON.parse`, call `normalizePlanManifestPayload(json, "")` (this route has no markdown frontmatter; an RF-only `requirement` therefore stays as stored, matching criterion 6's third clause). `console.warn` each warning. `planManifestSchema.safeParse` the normalized value. Leave every HTTP status and the success JSON shape unchanged. `requireAuthSession` stays first. | AC 2, 3, 4, 5, 6 |
| 12 | `engine/tests/test_dag.py` | Additive tests, no network. Keep `test_extract_plan_manifest_valid_and_waves`, `test_extract_plan_manifest_returns_none_when_absent`, `test_plan_manifest_rejects_cycles_and_missing_dependencies`, and `test_find_overlapping_paths`. Add the legacy cases in criteria 2–6 using `caplog` at WARNING on `factory_engine.planning.dag`. Pin two inline dicts, because the RF-01–RF-06 files are not in this repo: one labeled RF-03 whose extra top-level key is `depends_on_plan`, and one labeled RF-06 whose extra top-level key is `integration_prerequisite`. Both use `waves` and a task `protected_paths` list with no `owned_paths`. Assert they validate, warn, and do not raise. Include a fenced block whose `requirement` is `RF-03` and assert `extract_plan_manifest` with requirement argument `Ship the normalizer` still yields that argument. Include a direct `load_plan_manifest_dict` case where the JSON field `RF-03` becomes the override, a case where both sides are RF tokens and the JSON token remains, and a case with no frontmatter `requirement` key where the RF token remains. | AC 2, 3, 4, 5, 6 |
| 13 | `engine/tests/test_git_ops.py` | Update `test_prepare_branch_feature_sequence` to pass plan id `20261216-045512-fixed-plan-contract-for-insta-automation` and assert the branch from criterion 1. Replace the assertion that the branch starts with a random ai suffix. Add task-id, blank-`plan_id`, and fix-mode cases. Add `branch_references_plan` cases: `None` and `""` are true; a branch that is only a random feature suffix is false; the feature branch from criterion 1 is true. | AC 1 |
| 14 | `engine/tests/test_plan_review.py` | Add one offline test: the diff contains only the companion manifest under the plans directory, the head ref starts with the plan branch prefix, and the sibling markdown on disk has no `PLAN_STUB_MARKER`. GitHub client and LLM client are fakes. Assert `skipped` is false and `skip_reason` does not contain `no markdown files under`. Add one test that a diff with no plan markdown and no companion manifest still skips with that reason. Do not call the network. | AC 7 |
| 15 | `src/lib/plan-manifest-normalize.test.ts` | Add new file `src/lib/plan-manifest-normalize.test.ts` using `node:test`. The existing `npm test` script already collects tests under `src/lib`, so do not edit `package.json`. Import `normalizePlanManifestPayload` and `planManifestSchema`. Mirror criteria 2–6, including a legacy task that omits `type` and still `safeParse`s as `general`. Assert `safeParse` fails on an empty wave. No HTTP. | AC 2, 3, 4, 5, 6 |
| 16 | `engine/tests/conftest.py`, `engine/tests/test_trigger_coder.py`, `engine/tests/test_coder_model_attribution.py` | `default_task_context` in `engine/tests/conftest.py` has no `plan_id` and uses feature mode. Add `plan_id` set to `plan-fixture` so `GeminiCliCoder` and `CustomCliCoder` tests in `engine/tests/test_coder_router.py`, `engine/tests/test_custom_cli.py`, and `engine/tests/test_local_adapters.py` still reach git. Leave those three files unchanged unless `pytest` fails; their stub `CoderResult.branch_name` values are not `prepare_branch` output. In `engine/tests/test_trigger_coder.py`, every success-path mock `branchName` must contain the plan id taken from that test's head ref. Cover `test_run_trigger_coder_launches_agent_and_posts_callback`, `test_run_trigger_coder_multi_task_dispatches_wave1_with_task_slugs_and_ui_skill` (plan id `20261128-120000-multi-wave`), and any other success path that returns a branch. Add `test_run_trigger_coder_rejects_branch_without_plan_id`: the returned branch omits the plan id, the callback status is `FAILED`, `CoderTriggerError` is raised, and no `RUNNING` payload is posted. Leave `test_run_trigger_coder_omits_branch_when_not_in_cursor_response` as a success path. In `engine/tests/test_coder_model_attribution.py`, update `test_run_trigger_coder_legacy_use_router_false_includes_model_used`, the single-task router stub, and `test_run_trigger_coder_two_task_wave_model_used_per_task` (plan id `20261128-120000-multi-model`) so each returned branch contains that test's plan id. `uv run pytest -v` must exit 0 after these edits. | AC 1 |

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
| 7. Plan review on every plan push that touches the plan contract | 7, 14 | `engine/tests/test_plan_review.py` |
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
      "description": "Add normalize_legacy_plan_manifest and load_plan_manifest_dict in engine/factory_engine/planning/dag.py and use them from extract_plan_manifest, trigger_coder._load_plan_manifest_if_multi_task, and plan_review._collect_owned_paths. Flatten waves[].tasks by appending cross-wave depends_on, leave missing owned_paths empty, drop protected_paths without copying it, drop unknown top-level keys and list them in a warning, and replace an RF-only requirement only when frontmatter or caller text is a non-empty non-RF string. Fill omitted TypeScript task fields (type general and empty arrays) before planManifestSchema. Mirror that normalizer in src/app/api/plans/_schemas.ts and call it from GET src/app/api/plans/manifest/route.ts without changing HTTP status codes or the success body. Name feature branches with the feature prefix plus the plan id in prepare_branch, remove the implementation fallback in gemini_cli.py and custom_cli.py, and fail the coding callback when a non-empty returned branch omits the plan id. Update engine/tests/conftest.py, engine/tests/test_trigger_coder.py, and engine/tests/test_coder_model_attribution.py so existing success paths keep a branch name that contains the plan id, and add the fail-closed trigger test. Teach run_plan_review to review sidecar-only plan diffs. Do not edit .github/workflows/**, src/db/schema.ts, src/proxy.ts, or .agent-factory.yml.",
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
        "src/app/api/plans/_schemas.ts",
        "src/app/api/plans/manifest/route.ts",
        "src/lib/plan-manifest-normalize.test.ts"
      ],
      "skills": ["fullstack-next"],
      "acceptance_criteria": [
        "Feature branches from prepare_branch contain the plan id; a non-empty coder branch without that id records FAILED and raises CoderTriggerError; fix mode still uses pr_head_ref; existing trigger-coder success tests keep a branch name that contains their plan id",
        "Legacy waves, missing owned_paths, protected_paths, and unknown top-level keys normalize with deprecation warnings and do not raise",
        "protected_paths is never copied into owned_paths",
        "Flattened waves keep order and add cross-wave depends_on; an empty wave raises",
        "depends_on_plan and integration_prerequisite are stripped and named in the warning",
        "An RF-only requirement is replaced by frontmatter text; a full requirement string is kept",
        "run_plan_review reviews a plan/* diff that only changes the companion .plan.json and still skips diffs outside plan_dir and seed stubs"
      ]
    }
  ]
}
```
