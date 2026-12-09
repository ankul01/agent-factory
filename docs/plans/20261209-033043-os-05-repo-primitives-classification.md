---
plan_id: 20261209-033043-os-05-repo-primitives-classification
status: draft
created_at: 2026-12-09T03:30:43Z
revised_at: "2026-12-09T03:53:40Z"
---

# Draft Plan: 20261209-033043-os-05-repo-primitives-classification

> **Human Review Required:** Merging this Pull Request to the default branch marks this exact file and commit SHA as approved for implementation.

Slug: `os-05-repo-primitives-classification` · Single Wave-1 task (`depends_on: []`)

Optional `.agent-factory/primitives.yaml` domain classification, deterministic ADR reference checks, and a hard `<= 4000` character prompt block for Planner, Coder, and PR Review. No database, webhook, or workflow changes.

The four clarifying questions are resolved. The decisions are recorded under Assumptions.

## 1. Clarifying Questions and Assumptions

### Clarifying Questions
- None

### Assumptions
- **Decision (human, 2026-12-09): fail closed.** When `.agent-factory/primitives.yaml` exists but is invalid, or `docs/decisions/` contains a duplicate `NNNN-` prefix, `plan`, `revise`, `trigger-coder`, and `review` raise `PrimitivesValidationError` before any LLM call or coder dispatch. A missing primitives file, with `docs/decisions/` absent or free of duplicate prefixes, stays a silent success with an empty block and no log warning.
- **Decision (human, 2026-12-09): scan prefixes without the catalog.** Whenever `docs/decisions/` exists, scan its immediate `*.md` children and group names matching `^(\d{4})-.+\.md$`. The scan runs even when `.agent-factory/primitives.yaml` is absent. A repo with neither the file nor the directory stays a silent success.
- **Decision (human, 2026-12-09): coder empty ownership gets the full map.** When `task is None` or `owned_paths == []`, the coder prompt includes the full compact domain map and every linked active ADR once, still capped at `<= 4000` characters. When `owned_paths` is non-empty, include only overlapping domains. If that non-empty list matches zero domains, the block is `""` and the heading is omitted.
- **Decision (human, 2026-12-09): omit the review section on zero matches.** When no changed file matches a primitive glob, omit the primitives section so the review user prompt stays byte-identical to today. Do not insert a "no matching domain" line.
- Python stays on the existing `engine/pyproject.toml` set (`pydantic`, `pyyaml`, `pytest`, `ruff`). Parse YAML with `yaml.safe_load` only. Add no package and no environment variable.
- New prompt-builder parameters are optional and trailing, defaulting to `None`, so current callers in `engine/tests/test_planner_repo_context.py`, `engine/tests/test_deploy_mode_prompts.py`, `engine/tests/test_pr_review.py`, and `engine/tests/test_trigger_coder.py` keep today's prompt text when `target_dir` is omitted or the catalog file is absent.
- `check-primitives` is an engine CLI subcommand only. Do not edit `.github/workflows/**` to invoke it. `engine/tests/test_tier1_github_only.py` keeps its existing command lists (`plan`, `revise`, `trigger-coder`, `review`, `fix-pr`).
- Glob matching for concrete paths copies the anchored `**` / `*` / `?` behavior of `factory_engine.stages.pr_review._glob_to_regex` without changing that function.
- ADR and primitives files are read as UTF-8 with `errors="replace"`, at most 65,536 characters per ADR. Frontmatter splitting uses `splitlines()` so `\n` and `\r\n` both parse. `primitives.py` does not read `os.environ`, the network, or `subprocess`, and it does not write under `target_dir` or `factory_dir`.
- The catalog is loaded from `--target-dir` (the repo being planned or reviewed), not from `--factory-dir`.
- A secret finding in `run_pr_review` is posted before `validate_primitives`. A broken catalog cannot suppress the deterministic `[P0]` secret-leak comment.

## 2. Scope and Non-Goals

- **In Scope:**
  1. New `engine/factory_engine/primitives.py`: Pydantic catalog, path-containment checks, duplicate ADR prefix scan, active-ADR bullet extraction, deterministic `<= 4000` character rendering.
  2. Additive `factory-engine check-primitives` command in `engine/factory_engine/cli.py` (`main` / `build_parser`) with exit `0` on a missing file and exit `1` on a broken catalog.
  3. Prompt wiring in `build_planner_prompts`, `build_revise_prompts`, `build_coder_prompt`, and `build_review_prompts`, plus fail-closed `validate_primitives` calls on the `run_plan`, `run_revise`, `run_trigger_coder`, and `run_pr_review` paths that actually build prompts or dispatch a coder. `run_pr_review` calls `validate_primitives` only after the secret-finding short-circuit.
  4. This repo's `.agent-factory/primitives.yaml` with the seven domain ids named in the requirement, and three ADRs under `docs/decisions/`. Descriptions, invariants, and ADR bullets are short enough that the full-map render is 3454 characters (inside 3200–3500).
  5. Offline tests in `engine/tests/test_primitives.py`, including a self-check of this repo.
- **Non-Goals:**
  - No Control Plane `/decisions` UI, no ADR-drafting stage, and no required "new ADR per PR" gate.
  - No edits to `.github/workflows/**`, `src/db/schema.ts`, `src/proxy.ts`, root `.agent-factory.yml`, or `src/**`.
  - No Drizzle migration, no new public route, no change to `PUBLIC_EXACT_PATHS`, no new secret, no paid service, and no extra LLM call. Rendering is string formatting only.
  - No injection into `engine/factory_engine/stages/code_fix.py`. It does not call `build_coder_prompt`.
  - No change to `CallbackPayload` fields, requirement status transitions, or `nextRequirementStatus` / `transitionRequirementStatus`.

