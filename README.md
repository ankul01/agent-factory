# Agent Factory

Single-admin Software Factory Orchestrator built with Next.js 16 (App Router), Drizzle ORM, Neon Serverless Postgres, and Tailwind CSS v4.

## Local Setup

1. Install dependencies:
   ```bash
   npm install
   ```

2. Copy `.env.example` to `.env.local` and fill in all 8 server-side variables:
   ```bash
   cp .env.example .env.local
   ```

3. Push the Drizzle schema to Neon Postgres and seed the initial project (`ankul01/task-manager`):
   ```bash
   npm run db:push && npm run db:seed
   ```

4. Start the development server:
   ```bash
   npm run dev
   ```

## Verification Commands

```bash
npm run typecheck
npm test
npm run lint
npm run build
```

## Failed Workflow Diagnostics & Retry (Admin)

When a requirement reaches **FAILED**, authenticated admins can:

- `GET /api/requirements/{id}/diagnostics` — fetches the failed GitHub Actions job/step, an actionable hint, and a direct job log URL (requires a linked `gh_run_id` on the latest plan or coding task).
- `POST /api/requirements/{id}/retry` — re-dispatches the target repo planner workflow using the stored requirement prompt, slug, and model, then moves the requirement back to **PLANNING**.

Both routes require an admin session (`requireAdminSession`). The dashboard shows concise failure details, a **View Run Logs ↗** link, and a one-click **Retry** action on failed rows.

## Local-First Repositories (`deploy_mode: local`)

Target repositories that run only on a developer machine can opt out of cloud deployment and live-URL smoke tests by setting `deploy_mode: local` in their `.agent-factory.yml` (default is `cloud` for backward compatibility).

Effects:

- After a coding PR merges, the dashboard transitions the requirement to **`READY_FOR_LOCAL`** instead of **`DEPLOYING`**.
- The dashboard shows a **Local** badge on the project and a copyable command such as `git fetch && git checkout <branch>` (open PR) or `git pull origin main` (after merge).
- The Python engine planner/coder prompts omit Render / `render.yaml` deployment instructions when `deploy_mode` is `local`.

Quality gates (lint, tests, PR review) still run in GitHub Actions. Repositories should also pass `deploy_mode` through reusable workflow inputs once their workflow definitions support it.

## GitHub Webhook Configuration

Configure a repository webhook on each target GitHub repository:
- **Payload URL:** `https://<your-domain>/api/webhooks/github`
- **Content type:** `application/json`
- **Secret:** `<GITHUB_WEBHOOK_SECRET>`
- **Events:** `pull_request`, `workflow_run`, `issue_comment`, `release`

## Vercel Hobby Deployment

1. Import `ankul01/agent-factory` into Vercel.
2. Add all 8 environment variables from `.env.example` in Vercel Project Settings (do **not** prefix any with `NEXT_PUBLIC_`).
3. Deploy with the default Next.js build command (`npm run build`).
4. Run `npm run db:push && npm run db:seed` against your production Neon database.
