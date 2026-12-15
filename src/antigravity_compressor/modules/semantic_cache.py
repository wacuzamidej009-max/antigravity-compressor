"""SqliteVecSemanticCache: two-level exact SHA-256 + TF-IDF cosine cache bound to repo AST hash."""

from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
import time
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

_TOKEN_RE = re.compile(r"[a-zA-Zа-яА-Я0-9_]{2,}")


@dataclass(frozen=True)
class CacheLookupResult:
    hit: bool
    match_type: str  # "exact" | "semantic" | "miss"
    similarity: float
    compressed_prompt: str = ""
    route_target: str = ""


class SqliteVecSemanticCache:
    """Two-tier SQLite cache: L1 exact SHA-256, L2 cosine TF-IDF similarity.

    All entries are scoped by `repo_ast_hash`, automatically invalidating stale cache
    hits whenever repository code changes.
    """

    def __init__(
        self,
        db_path: Path,
        similarity_threshold: float = 0.88,
        ttl_seconds: int = 3600,
    ) -> None:
        self.db_path = db_path.resolve()
        self.similarity_threshold = similarity_threshold
        self.ttl_seconds = ttl_seconds

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path)
        try:
            conn.execute("PRAGMA journal_mode=MEMORY")
            conn.execute("PRAGMA synchronous=OFF")
        except sqlite3.DatabaseError:
            pass
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS semantic_cache (
                exact_key TEXT PRIMARY KEY,
                repo_ast_hash TEXT NOT NULL,
                prompt_text TEXT NOT NULL,
                tf_vector TEXT NOT NULL,
                compressed_prompt TEXT NOT NULL,
                route_target TEXT NOT NULL,
                created_at REAL NOT NULL
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_semcache_repo ON semantic_cache(repo_ast_hash)"
        )
        return conn

    @staticmethod
    def _exact_key(repo_ast_hash: str, prompt_text: str) -> str:
        raw = f"{repo_ast_hash}\n{prompt_text.strip()}".encode("utf-8", errors="replace")
        return hashlib.sha256(raw).hexdigest()

    @staticmethod
    def _vectorize(text: str) -> dict[str, float]:
        tokens = [t.lower() for t in _TOKEN_RE.findall(text)]
        if not tokens:
            return {}
        counts = Counter(tokens)
        norm = math.sqrt(sum(v * v for v in counts.values())) or 1.0
        return {k: round(v / norm, 6) for k, v in counts.items()}

    @staticmethod
    def _cosine(a: dict[str, float], b: dict[str, float]) -> float:
        if not a or not b:
            return 0.0
        if len(a) > len(b):
            a, b = b, a
        return sum(val * b.get(k, 0.0) for k, val in a.items())

    def get(
        self,
        repo_ast_hash: str,
        prompt_text: str,
        now: float | None = None,
    ) -> CacheLookupResult:
        ts = time.time() if now is None else now
        min_ts = ts - self.ttl_seconds
        exact = self._exact_key(repo_ast_hash, prompt_text)

        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT compressed_prompt, route_target
                FROM semantic_cache
                WHERE exact_key = ? AND repo_ast_hash = ? AND created_at >= ?
                """,
                (exact, repo_ast_hash, min_ts),
            ).fetchone()
            if row:
                return CacheLookupResult(
                    hit=True,
                    match_type="exact",
                    similarity=1.0,
                    compressed_prompt=row[0],
                    route_target=row[1],
                )

            query_vec = self._vectorize(prompt_text)
            if not query_vec:
                return CacheLookupResult(hit=False, match_type="miss", similarity=0.0)

            candidates = conn.execute(
                """
                SELECT tf_vector, compressed_prompt, route_target
                FROM semantic_cache
                WHERE repo_ast_hash = ? AND created_at >= ?
                ORDER BY created_at DESC
                LIMIT 100
                """,
                (repo_ast_hash, min_ts),
            ).fetchall()

        best_sim = 0.0
        best_prompt = ""
        best_route = ""
        for vec_json, comp_prompt, route in candidates:
            try:
                cand_vec = json.loads(vec_json)
            except Exception:
                continue
            sim = self._cosine(query_vec, cand_vec)
            if sim > best_sim:
                best_sim = sim
                best_prompt = comp_prompt
                best_route = route

        if best_sim >= self.similarity_threshold:
            return CacheLookupResult(
                hit=True,
                match_type="semantic",
                similarity=round(best_sim, 4),
                compressed_prompt=best_prompt,
                route_target=best_route,
            )
        return CacheLookupResult(hit=False, match_type="miss", similarity=round(best_sim, 4))

    def put(
        self,
        repo_ast_hash: str,
        prompt_text: str,
        compressed_prompt: str,
        route_target: str = "antigravity",
        now: float | None = None,
    ) -> None:
        ts = time.time() if now is None else now
        exact = self._exact_key(repo_ast_hash, prompt_text)
        vec = self._vectorize(prompt_text)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO semantic_cache
                (exact_key, repo_ast_hash, prompt_text, tf_vector, compressed_prompt, route_target, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    exact,
                    repo_ast_hash,
                    prompt_text.strip(),
                    json.dumps(vec, ensure_ascii=False),
                    compressed_prompt,
                    route_target,
                    ts,
                ),
            )
