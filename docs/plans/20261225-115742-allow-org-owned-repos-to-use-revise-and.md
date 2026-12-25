---
plan_id: 20261225-115742-allow-org-owned-repos-to-use-revise-and
status: draft
created_at: 2026-12-25T11:57:42Z
requirement: "Allow org-owned repositories to run /revise and /fix by replacing github.actor == github.repository_owner with an author_association allowlist, and grant contents: write so gemini_cli/custom_cli fallbacks can push."
---

> **Human Review Required:** This plan is a draft. Review the Markdown, then merge only when you approve this exact version for implementation. Reply with `/revise` to change a recommended default below.

# Allow org-owned repos to use /revise and /fix, and grant contents: write for coder fallbacks

Sequence: **2 of 4**. Implement only after sequence #1 has landed, and before sequence #3. Do not run this change in parallel with sequence #3: both regenerate the Tier-1 release assets and checksums.

On an organization-owned repository, `github.repository_owner` is the org login, so `github.actor == github.repository_owner` never matches a human commenter. That conjunct is still present in the factory planner-revise caller, the factory code-fix caller, `src/lib/bootstrap-templates.ts` (`PLANNER_REVISE_YML` and `CODE_FIX_YML`, owner-login only), `release/tier1/planner-revise.yml`, and `release/tier1/code-fix.yml`.

Separately, the reusable code-fix and trigger-coder jobs grant `contents: read`. Fallback coders push with `GH_TOKEN` from `github.token` via `commit_and_push` in `engine/factory_engine/coders/git_ops.py`, so the fallback push fails with HTTP 403 when Cursor is unavailable.

The control plane still encodes the old owner-login contract: `patLoginTriggersPlanCommentWorkflows` in `src/app/api/plans/_github.ts` requires the server PAT login to equal the repository owner, and `POST /api/plans/actions` returns `422` otherwise. Org-owned projects therefore cannot use dashboard Revise/Fix even after the workflow guards change.

## 1. Clarifying Questions and Assumptions

### Clarifying Questions

- Should `/revise` and comment-based `/fix` authorize with the same `author_association` allowlist already used by `/qa` (`OWNER`, `MEMBER`, `COLLABORATOR`), or also honor an optional repository variable such as `FACTORY_MAINTAINERS`? *(Recommended default: `author_association` only, matching the existing `/qa` caller. Do not add `FACTORY_MAINTAINERS` in this PR; GitHub `if:` expressions cannot safely parse a comma-separated maintainer list without a new resolve job.)*
- Should this PR also relax the control-plane gate `patLoginTriggersPlanCommentWorkflows`, which currently 422s dashboard Revise/Fix unless the `GITHUB_PAT` login equals `repoOwner`? *(Recommended default: yes. Keep the helper name. Allow the action when the PAT login equals the owner **or** GitHub reports the PAT login’s repository permission as `admin`, `maintain`, or `write` via `GET /repos/{owner}/{repo}/collaborators/{username}/permission`. Preserve existing `401` / `422` / `502` / `504` statuses. Without this, org-owned dashboard Revise/Fix stays blocked.)*
- Should `CONTRIBUTOR` (a user who previously had a merged PR, but is not an owner, org member, or collaborator) be allowed to trigger `/revise` or `/fix`? *(Recommended default: no. Allow only `OWNER`, `MEMBER`, and `COLLABORATOR`, matching `/qa`. Deny `CONTRIBUTOR`, `NONE`, bots, and other associations.)*
- Should operator docs that still show `github.actor == github.repository_owner` or `contents: read` on coder callers be updated in this PR? *(Recommended default: yes. Update the YAML snippets in `docs/guides/tier1-github-only.md` and the stale “still need … `contents: write`” sentence in `docs/guides/coder-providers-and-fallback.md` so they match the regenerated callers. Do not publish a release or move tags.)*

### Assumptions

