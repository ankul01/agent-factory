---
plan_id: 20261209-060151-os-09-plan-document-review-workflow
status: draft
created_at: 2026-12-09T06:01:51Z
---

# Draft Plan: 20261209-060151-os-09-plan-document-review-workflow

> **Human Review Required:** Merging this Pull Request to the default branch marks this exact file and commit SHA as approved for implementation.

Slug: `os-09-plan-document-review-workflow` · Single Wave-1 task (`depends_on: []`)

Add one plan-document review stage. It comments on plan pull requests and leaves merge, approval, fix, and revise to a human. Code-PR review stays on the existing `pr-review.yml` path.

Implement the recommended defaults in the clarifying questions. A later `/revise` that changes a default overrides only that decision.

## 1. Clarifying Questions and Assumptions

### Clarifying Questions
- Which event should start plan review? `github-actions[bot]` opens the plan PR and pushes the seed commit with `GITHUB_TOKEN` (`reusable-planner.yml` sets `GH_TOKEN: ${{ github.token }}`), and GitHub does not start `pull_request` workflows from that token. The seed file is the stub `_Generating plan via Cursor Cloud Agent..._`. The Cursor cloud agent later pushes the real plan with a different credential, which does emit `pull_request` `synchronize`. A fully in-process HTTP plan never gets that second push. *(Recommended default: three entry points, one engine gate. (1) `plan-review.yml` on `pull_request` `opened`, `synchronize`, `reopened`, and `ready_for_review` when the head ref starts with `plan/` and the head repo is this repository. (2) A second job on `planner.yml` that `workflow_call`s `reusable-plan-review.yml` only when the plan step sets `plan_review_ready=true` (non-stub file written in that job). (3) `issue_comment` `/review-plan` as a manual re-run, with the same actor checks as `/revise`: pull request comment, `sender.type != Bot`, `actor == repository_owner`, body prefix `/review-plan`. Do not make `/review-plan` the only trigger.)*
- When the plan file is still the seed stub, should the job post a comment? *(Recommended default: exit 0, log one line, do not call the LLM, and do not post a comment. A green check with no plan-review comment is not an approval. This workflow must not be a required status check.)*
- Should `CHANGES_REQUESTED` or `PENDING` fail the workflow? *(Recommended default: after a comment is posted, or after a deliberate skip, exit 0. Do not submit a GitHub review, do not request changes, do not approve, and do not merge. Exit 1 only when the job cannot complete its own work, such as checkout failure or a GitHub comment API error.)*
- How should missing paths and protected paths be judged, and what if the plan PR also changes files outside the plan directory? *(Recommended default: a path the plan marks as new is not a missing-path finding. A path the plan describes as an edit that is absent on the trusted base ref is `[P1]`. Any proposed create or edit of `.github/workflows/**`, `src/db/schema.ts`, `src/proxy.ts`, or root `.agent-factory.yml` is `[P0]`. If the diff also touches a file outside `plan_dir`, add `[P0]` and still do not run code review, auto-fix, or auto-revise.)*

