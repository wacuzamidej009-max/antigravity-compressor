"""TelemetryLogger: SQLite run telemetry and zstd/zlib compressed packet archive."""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path

from ..core.storage import compress_blob, decompress_blob


class TelemetryLogger:
    """Logs token savings, routing outcomes, and compressed packet snapshots to .antigravity/history.db."""

    def __init__(self, repo_root: Path) -> None:
        self.db_path = repo_root.resolve() / ".antigravity" / "history.db"

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path)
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
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS packet_archive (
                run_id INTEGER PRIMARY KEY,
                ts REAL NOT NULL,
                compressed_blob BLOB NOT NULL
            )
            """
        )
        return conn

    def log_run(
        self,
        route: str,
        raw_tokens: int,
        compressed_tokens: int,
        packet_text: str | None = None,
    ) -> int:
        ts = time.time()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO telemetry_runs (ts, route, raw_tokens, compressed_tokens, patch_accepted, retries)
                VALUES (?, ?, ?, ?, 1, 0)
                """,
                (ts, route, max(1, raw_tokens), max(1, compressed_tokens)),
            )
            run_id = int(cur.lastrowid or 0)
            if packet_text:
                conn.execute(
                    "INSERT OR REPLACE INTO packet_archive (run_id, ts, compressed_blob) VALUES (?, ?, ?)",
                    (run_id, ts, compress_blob(packet_text)),
                )
            return run_id

    def read_archived_packet(self, run_id: int) -> str | None:
        if not self.db_path.is_file():
            return None
        with self._connect() as conn:
            row = conn.execute(
                "SELECT compressed_blob FROM packet_archive WHERE run_id = ?", (run_id,)
            ).fetchone()
        return decompress_blob(row[0]) if row else None

    def mark_last_patch_outcome(self, accepted: bool) -> None:
        if not self.db_path.is_file():
            return
        with self._connect() as conn:
            row = conn.execute("SELECT id FROM telemetry_runs ORDER BY id DESC LIMIT 1").fetchone()
            if row:
                conn.execute(
                    "UPDATE telemetry_runs SET patch_accepted = ?, retries = ? WHERE id = ?",
                    (1 if accepted else 0, 0 if accepted else 1, row[0]),
                )
