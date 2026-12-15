"""AdaptiveCompressionTuner: auto-calibrates window_lines & llmlingua_rate from history.db."""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class TuningRecommendation:
    sample_size: int
    retry_rate: float
    action: str  # "loosen" | "tighten" | "hold"
    new_window_lines: int
    new_llmlingua_rate: float
    reason: str


class AdaptiveCompressionTuner:
    """Self-calibrates compression aggressiveness from SQLite patch acceptance telemetry."""

    def __init__(
        self,
        history_db: Path,
        min_samples: int = 5,
        loosen_retry_threshold: float = 0.25,
        tighten_retry_threshold: float = 0.05,
    ) -> None:
        self.history_db = history_db
        self.min_samples = min_samples
        self.loosen_retry_threshold = loosen_retry_threshold
        self.tighten_retry_threshold = tighten_retry_threshold

    def _ensure_schema(self, conn: sqlite3.Connection) -> None:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS telemetry_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts REAL NOT NULL,
                route TEXT NOT NULL,
                raw_tokens INTEGER NOT NULL,
                compressed_tokens INTEGER NOT NULL,
                patch_accepted INTEGER NOT NULL DEFAULT 1,
                retries INTEGER NOT NULL DEFAULT 0
            )
            """
        )

    def evaluate(
        self,
        current_window_lines: int = 35,
        current_llmlingua_rate: float = 0.45,
        lookback: int = 20,
    ) -> TuningRecommendation:
        if not self.history_db.is_file():
            return TuningRecommendation(
                sample_size=0,
                retry_rate=0.0,
                action="hold",
                new_window_lines=current_window_lines,
                new_llmlingua_rate=current_llmlingua_rate,
                reason="No history.db telemetry yet",
            )

        with sqlite3.connect(self.history_db) as conn:
            self._ensure_schema(conn)
            rows = conn.execute(
                "SELECT patch_accepted, retries FROM telemetry_runs ORDER BY id DESC LIMIT ?",
                (lookback,),
            ).fetchall()

        n = len(rows)
        if n < self.min_samples:
            return TuningRecommendation(
                sample_size=n,
                retry_rate=0.0,
                action="hold",
                new_window_lines=current_window_lines,
                new_llmlingua_rate=current_llmlingua_rate,
                reason=f"Insufficient telemetry ({n}/{self.min_samples} runs)",
            )

        failed_or_retried = sum(1 for accepted, retries in rows if accepted == 0 or retries > 0)
        retry_rate = round(failed_or_retried / n, 3)

        if retry_rate >= self.loosen_retry_threshold:
            new_win = min(60, current_window_lines + 5)
            new_rate = round(min(0.70, current_llmlingua_rate + 0.05), 2)
            return TuningRecommendation(
                sample_size=n,
                retry_rate=retry_rate,
                action="loosen",
                new_window_lines=new_win,
                new_llmlingua_rate=new_rate,
                reason=f"High retry/reject rate ({retry_rate:.0%}); expanding context window",
            )

        if retry_rate <= self.tighten_retry_threshold:
            new_win = max(20, current_window_lines - 5)
            new_rate = round(max(0.30, current_llmlingua_rate - 0.05), 2)
            return TuningRecommendation(
                sample_size=n,
                retry_rate=retry_rate,
                action="tighten",
                new_window_lines=new_win,
                new_llmlingua_rate=new_rate,
                reason=f"Clean pass rate ({1.0 - retry_rate:.0%}); tightening compression safely",
            )

        return TuningRecommendation(
            sample_size=n,
            retry_rate=retry_rate,
            action="hold",
            new_window_lines=current_window_lines,
            new_llmlingua_rate=current_llmlingua_rate,
            reason=f"Balanced retry rate ({retry_rate:.0%}); keeping current config",
        )

    @staticmethod
    def apply_to_toml(toml_path: Path, rec: TuningRecommendation) -> bool:
        if rec.action == "hold" or not toml_path.is_file():
            return False
        text = toml_path.read_text(encoding="utf-8", errors="replace")
        updated = re.sub(
            r"(target_window_lines\s*=\s*)\d+",
            rf"\g<1>{rec.new_window_lines}",
            text,
        )
        updated = re.sub(
            r"(llmlingua_rate\s*=\s*)[0-9.]+",
            rf"\g<1>{rec.new_llmlingua_rate}",
            updated,
        )
        if updated != text:
            toml_path.write_text(updated, encoding="utf-8")
            return True
        return False