### Assumptions
- Add a new CLI command `review-plan`. Leave the `review` command, `run_pr_review`, and both `pr-review.yml` and `reusable-pr-review.yml` behavior unchanged. `pr-review.yml` already skips `plan/*` heads with `!startsWith(github.head_ref, 'plan/')`.
- LLM calls go through the existing `run_configured_llm_stage(..., stage="review")` path, then the existing `LLMClient.generate(profile="reviewer")` fallback when no `stages.review` route is configured. That is the same routing `run_pr_review` uses. Timeouts, fatal HTTP codes (`400`, `401`, `403`, `404`, `410`), and bounded retries stay inside `LLMClient` and `RouteConfig`.
- Reuse `extract_review_metrics`, `find_protected_path_violations`, `scan_added_diff_lines`, and `format_secret_findings_block`. Do not call `_send_review_callback` or `post_workflow_callback`.
- Post with `GitHubClient.comment_on_pr`. The comment heading is `## Automated Plan Review Summary`. It must not contain the substrings `Automated Code Review` or `AI Code Review`. `parseReviewComment` still treats `[P0]`, `[P1]`, and `Verdict:` as review markers, and `handleIssueCommentWebhook` applies that parser only when a `codingTasks` row exists for the PR number. Plan review must not insert `codingTasks` or `reviewRuns`.
- Stub marker is the exact sentence `_Generating plan via Cursor Cloud Agent..._` written by `run_plan`. Move that literal to one shared constant and use it from both stub sites in `planner.py`.
- `FactoryConfig.plan_dir` default remains `docs/plans`. The workflow `paths` filter is the literal `docs/plans/**`. The engine gate uses `load_config(target_dir).plan_dir`.
- Plan text sent to the model is capped with the existing `MAX_DIFF_CHARS` (`100_000`). A truncated plan cannot be `APPROVED`; downgrade that verdict to `PENDING`.
- Deterministic `[P0]` forces `CHANGES_REQUESTED`. Deterministic `[P1]` is listed and does not by itself override `APPROVED`. `CHANGES_REQUESTED` with zero `[P0]` and zero `[P1]` downgrades to `PENDING`, matching `run_pr_review`. Secret findings skip the LLM and use `CHANGES_REQUESTED`.
- Requirement text for the completeness prompt comes from YAML frontmatter `requirement:` when present (the HTTP planner writes it with `json.dumps` in `assemble_plan_document`), otherwise from the pull request body. Empty text adds `[P1]` and forbids `APPROVED` (verdict stays `PENDING` unless a deterministic `[P0]` forces `CHANGES_REQUESTED`).
- No new Python or npm dependency. `pyyaml` is already an engine dependency. Tests stay offline with `respx`, `monkeypatch`, and `tmp_path`.
- Do not edit `src/proxy.ts`, `src/db/schema.ts`, root `.agent-factory.yml`, `src/lib/webhook.ts`, `src/app/api/callbacks/workflow/route.ts`, or `src/lib/bootstrap-templates.ts`.
- Draft plan PRs are in scope. Do not copy the `pr-review.yml` draft exclusion.
- Job timeout is 15 minutes, matching `reusable-pr-review.yml`. One comment attempt. No retry loop around the GitHub comment API. `GitHubClient` already uses `httpx.Timeout(30)`.

## 2. Scope and Non-Goals

- **In Scope:**
  1. Review only pull requests whose head ref starts with `plan/` and whose diff includes a markdown file under `plan_dir` (default `docs/plans/**`).
  2. Leave code-PR review on `pr-review.yml` / `reusable-pr-review.yml` unchanged, including the existing `plan/*` skip.
  3. Run the plan checklist through `stages.review` routing: completeness against the linked requirement, edit paths that exist on the trusted base ref, protected paths, acceptance criteria and tests, scope creep, and stub or placeholder text.
  4. Post one issue comment per run on the plan PR via `comment_on_pr`.
  5. Add `.github/workflows/plan-review.yml` and `.github/workflows/reusable-plan-review.yml` with `secrets: inherit`, least-privilege permissions, and no auto-fix input.
  6. Skip seed stubs before any LLM call.
  7. Keep `classifyWorkflowStage` from treating `plan-review.yml` as a planner workflow.
  8. State how the protected workflow files are committed without weakening the coder guard.
- **Non-Goals:**
  - No auto-merge, auto-approve, GitHub review submission, auto-fix (`factory-engine fix-pr`), or auto-revise (`factory-engine revise`).
  - No second review pass and no loop that reacts to the review comment.
  - No Drizzle change, no new table or column, no write to `review_runs`, `coding_tasks`, `plan_runs`, or `requirements`.
  - No edit to `PUBLIC_EXACT_PATHS`, webhook signature checks, or `nextRequirementStatus` / `transitionRequirementStatus` rules.
  - No change to bootstrap templates. Already bootstrapped target repos do not gain a plan-review caller in this PR. `reusable-plan-review.yml` is still callable later with `workflow_call`.
  - No new SaaS, no new API key, and no change to coder protected-path enforcement (`git_ops.IMMUTABLE_PROTECTED` stays `.github/workflows/**` and `.agent-factory.yml`).

## 3. Acceptance Criteria