## 3. Acceptance Criteria

1. **Given** a target directory with no `.agent-factory/primitives.yaml` and no `docs/decisions/` directory, **when** `validate_primitives` runs, **then** it returns `None`, emits no log warning, and does not raise. `render_primitives_context` returns `""`.
2. **Given** that same empty target, **when** `build_planner_prompts`, `build_revise_prompts`, `build_coder_prompt`, and `build_review_prompts` run with `target_dir` pointing at it, **then** the returned prompt strings are unchanged from the pre-change builders (no `### Repository Primitives and ADR Constraints` heading).
3. **Given** `factory-engine check-primitives --target-dir <empty>`, **when** `main` runs, **then** the process exits `0`, prints `[factory-engine] check-primitives ok` to stdout, and does not call `run_plan`, `run_revise`, `run_trigger_coder`, `run_pr_review`, or `run_code_fix`.
4. **Given** a catalog whose `adrs` entry is absolute (`/etc/passwd`), starts with `~`, or contains a `..` segment, **when** validation runs, **then** it raises `PrimitivesValidationError` naming that entry and does not read a path outside `target_dir`. The same raise happens for a relative path whose `resolve()` is not `is_relative_to(target_dir)`, including a symlink that escapes the root. A `paths` glob that is blank, starts with `~`, is absolute, or contains a `..` segment raises the same way, before any filesystem read.
5. **Given** an `adrs` entry that stays inside the root but the file is missing or is a directory, **when** validation runs, **then** it raises `PrimitivesValidationError` containing the repo-relative path `docs/decisions/...`.
6. **Given** `docs/decisions/0002-a.md` and `docs/decisions/0002-b.md`, **when** validation or `check-primitives` runs, **then** validation fails even if `.agent-factory/primitives.yaml` is absent. The message contains `0002` and both filenames. Exit code is `1`.
7. **Given** `docs/decisions/README.md` and `docs/decisions/0001-only.md` (one four-digit prefix), **when** the prefix scan runs, **then** `README.md` is ignored and validation does not fail for prefixes. Names that are not exactly `^(\d{4})-.+\.md$` (including `001-a.md` and `00001-a.md`) are ignored.
8. **Given** a referenced ADR whose YAML frontmatter `status` is `superseded`, **when** the context block is rendered, **then** none of its bullets appear. **Given** `status: active`, **then** only bullet lines under exact headings `## Decision`, `## Constraints`, and `## Do Not` appear. **Given** a missing frontmatter, a non-mapping frontmatter, or any other `status` string (including `draft`), **then** validation raises. **Given** the same active ADR saved with `\r\n` line endings, **then** `splitlines()` parsing still accepts `status: active`.
9. **Given** a rendered block longer than 4000 characters, **when** `render_primitives_context` returns, **then** `len(block) <= 4000` and the block ends with `...[primitives context truncated]...`. **Given** a block that already fits, **then** that marker is absent.
10. **Given** a planner or revise call with a valid catalog, **when** prompts are built, **then** the user prompt contains every domain `id` and each linked active constraint once, and the system prompt is unchanged aside from the existing archetype-skill concatenation. `deploy_mode: local` text, when present, remains in the planner user prompt.
11. **Given** `build_coder_prompt(..., task=task, target_dir=...)` where `task.owned_paths` overlaps a domain, **when** the prompt is built, **then** that domain and its linked active ADR bullets are present and a non-overlapping domain id is absent. **Given** `task is None` or `owned_paths == []`, **then** every domain id is present. **Given** non-empty `owned_paths` that overlap no domain, **then** the prompt has no primitives heading. The assigned-task file-ownership paragraph, when `task` is set, remains in the prompt.
12. **Given** `build_review_prompts(..., target_dir=..., changed_files=["src/lib/status.ts"])` and a domain whose glob is `src/lib/status.ts`, **when** prompts are built, **then** the user prompt contains that domain and not an unmatched domain. **Given** `changed_files=[]` or no match, **then** the user prompt has no primitives heading and no "no matching domain" line. **Given** `target_dir is None` (existing callers), **then** the user prompt is unchanged.
13. **Given** `run_pr_review` with a mocked `GitHubClient.get_pr_diff` returning a one-file diff and a mocked LLM generate that records `user_prompt`, **when** the changed path matches a fixture domain and the catalog is valid, **then** generate is called once, `user_prompt` contains the active constraint, and `verdict` parsing is unchanged. **Given** an empty diff, **then** the result stays `has_diff is False`, `verdict == "PENDING"`, `comment_body == ""`, and primitives validation is not required. **Given** a secret finding from `scan_added_diff_lines`, **then** the LLM is not called, the deterministic `[P0]` secret-leak block is posted, `needs_fix` is `False`, and `validate_primitives` is not called, including when `.agent-factory/primitives.yaml` is invalid or `docs/decisions/` has a duplicate prefix. **Given** a non-secret diff and a broken catalog, **then** `PrimitivesValidationError` propagates before `build_review_prompts` and the LLM.
14. **Given** a valid catalog and `run_trigger_coder(..., dry_run=True)` on a multi-task plan (the early return before `build_coder_prompt`), **when** the catalog is replaced with duplicate ADR prefixes, **then** `PrimitivesValidationError` is raised and no coder client is called. **Given** a missing primitives file, **then** dry-run behavior is otherwise unchanged.
15. **Given** invalid YAML, a non-mapping root other than an empty document, duplicate domain `id`s, an empty `paths` list, a blank `paths` entry, a `paths` entry that starts with `~` or is absolute or contains `..`, or an unknown extra field, **when** validation runs, **then** it raises `PrimitivesValidationError`. An empty file, `null`, `{}`, and `domains: []` are valid empty catalogs. `check-primitives` exits `1` only for real validation errors.
16. **Given** this repository root (`Path(__file__).resolve().parents[2]` from `engine/tests/test_primitives.py`), **when** `validate_primitives` and `main(["check-primitives", "--target-dir", <root>])` run, **then** both succeed, the full-map render contains all seven domain ids and all three ADR filenames, `3200 <= len(render) <= 3500` (the Step 8 text is 3454 characters under the Step 1 assembly rules), `len(render) <= 4000`, and the truncation marker is absent.
17. `cd engine && uv run ruff check . && uv run pytest -v` passes with zero errors and without network access. `git diff --name-only` against `main` for the implementation change does not include `.github/workflows/**`, `src/db/schema.ts`, `src/proxy.ts`, or root `.agent-factory.yml`.

