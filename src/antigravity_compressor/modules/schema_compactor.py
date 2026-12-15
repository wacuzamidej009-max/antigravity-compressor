"""SchemaCompactor: compacts OpenAPI, JSON Schema, SQL DDL (paren-safe), and GraphQL into DSL."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

_CREATE_TABLE_RE = re.compile(
    r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?[`\"'\[]?([\w.]+)[`\"'\]]?\s*\((.*?)\)\s*;",
    flags=re.IGNORECASE | re.DOTALL,
)
_COL_RE = re.compile(
    r"^\s*[`\"'\[]?(\w+)[`\"'\]]?\s+([A-Z0-9_]+(?:\s*\([^)]*\))?)(.*)$",
    flags=re.IGNORECASE,
)
_GQL_TYPE_RE = re.compile(
    r"\b(type|input|interface)\s+([A-Za-z_][A-Za-z0-9_]*)\s*\{([^}]*)\}",
    flags=re.DOTALL,
)


@dataclass(frozen=True)
class CompactedSchema:
    kind: str
    compact_dsl: str
    anchors: list[str]
    raw_chars: int

    @property
    def saved_pct(self) -> float:
        if self.raw_chars == 0:
            return 0.0
        return round((1.0 - len(self.compact_dsl) / self.raw_chars) * 100.0, 1)


def _split_top_level_commas(text: str) -> list[str]:
    """Splits SQL column definitions on commas while respecting nested parentheses like DECIMAL(10, 2)."""
    parts: list[str] = []
    buf: list[str] = []
    depth = 0
    in_quote: str | None = None
    for ch in text:
        if in_quote:
            buf.append(ch)
            if ch == in_quote:
                in_quote = None
            continue
        if ch in ("'", '"', "`"):
            in_quote = ch
            buf.append(ch)
        elif ch == "(":
            depth += 1
            buf.append(ch)
        elif ch == ")":
            depth = max(0, depth - 1)
            buf.append(ch)
        elif ch == "," and depth == 0:
            parts.append("".join(buf).strip())
            buf = []
        else:
            buf.append(ch)
    tail = "".join(buf).strip()
    if tail:
        parts.append(tail)
    return parts


class SchemaCompactor:
    """Compacts OpenAPI JSON, JSON Schema, SQL DDL, and GraphQL into compact DSL preserving anchors."""

    def __init__(self, max_schema_chars: int = 3000) -> None:
        self.max_schema_chars = max_schema_chars

    @staticmethod
    def can_compact(path: Path, raw_text: str) -> bool:
        suffix = path.suffix.lower()
        if suffix == ".sql" and "CREATE TABLE" in raw_text.upper():
            return True
        if suffix in {".graphql", ".gql"} and _GQL_TYPE_RE.search(raw_text):
            return True
        if suffix == ".json":
            try:
                data = json.loads(raw_text)
            except Exception:
                return False
            if isinstance(data, dict) and (
                "paths" in data or "openapi" in data or "swagger" in data or "$schema" in data or "properties" in data
            ):
                return True
        return False

    def compact_auto(self, path: Path, raw_text: str) -> CompactedSchema:
        suffix = path.suffix.lower()
        if suffix == ".sql":
            return self.compact_sql_ddl(raw_text)
        if suffix in {".graphql", ".gql"}:
            return self.compact_graphql(raw_text)
        if suffix == ".json":
            data = json.loads(raw_text)
            if isinstance(data, dict) and ("paths" in data or "openapi" in data or "swagger" in data):
                return self.compact_openapi(raw_text)
            return self.compact_json_schema(raw_text)
        return CompactedSchema("raw", raw_text[: self.max_schema_chars], [], len(raw_text))

    def compact_openapi(self, raw_json: str) -> CompactedSchema:
        data = json.loads(raw_json)
        lines: list[str] = []
        anchors: list[str] = []

        for path, methods in (data.get("paths") or {}).items():
            anchors.append(path)
            if not isinstance(methods, dict):
                continue
            for method, spec in methods.items():
                if method.lower() not in {"get", "post", "put", "patch", "delete"}:
                    continue
                if not isinstance(spec, dict):
                    continue
                params: list[str] = []
                for p in spec.get("parameters") or []:
                    name = p.get("name", "")
                    ptype = (p.get("schema") or {}).get("type", "any")
                    opt = "" if p.get("required") else "?"
                    if name:
                        params.append(f"{name}:{ptype}{opt}")
                        anchors.append(name)

                req_body = spec.get("requestBody") or {}
                content = (req_body.get("content") or {}).get("application/json") or {}
                body_schema = content.get("schema") or {}
                if "$ref" in body_schema:
                    ref_name = body_schema["$ref"].split("/")[-1]
                    params.append(f"body:{ref_name}")
                    anchors.append(ref_name)
                elif isinstance(body_schema.get("properties"), dict):
                    req_fields = set(body_schema.get("required") or [])
                    for k, v in body_schema["properties"].items():
                        opt = "" if k in req_fields else "?"
                        params.append(f"{k}:{v.get('type', 'any')}{opt}")
                        anchors.append(k)

                resps: list[str] = []
                for code, rspec in (spec.get("responses") or {}).items():
                    rcontent = ((rspec.get("content") or {}).get("application/json") or {}).get("schema") or {}
                    rtype = rcontent.get("$ref", "").split("/")[-1] or rcontent.get("type", "ok")
                    resps.append(f"{code}:{rtype}")
                    if rtype not in {"ok", "object", "string", "integer", "number", "boolean", "array"}:
                        anchors.append(rtype)

                lines.append(f"{method.upper()} {path} ({', '.join(params)}) -> {' | '.join(resps)}")

        schemas = (data.get("components") or {}).get("schemas") or (data.get("definitions") or {})
        for sname, sdef in schemas.items():
            anchors.append(sname)
            req_fields = set(sdef.get("required") or [])
            props: list[str] = []
            for k, v in (sdef.get("properties") or {}).items():
                opt = "" if k in req_fields else "?"
                props.append(f"{k}:{v.get('type', 'any')}{opt}")
                anchors.append(k)
            lines.append(f"TYPE {sname}{{{', '.join(props)}}}")

        dsl = "\n".join(lines)[: self.max_schema_chars]
        return CompactedSchema(
            kind="openapi",
            compact_dsl=f"[SCHEMA_DSL kind=openapi]\n{dsl}",
            anchors=sorted(set(anchors)),
            raw_chars=len(raw_json),
        )

    def compact_json_schema(self, raw_json: str) -> CompactedSchema:
        data = json.loads(raw_json)
        lines: list[str] = []
        anchors: list[str] = []

        def _format_object(name: str, obj: dict) -> str:
            anchors.append(name)
            req = set(obj.get("required") or [])
            fields: list[str] = []
            for k, v in (obj.get("properties") or {}).items():
                anchors.append(k)
                opt = "" if k in req else "?"
                ftype = v.get("$ref", "").split("/")[-1] if isinstance(v, dict) and "$ref" in v else (
                    v.get("type", "any") if isinstance(v, dict) else "any"
                )
                fields.append(f"{k}:{ftype}{opt}")
            return f"SCHEMA {name}{{{', '.join(fields)}}}"

        root_name = str(data.get("title") or "Root")
        if "properties" in data:
            lines.append(_format_object(root_name, data))
        for defs_key in ("$defs", "definitions"):
            for dname, dval in (data.get(defs_key) or {}).items():
                if isinstance(dval, dict):
                    lines.append(_format_object(dname, dval))

        dsl = "\n".join(lines)[: self.max_schema_chars]
        return CompactedSchema(
            kind="json_schema",
            compact_dsl=f"[SCHEMA_DSL kind=json_schema]\n{dsl}",
            anchors=sorted(set(anchors)),
            raw_chars=len(raw_json),
        )

    def compact_sql_ddl(self, raw_sql: str) -> CompactedSchema:
        lines: list[str] = []
        anchors: list[str] = []

        for table_name, body in _CREATE_TABLE_RE.findall(raw_sql):
            anchors.append(table_name)
            cols: list[str] = []
            for raw_col in _split_top_level_commas(body):
                col_line = raw_col.strip()
                if not col_line or col_line.upper().startswith(
                    ("PRIMARY", "FOREIGN", "CONSTRAINT", "UNIQUE", "INDEX", "KEY", "CHECK")
                ):
                    continue
                m = _COL_RE.match(col_line)
                if not m:
                    continue
                cname, ctype, tail = m.groups()
                anchors.append(cname)
                flags: list[str] = []
                tail_u = tail.upper()
                if "PRIMARY KEY" in tail_u:
                    flags.append("PK")
                if "UNIQUE" in tail_u:
                    flags.append("UQ")
                if "NOT NULL" in tail_u:
                    flags.append("NN")
                flag_str = (" " + "/".join(flags)) if flags else ""
                compact_type = re.sub(r"\s+", "", ctype.upper())
                cols.append(f"{cname}:{compact_type}{flag_str}")
            lines.append(f"TABLE {table_name}({', '.join(cols)})")

        dsl = "\n".join(lines)[: self.max_schema_chars]
        return CompactedSchema(
            kind="sql_ddl",
            compact_dsl=f"[SCHEMA_DSL kind=sql_ddl]\n{dsl}",
            anchors=sorted(set(anchors)),
            raw_chars=len(raw_sql),
        )

    def compact_graphql(self, raw_gql: str) -> CompactedSchema:
        lines: list[str] = []
        anchors: list[str] = []
        for kind, name, body in _GQL_TYPE_RE.findall(raw_gql):
            anchors.append(name)
            fields: list[str] = []
            for ln in body.splitlines():
                clean = ln.split("#", 1)[0].strip()
                if not clean:
                    continue
                fields.append(re.sub(r"\s+", " ", clean))
                fname = clean.split(":", 1)[0].split("(", 1)[0].strip()
                if fname:
                    anchors.append(fname)
            lines.append(f"{kind.upper()} {name}{{{', '.join(fields)}}}")
        dsl = "\n".join(lines)[: self.max_schema_chars]
        return CompactedSchema(
            kind="graphql",
            compact_dsl=f"[SCHEMA_DSL kind=graphql]\n{dsl}",
            anchors=sorted(set(anchors)),
            raw_chars=len(raw_gql),
        )