1. **Given** a `pull_request` whose head ref does not start with `plan/`, **when** workflows are evaluated, **then** `plan-review.yml` does not call `reusable-plan-review.yml`, and `pr-review.yml` still calls `reusable-pr-review.yml` with `runtime: node22` unless the PR is draft. **Given** a head ref `plan/<id>` on a non-draft PR, **when** `pr-review.yml` is evaluated, **then** its job `if` is false.
2. **Given** `review-plan` with head ref `feature/ai-abc`, or a `plan/*` head whose diff has no `*.md` under `plan_dir`, **when** the stage runs, **then** it returns skipped, posts no comment, does not call the LLM, and the process exit code is 0.
3. **Given** a non-stub plan markdown under `docs/plans/` on head `plan/<id>`, a mocked `stages.review` route, and requirement text in frontmatter, **when** `review-plan` runs, **then** the LLM request uses `run_configured_llm_stage` with `stage="review"` (or `profile="reviewer"` when `stages.review` is unset) and the user prompt contains the requirement text and the plan body. The code-review system prompt in `run_pr_review` is not used.
4. **Given** a plan that proposes an edit to `src/lib/github.ts` and that file is absent from the trusted base tree, **when** review runs, **then** the comment contains `[P1]` and the path. **Given** the same path described as a new file, **then** there is no missing-path finding for it.
5. **Given** a plan that proposes creating or editing `.github/workflows/planner.yml`, `src/db/schema.ts`, `src/proxy.ts`, or root `.agent-factory.yml`, **when** review runs, **then** the comment contains `[P0]` for each such path and the verdict is `CHANGES_REQUESTED`, including when the model text says `APPROVED`.
6. **Given** a plan missing an Acceptance Criteria heading, **when** review runs, **then** the comment contains `[P0]`. **Given** a plan whose verification section has no test word (`test` or `tests`), **then** the comment contains `[P1]`. **Given** `TBD`, `TODO`, `FIXME`, `placeholder`, or `to be determined` on a line that is not a "do not" / "must not" instruction, **then** the comment contains `[P1]`.
7. **Given** requirement text that does not mention a new service and a plan that adds one, **when** the mocked model returns a scope-creep `[P1]`, **then** that finding remains in the comment. **Given** no requirement text in frontmatter or PR body, **then** the comment contains `[P1]` for the missing requirement and the verdict is not `APPROVED`.
8. **Given** a successful review and `dry_run=False`, **when** the stage finishes, **then** `comment_on_pr` is called once and the stored comment URL is the `html_url` returned by that call. **Given** `dry_run=True`, **then** `comment_on_pr` is not called.
9. **Given** the new workflows, **when** their YAML is inspected, **then** they contain no `factory-engine fix-pr`, no `factory-engine revise`, no `auto_fix` input, no merge step, and no pulls review API (`pulls/.../reviews`). Permissions are `contents: read` and `pull-requests: write` only.
10. **Given** verdict `CHANGES_REQUESTED` or `PENDING` after a comment post, **when** the CLI exits, **then** the exit code is 0 and `GITHUB_OUTPUT` does not contain `needs_fix=true`. **Given** the GitHub comment API returns `401`, `403`, `404`, or `422`, **then** the process exits 1, no requirement status is written, and the log line does not contain the token.
11. **Given** `plan-review.yml`, **when** it is parsed, **then** it uses `ankul01/agent-factory/.github/workflows/reusable-plan-review.yml@main` with `secrets: inherit`, passes `pr_number` as a quoted string input, and binds `github.event.comment.body`, `github.head_ref`, and `inputs.*` only through step `env:` (never inside `run:` as `${{ ... }}`). `reusable-plan-review.yml` checks out the caller repo to `path: target`, sparse-checkouts `ankul01/agent-factory` (`engine`, `skills`, `.agent-factory/prompts`) to `path: factory` at `inputs.factory_ref` default `main`, and runs `uv run --project ../factory/engine factory-engine review-plan` with `working-directory: target`. `cache-dependency-glob` is `factory/engine/pyproject.toml`.
12. **Given** plan markdown that contains `_Generating plan via Cursor Cloud Agent..._`, **when** `review-plan` runs, **then** it skips with no LLM call and no comment, even if other headings are present. **Given** `factory-engine plan` wrote a non-stub file and `GITHUB_OUTPUT` is set, **then** the output file contains `plan_review_ready=true`, `pr_number=<number>`, and `head_ref=plan/<plan_id>`. **Given** the stub seed path, **then** `plan_review_ready=false`.
13. **Given** `git diff` for the implementation PR, **when** protected-path policy is checked, **then** `git_ops.IMMUTABLE_PROTECTED` and `enforce_protected_paths` are unchanged. The two new workflow files and the additive `planner.yml` / `reusable-planner.yml` edits are present because a human operator committed them on the implementation branch. An autonomous coder commit that includes `.github/workflows/**` still raises `CoderError` containing `protected path`.
14. **Given** `classifyWorkflowStage(".github/workflows/plan-review.yml")` and the same for `plan-review.yaml`, `reusable-plan-review.yml`, and `reusable-plan-review.yaml`, **when** called, **then** each returns `ignored`. `planner.yml`, `planner-revise.yml` stay `planner`. `pr-review.yml` and `ci.yml` stay `review`. A failed `plan-review.yml` run whose `head_branch` matches a plan branch must not take the planner failure branch in `handleWorkflowRunWebhook` (that branch requires `workflowStage === "planner"`).
15. **Given** added diff lines that `scan_added_diff_lines` flags, **when** `review-plan` runs, **then** it does not call the LLM, posts `format_secret_findings_block`, sets `CHANGES_REQUESTED`, and does not call `post_workflow_callback`. **Given** an empty diff, **then** the stage skips with no comment.
16. `cd engine && uv run ruff check . && uv run pytest -v` exits 0. `npm run lint`, `npx tsc --noEmit`, `npm run build`, and `npm test` exit 0. Workflow YAML in `.github/workflows/*.yml` parses with `yaml.safe_load`. Existing `test_pr_review.py` cases for `run_pr_review` stay green.

