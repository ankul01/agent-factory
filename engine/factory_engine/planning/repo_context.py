"""Bounded repository context snippets for planner grounding."""

from __future__ import annotations

import fnmatch
import re
from pathlib import Path

MAX_REPO_CONTEXT_CHARS = 80_000
MAX_FILE_CHARS = 24_000
# Worst-case UTF-8 byte-to-char ratio used to short-circuit oversized files before reading.
_MAX_UTF8_BYTES_PER_CHAR = 4

_SAFE_EXTENSIONS: frozenset[str] = frozenset(
    {".ts", ".tsx", ".js", ".jsx", ".py", ".md", ".json", ".yml", ".yaml", ".toml"}
)

_SECRET_FILE_PATTERNS: tuple[str, ...] = (
    ".env",
    ".env.*",
    "*.key",
    "*.pem",
    "*.crt",
    "*.secret",
)

_ANCHOR_REL_PATHS: tuple[str, ...] = (
    "package.json",
    "pyproject.toml",
    "engine/pyproject.toml",
    "src/db/schema.ts",
    ".agent-factory.yml",
    "AGENTS.md",
)

_TREE_ROOT_PREFIXES: tuple[str, ...] = ("src", "engine", "app")

_PATH_LIKE_RE = re.compile(
    r"`([^`\n]+)`|(?:\b)([a-zA-Z0-9_.-]+(?:/[a-zA-Z0-9_.-]+)+\.(?:ts|tsx|js|jsx|py|md|yml|yaml|json))"
)


def _is_secret_path(rel_path: str) -> bool:
    name = Path(rel_path).name.lower()
    return any(fnmatch.fnmatch(name, pattern) for pattern in _SECRET_FILE_PATTERNS)


def _is_allowed_context_path(rel_path: str) -> bool:
    if _is_secret_path(rel_path):
        return False
    return Path(rel_path).suffix.lower() in _SAFE_EXTENSIONS


def _safe_read_snippet(target_root: Path, rel_path: str, *, max_chars: int) -> str | None:
    clean = rel_path.replace("\\", "/").lstrip("./")
    if not clean or clean.startswith(".."):
        return None
    if not _is_allowed_context_path(clean):
        return None
    full = (target_root / clean).resolve()
    if not full.is_relative_to(target_root) or not full.is_file():
        return None
    if full.stat().st_size > max_chars * _MAX_UTF8_BYTES_PER_CHAR:
        text = full.read_text(encoding="utf-8", errors="replace")[:max_chars]
        return f"{text}\n\n...[truncated — file exceeds planner context budget]...\n"
    text = full.read_text(encoding="utf-8", errors="replace")
    if len(text) > max_chars:
        return f"{text[:max_chars]}\n\n...[truncated at {max_chars} characters]...\n"
    return text


def _paths_from_requirement(requirement: str) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    for match in _PATH_LIKE_RE.finditer(requirement):
        raw = (match.group(1) or match.group(2) or "").strip()
        norm = raw.replace("\\", "/").lstrip("./")
        if not norm or norm.startswith("http"):
            continue
        if norm not in seen:
            seen.add(norm)
            ordered.append(norm)
    return ordered


def _shallow_tree_listing(target_root: Path, *, max_lines: int = 120) -> str:
    lines: list[str] = []
    for prefix in _TREE_ROOT_PREFIXES:
        root = target_root / prefix
        if not root.is_dir():
            continue
        lines.append(f"{prefix}/")
        try:
            entries = sorted(root.rglob("*"), key=lambda p: str(p).lower())
        except OSError:
            continue
        for path in entries:
            if path.is_dir():
                continue
            try:
                rel = path.relative_to(target_root).as_posix()
            except ValueError:
                continue
            skip_dirs = {".git", "node_modules", ".next", "dist", "__pycache__"}
            if any(part in skip_dirs for part in path.parts):
                continue
            if not _is_allowed_context_path(rel):
                continue
            lines.append(f"  {rel}")
            if len(lines) >= max_lines:
                lines.append("  ...[tree listing truncated]")
                return "\n".join(lines) + "\n"
    return "\n".join(lines) + ("\n" if lines else "")


def build_planner_repo_context(
    target_dir: Path | str,
    requirement: str,
    *,
    max_total_chars: int = MAX_REPO_CONTEXT_CHARS,
) -> str:
    """
  Collect bounded filesystem context so planner grounding rules can cite real symbols.

  Includes anchor manifests/schema files, requirement-referenced paths, and a shallow
  file listing under common source roots when present.
  """
    target_root = Path(target_dir).resolve()
    sections: list[str] = []
    budget = max_total_chars

    def _append_section(title: str, body: str) -> None:
        nonlocal budget
        block = f"### {title}\n```\n{body.rstrip()}\n```\n"
        if len(block) > budget:
            block = block[: budget - 80] + "\n...[context budget exhausted]...\n```\n"
            budget = 0
        else:
            budget -= len(block)
        sections.append(block)

    listed_paths: set[str] = set()

    for rel in _ANCHOR_REL_PATHS:
        snippet = _safe_read_snippet(target_root, rel, max_chars=min(MAX_FILE_CHARS, budget))
        if snippet is None:
            continue
        listed_paths.add(rel)
        _append_section(f"File: {rel}", snippet)
        if budget <= 0:
            break

    if budget > 0:
        for rel in _paths_from_requirement(requirement):
            if rel in listed_paths:
                continue
            if not _is_allowed_context_path(rel):
                clean = rel.replace("\\", "/").lstrip("./")
                candidate = (
                    (target_root / clean).resolve()
                    if clean and not clean.startswith("..")
                    else None
                )
                if _is_secret_path(rel) or (
                    candidate is not None
                    and candidate.is_relative_to(target_root)
                    and candidate.is_file()
                ):
                    listed_paths.add(rel)
                    _append_section(f"File: {rel}", "...[skipped confidential file]...")
                    if budget <= 0:
                        break
                continue
            snippet = _safe_read_snippet(
                target_root, rel, max_chars=min(MAX_FILE_CHARS, budget)
            )
            if snippet is None:
                continue
            listed_paths.add(rel)
            _append_section(f"File: {rel}", snippet)
            if budget <= 0:
                break

    if budget > 0:
        tree = _shallow_tree_listing(target_root)
        if tree.strip():
            _append_section("Repository file listing (partial)", tree)

    if not sections:
        return (
            "### Repository Context\n"
            "_No readable anchor files were found in the target checkout. "
            "Ground plans only on paths and symbols explicitly named in the requirement "
            "or mark symbols as assumptions when unavailable._\n"
        )

    header = (
        "### Repository Context\n"
        "Use only symbols, dependencies, and paths evidenced in the snippets below. "
        "Do not invent schema columns, env vars, or packages not shown here.\n\n"
    )
    return header + "\n".join(sections)