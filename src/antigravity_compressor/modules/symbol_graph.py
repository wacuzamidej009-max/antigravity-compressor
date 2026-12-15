"""Incremental SQLite SymbolGraph with BM25 + Personalized PageRank file ranking."""

from __future__ import annotations

import ast
import hashlib
import math
import os
import re
import sqlite3
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

_CAMEL_SPLIT_RE = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")

_IGNORED_DIRS = {
    ".git",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    ".antigravity",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "dist",
    "build",
    "target",
    ".bg-logs",
}

_SOURCE_EXTENSIONS = {
    ".py",
    ".ts",
    ".tsx",
    ".js",
    ".jsx",
    ".go",
    ".rs",
    ".sql",
    ".json",
    ".graphql",
    ".gql",
}

_WORD_RE = re.compile(r"[a-zA-Zа-яА-Я0-9_]{2,}")
_JS_TS_SYMBOL_RE = re.compile(
    r"^\s*(?:export\s+)?(?:async\s+)?(?:function|class|interface|type|const)\s+([A-Za-z_][A-Za-z0-9_]*)",
    flags=re.MULTILINE,
)
_GO_SYMBOL_RE = re.compile(
    r"^\s*(?:func\s+(?:\([^)]+\)\s*)?|type\s+)([A-Za-z_][A-Za-z0-9_]*)",
    flags=re.MULTILINE,
)
_RUST_SYMBOL_RE = re.compile(
    r"^\s*(?:pub\s+)?(?:async\s+)?(?:fn|struct|enum|trait)\s+([A-Za-z_][A-Za-z0-9_]*)",
    flags=re.MULTILINE,
)


@dataclass(frozen=True)
class SymbolRecord:
    rel_path: str
    name: str
    kind: str
    lineno: int
    end_lineno: int
    signature: str


@dataclass(frozen=True)
class RankedFile:
    rel_path: str
    score: float
    matched_symbols: list[str] = field(default_factory=list)


