"""Loads archetype skills and optional stage prompt overrides with graceful fallback."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class PromptBundle:
    """Resolved skill and stage prompt texts."""

    archetype_skill: str = ""
    stage_prompt: str = ""


def _read_optional(path: Path) -> str:
    if path.is_file():
        return path.read_text(encoding="utf-8").strip()
    return ""


def load_prompts(
    factory_dir: Path | str,
    archetype: str,
    stage: str,
) -> PromptBundle:
    """
    Load `<factory-dir>/skills/<archetype>.md` and optional
    `<factory-dir>/.agent-factory/prompts/<stage>.md`, falling back to empty
    strings when either file is absent.
    """
    base = Path(factory_dir)
    skill_text = _read_optional(base / "skills" / f"{archetype}.md")
    override = _read_optional(base / ".agent-factory" / "prompts" / f"{stage}.md")
    packaged = _read_optional(Path(__file__).resolve().parent / f"{stage}.md")
    if not packaged:
        packaged = _read_optional(
            base / "engine" / "factory_engine" / "prompts" / f"{stage}.md"
        )
    stage_text = override or packaged
    return PromptBundle(archetype_skill=skill_text, stage_prompt=stage_text)


def load_skill(factory_dir: Path | str, skill_name: str) -> str | None:
    """Load `<factory-dir>/skills/<skill_name>.md` if present and non-empty."""
    clean_name = skill_name.strip()
    if not clean_name or "/" in clean_name or "\\" in clean_name or ".." in clean_name:
        return None
    skills_root = (Path(factory_dir) / "skills").resolve()
    skill_path = (skills_root / f"{clean_name}.md").resolve()
    if not skill_path.is_relative_to(skills_root):
        return None
    text = _read_optional(skill_path)
    return text or None