## 4. Proposed Implementation Steps

Protected paths that must not be modified: `.github/workflows/**`, `src/db/schema.ts`, `src/proxy.ts`, and root `.agent-factory.yml`. Do not add columns, do not change `PUBLIC_EXACT_PATHS`, and do not add a `workflow_call` input.

### Preserved Invariants
- Existing CLI commands, their flags, and success exit `0` stay as they are. `build_parser` still uses `dest="command"` and `required=True`. `check-primitives` is additive. It accepts `_add_common_args` (`--target-dir`, `--factory-dir`) and ignores `--factory-dir`. It does not take `--requirement-id` or `--gh-run-id`.
- Public signatures that must keep working, with any new parameters optional and last:
  - `build_planner_prompts(requirement, config, factory_dir, target_dir=None)` — already has `target_dir`. Do not reorder.
  - `build_revise_prompts(current_plan, feedback, revised_at, config, factory_dir, target_dir=None)`.
  - `build_coder_prompt(plan_id, plan_path, merge_commit_sha, base_branch, config, factory_dir, task=None, coder_provider="cursor", target_dir=None)`.
  - `build_review_prompts(diff_text, plan_context, config, factory_dir, target_dir=None, changed_files=None)`.
- Keep these exports and behaviors intact: `run_plan`, `run_revise`, `run_trigger_coder`, `run_pr_review`, `extract_changed_files_from_diff`, `_glob_to_regex`, `find_protected_path_violations`, `extract_plan_reference`, `strip_lockfile_diffs`, `truncate_diff` (`MAX_DIFF_CHARS = 100_000`), `extract_review_metrics`, `format_review_comment`, `ReviewMetrics`, `PRReviewResult`, `PlanTask.owned_paths`, `sanitize_slug`, `resolve_plan_path`, `count_open_questions`, `_scrub_secrets`.
- Empty-diff review still returns `has_diff=False`, `verdict="PENDING"`, empty `comment_body`, and no LLM call, and it returns before primitives validation.
- Secret findings still skip `validate_primitives`, `build_review_prompts`, and the LLM. The deterministic `[P0]` secret-leak comment is posted and `needs_fix` stays `False` even when the catalog is broken. Protected-path `needs_fix = False`, truncation downgrade, and review callback status mapping stay as they are on targets without a broken catalog.
- `run_plan` / `run_revise` branch names (`plan/<plan_id>`), `CallbackPayload` field names, and `dry_run` short-circuits stay as they are. This change does not write `requirements.status`.
- Factory-dir remains read-only. Primitives code never writes files. Stage modules still mutate only `target_dir` on their existing paths.

### Negative / Out-of-Order Cases
- Missing primitives file and missing `docs/decisions/`: empty context, exit `0`, no warning.
- Missing primitives file and a clean `docs/decisions/`: exit `0`.
- Missing primitives file and duplicate `0002-` files: `PrimitivesValidationError`, CLI exit `1`.
- Invalid YAML, duplicate domain id, extra YAML field, empty `paths`, a blank path, a `~` path, an absolute path, or a `..` segment: validation error, no LLM call.
- ADR path `../x.md`, `/tmp/x.md`, `docs/decisions/../../x.md`, or a symlink resolving outside the root: validation error, no read outside `target_dir`.
- Referenced ADR missing, or `status` not exactly `active` or `superseded`: validation error.
- `status: superseded`: file must exist and parse; its bullets are omitted. The domain's own `invariants` still render when that domain is included.
- Unreferenced `docs/decisions/*.md` files are prefix-scanned only. They are not parsed for frontmatter unless a domain lists them.
- `changed_files` that match nothing, or non-empty `owned_paths` that overlap nothing: return `""` (omit the heading). Do not raise. Do not add a "no matching domain" line.
- Re-running `check-primitives` is a pure read. The rendered block contains no timestamp, so the same tree produces the same string.
- `target_dir is None` on any builder: skip loading (do not raise), even if the process cwd contains a broken catalog.
- A catalog error during `run_pr_review` on a non-secret diff propagates. It is not turned into a review comment, a `PENDING` verdict, or an HTTP response. There is no HTTP surface in this change.
- A secret finding during `run_pr_review` returns the deterministic `[P0]` block and does not call `validate_primitives`, even if the catalog is broken or a prefix is duplicated.
- `main` for `check-primitives` returns `1` on `PrimitivesValidationError`. Argparse usage errors stay exit `2`. Do not print ADR bodies or YAML source beyond a 300-character error summary.

