"""ConversationDeltaCompactor: folds stale assistant/tool messages in proxy messages[]."""

from __future__ import annotations

import re

_FILE_HINT_RE = re.compile(r"[\w./-]+\.(?:py|ts|tsx|js|go|rs|toml|sql|json|md)")


class ConversationDeltaCompactor:
    """Folds verbose historical assistant/tool turns without mutating system prefix or recent tail."""

    def __init__(self, keep_recent_messages: int = 4, fold_min_chars: int = 350) -> None:
        self.keep_recent_messages = keep_recent_messages
        self.fold_min_chars = fold_min_chars

    @staticmethod
    def _summarize_message(role: str, content: str) -> str:
        files = sorted(set(_FILE_HINT_RE.findall(content)))[:4]
        first_line = next((ln.strip() for ln in content.splitlines() if ln.strip()), "")[:90]
        if "<<<<<<< SEARCH" in content or "+++ b/" in content:
            kind = "patch"
        elif "Traceback" in content or "FAILED" in content:
            kind = "error_log"
        else:
            kind = "text"
        file_part = f" files={','.join(files)}" if files else ""
        return f"[FOLDED role={role} type={kind}{file_part} orig_chars={len(content)}] {first_line}"

    def compact_messages(self, messages: list[dict]) -> list[dict]:
        if len(messages) <= self.keep_recent_messages + 1:
            return messages
        cutoff = len(messages) - self.keep_recent_messages
        compacted: list[dict] = []
        for idx, msg in enumerate(messages):
            role = msg.get("role", "")
            content = msg.get("content", "")
            if role == "system" or idx >= cutoff or not isinstance(content, str):
                compacted.append(msg)
                continue
            if role in {"assistant", "tool"} and len(content) >= self.fold_min_chars:
                new_msg = dict(msg)
                new_msg["content"] = self._summarize_message(role, content)
                compacted.append(new_msg)
            else:
                compacted.append(msg)
        return compacted