## 4. Proposed Implementation Steps

Protected paths. This change **adds and edits** workflow files, which ADR 0002 and `git_ops.IMMUTABLE_PROTECTED` forbid for autonomous coder commits. Do not relax that guard, do not add an allow-list, and do not teach `trigger-coder` to commit `.github/workflows/**`.

How the workflow edit is made:

1. After this plan is merged, `trigger-coder.yml` may implement the engine and `src/lib/status.ts` portions only. If the coder's commit includes a workflow path, `enforce_protected_paths` raises `CoderError` and that commit must not land.
2. A human operator (repository owner) commits these files on the **same** implementation branch, in a commit the coder did not create: `.github/workflows/plan-review.yml`, `.github/workflows/reusable-plan-review.yml`, and the additive edits to `.github/workflows/planner.yml` and `.github/workflows/reusable-planner.yml`.
3. Open one pull request containing both the coder commit and the human workflow commit. Human merge remains the gate. Do not split the workflow files into a second requirement.
4. `src/db/schema.ts`, `src/proxy.ts`, and root `.agent-factory.yml` stay untouched. `src/lib/status.ts` is not in `IMMUTABLE_PROTECTED`; the coder may edit it.

`src/proxy.ts` `PUBLIC_EXACT_PATHS` must not gain a route. There is no database migration.

### Preserved Invariants
- `run_pr_review` still posts code-review comments, still calls `_send_review_callback` with `stage="review"`, still downgrades a truncated diff and an empty `CHANGES_REQUESTED`, and still sets `needs_fix` only for failed tests or `p0_count > 0` when there is no protected-path or secret block. `pr-review.yml` and `reusable-pr-review.yml` bytes stay as they are, except this plan does not require a byte-identical claim if `main` moves for unrelated reasons: the implementation diff must not modify those two files.
- `requirements.status` still changes only through `nextRequirementStatus` / `transitionRequirementStatus`. Plan review does not call them. `BACKLOG` still ignores `FAILED`. `DEPLOYED` and `READY_FOR_LOCAL` stay terminal when no stage is supplied.
- Callback `stage === "review"` behavior in `src/app/api/callbacks/workflow/route.ts` stays as it is (it inserts `codingTasks` and `reviewRuns` and candidates `IN_REVIEW`). Plan review must not send that callback, because a plan head `plan/<plan_id>` would otherwise create a coding task and `nextRequirementStatus` can move `AWAITING_PLAN_APPROVAL` forward to `IN_REVIEW`.
- `handleWorkflowRunWebhook` planner-failure updates (`plan_runs.status = FAILED`, requirement `FAILED`) still run only when `classifyWorkflowStage` returns `planner`. `plan-review.yml` must return `ignored`, so a failed or cancelled plan-review run on a `plan/*` branch falls through to `ignored: uncorrelated workflow_run`.
- `classifyWorkflowStage` explicit names stay: `planner.yml` / `planner-revise.yml` → `planner`; `trigger-coder.yml` → `coder`; `pr-review.yml` / `ci.yml` → `review`; `deploy.yml` → `deploy`.
- `FactoryConfig` defaults stay language-agnostic (`archetype="general"`, `plan_dir="docs/plans"`, `protected_paths` default `[".github/workflows/**"]`).
- Issue comments that start with `/revise` or `/fix` keep their current workflows. The plan-review comment must not start with `/revise` or `/fix`. `sender.type != 'Bot'` on the new comment job stops the bot comment from retriggering it.
- Workspace writes: `review-plan` must not create or modify files under `target_dir` or `factory_dir`. `factory_dir` stays read-only. The `plan` command may keep writing the plan file under `target_dir` as it does today.

