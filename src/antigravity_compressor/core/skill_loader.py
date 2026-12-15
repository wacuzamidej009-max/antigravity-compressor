"""LazySkillLoader: injects at most 1 atomic micro-skill (<= 400 chars) by task keywords."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

_SKILL_KEYWORDS: dict[str, tuple[str, ...]] = {
    "sec-audit": (
        "security",
        "audit",
        "vulnerability",
        "secret",
        "token",
        "auth",
        "jwt",
        "sql injection",
        "xss",
        "traversal",
        "безопасност",
        "уязвим",
        "аудит",
        "секрет",
    ),
    "docs-clean": (
        "readme",
        "docs",
        "documentation",
        "changelog",
        "release notes",
        "commit message",
        "документац",
        "описан",
        "релиз",
    ),
    "pony-diff": (
        "fix",
        "bug",
        "refactor",
        "patch",
        "add",
        "update",
        "test",
        "исправ",
        "почин",
        "добав",
        "обнов",
        "рефактор",
        "патч",
    ),
}


@dataclass(frozen=True)
class LoadedSkill:
    name: str
    content: str


class LazySkillLoader:
    """Loads at most one compact micro-skill from .antigravity/skills/ based on task text."""

    def __init__(self, repo_root: Path, max_skill_chars: int = 400) -> None:
        self.skills_dir = repo_root.resolve() / ".antigravity" / "skills"
        self.max_skill_chars = max_skill_chars

    def select_skill(self, task_text: str) -> LoadedSkill | None:
        if not self.skills_dir.is_dir():
            return None
        lower = task_text.lower()

        # Priority order: sec-audit -> docs-clean -> pony-diff
        chosen_name: str | None = None
        for skill_name in ("sec-audit", "docs-clean", "pony-diff"):
            keywords = _SKILL_KEYWORDS[skill_name]
            if any(kw in lower for kw in keywords):
                candidate = self.skills_dir / f"{skill_name}.md"
                if candidate.is_file():
                    chosen_name = skill_name
                    break

        if chosen_name is None:
            fallback = self.skills_dir / "pony-diff.md"
            if fallback.is_file():
                chosen_name = "pony-diff"

        if chosen_name is None:
            return None

        raw = (self.skills_dir / f"{chosen_name}.md").read_text(encoding="utf-8", errors="replace").strip()
        if not raw:
            return None
        if len(raw) > self.max_skill_chars:
            raw = raw[: self.max_skill_chars - 3].rstrip() + "..."
        return LoadedSkill(name=chosen_name, content=raw)