### Traceability

| Deliverable / constraint | Implementation step | Unit test |
|---|---|---|
| 1. Pydantic schema and missing-file no-op | Steps 1–2 | AC 1, 2, 15 |
| 2. Traversal, missing ADR, duplicate prefix, `check-primitives` | Steps 1–2, 3 | AC 3–8, 15 |
| 3. `<= 4000` block in planner, revise, coder, review | Steps 1, 4–7 | AC 9–13 |
| 4. Self-dogfood YAML + three ADRs, full-map length 3454 | Step 8 | AC 16 |
| 5. Offline `test_primitives.py` | Step 9 | AC 1–17 |
| No workflow, schema, proxy, or `.agent-factory.yml` edits | Steps 1–9 | AC 17 |
| No extra LLM call and no DB migration | Steps 4–7 | AC 13, 14 |
| Secret leak posted before catalog validation | Steps 3, 7 | AC 13 |

### Step 1 — Add `engine/factory_engine/primitives.py`

Create this module. Do not re-export it from `engine/factory_engine/__init__.py` (that module only defines `__version__ = "0.1.0"`).

Public names:

- `PRIMITIVES_REL = ".agent-factory/primitives.yaml"`
- `DECISIONS_DIR = "docs/decisions"`
- `MAX_PRIMITIVES_CONTEXT_CHARS = 4000`
- `TRUNCATION_MARKER = "...[primitives context truncated]..."`
- `ADR_NAME_RE = re.compile(r"^(\d{4})-.+\.md$")`
- `class PrimitivesValidationError(ValueError)`
- `class DomainPrimitive(BaseModel)` with `model_config = ConfigDict(extra="forbid")`
  - `id: str` matching `^[a-z0-9]+(?:-[a-z0-9]+)*$`, unique across `domains`
  - `name: str` (non-empty after strip)
  - `description: str` (non-empty after strip)
  - `paths: list[str]` with at least one entry. After strip, every entry is non-blank, does not start with `~`, is not absolute, and contains no `..` segment. Reject these before any filesystem read.
  - `invariants: list[str] = []`
  - `adrs: list[str] = []` repo-relative `.md` paths
- `class PrimitivesCatalog(BaseModel)` with `extra="forbid"` and `domains: list[DomainPrimitive] = []`
- `validate_primitives(target_dir: Path) -> PrimitivesCatalog | None`
- `render_primitives_context(target_dir: Path, *, match_paths: list[str] | None = None, match_mode: Literal["all", "files", "owned"] = "all") -> str`
- `compile_glob(pattern: str) -> re.Pattern[str]`

`validate_primitives` behavior:

1. Resolve `target_dir`. If `PRIMITIVES_REL` is not a file, catalog is `None`. Still run the prefix scan below.
2. If the file exists, `yaml.safe_load` it. `None`, `{}`, and `domains: []` become an empty `PrimitivesCatalog`. A non-dict root, a `yaml.YAMLError`, or a Pydantic validation error becomes `PrimitivesValidationError` whose message includes `.agent-factory/primitives.yaml` and at most 300 characters of the parser message.
3. For every `adrs` entry, reject absolute paths, `~`, and any `..` segment before I/O. `resolve()` the candidate and require `is_relative_to(target_root)` and `is_file()`. On failure, raise without reading a file outside the root.
4. Parse referenced ADR frontmatter from the 65,536-character UTF-8 read (`errors="replace"`). Split the text with `splitlines()` so both `\n` and `\r\n` files work. Strip a leading UTF-8 BOM if present. The frontmatter is a leading block whose first line is exactly `---` and that closes on a later line that is exactly `---`. `yaml.safe_load` the interior. `status` must be exactly `active` or `superseded`. A missing block, a non-mapping body, or any other status raises `PrimitivesValidationError`.
5. Independently of the YAML file, if `docs/decisions` is a directory, list only immediate `*.md` children (not recursive). Group names matching `ADR_NAME_RE` by the four-digit prefix. Two or more files with the same prefix raise, listing the sorted filenames. Other filenames are ignored.

`compile_glob` must match `pr_review._glob_to_regex` for the same pattern string: normalize backslashes, strip a leading `./`, anchor `^` and `$`, `**` followed by `/` becomes `(?:.*/)?`, a bare `**` becomes `.*`, a single `*` becomes `[^/]*`, `?` becomes `[^/]`, and every other character is `re.escape`'d. Do not edit `_glob_to_regex`. Add a test that both functions match the same boolean for `engine/**/*.py`, `src/lib/**`, `src/lib/status.ts`, and `*` against `engine/factory_engine/stages/planner.py`, `src/lib/status.ts`, and `src/proxy.ts`.

Match modes for `render_primitives_context`:

- `"all"`: every domain, sorted by `id`. Ignore `match_paths`.
- `"files"`: keep a domain when any candidate path matches any of its globs via `compile_glob`. Candidates are the strings in `match_paths` (review uses `extract_changed_files_from_diff`, which already returns both `a/` and `b/` paths). This is the PR review mode. An empty candidate list selects nothing.
- `"owned"`: normalize each owned path by replacing backslashes, stripping `./` and trailing `/`. A domain matches when any owned path matches a glob with `compile_glob`, **or** the owned path and the glob's static prefix share a directory relationship. The static prefix is the glob text before the first `*` or `?`, with trailing `/` removed. An empty static prefix (the glob starts with a wildcard) overlaps every owned path. Otherwise one path is equal to the other or is a `parent + "/"` prefix of the other. This is the coder mode. Non-empty `owned_paths` that overlap nothing select nothing.

Rendering rules:

- Return `""` when the catalog is `None`, `domains` is empty, or the selected domain list is empty.
- Otherwise start with the exact heading `### Repository Primitives and ADR Constraints`.
- Domains in ascending `id` order. For each:

```text
#### {id} — {name}
{description}
Paths: `{glob1}`, `{glob2}`
Invariants:
- {invariant}
```

  The `—` in the domain heading is U+2014. Omit the `Invariants:` block when there are no non-blank invariants. Collapse newlines inside `name`, `description`, invariants, and bullets to single spaces.
- After the domains, one shared section `### Active ADR constraints`. Include each linked ADR path at most once, sorted by repo-relative path, and only if at least one **included** domain lists it and its status is `active`. Skip `superseded` ADRs. Under each path, emit only bullet lines (`- ` or `* `) that sit under a heading whose text is exactly `Decision`, `Constraints`, or `Do Not` (ATX level 2: `## Decision`, `## Constraints`, `## Do Not`). Stop a section at the next ATX heading. Do not emit the heading line itself. Normalize `* ` bullets to `- `.
- Assembly, which the Step 8 self-check length depends on:
  - Join the lines of one domain block with `\n`. Separate domain blocks with one blank line (`\n\n`).
  - After the last domain block, one blank line, the line `### Active ADR constraints`, one blank line, then ADR blocks separated by one blank line.
  - Each ADR block is the repo-relative path, `\n`, then its bullet lines joined by `\n`.
  - The returned string ends with a single `\n` after the last bullet and does not end with an extra blank line.
- If `len(text) > 4000`, keep a prefix such that `prefix + TRUNCATION_MARKER` is `<= 4000`. Prefer the last newline that sits in the second half of the prefix; otherwise cut characters. The marker is the suffix. Never return a string longer than 4000.

### Step 2 — CLI `check-primitives`

In `build_parser`, add a subparser named `check-primitives` with help text `Validate optional primitives.yaml and ADR numbering.` Call `_add_common_args` only.

In `main`, before the `plan` branch, handle `args.command == "check-primitives"`:

- Call `validate_primitives(target_dir)`.
- On success, print `[factory-engine] check-primitives ok` and return `0`. This includes a missing file (`None`) and an empty catalog.
- On `PrimitivesValidationError`, print `[factory-engine] check-primitives failed: {message}` to stderr and return `1`.
- Do not construct `GitHubClient`, `LLMClient`, or any stage runner.

### Step 3 — Fail closed on the stage entrypoints

Call `validate_primitives(target_path)` and let it raise:

- `run_plan`: immediately after `target_path` / `factory_path` are resolved and before `build_planner_prompts`. `build_planner_prompts` also renders through the same loader, so a broken catalog cannot reach `LLMClient`.
- `run_revise`: immediately after `target_path` is resolved and before `build_revise_prompts`. Pass `target_dir=target_path` into `build_revise_prompts`.
- `run_trigger_coder`: immediately after `load_config(target_path)` and **before** `resolve_approved_plan`, so the multi-task `dry_run=True` early return cannot skip a broken catalog and no callback is sent for a catalog error.
- `run_pr_review`: after the empty-diff return, run the existing secret-finding check first. When `secret_findings` is non-empty, post the deterministic `[P0]` secret-leak block, set `needs_fix = False`, and do **not** call `validate_primitives`. Otherwise, at the top of the non-secret `else` branch, call `validate_primitives(target_path)` before `build_review_prompts` and any LLM call. A broken catalog on a non-secret diff fails the process. A missing file does not change the secret short-circuit or the LLM path.

Do not catch `PrimitivesValidationError` inside these stages.

### Step 4 — Planner prompt (`engine/factory_engine/stages/planner.py`)

Inside `build_planner_prompts`, when `target_dir is not None`, call `render_primitives_context(target_dir, match_mode="all")`. If the result is non-empty, append it to `user_prompt` after the repository-context block and **before** the `deploy_mode == "local"` block. If the result is empty, do not append a heading or an extra newline, so `engine/tests/test_planner_repo_context.py` and `engine/tests/test_deploy_mode_prompts.py` stay green. Leave `_DEFAULT_PLANNER_SYSTEM_PROMPT` and the archetype-skill concatenation unchanged.

`run_plan` already passes `target_dir=target_path` into `build_planner_prompts`. Keep that call.

### Step 5 — Revise prompt (`engine/factory_engine/stages/planner_revise.py`)

Add the optional `target_dir` parameter. When it is not `None`, render with `match_mode="all"` and, if non-empty, append the block after the existing user-prompt feedback section. `run_revise` must pass `target_dir=target_path`. Do not change `extract_revise_feedback`, `extract_slug_from_plan_id`, or `build_cursor_revise_prompt`. The cursor revise prompt already embeds `user_prompt`, so the block reaches that path without a second copy.