- The trusted comment-guard expression is exactly: `contains(fromJSON('["OWNER","MEMBER","COLLABORATOR"]'), github.event.comment.author_association)`, copied from the `/qa` caller. Keep `github.event.sender.type != 'Bot'` and the existing `startsWith(..., '/revise'|'/fix')` prefixes.
- Factory caller workflows keep `uses: ...@main`. Bootstrap / Tier-1 callers keep `FACTORY_WORKFLOW_REF` / `@v1` (or the installer’s pinned release tag). This PR does not retarget pins.
- `actions/checkout@v4` on the reusable code-fix and trigger-coder jobs currently omits `persist-credentials`, so the default remains `true`. Do not add or flip `persist-credentials`.
- `getTier1ReleaseTemplates()` remains the source of the Tier-1 release YAML. `npx tsx scripts/render-tier1-release.ts` rewrites those files, `install.sh`, and `release/tier1/SHA256SUMS`. `install.sh` changes only if `generateInstallScript()` output changes.
- `npm test` runs the `src/lib` and layout unit tests. Create new file `src/lib/plan-comment-auth.test.ts` if the control-plane default is accepted, so the new tests execute in `npm test`.
- `fetchGithub` already applies `GITHUB_FETCH_TIMEOUT_MS` (10_000) and clears the abort timer in `finally`. Reuse it for the collaborator-permission lookup. Do not add packages.
- Existing exports stay: `getBootstrapTemplates`, `getTier1Templates`, `getTier1ReleaseTemplates`, `listTier1TemplatePaths`, `patLoginTriggersPlanCommentWorkflows`, `fetchGithubPatLogin`, `fetchGithub`.
- Do not treat factory workflow files as out of scope: this requirement is the explicit approval to edit the listed planner-revise, code-fix, trigger-coder, reusable-code-fix, and reusable-trigger-coder callers. Plan-review owned_paths omit those protected files because the checker fail-closes on them; the linked requirement still authorizes the edits.

## 2. Scope and Non-Goals

- **In Scope:**
  - Remove `github.actor == github.repository_owner` from planner-revise and code-fix comment guards in the factory callers, `src/lib/bootstrap-templates.ts`, `release/tier1/planner-revise.yml`, and `release/tier1/code-fix.yml`.
  - Require `author_association` in `OWNER` / `MEMBER` / `COLLABORATOR` on those comment paths, including bootstrap templates that currently lack that check.
  - Keep the code-fix `workflow_dispatch` short-circuit so QA auto-fix still bypasses the comment association check.
  - Change `contents: read` to `contents: write` on the reusable code-fix and trigger-coder jobs, the factory code-fix and trigger-coder callers, the bootstrap/Tier-1 code-fix and trigger-coder callers (workflow-level and job-level), `release/tier1/code-fix.yml`, and `release/tier1/trigger-coder.yml`.
  - Re-run `npx tsx scripts/render-tier1-release.ts` and commit regenerated Tier-1 release assets and `release/tier1/SHA256SUMS`.
  - Update `src/lib/bootstrap-templates.test.ts`, `src/lib/install.test.ts`, and `src/lib/install-legacy.test.ts` for the new guards and permissions.
  - If the recommended control-plane default is accepted: update `patLoginTriggersPlanCommentWorkflows` / `POST /api/plans/actions` so org members and collaborators with write-equivalent permission can trigger dashboard Revise/Fix.
  - If the recommended docs default is accepted: refresh the cited guide snippets.
- **Non-Goals:**
  - Allowing bots, `CONTRIBUTOR`, `NONE`, or other untrusted commenters to trigger `/fix` or `/revise`.
  - Changing QA `workflow_dispatch` semantics, the auto-fix cap, or `/qa` access control.
  - Changing `/review-plan` in `.github/workflows/plan-review.yml` (still has the owner-login conjunct; out of this requirement’s file list).
  - Editing `engine/` coder, git, or timeout logic.
  - Adding `FACTORY_MAINTAINERS` unless a `/revise` overrides the recommended default.
  - Publishing a GitHub Release, moving `v1` / `v1.0.1` tags, or changing `RELEASE_TAG`.
  - Changing `src/db/schema.ts`, `src/proxy.ts`, root `.agent-factory.yml`, reusable workflow input/secret names, or `persist-credentials`.
  - Raising `timeout-minutes` on reusable coder jobs.