### Negative / out-of-order cases
- `pull_request` from a fork (`head.repo.full_name != github.repository`): caller `if` is false. If `review-plan` is invoked anyway and `get_pull_request` shows a different head repo, skip with exit 0 and no comment.
- `/review-plan` from a bot, from a non-owner, on an issue that is not a pull request, or with a body that does not start with `/review-plan`: caller `if` is false. No partial prefix match inside a larger sentence is required; `startsWith` is the rule, matching `/revise`.
- Stub marker present: skip, including when the file also contains `## 3. Acceptance Criteria`.
- Empty PR diff, or diff with no `*.md` under `plan_dir`: skip, no comment.
- Secret finding on an added line: no LLM request (do not send the secret to a model), comment is the findings block, no callback.
- LLM `LLMError`: post a short unavailable notice with verdict `PENDING`, log `type(exc).__name__` only, exit 0. Do not log API keys, `Authorization`, or the prompt.
- LLM `401` / `403` (`HTTP401` / `HTTP403`) still abort the route chain inside `run_configured_llm_stage` as they do today. The stage catches `LLMError` and posts the fallback notice. It does not fail the requirement.
- GitHub comment `401`, `403`, `404`, `422`: exit 1, no callback, no status write. Do not retry.
- Repeat `synchronize` or a second `/review-plan`: post another comment. There is no update-comment API on `GitHubClient`. Duplicate comments are expected. Do not resolve or hide older comments.
- Out-of-order workflow_run for `plan-review.yml` after the plan is already `PR_OPEN` or `APPROVED`: classifier `ignored`, so the handler must not set `plan_runs.status` to `FAILED` and must not move the requirement to `FAILED` or `IN_REVIEW`.
- `plan_review_ready` missing or `false`: the `planner.yml` review job is skipped. The Cursor seed path must set `false` so the stub is not reviewed inside the planner run.
- Idempotent engine re-run on an unchanged plan: read-only against git, one new comment per invocation, no local file write.

