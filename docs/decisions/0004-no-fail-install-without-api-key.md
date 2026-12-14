---
status: active
---

# 0004 — No-fail install without API key

## Decision

Running `install.sh` **without** providing an API key must **never** fail, exit non-zero, or block the developer — in **strict mode**, **placeholder mode** (`--placeholder-secret`), or **non-interactive `--yes` mode**. The installer completes all scaffold and GitHub configuration stages, then prints an explicit **Stage 8** notice to add or replace the provider secret under **GitHub Repo Settings → Secrets and variables → Actions** before the first `planner.yml` run.

## Context

Onboarding feedback showed that requiring an API key before scaffolding workflows aborts installation unnecessarily and erodes trust when developers pipe a remote installer into `sh`. Tier 1 targets a single free provider key configured in GitHub Actions, not in the install script or target git history.

## Alternatives considered

1. **Hard-fail when no key is provided** — Rejected: blocks zero-friction `curl | sh` adoption and wastes completed preflight work.
2. **Blocking interactive prompt that aborts when skipped** — Rejected: breaks CI-style `--yes` installs and non-tty automation.
3. **Deferred-key completion with GitHub Settings notification plus workflow preflight guard** — **Chosen**: install always succeeds; workflows fail fast with a Settings link when secrets are empty or `REPLACE_ME_*` placeholders.

## Consequences

- Smooth Tier 1 onboarding in strict, placeholder, and `--yes` modes without ever writing raw keys to disk from argv.
- Reusable workflows include a small preflight guard (`empty` or `REPLACE_ME_*`) so first planner runs fail loudly with the exact secret name and Settings URL instead of opaque HTTP 401 errors.
- Install-time placeholder secrets (`--placeholder-secret`) reserve a slot but still require manual replacement before production planner runs.

## Do Not

- Do not accept API key values as CLI flags, URL query parameters, or committed files in the target repository.
- Do not treat `pass show …` or password-manager CLIs as the default key path in help text (optional advanced tip only).
