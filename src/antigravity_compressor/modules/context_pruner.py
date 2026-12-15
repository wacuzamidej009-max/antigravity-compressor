"""ContextPruner & StructuredPayloadCompactor: cleans logs, strips vendor frames, JSON->TSV."""

from __future__ import annotations

import json
import re
from typing import Any

from ..core.optional_deps import OptionalDeps

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[a-zA-Z]")
_VENDOR_FRAME_RE = re.compile(r"(?:site-packages|dist-packages|node_modules|lib/python\d+\.\d+)", flags=re.IGNORECASE)


class StructuredPayloadCompactor:
    """Converts homogeneous JSON record arrays into compact TSV to save 50-75% tokens."""

    @staticmethod
    def json_records_to_tsv(records: list[dict[str, Any]], max_rows: int = 50) -> str:
        if not records or not all(isinstance(r, dict) for r in records):
            return json.dumps(records, ensure_ascii=False)

        keys: list[str] = []
        for row in records:
            for k in row:
                if k not in keys:
                    keys.append(str(k))
        if not keys:
            return ""

        lines: list[str] = ["\t".join(keys)]
        for row in records[:max_rows]:
            vals: list[str] = []
            for k in keys:
                val = row.get(k, "")
                if isinstance(val, (dict, list)):
                    cell = json.dumps(val, ensure_ascii=False, separators=(",", ":"))
                else:
                    cell = str(val)
                vals.append(cell.replace("\t", " ").replace("\n", "\\n"))
            lines.append("\t".join(vals))

        if len(records) > max_rows:
            lines.append(f"... (+{len(records) - max_rows} more rows)")
        return "\n".join(lines)

    @classmethod
    def compact_json_text(cls, raw_text: str) -> str:
        stripped = raw_text.strip()
        if not stripped or stripped[0] not in "[{":
            return raw_text
        try:
            parsed = json.loads(stripped)
        except Exception:
            json_repair = OptionalDeps.get_module("json_repair")
            if json_repair is None:
                return raw_text
            try:
                parsed = json_repair.loads(stripped)
            except Exception:
                return raw_text

        if isinstance(parsed, list) and len(parsed) >= 2 and all(isinstance(r, dict) for r in parsed):
            return "[TSV_TABLE]\n" + cls.json_records_to_tsv(parsed)
        return json.dumps(parsed, ensure_ascii=False, separators=(",", ":"))


class ContextPruner:
    """Repairs encoding noise, strips vendor traceback frames, deduplicates lines, converts JSON->TSV."""

    def __init__(
        self,
        max_log_chars: int = 4000,
        strip_vendor_tracebacks: bool = True,
        convert_json_records_to_tsv: bool = True,
    ) -> None:
        self.max_log_chars = max_log_chars
        self.strip_vendor_tracebacks = strip_vendor_tracebacks
        self.convert_json_records_to_tsv = convert_json_records_to_tsv

    @staticmethod
    def _fix_text_encoding(text: str) -> str:
        cleaned = _ANSI_RE.sub("", text).replace("\r\n", "\n").replace("\r", "\n")
        ftfy = OptionalDeps.get_module("ftfy")
        if ftfy is not None:
            try:
                cleaned = ftfy.fix_text(cleaned)
            except Exception:
                pass
        return cleaned

    def prune(self, raw_text: str, force_tokens: list[str] | None = None) -> str:
        if not raw_text.strip():
            return ""
        text = self._fix_text_encoding(raw_text).strip()

        if self.convert_json_records_to_tsv and text and text[0] in "[{":
            compacted = StructuredPayloadCompactor.compact_json_text(text)
            if len(compacted) < len(text):
                text = compacted

        force = set(force_tokens or [])
        lines = text.splitlines()
        out: list[str] = []
        seen_index: dict[str, int] = {}
        seen_counts: dict[str, int] = {}
        skip_next_code_line = False
        vendor_omitted = 0

        for line in lines:
            stripped = line.strip()
            if not stripped:
                continue

            has_force = any(tok in line for tok in force)

            if self.strip_vendor_tracebacks and not has_force:
                if _VENDOR_FRAME_RE.search(line) and ('File "' in line or "at " in line):
                    vendor_omitted += 1
                    skip_next_code_line = True
                    continue
                if skip_next_code_line:
                    skip_next_code_line = False
                    if line.startswith("    "):
                        continue

            seen_counts[stripped] = seen_counts.get(stripped, 0) + 1
            if seen_counts[stripped] == 1:
                seen_index[stripped] = len(out)
                out.append(line.rstrip())
            else:
                idx = seen_index[stripped]
                base = out[idx].rsplit(" [x", 1)[0]
                out[idx] = f"{base} [x{seen_counts[stripped]}]"

        if vendor_omitted > 0:
            out.append(f"[PRUNED {vendor_omitted} vendor/site-packages traceback frames]")

        result = "\n".join(out)
        if len(result) > self.max_log_chars:
            head_budget = int(self.max_log_chars * 0.45)
            tail_budget = self.max_log_chars - head_budget - 40
            result = (
                result[:head_budget].rstrip()
                + "\n... [middle log lines pruned] ...\n"
                + result[-tail_budget:].lstrip()
            )
        return result
