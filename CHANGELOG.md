# Changelog

All notable changes to **Agent Factory** are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.1.1] - 2026-12-30

### Fixed
- CLI coder git identity, GITHUB_TOKEN review dispatch on the trusted base ref, and QA handoff via `PR Tests and AI Code Review PR #<n>`.
- Review auto-fix dispatches `code-fix.yml` with `trigger_source=auto`; QA skips runs that published `autofix-dispatched`.
- Gemini CLI npx pin `@google/gemini-cli@0.74.1`, 15-minute trigger-coder budget, CLI secret isolation, and planner model override (`model` input, then `PLAN_MODEL`, then `stages.plan.model`).
- Installer `--test-command` / `--coder`, cursor fallback on code/fix, Stage 8 workflow path check, and `factory_ref: v1.1.1` on generated callers.

## [1.1.0] - 2026-12-16

### Added
- Tier 1 GitHub-only installer pin, QA workflow, and Gemini CLI coder path for plan → code → review → QA.

## [1.0.1] - 2026-12-14

### Fixed
- Installer origin and release-asset pin for GitHub Releases (`install.sh` no longer embeds a Vercel hostname).

## [1.0.0] - 2026-12-11

First public open-source release of **Agent Factory** (`ankul01/agent-factory`), a $0-capable AI software factory combining a Next.js 16 control plane, a Python `factory-engine`, and reusable GitHub Actions workflows.

### Added
- **Tier-1 (GitHub-only, $0) & Tier-2 (Control Plane, $0) modes:** Run the full Plan → Approve → Code → Review → Fix pipeline purely on GitHub Actions (`GITHUB_TOKEN` + one free LLM key), or pair it with the Next.js 16 + Drizzle + Neon Postgres dashboard on Vercel Hobby (`OS-01`, `OS-06`, Tier-1 verification).
- **Pluggable coder routing & multi-provider fallback (`OS-02`):** Per-stage `provider`, `model`, `timeout_sec`, and ordered `fallback` chains in `.agent-factory.yml`, supporting `$0` free/local models (`gemini`, `groq`, `gemini_cli`, `ollama`, `custom_cli`) as well as `cursor` (Cursor Pro), `openai`, `openrouter`, `nvidia`, and `openai_compatible`.
- **Local LLM & custom CLI adapters (`OS-08`):** First-class `ollama` (`OLLAMA_BASE_URL`) and `custom_cli` (`CUSTOM_CODER_CMD`) adapters with bounded timeouts and offline tests, documented in [Local models and custom CLIs](docs/guides/local-models-and-coders.md).
- **Repository primitives & ADR guardrails (`OS-05`):** Fail-closed validation of `.agent-factory/primitives.yaml` and `docs/decisions/NNNN-*.md` (`active` and `superseded` ADRs) via `factory-engine check-primitives`, plus bounded prompt injection into `planner`, `revise`, `coder`, and `review` stages ([Repository primitives and ADRs](docs/guides/repo-primitives.md)).
- **One-level AI plan document review (`OS-09`):** `factory-engine review-plan` reviews `plan/*` PRs touching `docs/plans/**` using `stages.review` and deterministic protected-path/missing-path checks without auto-merging or looping.
- **Agent analytics & backlog console (`OS-04`):** Dedicated `/analytics` and `/backlog` routes with per-stage model/provider attribution and analytics across `plan_runs`, `coding_tasks`, and `review_runs`.
- **Open-source hygiene & onboarding (`OS-06`):** MIT `LICENSE`, `.env.example`, `CONTRIBUTING.md`, `SECURITY.md`, one-click Vercel Deploy button, empty-project **Add / Bootstrap Project** onboarding flow, and `@v1`-pinned reusable workflow templates in `getBootstrapTemplates`.
- **Community templates:** `.github/ISSUE_TEMPLATE/{bug_report.yml,feature_request.yml,config.yml}` and `.github/PULL_REQUEST_TEMPLATE.md`.

### Security
- **Secret guards & PR templates (`OS-03`):** Deterministic PR-diff secret scanning via `secret_scan.py` (separate from pre-commit `protected_paths` enforcement), constant-time HMAC-SHA256 webhook verification (`crypto.timingSafeEqual`) and callback bearer validation (`ORCHESTRATOR_CALLBACK_SECRET`), credential scrubbing before error truncation, and fail-closed protected-path enforcement (`.github/workflows/**`, `.agent-factory.yml`).