### Step 6 — Coder prompt (`engine/factory_engine/stages/trigger_coder.py`)

Add optional `target_dir` to `build_coder_prompt`. When it is not `None`:

- If `task is not None` and `task.owned_paths` is non-empty, render with `match_mode="owned"` and `match_paths=list(task.owned_paths)`.
- Otherwise render with `match_mode="all"`.

If the block is non-empty, insert it in `parts` immediately before the `### deploy_mode: local` part when that part is added, otherwise immediately before the `### Assigned Task:` part, otherwise at the end. An empty block leaves `parts` unchanged, so existing `build_coder_prompt` tests that omit `target_dir` stay byte-identical. Non-empty `owned_paths` that match nothing also leave `parts` unchanged.

Pass `target_dir=target_path` at all four `build_coder_prompt` call sites in `run_trigger_coder` (cursor and gemini task prompts, and cursor and gemini single-plan prompts). Do not change `CoderProviderName`, workflow rule text, protected-path joining, or `_load_plan_manifest_if_multi_task` (it still returns `None` when the manifest has fewer than 2 tasks).

### Step 7 — Review prompt (`engine/factory_engine/stages/pr_review.py`)

Add optional `target_dir` and `changed_files` to `build_review_prompts`. When `target_dir is not None`, render with `match_mode="files"` and `match_paths=list(changed_files or [])`. When the block is non-empty, place it between `plan_context` and the existing `---` / `### Pull Request Diff` section. When `target_dir is None` or the block is empty, keep the current user-prompt expression so `test_strip_lockfile_diffs_and_build_prompts` stays green. Do not add a "no matching domain" line.

In the non-secret branch of `run_pr_review`, call `validate_primitives(target_path)` first, then pass:

- `target_dir=target_path`
- `changed_files=extract_changed_files_from_diff(diff_text)`

Do not call `validate_primitives` or the renderer on the secret-finding branch. Do not change `MAX_DIFF_CHARS`, `strip_lockfile_diffs`, or `truncate_diff`.

### Step 8 — Dogfood catalog and ADRs

Create `.agent-factory/primitives.yaml` with exactly these domains (ids are fixed). Keep descriptions, invariants, and ADR bullets to the sentences below. Under the Step 1 assembly rules the full-map render is 3454 characters, inside 3200–3500, with no truncation marker.

```yaml
domains:
  - id: control-plane-webhooks
    name: Control-plane webhooks
    description: Webhook signatures and public routes.
    paths:
      - src/app/api/webhooks/**
      - src/app/api/callbacks/**
      - src/lib/webhook.ts
      - src/lib/github-webhook-route-deps.ts
      - src/lib/crypto.ts
      - src/proxy.ts
    invariants:
      - Timing-safe HMAC-SHA256 on the raw body before JSON parse or database writes.
      - Do not add requirement, project, or dispatch routes to PUBLIC_EXACT_PATHS.
    adrs:
      - docs/decisions/0001-zero-dollar-free-tier-first.md
      - docs/decisions/0002-protected-paths-boundary.md

  - id: state-machine
    name: Requirement state machine
    description: Monotonic status transitions.
    paths:
      - src/lib/status.ts
    invariants:
      - Write requirements.status only through nextRequirementStatus or transitionRequirementStatus.
      - BACKLOG ignores FAILED. DEPLOYED and READY_FOR_LOCAL are terminal with no stage.
    adrs:
      - docs/decisions/0003-monotonic-state-machine.md
      - docs/decisions/0002-protected-paths-boundary.md

  - id: backlog-queue
    name: Backlog queue
    description: Backlog API, priority, trigger, and UI.
    paths:
      - src/app/api/backlog/**
      - src/app/backlog/**
      - src/lib/backlog-priority.ts
      - src/lib/backlog-trigger.ts
      - src/components/BacklogClient.tsx
    invariants:
      - Do not mark BACKLOG as FAILED from an out-of-order workflow event.
    adrs:
      - docs/decisions/0003-monotonic-state-machine.md

  - id: bootstrap-templates
    name: Bootstrap templates
    description: Repo bootstrap and GitHub file seeding.
    paths:
      - src/lib/bootstrap-templates.ts
      - src/lib/bootstrap-repo.ts
      - src/lib/bootstrap-github.ts
      - src/app/api/projects/**
    invariants:
      - No target stack in engine defaults; settings stay in that repo's .agent-factory.yml.
    adrs:
      - docs/decisions/0001-zero-dollar-free-tier-first.md
      - docs/decisions/0002-protected-paths-boundary.md

  - id: engine-stage-routing
    name: Engine stage routing
    description: Planner, revise, coder, and review.
    paths:
      - engine/factory_engine/cli.py
      - engine/factory_engine/stage_routing.py
      - engine/factory_engine/stages/**
    invariants:
      - Writes stay under target_dir. factory_dir is read-only.
      - New stages ship with offline tests and no live network.
    adrs:
      - docs/decisions/0001-zero-dollar-free-tier-first.md
      - docs/decisions/0002-protected-paths-boundary.md

  - id: engine-coder-router
    name: Engine coder router
    description: Coder routing, git, and CLI timeouts.
    paths:
      - engine/factory_engine/coders/**
    invariants:
      - Keep coder subprocess timeouts explicit. Do not edit protected paths.
    adrs:
      - docs/decisions/0001-zero-dollar-free-tier-first.md
      - docs/decisions/0002-protected-paths-boundary.md

  - id: engine-pr-review
    name: Engine PR review
    description: Diff review, protected paths, and secrets.
    paths:
      - engine/factory_engine/stages/pr_review.py
      - engine/factory_engine/security/**
    invariants:
      - Do not treat a truncated diff or a skipped secret scan as APPROVED.
      - Use immutable defaults and the trusted base ref, including a/ and b/ renames.
    adrs:
      - docs/decisions/0001-zero-dollar-free-tier-first.md
      - docs/decisions/0002-protected-paths-boundary.md
```

