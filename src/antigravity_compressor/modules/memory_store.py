"""ProjectMemoryStore: long-term SQLite episodic memory (Mem0 / Letta / Zep inspired)."""

from __future__ import annotations

import re
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path

_TOKEN_RE = re.compile(r"[a-zA-Zа-яА-Я0-9_./:-]{2,}")


@dataclass(frozen=True)
class MemoryItem:
    id: int
    kind: str  # "decision" | "architecture" | "convention" | "pitfall" | "file_note"
    content: str
    entities: list[str]
    importance: float
    hit_count: int
    updated_at: float


class ProjectMemoryStore:
    """Persistent per-project SQLite memory with semantic deduplication and targeted recall."""

    def __init__(self, repo_root: Path, db_path: Path | None = None) -> None:
        self.repo_root = repo_root.resolve()
        self.db_path = (db_path or (self.repo_root / ".antigravity" / "memory.db")).resolve()

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path)
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS memories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                kind TEXT NOT NULL,
                content TEXT NOT NULL,
                entities TEXT NOT NULL DEFAULT '',
                importance REAL NOT NULL DEFAULT 1.0,
                hit_count INTEGER NOT NULL DEFAULT 0,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL
            )
            """
        )
        return conn

    @staticmethod
    def _tokens(text: str) -> set[str]:
        raw = {t.lower() for t in _TOKEN_RE.findall(text)}
        expanded = set(raw)
        for tok in raw:
            for part in re.split(r"[/\\.:-]+", tok):
                if len(part) >= 2:
                    expanded.add(part)
        return expanded

    @classmethod
    def _jaccard(cls, a: str, b: str) -> float:
        ta, tb = cls._tokens(a), cls._tokens(b)
        if not ta or not tb:
            return 0.0
        return len(ta & tb) / len(ta | tb)

    def remember(
        self,
        content: str,
        kind: str = "convention",
        entities: list[str] | None = None,
        importance: float = 1.0,
        dedup_threshold: float = 0.72,
    ) -> MemoryItem:
        clean = " ".join(content.strip().split())[:260]
        if not clean:
            raise ValueError("Memory content cannot be empty")
        ent_list = sorted({e.strip() for e in (entities or []) if e.strip()})
        ent_str = ",".join(ent_list)
        now = time.time()

        with self._connect() as conn:
            existing_rows = conn.execute(
                "SELECT id, kind, content, entities, importance, hit_count FROM memories"
            ).fetchall()
            for row_id, r_kind, r_content, r_ent, r_imp, r_hits in existing_rows:
                if self._jaccard(clean, r_content) >= dedup_threshold:
                    merged_ents = sorted(
                        set(e for e in r_ent.split(",") if e) | set(ent_list)
                    )
                    new_imp = max(float(r_imp), float(importance))
                    conn.execute(
                        "UPDATE memories SET kind=?, content=?, entities=?, importance=?, updated_at=? WHERE id=?",
                        (kind, clean, ",".join(merged_ents), new_imp, now, row_id),
                    )
                    return MemoryItem(
                        id=int(row_id),
                        kind=kind,
                        content=clean,
                        entities=merged_ents,
                        importance=new_imp,
                        hit_count=int(r_hits),
                        updated_at=now,
                    )

            cur = conn.execute(
                """
                INSERT INTO memories (kind, content, entities, importance, hit_count, created_at, updated_at)
                VALUES (?, ?, ?, ?, 0, ?, ?)
                """,
                (kind, clean, ent_str, float(importance), now, now),
            )
            return MemoryItem(
                id=int(cur.lastrowid or 0),
                kind=kind,
                content=clean,
                entities=ent_list,
                importance=float(importance),
                hit_count=0,
                updated_at=now,
            )

    def recall(
        self,
        query_text: str,
        target_files: list[str] | None = None,
        top_k: int = 5,
    ) -> list[MemoryItem]:
        if not self.db_path.is_file():
            return []
        q_tokens = self._tokens(query_text)
        file_stems = {Path(f).stem.lower() for f in (target_files or [])}
        file_names = {Path(f).name.lower() for f in (target_files or [])}
        file_paths = {f.lower() for f in (target_files or [])}

        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, kind, content, entities, importance, hit_count, updated_at FROM memories"
            ).fetchall()

            scored: list[tuple[float, MemoryItem]] = []
            for row_id, kind, content, ent_str, importance, hit_count, updated_at in rows:
                ents = [e for e in ent_str.split(",") if e]
                mem_tokens = self._tokens(f"{content} {' '.join(ents)}")
                overlap = len(q_tokens & mem_tokens)
                entity_bonus = 0.0
                for ent in ents:
                    ent_l = ent.lower()
                    if (
                        ent_l in file_paths
                        or ent_l in file_names
                        or ent_l in file_stems
                        or ent_l in q_tokens
                    ):
                        entity_bonus += 4.0
                score = (overlap * 1.5 + entity_bonus) * float(importance)
                if score > 0:
                    scored.append(
                        (
                            score,
                            MemoryItem(
                                id=int(row_id),
                                kind=str(kind),
                                content=str(content),
                                entities=ents,
                                importance=float(importance),
                                hit_count=int(hit_count),
                                updated_at=float(updated_at),
                            ),
                        )
                    )

            scored.sort(key=lambda item: (item[0], item[1].updated_at), reverse=True)
            chosen = [item[1] for item in scored[:top_k]]
            for mem in chosen:
                conn.execute("UPDATE memories SET hit_count = hit_count + 1 WHERE id = ?", (mem.id,))
            return chosen

    def render_recall_block(
        self,
        query_text: str,
        target_files: list[str] | None = None,
        top_k: int = 4,
        max_chars: int = 500,
    ) -> str:
        items = self.recall(query_text, target_files=target_files, top_k=top_k)
        if not items:
            return ""
        lines = ["[MEMORY_RECALL]"]
        used = len(lines[0])
        for it in items:
            ent_tag = f" ({', '.join(it.entities[:2])})" if it.entities else ""
            row = f"- [{it.kind}]{ent_tag} {it.content}"
            if used + len(row) + 1 > max_chars:
                break
            lines.append(row)
            used += len(row) + 1
        return "\n".join(lines) if len(lines) > 1 else ""

    def list_all(self, limit: int = 50) -> list[MemoryItem]:
        if not self.db_path.is_file():
            return []
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, kind, content, entities, importance, hit_count, updated_at
                FROM memories
                ORDER BY updated_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [
            MemoryItem(
                id=int(r[0]),
                kind=str(r[1]),
                content=str(r[2]),
                entities=[e for e in str(r[3]).split(",") if e],
                importance=float(r[4]),
                hit_count=int(r[5]),
                updated_at=float(r[6]),
            )
            for r in rows
        ]
