"""StateCompactorAgent: semantic Jaccard deduplication of NAPKIN.md and milestone folding of STATE.md."""

from __future__ import annotations

import re

_TOKEN_RE = re.compile(r"[a-zA-Zа-яА-Я0-9_./:-]+")


class StateCompactorAgent:
    """Compacts STATE.md and deduplicates NAPKIN.md rules within strict character budgets."""

    def __init__(
        self,
        max_state_chars: int = 1500,
        max_napkin_chars: int = 600,
        similarity_threshold: float = 0.72,
    ) -> None:
        self.max_state_chars = max_state_chars
        self.max_napkin_chars = max_napkin_chars
        self.similarity_threshold = similarity_threshold

    @staticmethod
    def _token_set(line: str) -> set[str]:
        return {t.lower() for t in _TOKEN_RE.findall(line) if len(t) > 1}

    @classmethod
    def _jaccard(cls, a: str, b: str) -> float:
        ta, tb = cls._token_set(a), cls._token_set(b)
        if not ta or not tb:
            return 0.0
        return len(ta & tb) / len(ta | tb)

    def compact_napkin(self, napkin_text: str) -> str:
        """Retains the freshest unique ERR_PATTERN -> FIX_RULE lines within budget."""
        raw_lines = [line.strip() for line in napkin_text.splitlines() if line.strip()]
        deduped_rev: list[str] = []
        for line in reversed(raw_lines):
            if any(self._jaccard(line, kept) >= self.similarity_threshold for kept in deduped_rev):
                continue
            deduped_rev.append(line)

        result: list[str] = []
        total = 0
        for line in deduped_rev:
            if total + len(line) + 1 > self.max_napkin_chars:
                break
            result.append(line)
            total += len(line) + 1
        return "\n".join(reversed(result))

    def compact_state(self, state_text: str) -> str:
        """Folds completed [x] items into [COMPLETED_MILESTONES] when approaching budget."""
        if len(state_text) <= self.max_state_chars:
            return state_text.strip()

        active_lines: list[str] = []
        completed_items: list[str] = []
        for raw in state_text.splitlines():
            stripped = raw.strip()
            if stripped.startswith(("- [x]", "* [x]", "- [X]", "* [X]")):
                item = stripped[5:].strip().split("—")[0].strip()
                if item:
                    completed_items.append(item)
            else:
                active_lines.append(raw)

        compact_body = "\n".join(active_lines).strip()
        if completed_items:
            milestone_line = "[COMPLETED_MILESTONES] " + "; ".join(completed_items[-8:])
            compact_body = f"{compact_body}\n\n{milestone_line}".strip()

        if len(compact_body) > self.max_state_chars:
            compact_body = compact_body[: self.max_state_chars - 3].rstrip() + "..."
        return compact_body
