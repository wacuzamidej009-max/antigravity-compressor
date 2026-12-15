"""Lossless technical anchor extraction (AnchorGuard) and restoration (IntegrityGate)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum


class AnchorType(str, Enum):
    FILE_PATH = "file_path"
    SYMBOL = "symbol"
    CLI_FLAG = "cli_flag"
    ERROR_CODE = "error_code"
    HASH = "hash"
    API_ROUTE = "api_route"
    SCHEMA_ENTITY = "schema_entity"


@dataclass(frozen=True)
class Anchor:
    value: str
    anchor_type: AnchorType


@dataclass(frozen=True)
class IntegrityReport:
    total_anchors: int
    preserved_before_gate: int
    restored_anchors: list[str]
    preserved_after_gate: int
    retention_pct: float
    final_text: str


_PATTERNS: tuple[tuple[AnchorType, re.Pattern[str]], ...] = (
    (
        AnchorType.FILE_PATH,
        re.compile(
            r"(?<![\w.-])[\w./\\-]+\.(?:py|ts|tsx|js|jsx|go|rs|sql|json|toml|ya?ml|md|bat|sh|pyw|graphql|gql)(?::\d+)?\b"
        ),
    ),
    (
        AnchorType.API_ROUTE,
        re.compile(r"(?:^|\s)(/(?:api|v\d+)/[\w./{}-]+)"),
    ),
    (
        AnchorType.CLI_FLAG,
        re.compile(r"(?:^|\s)(--[a-zA-Z0-9][\w-]*(?:=[\w./:-]+)?)"),
    ),
    (
        AnchorType.ERROR_CODE,
        re.compile(
            r"\b(?:[A-Z][a-zA-Z0-9]+(?:Error|Exception|Warning)|(?:ERR|HTTP|SQLSTATE)_[A-Z0-9_]+|E\d{3,4}|F\d{3,4})\b"
        ),
    ),
    (
        AnchorType.HASH,
        re.compile(r"\b[0-9a-f]{7,40}\b"),
    ),
    (
        AnchorType.SYMBOL,
        re.compile(
            r"`([a-zA-Z_][a-zA-Z0-9_.]*)`"
            r"|\b([A-Z][a-zA-Z0-9]+(?:Agent|Guard|Bridge|Router|Mapper|Compactor|Slicer|Pruner|Gate|Keeper|Loader|Orchestrator|Applier|Dashboard|Simulator|Registry|Cache|Interceptor|Wrapper|Exporter))\b"
            r"|\b([a-z][a-z0-9]+_[a-z0-9_]+)\b"
        ),
    ),
)

_STOP_HASHES = {"deadbeef", "cafebabe"}
_STOP_SYMBOLS = {"utf_8", "true", "false", "none"}


class AnchorGuard:
    """Extracts indestructible technical anchors before compression runs."""

    def __init__(self, max_anchors: int = 40) -> None:
        self.max_anchors = max_anchors

    def extract(self, *texts: str, extra_anchors: list[str] | None = None) -> list[Anchor]:
        combined = "\n".join(t for t in texts if t)
        combined = re.sub(r"\[FIREWALL_NEUTRALIZED_INJECTION:[^\]]+\]", "", combined)
        seen: set[str] = set()
        anchors: list[Anchor] = []

        def _add(val: str, atype: AnchorType) -> None:
            clean = val.strip().strip("`\"',;()")
            if not clean or len(clean) < 2:
                return
            if atype == AnchorType.HASH and (clean.isdigit() or clean in _STOP_HASHES):
                return
            if atype == AnchorType.SYMBOL and clean.lower() in _STOP_SYMBOLS:
                return
            if clean in seen:
                return
            seen.add(clean)
            anchors.append(Anchor(value=clean, anchor_type=atype))

        for atype, pattern in _PATTERNS:
            for match in pattern.finditer(combined):
                if match.lastindex:
                    picked = next((g for g in match.groups() if g), "")
                else:
                    picked = match.group(0)
                if picked:
                    _add(picked, atype)
                if len(anchors) >= self.max_anchors:
                    break
            if len(anchors) >= self.max_anchors:
                break

        for extra in extra_anchors or []:
            if len(anchors) >= self.max_anchors:
                break
            _add(extra, AnchorType.SCHEMA_ENTITY)

        return anchors

    @staticmethod
    def to_force_tokens(anchors: list[Anchor]) -> list[str]:
        """Convert extracted anchors into force-keep token strings (for LLMLingua / pruner)."""
        tokens: list[str] = []
        seen: set[str] = set()
        for anchor in anchors:
            if anchor.value not in seen:
                seen.add(anchor.value)
                tokens.append(anchor.value)
        return tokens


class IntegrityGate:
    """Deterministic post-compression check guaranteeing 100% anchor preservation."""

    @staticmethod
    def enforce(rendered_text: str, anchors: list[Anchor] | list[str]) -> IntegrityReport:
        anchor_values = [a.value if isinstance(a, Anchor) else str(a) for a in anchors]
        deduped: list[str] = []
        for val in anchor_values:
            if val and val not in deduped:
                deduped.append(val)

        if not deduped:
            return IntegrityReport(
                total_anchors=0,
                preserved_before_gate=0,
                restored_anchors=[],
                preserved_after_gate=0,
                retention_pct=100.0,
                final_text=rendered_text,
            )

        missing = [val for val in deduped if val not in rendered_text]
        preserved_before = len(deduped) - len(missing)

        final_text = rendered_text
        if missing:
            block = "[MUST_KEEP_ANCHORS]\n" + ", ".join(missing)
            if "[MUST_KEEP_ANCHORS]" in final_text:
                final_text = final_text.rstrip() + "\n" + ", ".join(missing)
            else:
                final_text = final_text.rstrip() + "\n\n" + block

        preserved_after = sum(1 for val in deduped if val in final_text)
        retention_pct = round((preserved_after / len(deduped)) * 100.0, 2)
        return IntegrityReport(
            total_anchors=len(deduped),
            preserved_before_gate=preserved_before,
            restored_anchors=missing,
            preserved_after_gate=preserved_after,
            retention_pct=retention_pct,
            final_text=final_text,
        )