Create these three files with `status: active` and only the bullets below. Do not add a fourth ADR. The four protected-path lines in `0002` are one bullet. The `0003` status and casing rules are shortened so the full map stays inside the band.

`docs/decisions/0001-zero-dollar-free-tier-first.md`

~~~markdown
---
status: active
---

# 0001 — Zero-dollar free-tier first

## Decision

- Keep hosting, CI, and model calls on the free tier.

## Constraints

- No paid SaaS, long-running server, or unbounded LLM or API loop.
- Engine tests stay offline with mocked HTTP and subprocess calls.
- Bound every primitives prompt block at 4000 characters.

## Do Not

- Do not log API keys, webhook secrets, or deploy hook URLs, or set a secret on NEXT_PUBLIC_*.
~~~

`docs/decisions/0002-protected-paths-boundary.md`

~~~markdown
---
status: active
---

# 0002 — Protected paths boundary

## Decision

- Autonomous PRs do not edit factory control boundaries.

## Constraints

- Do not edit `.github/workflows/**`, `src/db/schema.ts`, `src/proxy.ts`, or the root `.agent-factory.yml`.

## Do Not

- Do not trust a PR-edited config alone. Use the trusted base ref plus immutable workflow and `.agent-factory.yml` baselines, including a/ and b/ paths.
~~~

`docs/decisions/0003-monotonic-state-machine.md`

~~~markdown
---
status: active
---

# 0003 — Monotonic state machine

## Decision

- Status moves only through the shared state machine.

## Constraints

- Use nextRequirementStatus, or transitionRequirementStatus when a stage is supplied.
- On FAILED, leave BACKLOG. With no stage, leave DEPLOYED and READY_FOR_LOCAL.

## Do Not

- No status-policy migration. Uppercase smokeTestStatus: PENDING, PASSED, FAILED, SKIPPED. Lowercase deployStatus: deploying, live, failed.
~~~

`src/lib/status.ts` already exports `nextRequirementStatus`, `transitionRequirementStatus`, `REQUIREMENT_STATUSES` (including `BACKLOG`, `DEPLOYED`, `READY_FOR_LOCAL`), and the `BACKLOG` + `FAILED` guard. The ADR text cites those symbols. It does not add a column. `smokeTestStatus` / `deployStatus` casing is the contract in `AGENTS.md`; this change does not alter `src/db/schema.ts`.

### Step 9 — Tests in `engine/tests/test_primitives.py`

New file only. Use `tmp_path`. No `respx` network mocks are required for the pure helpers. The `run_pr_review` wiring test may use `unittest.mock.MagicMock` the same way `engine/tests/test_pr_review.py` does, and must not call a live model.

Cover at least:

- Schema accept and reject (duplicate id, extra field, empty paths, blank path, `~` path, absolute path, `..` segment, bad id).
- Missing file returns `None` and `render_primitives_context` returns `""`.
- File glob hit and miss, including both sides of a `diff --git` rename via `extract_changed_files_from_diff`.
- Owned-path overlap (`engine/factory_engine/stages` overlaps `engine/factory_engine/stages/**`; `src/components` does not overlap `src/lib/status.ts`). Non-empty `owned_paths` that overlap nothing return `""`.
- `superseded` bullets excluded; `active` Decision / Constraints / Do Not bullets included; a `## Context` bullet excluded.
- Active ADR frontmatter round-trips when the file uses `\r\n` (`splitlines()`).
- Hard cap: a long description produces `len <= 4000` and a trailing truncation marker; a short catalog does not.
- Broken ADR ref, `../` traversal, absolute path, duplicate `0002-` prefix with and without the YAML file.
- `compile_glob` agrees with `_glob_to_regex` on the patterns in Step 1.
- `build_planner_prompts`, `build_revise_prompts`, and `build_coder_prompt` include the heading when `target_dir` has a fixture catalog, and omit it when the file is absent. Coder filters on `owned_paths` and uses the full map when `task is None` or `owned_paths == []`.
- `build_review_prompts` filters on `changed_files` and omits the heading when nothing matches. A `run_pr_review` test with a mocked diff and a recording LLM sees the matched invariant in `user_prompt` exactly once.
- A `run_pr_review` test with secret findings and an invalid `primitives.yaml` posts the `[P0]` block, sets `needs_fix` false, does not call the LLM, and does not raise `PrimitivesValidationError`.
- `main(["check-primitives", "--target-dir", ...])` returns `0` for a missing file and for this repo root, and `1` for a duplicate prefix.
- Self-check: `validate_primitives(repo_root)` succeeds; full-map render contains `control-plane-webhooks`, `state-machine`, `backlog-queue`, `bootstrap-templates`, `engine-stage-routing`, `engine-coder-router`, `engine-pr-review`, and the three ADR filenames; `3200 <= len(render) <= 3500`; truncation marker absent.

