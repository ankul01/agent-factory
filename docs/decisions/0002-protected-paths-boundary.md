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