# Contributing to Agent Factory

Thank you for helping improve Agent Factory. This document covers local setup, verification, and pull-request expectations.

## Local setup

1. Install Node.js dependencies at the repository root:

   ```bash
   npm install
   ```

2. Install Python 3.12+ and [uv](https://docs.astral.sh/uv/) for the `engine/` package (`engine/pyproject.toml` requires `>=3.12`).

3. Copy environment placeholders and fill secrets locally (never commit `.env` or `.env.local`):

   ```bash
   cp .env.example .env.local
   ```

4. Push the Drizzle schema to your Neon database:

   ```bash
   npm run db:push
   ```

   `npm run db:seed` verifies that a database URL is configured but **does not insert a default project**. Add your first target repository from the dashboard (**Add / Bootstrap Project**).

## Development server

```bash
npm run dev
```

## Verification

Run these commands before opening a pull request:

```bash
npm run lint
npx tsc --noEmit
npm run build
npm test
cd engine && uv run ruff check . && uv run pytest -v
```

## Pull requests

- Keep each pull request focused on one change set.
- Do not commit secrets, `.env`, or `.env.local`.
- Database schema changes must stay **additive** (nullable or defaulted columns, new tables/indexes only).
- Public webhook routes must continue to verify HMAC signatures on the **raw** request body before parsing JSON or writing to the database.

For security reporting, community standards, and engineering rules, see [SECURITY.md](SECURITY.md), [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md), and [AGENTS.md](AGENTS.md).

## Protected paths

Autonomous coding agents and contributors must not edit these factory control boundaries in drive-by changes:

- `.github/workflows/**`
- `src/proxy.ts`
- `src/db/schema.ts`
- Root `.agent-factory.yml`

Target-repository settings (stack, deploy lane, protected paths, stage providers) belong in **that repo's** `.agent-factory.yml`, not in shared factory defaults.