class SymbolGraph:
    """Incremental SQLite AST symbol graph keyed by (rel_path, mtime_ns, file_size)."""

    def __init__(self, repo_root: Path, db_path: Path | None = None) -> None:
        self.repo_root = repo_root.resolve()
        self.db_path = (db_path or (self.repo_root / ".antigravity" / "symbol_graph.db")).resolve()
        self._conn: sqlite3.Connection | None = None

    def __enter__(self) -> SymbolGraph:
        self._connect()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def close(self) -> None:
        if self._conn is not None:
            try:
                self._conn.close()
            except Exception:
                pass
            self._conn = None

    def __del__(self) -> None:
        self.close()

    def _connect(self) -> sqlite3.Connection:
        if self._conn is not None:
            return self._conn
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path)
        try:
            conn.execute("PRAGMA journal_mode=MEMORY")
            conn.execute("PRAGMA synchronous=OFF")
            conn.execute("PRAGMA temp_store=MEMORY")
        except sqlite3.DatabaseError:
            pass
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS files (
                rel_path TEXT PRIMARY KEY,
                mtime_ns INTEGER NOT NULL,
                file_size INTEGER NOT NULL,
                content_hash TEXT NOT NULL,
                imports TEXT NOT NULL DEFAULT ''
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS symbols (
                rel_path TEXT NOT NULL,
                name TEXT NOT NULL,
                kind TEXT NOT NULL,
                lineno INTEGER NOT NULL,
                end_lineno INTEGER NOT NULL,
                signature TEXT NOT NULL
            )
            """
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_symbols_name ON symbols(name)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_symbols_path ON symbols(rel_path)")
        conn.commit()
        self._conn = conn
        return conn

    @staticmethod
    def _tokenize_identifier(text: str) -> list[str]:
        """Splits identifiers on snake_case and CamelCase while keeping whole lowered token."""
        out: list[str] = []
        for raw in _WORD_RE.findall(text):
            low = raw.lower()
            out.append(low)
            for chunk in raw.split("_"):
                if not chunk:
                    continue
                parts = _CAMEL_SPLIT_RE.split(chunk)
                if len(parts) > 1 or "_" in raw:
                    for p in parts:
                        pl = p.lower()
                        if len(pl) >= 2 and pl != low:
                            out.append(pl)
        return out

    @staticmethod
    def _extract_python_symbols(
        rel_path: str, source: str
    ) -> tuple[list[SymbolRecord], list[str]]:
        records: list[SymbolRecord] = []
        imports: list[str] = []
        try:
            tree = ast.parse(source)
        except SyntaxError:
            return records, imports

        for node in tree.body:
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imports.append(alias.name)
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                if mod:
                    imports.append(mod)
                for alias in node.names:
                    if alias.name != "*":
                        imports.append(f"{mod}.{alias.name}" if mod else alias.name)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                args = [a.arg for a in node.args.args]
                prefix = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
                sig = f"{prefix} {node.name}({', '.join(args)}): # L{node.lineno}"
                records.append(
                    SymbolRecord(
                        rel_path=rel_path,
                        name=node.name,
                        kind="function",
                        lineno=node.lineno,
                        end_lineno=getattr(node, "end_lineno", node.lineno) or node.lineno,
                        signature=sig,
                    )
                )
            elif isinstance(node, ast.ClassDef):
                sig = f"class {node.name}: # L{node.lineno}"
                records.append(
                    SymbolRecord(
                        rel_path=rel_path,
                        name=node.name,
                        kind="class",
                        lineno=node.lineno,
                        end_lineno=getattr(node, "end_lineno", node.lineno) or node.lineno,
                        signature=sig,
                    )
                )
                for item in node.body:
                    if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        args = [a.arg for a in item.args.args]
                        prefix = "async def" if isinstance(item, ast.AsyncFunctionDef) else "def"
                        msig = f"class {node.name}.{prefix} {item.name}({', '.join(args)}): # L{item.lineno}"
                        records.append(
                            SymbolRecord(
                                rel_path=rel_path,
                                name=item.name,
                                kind="method",
                                lineno=item.lineno,
                                end_lineno=getattr(item, "end_lineno", item.lineno) or item.lineno,
                                signature=msig,
                            )
                        )
        return records, imports

    @staticmethod
    def _extract_regex_symbols(rel_path: str, source: str, suffix: str) -> list[SymbolRecord]:
        pattern = None
        if suffix in {".ts", ".tsx", ".js", ".jsx"}:
            pattern = _JS_TS_SYMBOL_RE
        elif suffix == ".go":
            pattern = _GO_SYMBOL_RE
        elif suffix == ".rs":
            pattern = _RUST_SYMBOL_RE
        if pattern is None:
            return []

        records: list[SymbolRecord] = []
        for match in pattern.finditer(source):
            lineno = source.count("\n", 0, match.start()) + 1
            line_text = source.splitlines()[lineno - 1].strip() if lineno <= len(source.splitlines()) else match.group(0)
            records.append(
                SymbolRecord(
                    rel_path=rel_path,
                    name=match.group(1),
                    kind="symbol",
                    lineno=lineno,
                    end_lineno=lineno + 10,
                    signature=f"{line_text[:100]} # L{lineno}",
                )
            )
        return records

    def _iter_repo_files(self) -> list[Path]:
        found: list[Path] = []
        root_str = str(self.repo_root)
        for dirpath, dirnames, filenames in os.walk(root_str, topdown=True):
            # Prune ignored directories in place so os.walk never enters .git/.venv/node_modules
            dirnames[:] = [d for d in dirnames if d not in _IGNORED_DIRS]
            for fname in filenames:
                dot = fname.rfind(".")
                if dot == -1:
                    continue
                if fname[dot:].lower() in _SOURCE_EXTENSIONS:
                    found.append(Path(dirpath) / fname)
        found.sort()
        return found

    def refresh(self) -> dict[str, int]:
        """Incrementally updates only added, changed, or deleted files."""
        current_files = self._iter_repo_files()
        current_map: dict[str, Path] = {
            p.relative_to(self.repo_root).as_posix(): p for p in current_files
        }

        updated = 0
        removed = 0
        skipped = 0

        conn = self._connect()
        existing = {
            row[0]: (int(row[1]), int(row[2]))
            for row in conn.execute("SELECT rel_path, mtime_ns, file_size FROM files").fetchall()
        }

        stale_paths = [rel for rel in existing if rel not in current_map]
        for rel in stale_paths:
            conn.execute("DELETE FROM files WHERE rel_path = ?", (rel,))
            conn.execute("DELETE FROM symbols WHERE rel_path = ?", (rel,))
            removed += 1

        for rel, path in current_map.items():
            try:
                st = path.stat()
            except OSError:
                continue
            if rel in existing and existing[rel] == (st.st_mtime_ns, st.st_size):
                skipped += 1
                continue

            text = path.read_text(encoding="utf-8", errors="replace")
            digest = hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()[:16]
            if path.suffix.lower() == ".py":
                syms, imports = self._extract_python_symbols(rel, text)
            else:
                syms = self._extract_regex_symbols(rel, text, path.suffix.lower())
                imports = []

            conn.execute("DELETE FROM symbols WHERE rel_path = ?", (rel,))
            conn.execute(
                """
                INSERT OR REPLACE INTO files (rel_path, mtime_ns, file_size, content_hash, imports)
                VALUES (?, ?, ?, ?, ?)
                """,
                (rel, st.st_mtime_ns, st.st_size, digest, ",".join(imports)),
            )
            if syms:
                conn.executemany(
                    """
                    INSERT INTO symbols (rel_path, name, kind, lineno, end_lineno, signature)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    [
                        (s.rel_path, s.name, s.kind, s.lineno, s.end_lineno, s.signature)
                        for s in syms
                    ],
                )
            updated += 1

        if updated > 0 or removed > 0:
            conn.commit()

        return {
            "total_files": len(current_map),
            "updated": updated,
            "skipped": skipped,
            "removed": removed,
        }

    def compute_repo_ast_hash(self) -> str:
        """Stable hash of the indexed repository state for semantic cache invalidation."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT rel_path, content_hash FROM files ORDER BY rel_path"
            ).fetchall()
        h = hashlib.sha256()
        for rel, digest in rows:
            h.update(f"{rel}:{digest}\n".encode("utf-8"))
        return h.hexdigest()[:20]

    def lookup_symbol(self, name: str, limit: int = 5) -> list[SymbolRecord]:
        conn = self._connect()
        rows = conn.execute(
            """
            SELECT rel_path, name, kind, lineno, end_lineno, signature
            FROM symbols
            WHERE name = ?
            LIMIT ?
            """,
            (name, limit),
        ).fetchall()
        return [SymbolRecord(*r) for r in rows]

    def lookup_symbols_batch(
        self, names: list[str], limit_per_name: int = 2
    ) -> dict[str, list[SymbolRecord]]:
        """Batch-fetches symbols for many names in a single SQL query (eliminates N+1 DB lookups)."""
        unique = list(dict.fromkeys(n for n in names if n))
        if not unique:
            return {}
        conn = self._connect()
        result: dict[str, list[SymbolRecord]] = {}
        # Chunk to stay safely below SQLite's max variable limit (999)
        for i in range(0, len(unique), 400):
            chunk = unique[i : i + 400]
            placeholders = ",".join("?" for _ in chunk)
            rows = conn.execute(
                f"""
                SELECT rel_path, name, kind, lineno, end_lineno, signature
                FROM symbols
                WHERE name IN ({placeholders})
                """,
                chunk,
            ).fetchall()
            for r in rows:
                rec = SymbolRecord(*r)
                bucket = result.setdefault(rec.name, [])
                if len(bucket) < limit_per_name:
                    bucket.append(rec)
        return result

    def get_file_symbols(self, rel_path: str) -> list[SymbolRecord]:
        conn = self._connect()
        rows = conn.execute(
            """
            SELECT rel_path, name, kind, lineno, end_lineno, signature
            FROM symbols
            WHERE rel_path = ?
            ORDER BY lineno
            """,
            (rel_path,),
        ).fetchall()
        return [SymbolRecord(*r) for r in rows]

    def rank_files(
        self,
        query_text: str,
        anchors: list[str] | None = None,
        git_modified: list[str] | None = None,
        top_k: int = 6,
        exclude_tests: bool = True,
    ) -> list[RankedFile]:
        """Rank files combining CamelCase/snake_case BM25, anchor hits, git delta, and PageRank."""
        conn = self._connect()
        file_rows = conn.execute("SELECT rel_path, imports FROM files").fetchall()
        sym_rows = conn.execute("SELECT rel_path, name FROM symbols").fetchall()

        if not file_rows:
            return []

        symbols_by_file: dict[str, list[str]] = defaultdict(list)
        for rel, name in sym_rows:
            symbols_by_file[rel].append(name)

        query_tokens = self._tokenize_identifier(query_text)
        query_token_set = set(query_tokens)
        anchor_lower = [a.lower() for a in (anchors or [])]
        anchor_set = set(anchor_lower)
        git_set = set(git_modified or [])

        # Build lightweight BM25 corpus per file (path tokens + CamelCase/snake_case symbol tokens)
        docs: dict[str, Counter[str]] = {}
        df: Counter[str] = Counter()
        imports_by_file: dict[str, list[str]] = {}

        for rel, imp_str in file_rows:
            if exclude_tests and (
                rel.startswith("tests/") or "/tests/" in rel or Path(rel).name.startswith("test_")
            ):
                continue
            imps = [x.strip() for x in imp_str.split(",") if x.strip()]
            imports_by_file[rel] = imps
            bag_tokens = self._tokenize_identifier(rel.replace("/", " ").replace(".", " "))
            for s in symbols_by_file.get(rel, []):
                bag_tokens.extend(self._tokenize_identifier(s))
            counts = Counter(bag_tokens)
            docs[rel] = counts
            for tok in counts:
                df[tok] += 1

        if not docs:
            return []

        n_docs = len(docs)
        avgdl = sum(sum(c.values()) for c in docs.values()) / max(1, n_docs)
        k1, b = 1.5, 0.75

        base_scores: dict[str, float] = {}
        matched_syms_map: dict[str, list[str]] = {}

        for rel, counts in docs.items():
            dl = sum(counts.values())
            bm25 = 0.0
            for qt in query_token_set:
                tf = counts.get(qt, 0)
                if tf == 0:
                    continue
                idf = math.log(1.0 + (n_docs - df[qt] + 0.5) / (df[qt] + 0.5))
                bm25 += idf * ((tf * (k1 + 1.0)) / (tf + k1 * (1.0 - b + b * dl / max(1.0, avgdl))))

            rel_l = rel.lower()
            stem_l = Path(rel).stem.lower()
            stem_compact = stem_l.replace("_", "")
            anchor_bonus = 0.0
            matched_syms: list[str] = []

            for a in anchor_lower:
                base_a = a.split(":")[0]
                if base_a == rel_l or rel_l.endswith(base_a) or base_a in rel_l:
                    anchor_bonus += 12.0
            if stem_l in query_token_set or stem_compact in query_token_set:
                anchor_bonus += 6.0

            for sym in symbols_by_file.get(rel, []):
                sym_l = sym.lower()
                if sym_l in anchor_set or sym_l in query_token_set:
                    anchor_bonus += 7.0
                    if sym not in matched_syms:
                        matched_syms.append(sym)

            git_bonus = 2.5 if rel in git_set else 0.0
            total = bm25 + anchor_bonus + git_bonus
            base_scores[rel] = total
            matched_syms_map[rel] = matched_syms

        # Build file-to-file import graph for 1-hop Personalized PageRank propagation
        stem_to_files: dict[str, list[str]] = defaultdict(list)
        for rel in docs:
            stem_to_files[Path(rel).stem].append(rel)

        neighbors: dict[str, set[str]] = defaultdict(set)
        for rel, imps in imports_by_file.items():
            for imp in imps:
                tail = imp.split(".")[-1]
                for target in stem_to_files.get(tail, []):
                    if target != rel:
                        neighbors[rel].add(target)
                        neighbors[target].add(rel)

        # Personalized PageRank damping over base scores (2 iterations)
        pr = dict(base_scores)
        damping = 0.25
        for _ in range(2):
            next_pr: dict[str, float] = {}
            for rel, score in base_scores.items():
                nbrs = neighbors.get(rel)
                propagated = 0.0
                if nbrs:
                    for nb in nbrs:
                        deg = max(1, len(neighbors.get(nb, ())))
                        propagated += pr.get(nb, 0.0) / deg
                next_pr[rel] = score + damping * propagated
            pr = next_pr

        ranked = [
            RankedFile(rel_path=rel, score=round(sc, 3), matched_symbols=matched_syms_map.get(rel, []))
            for rel, sc in pr.items()
            if sc > 0.0
        ]
        ranked.sort(key=lambda r: r.score, reverse=True)
        return ranked[:top_k]

    def connected_components(self, rel_paths: list[str]) -> list[list[str]]:
        """Group candidate files into connected components for SwarmDecomposerAgent."""
        path_set = set(rel_paths)
        with self._connect() as conn:
            rows = conn.execute("SELECT rel_path, imports FROM files").fetchall()

        stem_map: dict[str, list[str]] = defaultdict(list)
        for rel in path_set:
            stem_map[Path(rel).stem].append(rel)

        adj: dict[str, set[str]] = {rel: set() for rel in path_set}
        for rel, imp_str in rows:
            if rel not in path_set:
                continue
            for imp in imp_str.split(","):
                tail = imp.strip().split(".")[-1]
                for target in stem_map.get(tail, []):
                    if target != rel:
                        adj[rel].add(target)
                        adj[target].add(rel)

        visited: set[str] = set()
        components: list[list[str]] = []
        for rel in rel_paths:
            if rel in visited:
                continue
            comp: list[str] = []
            stack = [rel]
            while stack:
                node = stack.pop()
                if node in visited:
                    continue
                visited.add(node)
                comp.append(node)
                stack.extend(adj.get(node, ()))
            components.append(sorted(comp))
        return components
