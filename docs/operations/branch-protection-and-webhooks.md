# Branch protection, webhooks, and deployment integrations

Operational checklist for Agent Factory control-plane webhook ingestion and target-repository CI.

## GitHub webhook (control plane)

| Setting | Value |
|---|---|
| Payload URL | `https://<your-vercel-app>/api/webhooks/github` |
| Content type | `application/json` |
| Secret | Same value as `GITHUB_WEBHOOK_SECRET` in Vercel |
| Events | `pull_request`, `issue_comment`, `workflow_run`, `deployment_status`; optional `release`; include `ping` for setup |

After saving, confirm a green **ping** delivery. If a handler returns **500**, use **Redeliver** on the failed delivery after fixing the issue — failed deliveries are not retried indefinitely.

## Branch protection on `main`

Recommended settings for factory-managed repositories:

- Require a pull request before merging.
- Require status checks (typical names: **CI**, **PR Tests and AI Code Review**).
- Dismiss stale pull request approvals when new commits are pushed.
- Block force pushes and branch deletion.
- Align **Allow GitHub Actions to create and approve pull requests** with whether the planner workflow opens plan PRs on your behalf.

## Required-check caveat for plan PRs

Bootstrap `pr-review.yml` skips jobs when `github.head_ref` starts with `plan/` and ignores `docs/plans/**`-only changes. If **PR Tests and AI Code Review** is a **required** status check on `main`, plan PRs can remain in **Expected — Waiting for status to be reported** forever.

Mitigations:

- Do not mark **PR Tests and AI Code Review** as required, or
- Use a ruleset that excludes `plan/*` head branches, or
- Rely on the plan-approval workflow for plan PRs without requiring the review workflow.

## Merge strategy and deployment SHA matching

GitHub populates `pull_request.merge_commit_sha` on merged PRs for **merge commits**, **squash merges**, and **rebase merges**. For squash merges, the value is the squash commit on `main` (what providers such as Vercel deploy). Deployment `deployment_status` events are matched against that SHA in the control plane.

Enable **linear history** on `main` if you standardize on squash merges.

## Vercel GitHub integration

- Connect the repository in the Vercel dashboard.
- Set the production branch to `main`.
- Enable GitHub **Deployments** so `deployment_status` webhooks fire.

**Production gate (strict):** only deployments with `production_environment: true` **or** environment name `production` (case-insensitive) update requirement deploy state. Preview deployments are ignored.

## Render

Production Render deployments must be marked production in GitHub (`production_environment: true` or environment named `production`). Service-named non-production environments are ignored by the strict gate; use the dedicated `/api/webhooks/deploy` route for non-GitHub-deployment flows when needed.

## Ambiguous or stuck requirements

Unmatched production `deployment_status` events with multiple requirements in `DEPLOYING` or `IN_REVIEW` are **ignored by design**. If a requirement stays in `IN_REVIEW` or `DEPLOYING`:

1. Inspect recent webhook deliveries for the repository on GitHub.
2. Run `POST /api/requirements/[id]/sync` for manual reconciliation.

## Environment variables (names only)

Configure on Vercel (control plane): `GITHUB_WEBHOOK_SECRET`, `DATABASE_URL`, `ORCHESTRATOR_CALLBACK_SECRET`, and LLM/GitHub tokens as required by your deployment — never commit values to the repository.