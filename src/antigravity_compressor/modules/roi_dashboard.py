"""ROIDashboard: aggregates token, USD, KV-cache, and Antigravity offload telemetry."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class ROISnapshot:
    total_runs: int
    raw_tokens: int
    compressed_tokens: int
    saved_tokens: int
    saving_pct: float
    estimated_usd_saved: float
    kv_cache_hit_rate_pct: float
    offloaded_from_antigravity_pct: float
    patch_accept_rate_pct: float = 100.0
    route_counts: dict[str, int] = field(default_factory=dict)


class ROIDashboard:
    """Computes real savings analytics from .antigravity/history.db and prefix_cache.json."""

    def __init__(self, repo_root: Path, usd_per_1m_input_tokens: float = 3.0) -> None:
        self.ag_dir = repo_root.resolve() / ".antigravity"
        self.history_db = self.ag_dir / "history.db"
        self.prefix_cache_file = self.ag_dir / "prefix_cache.json"
        self.usd_per_1m_input_tokens = usd_per_1m_input_tokens

    def _read_kv_hit_rate(self) -> float:
        if not self.prefix_cache_file.is_file():
            return 0.0
        try:
            data = json.loads(self.prefix_cache_file.read_text(encoding="utf-8", errors="replace"))
            hits = int(data.get("cache_hits", 0))
            flushes = int(data.get("cache_flushes", 0))
            total = hits + flushes
            return round((hits / total) * 100.0, 1) if total else 0.0
        except Exception:
            return 0.0

    def compute(self) -> ROISnapshot:
        kv_hit_rate = self._read_kv_hit_rate()
        if not self.history_db.is_file():
            return ROISnapshot(0, 0, 0, 0, 0.0, 0.0, kv_hit_rate, 0.0, 100.0, {})

        with sqlite3.connect(self.history_db) as conn:
            tables = {
                r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            }
            if "telemetry_runs" not in tables:
                return ROISnapshot(0, 0, 0, 0, 0.0, 0.0, kv_hit_rate, 0.0, 100.0, {})
            rows = conn.execute(
                "SELECT route, raw_tokens, compressed_tokens, patch_accepted FROM telemetry_runs"
            ).fetchall()

        if not rows:
            return ROISnapshot(0, 0, 0, 0, 0.0, 0.0, kv_hit_rate, 0.0, 100.0, {})

        total_runs = len(rows)
        raw_tokens = sum(int(r[1]) for r in rows)
        comp_tokens = sum(int(r[2]) for r in rows)
        saved_tokens = max(0, raw_tokens - comp_tokens)
        saving_pct = round((saved_tokens / max(1, raw_tokens)) * 100.0, 1)
        usd_saved = round((saved_tokens / 1_000_000.0) * self.usd_per_1m_input_tokens, 4)

        route_counts: dict[str, int] = {}
        for r in rows:
            rt = str(r[0])
            route_counts[rt] = route_counts.get(rt, 0) + 1

        offloaded = sum(
            cnt for rt, cnt in route_counts.items() if rt in {"semantic_cache", "local_ollama", "gemini_api"}
        )
        offloaded_pct = round((offloaded / total_runs) * 100.0, 1)
        accepted = sum(1 for r in rows if int(r[3]) == 1)
        accept_pct = round((accepted / total_runs) * 100.0, 1)

        return ROISnapshot(
            total_runs=total_runs,
            raw_tokens=raw_tokens,
            compressed_tokens=comp_tokens,
            saved_tokens=saved_tokens,
            saving_pct=saving_pct,
            estimated_usd_saved=usd_saved,
            kv_cache_hit_rate_pct=kv_hit_rate,
            offloaded_from_antigravity_pct=offloaded_pct,
            patch_accept_rate_pct=accept_pct,
            route_counts=route_counts,
        )

    def render_text(self) -> str:
        s = self.compute()
        route_summary = (
            ", ".join(f"{k}={v}" for k, v in sorted(s.route_counts.items()))
            if s.route_counts
            else "none"
        )
        return (
            "=== Antigravity Commander ROI ===\n"
            f"Runs processed       : {s.total_runs}\n"
            f"Tokens (raw -> sent) : {s.raw_tokens:,} -> {s.compressed_tokens:,}\n"
            f"Tokens saved         : {s.saved_tokens:,} ({s.saving_pct:.1f}%)\n"
            f"Est. USD saved       : ${s.estimated_usd_saved:.4f}\n"
            f"KV-Cache hit rate    : {s.kv_cache_hit_rate_pct:.1f}%\n"
            f"Offloaded from AG    : {s.offloaded_from_antigravity_pct:.1f}% (cache/ollama/gemini)\n"
            f"Patch accept rate    : {s.patch_accept_rate_pct:.1f}%\n"
            f"Routes breakdown     : {route_summary}"
        )