| Step | File | Change |
|---|---|---|
| 1 | `engine/factory_engine/stages/plan_review.py` | New module. Define `PLAN_STUB_MARKER = "_Generating plan via Cursor Cloud Agent..._"`. Define `_PLAN_REVIEW_PROTECTED = (".github/workflows/**", "src/db/schema.ts", "src/proxy.ts", ".agent-factory.yml")`. Add `PlanReviewResult` with `pr_number`, `skipped`, `skip_reason`, `comment_body`, `comment_url`, `verdict`, `p0_count`, `p1_count`, `model_used`, `route_name`. `run_plan_review(...)` accepts explicit `target_dir`, `factory_dir`, `pr_number`, optional `head_ref`, `base_ref`, `pr_body`, `run_url`, `model_override`, `dry_run`, `github_client`, `llm_client`. Resolve the PR with `GitHubClient.get_pull_request` when `head_ref` is blank. Skip unless `head.ref` starts with `plan/` and `head.repo.full_name` equals `GitHubClient.repo` when both are non-empty. Load the diff with `get_pr_diff`. Collect `*.md` paths under `load_config().plan_dir` from `extract_changed_files_from_diff`. Skip if none. Read those files from `target_dir` only after `Path.resolve().is_relative_to(target_dir)`. If any content contains `PLAN_STUB_MARKER`, skip. If `scan_added_diff_lines(diff)` is non-empty, post the secret block and return `CHANGES_REQUESTED` without an LLM call. Build deterministic findings (step 2) and a plan-scoped prompt (step 3). Call `run_configured_llm_stage(stage="review", telemetry_stage_name="plan_review")`. If that returns `None`, call `llm.generate(profile="reviewer", ...)`. Format the comment, overlay verdict rules from Assumptions, append `append_pr_telemetry_footer`, and `comment_on_pr` unless `dry_run`. Do not call `post_workflow_callback`. Do not write `needs_fix`. |
| 2 | `engine/factory_engine/stages/plan_review.py` | Deterministic findings, unit-tested without a network: (a) missing heading matching `(?i)acceptance criteria` → `[P0]`. (b) verification/test section without `(?i)\btests?\b` → `[P1]`. (c) placeholder tokens `TBD`, `TODO`, `FIXME`, `placeholder`, `to be determined` → `[P1]` unless that line matches `(?i)\b(do not|must not|never)\b`. (d) backtick paths and root `.agent-factory.yml`. A path is new when the same line or table row matches `(?i)\b(new file|create|add)\b`. Otherwise it is an edit. Edit paths missing from the injected base-tree lister → `[P1]`. Paths `find_protected_path_violations` matches against `_PLAN_REVIEW_PROTECTED` → `[P0]` for both new and edit. (e) diff paths outside `plan_dir` → `[P0]`. (f) no requirement text → `[P1]` and block `APPROVED`. Base tree comes from `git ls-tree -r --name-only <base_ref>` in `target_dir`, with `base_ref` restricted to `[A-Za-z0-9._/-]+`. Tests pass a fake lister; they must not require a live `git` remote. |
| 3 | `engine/factory_engine/stages/plan_review.py` | System prompt asks for `## Automated Plan Review Summary`, a `Verdict:` line of `` `APPROVED` `` or `` `CHANGES_REQUESTED` ``, and `[P0]` / `[P1]` items covering completeness versus the linked requirement, scope creep, acceptance criteria, tests, and placeholders. Tell the model human merge is the only gate and it must not suggest `/revise`, `/fix`, or auto-merge. Pass the archetype skill from `load_prompts(factory_dir, config.archetype, "reviewer")` as guidelines, and do not replace the plan-review system prompt with `bundle.stage_prompt` (that file is the code-review prompt). Truncate plan text with `truncate_diff` / `MAX_DIFF_CHARS`. |
| 4 | `engine/factory_engine/stages/planner.py` | Replace the two identical stub sentences with `PLAN_STUB_MARKER` imported from `plan_review.py`. The seed document shape stays: frontmatter `plan_id`, `status: draft`, `created_at`, title `# Draft Plan: {plan_id}`, then the marker. Do not change branch naming `plan/{plan_id}`, PR creation, callback status `PR_OPEN`, or Cursor dispatch. |
| 5 | `engine/factory_engine/cli.py` | Register `review-plan` next to `review` with the same `--target-dir`, `--factory-dir`, `--pr-number`, `--pr-body`, `--run-url`, `--model-override`, `--dry-run`, and `--gh-run-id` arguments. Do not add `--test-status` or `--summary-out`. Wire `run_plan_review`. Exit 0 when `skipped` or when a comment was produced. Exit 1 on `ValueError` for an unsafe path and on `httpx.HTTPStatusError` from the comment post. After a successful `plan` command, if `GITHUB_OUTPUT` is set, append `plan_review_ready`, `pr_number`, and `head_ref`. `plan_review_ready=true` only when `result.pr_number` is not `None`, `dry_run` is false, the plan file exists, and it does not contain `PLAN_STUB_MARKER`. Never write tokens or plan bodies to `GITHUB_OUTPUT`. Leave `review` output `needs_fix` as it is. `review-plan` must not write `needs_fix`. |
| 6 | `.github/workflows/reusable-plan-review.yml` | New `workflow_call` workflow. Inputs: `factory_ref` string default `main`; `pr_number` string required; `head_ref` string default `""`; `base_ref` string default `""`. Optional secrets, all `required: false`: `GEMINI_API_KEY`, `NVIDIA_API_KEY`, `GROQ_API_KEY`, `OPENAI_API_KEY`, `CURSOR_API_KEY`. Do not declare `ORCHESTRATOR_CALLBACK_SECRET` and do not pass it into the step `env`. One job, `timeout-minutes: 15`, permissions `contents: read` and `pull-requests: write`. Steps: checkout caller to `path: target` with `ref: ${{ inputs.head_ref }}` when non-empty (omit `ref` when empty so `pull_request` merge checkout still works — pass `fetch-depth: 0`); checkout `ankul01/agent-factory` at `inputs.factory_ref` to `path: factory` with the same sparse-checkout as `reusable-pr-review.yml`; `astral-sh/setup-uv@v5` for Python 3.12 with `cache-dependency-glob: factory/engine/pyproject.toml`; copy the existing Cursor CLI install step from `reusable-pr-review.yml` unchanged (connect timeout 15, max time 60, retry 3, install timeout 120, skip when `CURSOR_API_KEY` is empty); run `factory-engine review-plan` with `working-directory: target`. Bind `GH_TOKEN`, `GH_REPO`, `PR_NUMBER`, `HEAD_REF`, `BASE_REF`, `RUN_URL`, and the four LLM keys plus `CURSOR_API_KEY` through `env:`. Quote `"$PR_NUMBER"` and `"$HEAD_REF"` in the shell. Do not run the target test suite. Do not set a step output `needs_fix`. |
| 7 | `.github/workflows/plan-review.yml` | New thin caller `name: Plan Document Review`. `on.pull_request.types`: `opened`, `synchronize`, `reopened`, `ready_for_review`. `on.pull_request.paths`: `docs/plans/**`. `on.issue_comment.types`: `created`. Two jobs, each `uses: ankul01/agent-factory/.github/workflows/reusable-plan-review.yml@main` with `secrets: inherit` and permissions `contents: read`, `pull-requests: write`. Job `plan-review-on-pr` `if`: `github.event_name == 'pull_request' && startsWith(github.head_ref, 'plan/') && github.event.pull_request.head.repo.full_name == github.repository`. Pass `pr_number: "${{ github.event.pull_request.number }}"`, `head_ref: ${{ github.head_ref }}`, `base_ref: ${{ github.base_ref }}`. Job `plan-review-on-comment` `if`: `github.event_name == 'issue_comment' && github.event.issue.pull_request && github.event.sender.type != 'Bot' && github.actor == github.repository_owner && startsWith(github.event.comment.body, '/review-plan')`. Pass `pr_number: "${{ github.event.issue.number }}"` and empty `head_ref` / `base_ref`. Do not pass `comment_body`. Add `concurrency` group `plan-review-<pr number>` with `cancel-in-progress: true`, using the pull request number or the issue number. |
| 8 | `.github/workflows/reusable-planner.yml`, `.github/workflows/planner.yml` | Additive only. On the existing generate step, set `id: generate` (keep the current `env` and `run`). Declare job outputs `plan_review_ready`, `pr_number`, and `head_ref` from that step. In `planner.yml`, add job `plan-review` with `needs: plan`, `if: needs.plan.outputs.plan_review_ready == 'true'`, `secrets: inherit`, permissions `contents: read` and `pull-requests: write`, `uses` `reusable-plan-review.yml@main`, and `with.pr_number` quoted from the output. Existing `planner.yml` inputs and the plan job `uses` inputs stay unchanged. Do not set the plan job timeout above 12 minutes. |
| 9 | `src/lib/status.ts`, `src/lib/status.test.ts` | Immediately before the `filename.includes("plan")` heuristic, return `ignored` for exact `plan-review.yml`, `plan-review.yaml`, `reusable-plan-review.yml`, and `reusable-plan-review.yaml`. Do not add these names to the `review` list (that would let sync treat them as code review). Extend `classifyWorkflowStage` tests. Do not edit `webhook.ts`; the existing `workflowStage === "planner"` checks are the invariant. |
| 10 | `engine/tests/test_plan_review.py` | Offline tests for acceptance criteria 2–10, 12, and 15. Monkeypatch `GitHubClient` and `run_configured_llm_stage` / `LLMClient.generate`. Assert `post_workflow_callback` is not called. Assert a protected-path plan forces `CHANGES_REQUESTED` even when the model returns `APPROVED`. Assert the stub marker skips. Assert `cli.main(["plan", ...])` writes `plan_review_ready` for a temp non-stub file and `false` for a stub file when `GITHUB_OUTPUT` points at a temp file (dry-run or a fully mocked `run_plan`). Parse `plan-review.yml`, `reusable-plan-review.yml`, `planner.yml`, and `reusable-planner.yml` with `yaml.safe_load` and assert criteria 9 and 11. Assert the diff of `pr-review.yml` is not part of this change by checking those files are not written by the test and that a source assertion reads `factory-engine review-plan` in the new reusable workflow and `factory-engine review` still in `reusable-pr-review.yml`. |