## 5. Verification, Risks & Rollback

- **Verification:** From the repo root, run `cd engine && uv run ruff check . && uv run pytest -v`. Do not run `npm run lint`, `npx tsc --noEmit`, or `npm run build` unless a file under `src/` or `package.json` was touched. This plan forbids those edits. Do not add a workflow step. The pytest self-check is the gate for this repo's catalog, including `3200 <= len(full-map render) <= 3500`.
- **Risks & Mitigations:**
  - **Authorization:** No route, session, or `PUBLIC_EXACT_PATHS` change. `check-primitives` reads the local target checkout only. It does not take a token.
  - **Prompt injection:** ADR and invariant text is repository-authored data inserted into prompts. Mitigation: fixed heading, bullet extraction only, 4000-character hard cap, no second LLM pass, and no shell evaluation of that text. A malicious target catalog can still bias its own planner. That is the target's own policy file, not a cross-repo write. `factory_dir` is not the catalog source.
  - **Path traversal:** Mitigation: reject absolute paths, `~`, and `..` on both `paths` globs and `adrs` entries before `open`, then require `Path.resolve().is_relative_to(target_root)` and `is_file()` for ADR files.
  - **Schema / migration:** No Drizzle change and no Neon write. Status strings in the ADR are documentation of `src/lib/status.ts` and the `AGENTS.md` casing contract.
  - **Backward compatibility:** Missing catalog stays a no-op with zero warnings. Optional builder arguments default to `None`. Existing stage tests that use `tmp_path` without the new file keep their prompt text. A target that already has duplicate `docs/decisions/NNNN-` files will start failing `plan`, `revise`, `trigger-coder`, and non-secret `review`. That fail-closed behavior is the resolved human decision. A review that finds a secret still posts the deterministic `[P0]` comment before that validation.
  - **Timeouts:** No HTTP client. Each ADR read is capped at 65,536 characters so a huge file cannot expand the prompt past the 4000-character render cap.
  - **Fail-closed partial state:** Superseded ADRs are omitted rather than treated as active. Unknown `status` fails validation instead of being injected. An empty match omits the block rather than inventing constraints. A secret leak is reported even when the catalog is broken.
- **Rollback:** Revert the implementation commit. There is no migration, no workflow-contract change, and no new env var. Removing `.agent-factory/primitives.yaml` returns this repo's stages to the empty-context path. Downstream repos that never added the file are unaffected even before rollback.

```json plan-manifest
{
  "plan_id": "20261209-033043-os-05-repo-primitives-classification",
  "slug": "os-05-repo-primitives-classification",
  "requirement": "Add optional .agent-factory/primitives.yaml domain classification, deterministic ADR reference and NNNN- prefix checks, and a hard <= 4000 character prompt block wired into Planner, Coder, and PR Review, plus self-dogfooding primitives and three veto-list ADRs for ankul01/agent-factory. No database migration, no workflow edits, and no extra LLM calls.",
  "tasks": [
    {
      "id": "task-repo-primitives",
      "title": "Primitives catalog, ADR checks, and bounded prompt injection",
      "type": "engine",
      "description": "Add engine/factory_engine/primitives.py and factory-engine check-primitives. Fail closed on invalid catalogs and duplicate ADR prefixes. Inject a deterministic <= 4000 character domain and active-ADR block into planner, revise, coder, and PR review prompts. In run_pr_review, post secret findings before validate_primitives. Add this repo's .agent-factory/primitives.yaml and three docs/decisions ADRs sized so the full-map render is 3200-3500 characters, with offline tests. Do not modify workflows, schema, proxy, or root .agent-factory.yml.",
      "depends_on": [],
      "owned_paths": [
        "engine/factory_engine/primitives.py",
        "engine/factory_engine/cli.py",
        "engine/factory_engine/stages/planner.py",
        "engine/factory_engine/stages/planner_revise.py",
        "engine/factory_engine/stages/trigger_coder.py",
        "engine/factory_engine/stages/pr_review.py",
        "engine/tests/test_primitives.py",
        ".agent-factory/primitives.yaml",
        "docs/decisions/0001-zero-dollar-free-tier-first.md",
        "docs/decisions/0002-protected-paths-boundary.md",
        "docs/decisions/0003-monotonic-state-machine.md"
      ],
      "skills": [
        "fullstack-next"
      ],
      "acceptance_criteria": [
        "A missing .agent-factory/primitives.yaml yields an empty prompt block, no warning, and check-primitives exit 0",
        "Path traversal, blank or absolute globs, missing ADR refs, invalid YAML, unknown ADR status, and duplicate NNNN- prefixes fail validation with check-primitives exit 1 and no LLM call",
        "Superseded ADRs are omitted, active Decision, Constraints, and Do Not bullets are included, and the rendered block is always <= 4000 characters with an explicit truncation marker only when cut",
        "Planner and revise receive the full domain map; coder filters on non-empty owned_paths and otherwise receives the full map; PR review injects only domains whose globs match changed files and omits the section when nothing matches",
        "This repo's primitives.yaml and docs/decisions validate, and the full-map render names all seven domain ids and three ADRs, is 3200-3500 characters, and has no truncation marker",
        "A secret finding in run_pr_review posts the deterministic P0 block and sets needs_fix false without calling validate_primitives or the LLM, even when the catalog is invalid",
        "cd engine && uv run ruff check . && uv run pytest -v passes offline with zero errors"
      ]
    }
  ]
}
```