## 3. Acceptance Criteria

1. **Given** the factory planner-revise and code-fix callers, **when** the job `if` expressions are read, **then** they contain `github.event.sender.type != 'Bot'`, `contains(fromJSON('["OWNER","MEMBER","COLLABORATOR"]'), github.event.comment.author_association)`, and the existing `/revise` or `/fix` `startsWith` check, and they do **not** contain `github.actor == github.repository_owner`.
2. **Given** `getBootstrapTemplates("python-local")`, `getBootstrapTemplates("generic-local")`, `getTier1Templates()`, `getTier1ReleaseTemplates()`, `release/tier1/planner-revise.yml`, and `release/tier1/code-fix.yml`, **when** those caller bodies are read, **then** `/revise` and comment `/fix` use the same association allowlist and Bot skip, and none of those `/revise` or `/fix` comment guards contain `github.actor == github.repository_owner`.
3. **Given** a simulated org-repo comment event with `author_association` `MEMBER` (or `OWNER` / `COLLABORATOR`), `sender.type` not `Bot`, a pull-request issue, and body prefix `/fix` or `/revise`, **when** the new guard is evaluated as a boolean conjunction of those clauses, **then** the guard is true. **Given** `author_association` `NONE` or `CONTRIBUTOR`, **then** the guard is false. **Given** `sender.type == 'Bot'`, **then** the guard is false even if association is `OWNER`.
4. **Given** the factory, bootstrap, Tier-1, and `release/tier1/code-fix.yml` callers, **when** the job `if` is read, **then** it still begins with `github.event_name == 'workflow_dispatch' ||` and the comment branch still requires a pull-request issue, non-Bot sender, association allowlist, and `/fix` prefix. Dispatch does not gain a new association check.
5. **Given** the reusable code-fix job `code-fix` and the reusable trigger-coder job `launch-cursor-coder`, **when** permissions are parsed, **then** `contents` is `write`. Existing `pull-requests: write` remains; code-fix keeps `issues: write`.
6. **Given** the factory code-fix and trigger-coder callers, bootstrap/Tier-1 templates, `release/tier1/code-fix.yml`, and `release/tier1/trigger-coder.yml`, **when** workflow-level and job-level permission maps are parsed, **then** every previously `contents: read` map on those callers is `contents: write`. Planner-revise callers keep `contents: write`.
7. **Given** checkout steps in the reusable code-fix and trigger-coder jobs, **when** inspected, **then** they still omit `persist-credentials` (default remains enabled). Dual checkout paths `target` and `factory` are unchanged.
8. **Given** `npx tsx scripts/render-tier1-release.ts` run from the repo root, **when** it finishes, **then** `git diff -- release/tier1/SHA256SUMS install.sh` is empty and `sha256sum -c release/tier1/SHA256SUMS` succeeds with `install.sh` present at the repo root.
9. **Given** `src/lib/bootstrap-templates.test.ts` test `trigger-coder template includes pull-requests write at workflow and job level`, **when** `npm test` runs, **then** it expects `contents: write` at workflow and job level. The caller-vs-reusable permission coverage test still passes after reusable jobs require `contents: write`. That test must not fail solely because `git show v1` of the reusable code-fix or trigger-coder workflow still has `contents: read` on the published tag.
10. **Given** install tests that compare the Tier-1 release directory to `getTier1ReleaseTemplates()` and verify `SHA256SUMS`, **when** `npm test` runs, **then** they pass against the regenerated assets.
11. **Given** every factory workflow YAML file, **when** the repo YAML parse command in Verification runs, **then** every file parses.
12. **Given** the recommended control-plane default, **when** `POST /api/plans/actions` handles `revise` or `fix` for an org-owned repo whose PAT login is not the org login but whose collaborator permission is `write`, `maintain`, or `admin`, **then** the route posts the `/revise` or `/fix` comment and does not return the current owner-only `422`. **When** permission is `read`, `triage`, `none`, or the lookup fails closed, **then** the route still returns `422` and does not post. Unauthenticated callers still get `401`. PAT `/user` timeout still `504`; `/user` upstream failure still `502`. Permission-lookup timeout returns `504`; permission-lookup upstream failure returns `502`.
13. **Given** `npm test`, `npx tsc --noEmit`, `npm run lint`, `npm run build`, and `cd engine && uv run ruff check . && uv run pytest -v`, **when** run after the change, **then** all pass. Engine sources are unmodified.
14. **Given** the implementation diff, **when** inspected, **then** it does not move tags, does not change `RELEASE_TAG`, and does not alter QA dispatch inputs or auto-fix cap logic. Do not edit the schema or proxy modules.

