"""Optional `.agent-factory/primitives.yaml` catalog and ADR constraint rendering."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

PRIMITIVES_REL = ".agent-factory/primitives.yaml"
DECISIONS_DIR = "docs/decisions"
MAX_PRIMITIVES_CONTEXT_CHARS = 4000
TRUNCATION_MARKER = "...[primitives context truncated]..."
ADR_NAME_RE = re.compile(r"^(\d{4})-.+\.md$")
_DOMAIN_ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_MAX_ADR_READ_CHARS = 65_536
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")


class PrimitivesValidationError(ValueError):
    """Raised when primitives catalog or ADR layout is invalid."""


class DomainPrimitive(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    description: str
    paths: list[str]
    invariants: list[str] = Field(default_factory=list)
    adrs: list[str] = Field(default_factory=list)

    @field_validator("id")
    @classmethod
    def _validate_id(cls, value: str) -> str:
        if not _DOMAIN_ID_RE.match(value):
            raise ValueError(f"invalid domain id: {value!r}")
        return value

    @field_validator("name", "description")
    @classmethod
    def _non_empty_stripped(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("must be non-empty after strip")
        return stripped

    @field_validator("paths")
    @classmethod
    def _validate_paths(cls, paths: list[str]) -> list[str]:
        if not paths:
            raise ValueError("paths must contain at least one entry")
        normalized: list[str] = []
        for entry in paths:
            stripped = entry.strip()
            if not stripped:
                raise ValueError("paths entry must be non-blank after strip")
            _reject_unsafe_path_segment(stripped, "paths")
            normalized.append(stripped)
        return normalized

    @field_validator("adrs")
    @classmethod
    def _validate_adrs_entries(cls, adrs: list[str]) -> list[str]:
        normalized: list[str] = []
        for entry in adrs:
            stripped = entry.strip()
            if not stripped:
                raise ValueError("adrs entry must be non-blank after strip")
            _reject_unsafe_path_segment(stripped, "adrs")
            normalized.append(stripped.replace("\\", "/"))
        return normalized


class PrimitivesCatalog(BaseModel):
    model_config = ConfigDict(extra="forbid")

    domains: list[DomainPrimitive] = Field(default_factory=list)

    @model_validator(mode="after")
    def _unique_domain_ids(self) -> PrimitivesCatalog:
        seen: set[str] = set()
        for domain in self.domains:
            if domain.id in seen:
                raise ValueError(f"duplicate domain id: {domain.id}")
            seen.add(domain.id)
        return self


def _reject_unsafe_path_segment(path: str, field: str) -> None:
    norm = path.replace("\\", "/")
    if norm.startswith("~"):
        raise ValueError(f"{field} entry must not start with ~: {path!r}")
    if Path(norm).is_absolute():
        raise ValueError(f"{field} entry must be relative: {path!r}")
    if "/../" in f"/{norm}/" or norm.startswith("../") or norm.endswith("/..") or norm == "..":
        raise ValueError(f"{field} entry must not contain .. segment: {path!r}")


def compile_glob(pattern: str) -> re.Pattern[str]:
    """Compile a POSIX glob pattern (supporting `**`) into an anchored regex."""
    norm = pattern.strip().replace("\\", "/").removeprefix("./")
    parts: list[str] = ["^"]
    i = 0
    n = len(norm)
    while i < n:
        ch = norm[i]
        if ch == "*":
            if i + 1 < n and norm[i + 1] == "*":
                if i + 2 < n and norm[i + 2] == "/":
                    parts.append("(?:.*/)?")
                    i += 3
                    continue
                parts.append(".*")
                i += 2
                continue
            parts.append("[^/]*")
        elif ch == "?":
            parts.append("[^/]")
        else:
            parts.append(re.escape(ch))
        i += 1
    parts.append("$")
    return re.compile("".join(parts))


def _split_frontmatter(text: str) -> tuple[dict[str, object] | None, str]:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return None, text
    end_idx: int | None = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end_idx = idx
            break
    if end_idx is None:
        return None, text
    fm_text = "\n".join(lines[1:end_idx])
    body = "\n".join(lines[end_idx + 1 :])
    try:
        loaded = yaml.safe_load(fm_text)
    except yaml.YAMLError:
        return None, body
    if loaded is None:
        return {}, body
    if not isinstance(loaded, dict):
        return None, body
    return loaded, body


def _read_adr_file(adr_path: Path, target_root: Path, repo_rel: str) -> tuple[str, str]:
    resolved = adr_path.resolve()
    if not resolved.is_relative_to(target_root.resolve()):
        raise PrimitivesValidationError(
            f"ADR path escapes target_dir: {repo_rel}"
        )
    if not resolved.is_file():
        raise PrimitivesValidationError(f"missing ADR file: {repo_rel}")
    with resolved.open(encoding="utf-8", errors="replace") as handle:
        raw = handle.read(_MAX_ADR_READ_CHARS)
    if raw.startswith("\ufeff"):
        raw = raw[1:]
    frontmatter, body = _split_frontmatter(raw)
    if frontmatter is None:
        raise PrimitivesValidationError(
            f"ADR frontmatter missing or invalid: {repo_rel}"
        )
    status = frontmatter.get("status")
    if status not in ("active", "superseded"):
        raise PrimitivesValidationError(
            f"ADR status must be active or superseded: {repo_rel}"
        )
    return str(status), body


def _extract_adr_bullets(body: str) -> list[str]:
    allowed = frozenset({"Decision", "Constraints", "Do Not"})
    bullets: list[str] = []
    in_section = False
    for line in body.splitlines():
        heading = _HEADING_RE.match(line)
        if heading:
            level = len(heading.group(1))
            title = heading.group(2).strip()
            in_section = level == 2 and title in allowed
            continue
        if not in_section:
            continue
        stripped = line.strip()
        if stripped.startswith("- "):
            bullets.append(stripped)
        elif stripped.startswith("* "):
            bullets.append("- " + stripped[2:])
    return bullets


def _scan_duplicate_adr_prefixes(target_root: Path) -> None:
    decisions_dir = target_root / DECISIONS_DIR
    if not decisions_dir.is_dir():
        return
    by_prefix: dict[str, list[str]] = {}
    for child in decisions_dir.iterdir():
        if not child.is_file() or child.suffix != ".md":
            continue
        match = ADR_NAME_RE.match(child.name)
        if not match:
            continue
        prefix = match.group(1)
        by_prefix.setdefault(prefix, []).append(child.name)
    for prefix, names in by_prefix.items():
        if len(names) >= 2:
            sorted_names = ", ".join(sorted(names))
            raise PrimitivesValidationError(
                f"duplicate ADR prefix {prefix}: {sorted_names}"
            )


def _load_catalog_file(target_root: Path) -> PrimitivesCatalog | None:
    catalog_path = target_root / PRIMITIVES_REL
    if not catalog_path.is_file():
        return None
    try:
        raw = catalog_path.read_text(encoding="utf-8", errors="replace")
        data = yaml.safe_load(raw)
    except yaml.YAMLError as exc:
        msg = str(exc)[:300]
        raise PrimitivesValidationError(
            f".agent-factory/primitives.yaml: YAML error: {msg}"
        ) from exc
    if data is None:
        return PrimitivesCatalog()
    if not isinstance(data, dict):
        msg = f"expected mapping root, got {type(data).__name__}"[:300]
        raise PrimitivesValidationError(
            f".agent-factory/primitives.yaml: {msg}"
        )
    try:
        return PrimitivesCatalog.model_validate(data)
    except Exception as exc:  # noqa: BLE001 — pydantic validation
        msg = str(exc)[:300]
        raise PrimitivesValidationError(
            f".agent-factory/primitives.yaml: {msg}"
        ) from exc


def validate_primitives(target_dir: Path) -> PrimitivesCatalog | None:
    """Load and validate optional primitives catalog and ADR numbering under ``target_dir``."""
    target_root = Path(target_dir).resolve()
    catalog = _load_catalog_file(target_root)
    _scan_duplicate_adr_prefixes(target_root)

    if catalog is None:
        return None

    seen_adrs: set[str] = set()
    for domain in catalog.domains:
        for adr_rel in domain.adrs:
            if adr_rel in seen_adrs:
                continue
            seen_adrs.add(adr_rel)
            candidate = (target_root / adr_rel).resolve()
            _reject_unsafe_path_segment(adr_rel, "adrs")
            if not candidate.is_relative_to(target_root):
                raise PrimitivesValidationError(
                    f"ADR path escapes target_dir: {adr_rel}"
                )
            _read_adr_file(candidate, target_root, adr_rel.replace("\\", "/"))

    return catalog


def _collapse_ws(text: str) -> str:
    return " ".join(text.split())


def _glob_static_prefix(pattern: str) -> str:
    norm = pattern.replace("\\", "/").removeprefix("./").rstrip("/")
    for idx, ch in enumerate(norm):
        if ch in ("*", "?"):
            return norm[:idx].rstrip("/")
    return norm


def _paths_share_directory(a: str, b: str) -> bool:
    if a == b:
        return True
    return a.startswith(b + "/") or b.startswith(a + "/")


def _owned_overlaps_glob(owned: str, glob_pattern: str) -> bool:
    norm_owned = owned.replace("\\", "/").removeprefix("./").rstrip("/")
    prefix = _glob_static_prefix(glob_pattern)
    if not prefix:
        return True
    if compile_glob(glob_pattern).match(norm_owned):
        return True
    return _paths_share_directory(norm_owned, prefix)


def _select_domains(
    catalog: PrimitivesCatalog,
    *,
    match_paths: list[str] | None,
    match_mode: Literal["all", "files", "owned"],
) -> list[DomainPrimitive]:
    if not catalog.domains:
        return []
    if match_mode == "all":
        return sorted(catalog.domains, key=lambda d: d.id)
    if match_mode == "files":
        candidates = [
            p.replace("\\", "/").removeprefix("./") for p in (match_paths or [])
        ]
        if not candidates:
            return []
        selected: list[DomainPrimitive] = []
        for domain in catalog.domains:
            if any(
                compile_glob(glob_pat).match(cand)
                for cand in candidates
                for glob_pat in domain.paths
            ):
                selected.append(domain)
        return sorted(selected, key=lambda d: d.id)
    # owned
    owned = [
        p.replace("\\", "/").removeprefix("./").rstrip("/")
        for p in (match_paths or [])
    ]
    if not owned:
        return []
    selected_owned: list[DomainPrimitive] = []
    for domain in catalog.domains:
        if any(
            _owned_overlaps_glob(owned_path, glob_pat)
            for owned_path in owned
            for glob_pat in domain.paths
        ):
            selected_owned.append(domain)
    return sorted(selected_owned, key=lambda d: d.id)


def _apply_truncation(text: str) -> str:
    if len(text) <= MAX_PRIMITIVES_CONTEXT_CHARS:
        return text
    max_prefix = MAX_PRIMITIVES_CONTEXT_CHARS - len(TRUNCATION_MARKER)
    prefix = text[:max_prefix]
    half = len(prefix) // 2
    cut_at = prefix.rfind("\n", half)
    if cut_at != -1:
        prefix = prefix[:cut_at]
    return prefix + TRUNCATION_MARKER


def render_primitives_context(
    target_dir: Path,
    *,
    match_paths: list[str] | None = None,
    match_mode: Literal["all", "files", "owned"] = "all",
) -> str:
    """Render a deterministic primitives + active-ADR block for prompt injection."""
    target_root = Path(target_dir).resolve()
    catalog = validate_primitives(target_root)
    if catalog is None or not catalog.domains:
        return ""

    domains = _select_domains(catalog, match_paths=match_paths, match_mode=match_mode)
    if not domains:
        return ""

    domain_blocks: list[str] = []
    for domain in domains:
        lines = [
            f"#### {domain.id} — {_collapse_ws(domain.name)}",
            _collapse_ws(domain.description),
            "Paths: " + ", ".join(f"`{p}`" for p in domain.paths),
        ]
        inv = [_collapse_ws(i) for i in domain.invariants if i.strip()]
        if inv:
            lines.append("Invariants:")
            lines.extend(f"- {item}" for item in inv)
        domain_blocks.append("\n".join(lines))

    adr_paths: list[str] = []
    seen_adr: set[str] = set()
    for domain in domains:
        for adr in domain.adrs:
            norm = adr.replace("\\", "/")
            if norm not in seen_adr:
                seen_adr.add(norm)
                adr_paths.append(norm)
    adr_paths.sort()

    adr_blocks: list[str] = []
    for adr_rel in adr_paths:
        adr_file = (target_root / adr_rel).resolve()
        status, body = _read_adr_file(adr_file, target_root, adr_rel)
        if status != "active":
            continue
        bullets = _extract_adr_bullets(body)
        if not bullets:
            adr_blocks.append(adr_rel)
        else:
            adr_blocks.append(adr_rel + "\n" + "\n".join(bullets))

    parts: list[str] = [
        "### Repository Primitives and ADR Constraints",
        "\n\n".join(domain_blocks),
    ]
    if adr_blocks:
        parts.append("### Active ADR constraints")
        parts.append("\n\n".join(adr_blocks))

    text = "\n\n".join(parts) + "\n"
    return _apply_truncation(text)