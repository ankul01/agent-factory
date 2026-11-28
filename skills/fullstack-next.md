# Skill: Full-Stack Next.js 16 + Python Engine Monorepo (`fullstack-next`)

Use this skill when planning, implementing, or reviewing changes in a Next.js 16 App Router + TypeScript + Drizzle/Neon Postgres application (including monorepos with a Python `engine/` and GitHub Actions workflows).

## 1. Next.js 16 & React
- Use App Router conventions (`app/`), keeping components as **Server Components by default**; add `"use client"` only at interactive leaf components.
- Enforce **strict TypeScript** (zero `any`, explicit boundary types, exhaustive narrowing).
- Style with **Tailwind v4** design tokens; avoid inline style hacks and avoid `dangerouslySetInnerHTML`.
- Any route reading repository files from disk (e.g., `skills/**`, `.agent-factory/prompts/**`) must resolve paths via `process.cwd()` and be declared in `next.config.*` `outputFileTracingIncludes`.

## 2. API & Security
- Validate all request bodies, query params, and path params with **Zod** before use.
- Enforce **fail-closed authentication** and **constant-time HMAC-SHA256 verification** (`crypto.timingSafeEqual`) on raw request bodies for public webhook routes before parsing JSON or writing to the database.
- Set explicit timeouts (`AbortController` cleaned up in `finally`) on all `fetch` / LLM calls.
- Never log, return, or expose secrets, tokens, or stack traces in HTTP responses or `NEXT_PUBLIC_*` variables.

## 3. Database (Drizzle ORM + Neon Postgres)
- **Strictly additive schema changes only:** add nullable columns, defaulted columns, or new tables/indexes. Never drop, rename, or destructively alter primary keys or live columns in a single PR.
- Use parameterized Drizzle queries only (no raw string-interpolated SQL).
- Keep webhook/callback writes idempotent with `.onConflictDoUpdate` aligned to unique indexes and explicit `NOT NULL` defaults.

## 4. Python `engine/` & GitHub Actions (When Touching `engine/` or `.github/`)
- **Python `engine/`:** Target Python 3.12 + `uv`, `pydantic` models, and explicit `httpx.Timeout`. Keep `stages/*.py` free of `os.environ` reads (pass config/clients explicitly), write 100% offline unit tests using `respx` + `tmp_path`, and keep `ruff` clean.
- **GitHub Actions:** Bind all untrusted inputs (`inputs.*`, `github.event.*`, `github.head_ref`) through step `env:` variables and double-quote `"$VAR"` in `run:` scripts—never interpolate `${{ ... }}` directly inside `run:`.

### Recurring Engineering Guardrails
- **Fail-Closed on Partial/Skipped State:** Never map skipped tests to `PASSED` or approve truncated diffs; downgrade to `PENDING` or block.
- **Paginate State-Bearing REST APIs:** Paginate all list endpoints used to enforce caps/counts (with bounded `max_pages` and safe `params is not None` termination).
- **Strict Workspace Path Containment:** Every file write in `stages/*.py` must resolve and assert `is_relative_to(target_dir)`.
- **Trusted Policy Evaluation & Rename Coverage:** Evaluate security/protection configs from the trusted base ref + immutable defaults (never trust PR-edited config alone), and inspect both `a/` and `b/` paths in `diff --git` renames.
- **Cross-Stage & Sidecar Parity:** Any sidecar file (`.plan.json`), branch naming format, or callback upsert key must stay in sync across all sibling stages (`planner` + `planner_revise`) and TypeScript webhook consumers (`matchFeatureBranch`, Drizzle upserts).
- **No Unwired Validators or Silent Task Drops:** Every safety validator must be called in the runtime path; never truncate or drop remaining DAG tasks silently—fall back cleanly or schedule all tasks.
- **Reusable Workflow Contracts:** Always declare optional `on.workflow_call.secrets`, quote numeric values passed to `type: string` inputs, and keep `requirements.txt` fallback for non-`uv` runners.

## 5. Verification Gate
- Control plane changes: `npx tsc --noEmit && npm run build` (plus `npm run lint` when touching `src/`).
- If `engine/` changed: `cd engine && uv run ruff check . && uv run pytest -v`.