## 4. Proposed Implementation Steps

| Step | File | Change | Invariants |
| --- | --- | --- | --- |
| 1 | factory planner-revise caller | Do not leave the owner-login conjunct in the revise job `if`. Keep PR check, Bot skip, existing `author_association` allowlist, and `/revise` prefix. Keep job permissions contents write, pull-requests write, and issues write, and `uses: ...reusable-planner-revise.yml@main`. | Comment body stays in `with.comment_body` (expression), not interpolated into `run:`. |
| 2 | factory code-fix caller | Do not leave the owner-login conjunct. Keep `workflow_dispatch \|\|` short-circuit, Bot skip, association allowlist, `/fix` prefix. Change job `permissions.contents` from `read` to `write`. Keep `uses: ...@main` and existing `with` inputs. | Dispatch path still bypasses comment association. Do not add a dispatch association check. |
| 3 | factory trigger-coder caller | Change job `permissions.contents` from `read` to `write`. Leave the merge and plan-branch `if` unchanged. | `pull-requests: write` stays. No new triggers. |
| 4 | reusable code-fix workflow | Change job `code-fix` `permissions.contents` from `read` to `write`. Do not edit checkout `with:` blocks, secrets, inputs, timeouts, or `run:` scripts. | `persist-credentials` remains unset. `GH_TOKEN` wiring stays. Dual checkout `target` / `factory` stays. |
| 5 | reusable trigger-coder workflow | Change job `launch-cursor-coder` `permissions.contents` from `read` to `write`. Same checkout/secret/input freeze as step 4. | `timeout-minutes: 5` stays. |
| 6 | `src/lib/bootstrap-templates.ts` | In `PLANNER_REVISE_YML` and `CODE_FIX_YML`, replace `github.actor == github.repository_owner` with the `/qa` association allowlist line. In `CODE_FIX_YML` and `TRIGGER_CODER_YML`, set workflow-level and job-level `contents: write`. Keep `getBootstrapTemplates`, `getTier1Templates`, `getTier1ReleaseTemplates`, pin/`__AF_WORKFLOW_REF__` behavior, and `workflow_dispatch` on code-fix. | `qaTestYml` `/qa` guard stays as-is. `prReviewYml` stays `contents: read`. Header comments stay. |
| 7 | `src/app/api/plans/_github.ts`, `src/app/api/plans/actions/route.ts` | **Only if clarifying default for the PAT gate is accepted.** Keep `patLoginTriggersPlanCommentWorkflows(patLogin, repositoryOwner)` true when logins match case-insensitively (personal-repo owner PAT). Add an async permission check using existing `fetchGithub` against `/repos/{owner}/{repo}/collaborators/{username}/permission`. Treat `admin` / `maintain` / `write` as allowed. Update the route to call the async check for `revise`/`fix`. Rewrite the 422 error string so it no longer claims the PAT must belong to the repository owner. | Fail closed on missing permission, 404, or unexpected payload. Do not log the PAT. Keep `requireAuthSession` 401. Keep merge-action behavior untouched. |
| 8 | Create new file `src/lib/plan-comment-auth.test.ts` (only with step 7) | Unit-test the pure permission/login predicate: owner login match allows; `MEMBER`-equivalent `write` allows; `read`/`none` deny; case-insensitive owner match still works. Mock `fetchGithub` if the async helper is tested here. | File name must match the `src/lib` unit-test glob. |
| 9 | `scripts/render-tier1-release.ts` | No source change unless the script is broken. Run `npx tsx scripts/render-tier1-release.ts` from repo root after template edits. Commit regenerated `release/tier1/planner-revise.yml`, `release/tier1/code-fix.yml`, `release/tier1/trigger-coder.yml`, any other rewritten Tier-1 assets, `release/tier1/SHA256SUMS`, and `install.sh` only if its bytes change. | Do not hand-edit `SHA256SUMS`. Do not change `SUM_FILENAMES`. |
| 10 | `src/lib/bootstrap-templates.test.ts` | Add assertions: Tier-1 and bootstrap planner-revise / code-fix callers contain the association allowlist and Bot skip; those comment guards omit `repository_owner`; code-fix still contains `workflow_dispatch`; code-fix and trigger-coder templates grant `contents: write` at workflow and job level. Update the existing trigger-coder test that currently asserts `contents: read`. Relax the `requiredMain` vs `requiredV1` `deepEqual` so an intentional `contents: read` to `write` bump on **main** reusable coder jobs does not fail the suite while tag `v1` is unmoved; still require callers to cover **main** reusable permissions, and still require `v1` reusable permissions to be a subset of main (rank `write` ≥ `read`). | Keep `REUSABLE_CALLER_CASES`, `assertPermissionsCover`, and injection checks. Keep qa-test tests. |
| 11 | `src/lib/install.test.ts`, `src/lib/install-legacy.test.ts` | Keep digest and fill-template tests. Add assertions on filled or on-disk Tier-1 planner-revise / code-fix callers that the new allowlist is present, `repository_owner` is absent from those comment guards, and coder callers contain `contents: write`. | Existing `@v1.0.1` pin assertions stay. Do not change `RELEASE_TAG`. |
| 12 | `docs/guides/tier1-github-only.md`, `docs/guides/coder-providers-and-fallback.md` | **Only if the docs default is accepted.** Replace owner-login snippets with the association allowlist; show `contents: write` on code-fix and trigger-coder callers; remove the claim that reusable coder workflows still need a future `contents: write` PR. | Do not rewrite unrelated guide sections. |

