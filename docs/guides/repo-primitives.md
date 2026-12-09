# Repository primitives and ADRs

This page documents the **OS-05** contract for optional target-repository catalogs. Reading this guide does not change engine behavior by itself; it describes what `factory-engine` already enforces when stages run.

## Optional `primitives.yaml`

Target repositories may ship `.agent-factory/primitives.yaml` at the repo root. The engine loads it from the **target** checkout (`--target-dir`), not from the factory checkout.

If the file is missing, validation succeeds: planners and coders receive an **empty** primitives prompt block and no warning is printed.

## Domain fields

Each entry under `domains` describes a bounded area of the codebase:

- **`id`** — stable slug for the domain.
- **`name`** — short human title.
- **`description`** — what the domain owns.
- **`paths`** — relative globs to files the domain covers. Absolute paths, a leading `~`, and `..` segments are rejected.
- **`invariants`** (optional) — bullet rules agents must respect.
- **`adrs`** (optional) — repo-relative paths to Markdown decision records.

## Architecture Decision Records (ADRs)

ADRs live as immediate children of `docs/decisions/`, named `NNNN-*.md` where `NNNN` is four digits. Frontmatter **`status`** must be exactly `active` or `superseded`.

Duplicate four-digit prefixes fail validation even when `primitives.yaml` is absent. The rendered prompt block includes each linked **`active`** ADR once and omits **`superseded`** records. Included content is taken from bullets under **Decision**, **Constraints**, and **Do Not** headings in those files.

## CLI: `check-primitives`

Validate a checkout without calling an LLM:

```bash
cd engine
uv run factory-engine check-primitives --target-dir /path/to/target-repo
```

Requires Python 3.12 and `uv` (script entry `factory-engine` in `engine/pyproject.toml`).

- **Success** (including a missing file): prints `[factory-engine] check-primitives ok` to stdout and exits `0`.
- **`PrimitivesValidationError`**: prints `[factory-engine] check-primitives failed: ...` to stderr and exits `1`.

This repository's CI does not yet invoke `check-primitives` from workflows; run it locally or in your target repo's pipeline when you adopt primitives.

## Fail-closed validation

An invalid catalog or a duplicate `NNNN-` ADR prefix raises **`PrimitivesValidationError`** before any LLM call or coder dispatch on **`plan`**, **`revise`**, **`trigger-coder`**, and **`review`**. During **review**, if a deterministic secret scan already found a violation, that finding is posted first; invalid primitives still block model-based approval.

## Prompt block (`<= 4000` characters)

When the selection is non-empty, stages inject a block that starts with:

`### Repository Primitives and ADR Constraints`

The same block is added to planner, revise, coder, and review prompts. The assembled text is always **at most 4000 characters**. If content would exceed that limit, the block ends with `...[primitives context truncated]...`. When nothing is selected, the section is omitted entirely.

## Further reading

- [SECURITY.md](../../SECURITY.md)
- [CONTRIBUTING.md](../../CONTRIBUTING.md)