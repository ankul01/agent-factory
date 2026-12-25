# Skill: Python Factory Engine (`engine-python`)

Use this skill when planning, implementing, or reviewing changes confined to the Python `engine/` package (GitHub Actions stage runners, LLM adapters, planning DAG, coders).

## Stack & Layout
- **Python 3.12**, **`uv`** for deps/lockfile, **Pydantic v2** models, **`httpx`** for HTTP, **`pytest`** + **`respx`** for tests, **`ruff`** for lint/format.
- Stage entrypoints live under `engine/factory_engine/stages/`; shared libs under `engine/factory_engine/` (config, LLM, GitHub, planning, coders, prompts).
- Tests live under `engine/tests/` and must run **100% offline** (mock HTTP/subprocess; use `tmp_path` for filesystem).

## Scope & Minimal Diff
- Implement only acceptance criteria from the approved plan; stop when verification passes.
- Edit only files named in the plan / `owned_paths`; no new helpers, barrels, or abstractions unless the plan names them (test files that mirror the plan are allowed).
- No drive-by refactors, import reordering, or reformatting outside required lines.
- No speculative CLI flags, env knobs, migrations, or future-proofing hooks.

## Engineering Rules
- **Workspace containment:** All git and file mutations target `--target-dir` only; never write outside it. Resolve paths and assert `is_relative_to(target_dir)` before writes in stages.
- **Config injection:** Keep `stages/*.py` free of direct `os.environ` reads—load via `FactoryConfig` / explicit parameters and pass clients (GitHub, LLM, HTTP) into call sites.
- **HTTP resilience:** Every `httpx` call uses an explicit `httpx.Timeout`; retry only bounded transient failures (`429`, `5xx`, timeouts); fail over immediately on fatal codes (`400`, `401`, `403`, `404`, `410`) or empty LLM content.
- **Secrets:** Never log tokens, API keys, webhook secrets, or full auth headers; scrub sensitive substrings from error messages shown to users.
- **Pagination:** When listing GitHub or other REST resources to enforce caps, paginate with a bounded `max_pages` and terminate safely when a page is empty.
- **Language-agnostic defaults:** Do not hardcode target-repo stacks (Java paths, specific health URLs) into `config.py` defaults—target overrides belong in each repo's `.agent-factory.yml`.

## Verification Gate
```bash
cd engine && uv run ruff check . && uv run pytest -v
```

Run this before opening a PR whenever `engine/**` changes.