**Protected paths:** Do not treat this as a blanket license. This requirement explicitly authorizes edits to the factory planner-revise, code-fix, trigger-coder, reusable-code-fix, and reusable-trigger-coder workflows. Do not edit other workflows (plan-review, qa-test, reusable planner, engine-ci, deploy/review/qa reusables). Do not edit the schema, proxy, or root factory config.

**Traceability**

| Requirement item | Implementation steps | Acceptance / tests |
| --- | --- | --- |
| 1. Replace owner-login check; apply to planner-revise and code-fix in workflows, Tier-1 release callers, bootstrap templates | 1, 2, 6, 9, 10, 11 | AC 1–4, 10 |
| 2. Grant `contents: write` to reusable coder jobs and callers; keep `persist-credentials` | 2–6, 9, 10, 11 | AC 5–7, 9 |
| 3. Re-run render script; commit Tier-1 release assets and `SHA256SUMS` | 9 | AC 8, 10 |
| 4. Update bootstrap-templates and install tests | 10, 11 | AC 2, 6, 9, 10 |
| Non-goal: no bots / untrusted commenters | 1, 2, 6 | AC 3 |
| Non-goal: keep QA dispatch semantics | 2, 6 | AC 4 |
| Non-goal: no release / tag move | 9 | AC 8, 14 |
| Verification: simulated MEMBER vs NONE | 10 | AC 3 |
| Org dashboard Revise/Fix (recommended default) | 7, 8 | AC 12 |