### Requirement traceability

| Deliverable | Step | Acceptance criteria |
|---|---|---|
| 1. Plan PRs only (`plan/*`, `docs/plans/**`); code PRs unchanged | 6, 7, 10 | 1, 2, 16 |
| 2. Same `stages.review` routing, plan checklist | 1, 2, 3, 10 | 3, 4, 5, 6, 7, 15 |
| 3. Comment on the plan PR | 1, 6 | 8 |
| 4. No auto-merge, approve, fix, or revise | 6, 7 | 9, 10 |
| 5. Thin caller, reusable workflow, `secrets: inherit`, least privilege | 6, 7, 8 | 11, 16 |
| Stub skip and planner `workflow_call` only when ready | 4, 5, 8 | 12 |
| Protected workflow edit procedure; classifier does not fail the plan | 9, human commit in the procedure above | 13, 14 |

## 5. Verification, Risks & Rollback

- **Verification:**
  - `cd engine && uv run ruff check . && uv run pytest -v`
  - `npm run lint && npx tsc --noEmit && npm run build && npm test`
  - `python3 -c 'import glob, yaml; [yaml.safe_load(open(f)) for f in glob.glob(".github/workflows/*.yml")]'`
  - `actionlint .github/workflows/plan-review.yml .github/workflows/reusable-plan-review.yml .github/workflows/planner.yml .github/workflows/reusable-planner.yml` when `actionlint` is installed.
  - Confirm `git diff --name-only` against `main` does not include `src/db/schema.ts`, `src/proxy.ts`, root `.agent-factory.yml`, `pr-review.yml`, or `reusable-pr-review.yml`.
