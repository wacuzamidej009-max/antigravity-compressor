"""PrefixCacheGuard: freezes [SYSTEM_RULES]+[PROJECT_STATE] for KV-cache hits."""

from __future__ import annotations

import hashlib
import json
import os
import time
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class PrefixEnvelope:
    frozen_prefix: str
    delta_state: str
    prefix_hash: str
    cache_hit: bool


class PrefixCacheGuard:
    """Maintains bit-for-bit static prefix stability under provider KV-cache TTL.

    Tracks both added and removed state lines in [DELTA_STATE] so deletions
    never silently go unnoticed, and persists state atomically.
    """

    def __init__(
        self,
        cache_file: Path,
        ttl_seconds: int = 300,
        flush_delta_chars: int = 600,
    ) -> None:
        self.cache_file = cache_file
        self.ttl_seconds = ttl_seconds
        self.flush_delta_chars = flush_delta_chars

    @staticmethod
    def _sha256(text: str) -> str:
        return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]

    @staticmethod
    def _compute_line_delta(base_state: str, current_state: str) -> str:
        base_lines = [ln for ln in base_state.splitlines() if ln.strip()]
        curr_lines = [ln for ln in current_state.splitlines() if ln.strip()]
        base_set = set(base_lines)
        curr_set = set(curr_lines)

        added = [f"+ {ln}" for ln in curr_lines if ln not in base_set]
        removed = [f"- {ln}" for ln in base_lines if ln not in curr_set]
        return "\n".join(removed + added)

    def _load(self) -> dict:
        if not self.cache_file.is_file():
            return {}
        try:
            return json.loads(self.cache_file.read_text(encoding="utf-8", errors="replace"))
        except Exception:
            return {}

    def _save(self, payload: dict) -> None:
        self.cache_file.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self.cache_file.with_suffix(self.cache_file.suffix + ".tmp")
        tmp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp_path, self.cache_file)

    def build_prefix(
        self,
        system_rules: str,
        current_state: str,
        now: float | None = None,
    ) -> PrefixEnvelope:
        ts = time.time() if now is None else now
        stored = self._load()
        rules_hash = self._sha256(system_rules)
        age = ts - float(stored.get("frozen_at", 0.0))

        if stored and stored.get("rules_hash") == rules_hash and 0 <= age < self.ttl_seconds:
            frozen_state = stored.get("frozen_state", "")
            delta = self._compute_line_delta(frozen_state, current_state)
            if len(delta) <= self.flush_delta_chars:
                stored["cache_hits"] = int(stored.get("cache_hits", 0)) + 1
                self._save(stored)
                frozen_prefix = (
                    f"[SYSTEM_RULES]\n{system_rules.strip()}\n\n"
                    f"[PROJECT_STATE]\n{frozen_state.strip()}"
                )
                return PrefixEnvelope(
                    frozen_prefix=frozen_prefix,
                    delta_state=f"[DELTA_STATE]\n{delta}" if delta else "",
                    prefix_hash=stored["prefix_hash"],
                    cache_hit=True,
                )

        frozen_prefix = (
            f"[SYSTEM_RULES]\n{system_rules.strip()}\n\n"
            f"[PROJECT_STATE]\n{current_state.strip()}"
        )
        prefix_hash = self._sha256(frozen_prefix)
        payload = {
            "rules_hash": rules_hash,
            "prefix_hash": prefix_hash,
            "frozen_state": current_state,
            "frozen_at": ts,
            "cache_hits": int(stored.get("cache_hits", 0)),
            "cache_flushes": int(stored.get("cache_flushes", 0)) + 1,
        }
        self._save(payload)
        return PrefixEnvelope(
            frozen_prefix=frozen_prefix,
            delta_state="",
            prefix_hash=prefix_hash,
            cache_hit=False,
        )