**Preserved Invariants**

- Comment jobs still run only for pull-request issue comments, non-Bot senders, and `/revise` or `/fix` prefixes.
- Code-fix `workflow_dispatch` still starts the job without the comment association check.
- Reusable `workflow_call` input and secret names stay the same. Callers still `secrets: inherit`.
- Planner-revise remains `contents: write`. PR review / QA callers stay `contents: read`.
- Dual checkout layout and `uv run --project ../factory/engine` invocation stay.
- Existing HTTP statuses on `POST /api/plans/actions` stay `401` unauthenticated, `400` invalid payload, `422` unauthorized PAT, `502` GitHub failure, `504` timeout, `200` `{ ok: true, action, prNumber, commentUrl }`.
- Monotonic requirement status, webhook HMAC, and Drizzle schema are untouched.

**Negative / Out-of-Order Cases**

- `author_association` `NONE`, `CONTRIBUTOR`, `FIRST_TIMER`, or missing association: comment job `if` is false; workflow is skipped.
- Bot or GitHub App commenter: skipped even with `OWNER` association.
- Comment on a non-PR issue: skipped (`github.event.issue.pull_request` falsy).
- `/fix` body that does not `startsWith` `/fix`: skipped.
- `workflow_dispatch` with empty `comment_body`: still allowed by the caller `if`; reusable workflow behavior unchanged.
- Fork PR / closed PR / plan-branch head: still handled inside the reusable code-fix validate step (exit 0), not by the new association guard.
- Caller grants `contents: write` while a target repo still pins reusable `@v1` with `contents: read`: GitHub intersects permissions; token remains read until a later release. This PR must not move tags.
- Stale dashboard client retry: permission check is read-only; comment post is the existing GitHub create-comment call.
- Collaborator-permission `401`/`403`/`404`: fail closed with `422` (not allowed) or `502` if treated as upstream error; do not post the comment. Prefer `502` for 5xx/network and `422` for authenticated-but-insufficient permission, including 404.
- Idempotent re-render: second `render-tier1-release.ts` run produces no diff.

## 5. Verification, Risks & Rollback

- **Verification:**
  - `npx tsx scripts/render-tier1-release.ts`
  - `git diff -- release/tier1 install.sh` (must be empty after the render is committed)
  - `sha256sum -c release/tier1/SHA256SUMS` (repo root, `install.sh` present)
  - `python3 -c 'import glob, yaml; [yaml.safe_load(open(f)) for f in glob.glob(".github/workflows/*.yml")]'`
  - `npm test`
  - `npx tsc --noEmit`
  - `npm run lint`
  - `npm run build`
  - `cd engine && uv run ruff check . && uv run pytest -v`
  - Static guard check: MEMBER/OWNER/COLLABORATOR allow, NONE/CONTRIBUTOR/Bot deny, as in AC 3.
  - Permission check: code-fix and trigger-coder reusable jobs and callers include `contents: write`.