- **Risks & Mitigations:**
  - **Auth / secrets:** Review uses `github.token` with `contents: read` and `pull-requests: write`. LLM keys stay in step `env` and are not echoed. The comment job does not receive `ORCHESTRATOR_CALLBACK_SECRET`. Secret-bearing diffs are not sent to the model. Logs for comment failures include the HTTP status only.
  - **Authorization:** `/review-plan` uses the same owner and non-bot checks as `planner-revise.yml`. Fork PRs do not run the caller. The engine repeats the same-repo check before commenting.
  - **State machine:** No callback and `classifyWorkflowStage` → `ignored` keep plan review from moving `requirements.status`, from inserting `codingTasks`, and from marking `plan_runs` `FAILED` when the review job fails. A green stub skip is not an approval; do not configure this workflow as a required check.
  - **Schema / migration:** No Drizzle change and no `drizzle-kit push`.
  - **Backward compatibility:** `review`, `plan`, `revise`, `trigger-coder`, and `fix-pr` CLI flags stay. New planner outputs are additive. Callers that ignore outputs keep working. Target repos bootstrapped before this change do not run plan review until they add a caller; `reusable-plan-review.yml` is ready for that follow-up.
  - **Timeouts and cost:** One review per qualifying event, job cap 15 minutes, route timeouts inside `RouteConfig` / `global_timeout_sec`, comment API timeout 30 seconds, no retry loop. `concurrency.cancel-in-progress` drops a superseded run on the same PR. Cursor CLI install keeps the existing 15s / 60s / retry 3 / 120s bounds and is skipped when `CURSOR_API_KEY` is unset.
  - **Protected paths:** Coder enforcement stays fail-closed. Workflow YAML reaches the branch only in a human commit. The plan-review checklist flags later plans that propose edits to those paths as `[P0]` and does not revise them.
  - **Shell injection:** Untrusted `head_ref`, PR number, and comment body never appear as `${{ }}` inside `run:`. The comment body is not passed into the review job at all.
  - **External dependency:** Tests mock GitHub and the LLM. A live provider outage posts the fallback notice and exits 0 so the plan PR remains mergeable by a human.
- **Rollback:** Revert the merge commit. No migration runs. `plan-review.yml` disappears, so new plan events stop commenting. `pr-review.yml` was not changed, so code review continues. Reverting `classifyWorkflowStage` is required in the same revert so a leftover workflow name cannot be classified as `planner`. In-flight `review-plan` jobs may fail on the missing workflow file after revert; they do not write Neon because they never call the callback.

```json plan-manifest
{
  "plan_id": "20261209-060151-os-09-plan-document-review-workflow",
  "slug": "os-09-plan-document-review-workflow",
  "requirement": "Add a one-level AI document review for plan PRs only (head plan/*, file under docs/plans/**). Reuse stages.review routing, comment on the PR, and do not auto-merge, approve, fix, or revise. Add plan-review.yml and reusable-plan-review.yml. Skip seed stubs. Keep pr-review.yml unchanged. Human commits the protected workflow files.",
  "tasks": [
    {
      "id": "task-plan-document-review",
      "title": "Add plan-document review stage and workflows",
      "type": "general",
      "description": "Add factory-engine review-plan using stages.review, deterministic stub and protected-path checks, and a PR comment. Add plan-review.yml and reusable-plan-review.yml. Call the reusable workflow from planner.yml only when the plan file is not a stub. Classify plan-review.yml as ignored in classifyWorkflowStage. Do not change pr-review.yml, schema, or proxy. A human commits the workflow files because coder protected-path enforcement must stay fail-closed.",
      "depends_on": [],
      "owned_paths": [
        "engine/factory_engine/stages/plan_review.py",
        "engine/factory_engine/stages/planner.py",
        "engine/factory_engine/cli.py",
        "engine/tests/test_plan_review.py",
        "src/lib/status.ts",
        "src/lib/status.test.ts",
        ".github/workflows/plan-review.yml",
        ".github/workflows/reusable-plan-review.yml",
        ".github/workflows/planner.yml",
        ".github/workflows/reusable-planner.yml"
      ],
      "skills": ["fullstack-next"],
      "acceptance_criteria": [
        "Code PRs still use pr-review.yml and plan/* heads still skip that workflow",
        "review-plan comments on a non-stub plan/* PR and skips the seed stub without an LLM call",
        "Protected paths in the plan text are [P0] and the verdict is CHANGES_REQUESTED",
        "No callback, no codingTasks insert, and plan-review.yml classifies as ignored",
        "No auto-fix, auto-revise, auto-approve, or auto-merge steps",
        "Engine pytest, ruff, npm lint, tsc, build, and npm test pass"
      ]
    }
  ]
}
```
