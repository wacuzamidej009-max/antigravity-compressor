"""ProjectRegistry: multi-project registry and instant context switching."""

from __future__ import annotations

import json
import os
import time
from dataclasses import asdict, dataclass
from pathlib import Path

_STACK_HINTS: dict[str, str] = {
    ".py": "Python",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
    ".js": "JavaScript",
    ".jsx": "JavaScript",
    ".go": "Go",
    ".rs": "Rust",
    ".sql": "SQL",
    ".graphql": "GraphQL",
    ".gql": "GraphQL",
}

_DEFAULT_SKILLS: dict[str, str] = {
    "pony-diff.md": (
        "[SKILL: pony-diff]\n"
        "Emit only minimal `FILE: path` + `<<<<<<< SEARCH / ======= / >>>>>>> REPLACE` blocks or unified diff.\n"
        "Include 2-3 unique context lines; never rewrite unchanged functions.\n"
    ),
    "sec-audit.md": (
        "[SKILL: sec-audit]\n"
        "Audit paths with `Path.resolve().is_relative_to(root)`. Never log secrets or interpolate shell commands.\n"
    ),
    "docs-clean.md": (
        "[SKILL: docs-clean]\n"
        "Write concise factual docs without marketing fluff or filler. Lead with concrete commands and paths.\n"
    ),
}


@dataclass
class ProjectEntry:
    alias: str
    root_path: str
    stack: list[str]
    git_branch: str
    last_used_ts: float


class ProjectRegistry:
    """Stores registered local repositories and manages active project switching."""

    def __init__(self, registry_file: Path | None = None) -> None:
        default_path = Path.home() / ".antigravity-commander" / "projects.json"
        self.registry_file = (registry_file or default_path).resolve()

    def _load(self) -> dict:
        if not self.registry_file.is_file():
            return {"active": None, "projects": {}}
        try:
            return json.loads(self.registry_file.read_text(encoding="utf-8", errors="replace"))
        except Exception:
            return {"active": None, "projects": {}}

    def _save(self, data: dict) -> None:
        self.registry_file.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self.registry_file.with_suffix(self.registry_file.suffix + ".tmp")
        tmp_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp_path, self.registry_file)

    @staticmethod
    def _detect_git_branch(repo_root: Path) -> str:
        head_file = repo_root / ".git" / "HEAD"
        if not head_file.is_file():
            return "no-git"
        content = head_file.read_text(encoding="utf-8", errors="replace").strip()
        if content.startswith("ref: refs/heads/"):
            return content.removeprefix("ref: refs/heads/")
        return content[:10] or "detached"

    @staticmethod
    def _detect_stack(repo_root: Path) -> list[str]:
        found: set[str] = set()
        ignored = {
            ".git",
            ".venv",
            "venv",
            "node_modules",
            "__pycache__",
            ".antigravity",
            "dist",
            "build",
            "target",
        }
        checked = 0
        for dirpath, dirnames, filenames in os.walk(str(repo_root), topdown=True):
            dirnames[:] = [d for d in dirnames if d not in ignored]
            # Limit walk depth to 3 levels for fast stack detection on huge monorepos
            rel_depth = Path(dirpath).relative_to(repo_root).parts
            if len(rel_depth) >= 3:
                dirnames[:] = []
            for fname in filenames:
                dot = fname.rfind(".")
                if dot != -1:
                    lang = _STACK_HINTS.get(fname[dot:].lower())
                    if lang:
                        found.add(lang)
                checked += 1
                if checked >= 300:
                    return sorted(found) or ["Generic"]
        return sorted(found) or ["Generic"]

    @staticmethod
    def _ensure_workspace_files(repo_root: Path, alias: str, stack: list[str]) -> None:
        ag_dir = repo_root / ".antigravity"
        skills_dir = ag_dir / "skills"
        skills_dir.mkdir(parents=True, exist_ok=True)

        state_file = ag_dir / "STATE.md"
        if not state_file.is_file():
            state_file.write_text(
                f"# Project: {alias}\nStack: {', '.join(stack)}\nActive tasks:\n"
                "- [ ] Initialized via Antigravity Commander\n",
                encoding="utf-8",
            )
        napkin_file = ag_dir / "NAPKIN.md"
        if not napkin_file.is_file():
            napkin_file.write_text("", encoding="utf-8")

        for skill_name, body in _DEFAULT_SKILLS.items():
            skill_path = skills_dir / skill_name
            if not skill_path.is_file():
                skill_path.write_text(body, encoding="utf-8")

    def register_project(
        self,
        path: Path,
        alias: str | None = None,
        auto_init: bool = True,
    ) -> ProjectEntry:
        root = path.resolve()
        if not root.is_dir():
            raise FileNotFoundError(f"Project directory not found: {root}")
        project_alias = (alias or root.name).strip()
        stack = self._detect_stack(root)
        branch = self._detect_git_branch(root)
        if auto_init:
            self._ensure_workspace_files(root, project_alias, stack)
        entry = ProjectEntry(
            alias=project_alias,
            root_path=str(root),
            stack=stack,
            git_branch=branch,
            last_used_ts=time.time(),
        )
        data = self._load()
        data["projects"][project_alias] = asdict(entry)
        if not data.get("active"):
            data["active"] = project_alias
        self._save(data)
        return entry

    def switch_project(self, alias_or_path: str) -> ProjectEntry:
        data = self._load()
        projects = data.get("projects", {})
        target_key: str | None = None
        if alias_or_path in projects:
            target_key = alias_or_path
        else:
            norm = str(Path(alias_or_path).resolve())
            for key, item in projects.items():
                if item.get("root_path") == norm:
                    target_key = key
                    break
        if not target_key:
            raise KeyError(f"Project not registered: {alias_or_path}")
        item = projects[target_key]
        root = Path(item["root_path"])
        item["git_branch"] = self._detect_git_branch(root)
        item["stack"] = self._detect_stack(root) if root.is_dir() else item.get("stack", ["Generic"])
        item["last_used_ts"] = time.time()
        data["active"] = target_key
        self._save(data)
        return ProjectEntry(**item)

    def remove_project(self, alias: str) -> bool:
        data = self._load()
        projects = data.get("projects", {})
        if alias not in projects:
            return False
        del projects[alias]
        if data.get("active") == alias:
            remaining = sorted(
                projects.items(),
                key=lambda kv: float(kv[1].get("last_used_ts", 0.0)),
                reverse=True,
            )
            data["active"] = remaining[0][0] if remaining else None
        self._save(data)
        return True

    def get_active(self) -> ProjectEntry | None:
        data = self._load()
        active_key = data.get("active")
        if not active_key or active_key not in data.get("projects", {}):
            return None
        return ProjectEntry(**data["projects"][active_key])

    def list_projects(self) -> list[ProjectEntry]:
        data = self._load()
        items = [ProjectEntry(**v) for v in data.get("projects", {}).values()]
        return sorted(items, key=lambda e: e.last_used_ts, reverse=True)