- **Risks & Mitigations:**
  - **Access-control widening:** dropping the owner-login check lets org `MEMBER`s and repo `COLLABORATOR`s trigger `/revise` and `/fix`. Mitigation: keep Bot skip; allowlist only `OWNER`/`MEMBER`/`COLLABORATOR`; deny `CONTRIBUTOR`/`NONE`; do not change dispatch beyond the existing bypass.
  - **Public-repo comment access:** any collaborator with write can now `/fix`. That matches `/qa` and the requirement. Mitigation: association is assigned by GitHub, not by comment body.
  - **`contents: write` token:** coder jobs can push. Mitigation: keep least privilege elsewhere; do not add `contents: write` to review/QA; keep protected-path enforcement in the engine; do not change `persist-credentials`.
  - **Tag skew:** published `v1` reusable workflows still have `contents: read` until a later release. Mitigation: do not move tags in this PR; callers may grant write early; document that fallback push on pinned `@v1` targets waits for the release sequence.
  - **Permission coverage test vs tag `v1`:** current `deepEqual(requiredMain, requiredV1)` will fail after the reusable permission bump. Mitigation: step 10 updates that assertion without moving the tag.
  - **Control-plane PAT gate:** leaving `patLogin == owner` keeps dashboard Revise/Fix broken for orgs. Mitigation: recommended collaborator-permission check, fail closed, reuse `fetchGithub` timeouts.
  - **External timeout:** permission lookup must use `fetchGithub` / `GITHUB_FETCH_TIMEOUT_MS` and map abort to `504`.
  - **Schema / migrations:** none. No Drizzle changes.
  - **Release checksum drift:** sequence #3 also regenerates `SHA256SUMS`. Mitigation: land this PR fully, then start #3; always re-render rather than hand-edit sums.
  - **Plan-review owned_paths:** protected workflow files cannot appear in owned_paths without a deterministic P0. Mitigation: omit them from the sidecar; the linked requirement still authorizes those edits.
  - **Backward compatibility:** personal-repo owners keep working because their association is `OWNER`. Existing `@v1` callers that still use owner-login remain owner-only until targets reinstall templates.
- **Rollback:** revert the merge commit on `main`. No database migration. Target repos keep previously installed caller YAML until they reinstall. Factory `@main` callers revert to the owner-login conjunct and `contents: read`. Do not move tags as part of rollback.

## Optional Multi-Task DAG Manifest

Single Wave-1 task: workflow guards, permission bumps, template/release regeneration, and tests must land together so `SHA256SUMS` and caller/reusable permission coverage stay consistent.

```json plan-manifest
{
  "tasks": [
    {
      "id": "task-org-revise-fix-auth-and-contents-write",
      "title": "Allow org MEMBER /revise and /fix and grant coder contents write",
      "type": "infra",
      "description": "Replace repository_owner comment guards with the OWNER/MEMBER/COLLABORATOR author_association allowlist, keep workflow_dispatch bypass, grant contents: write on code-fix and trigger-coder reusable jobs and callers, regenerate Tier-1 release assets, and update tests. Optionally relax the control-plane PAT owner check and refresh operator docs per plan defaults.",
      "depends_on": [],
      "owned_paths": [
        "src/lib/bootstrap-templates.ts",
        "src/lib/bootstrap-templates.test.ts",
        "src/lib/install.test.ts",
        "src/lib/install-legacy.test.ts",
        "src/lib/plan-comment-auth.test.ts",
        "src/app/api/plans/_github.ts",
        "src/app/api/plans/actions/route.ts",
        "release/tier1/agent-factory.yml",
        "release/tier1/code-fix.yml",
        "release/tier1/planner-revise.yml",
        "release/tier1/planner.yml",
        "release/tier1/pr-review.yml",
        "release/tier1/qa-test.yml",
        "release/tier1/trigger-coder.yml",
        "release/tier1/SHA256SUMS",
        "install.sh",
        "docs/guides/tier1-github-only.md",
        "docs/guides/coder-providers-and-fallback.md"
      ],
      "skills": ["fullstack-next"],
      "acceptance_criteria": [
        "planner-revise and code-fix comment guards use author_association OWNER/MEMBER/COLLABORATOR and omit github.actor == github.repository_owner.",
        "MEMBER association passes the simulated guard; NONE does not; Bots remain blocked; workflow_dispatch still bypasses the comment check.",
        "reusable-code-fix, reusable-trigger-coder, and their callers grant contents: write; persist-credentials checkout behavior is unchanged.",
        "npx tsx scripts/render-tier1-release.ts leaves no diff and sha256sum -c release/tier1/SHA256SUMS passes.",
        "npm test, npx tsc --noEmit, npm run lint, npm run build, and engine ruff + pytest pass."
      ]
    }
  ]
}
```
