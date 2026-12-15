"""ExactTokenMeter & PromptBudgetSimulator: dry-run section budget audit."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Callable

from .optional_deps import OptionalDeps

_SECTION_RE = re.compile(r"^(\[[A-Z0-9_]+(?:[^\]]*)\])", flags=re.MULTILINE)
_CYRILLIC_RE = re.compile(r"[а-яА-ЯёЁ]")


class ExactTokenMeter:
    """Measures token counts using tiktoken if available, else a calibrated multilingual estimator."""

    def __init__(self, model: str = "cl100k_base", usd_per_1m_input: float = 3.0) -> None:
        self.model = model
        self.usd_per_1m_input = usd_per_1m_input
        self._encoder = None
        tiktoken = OptionalDeps.get_module("tiktoken")
        if tiktoken is not None:
            try:
                self._encoder = tiktoken.get_encoding(model)
            except Exception:
                self._encoder = None

    def count_tokens(self, text: str) -> int:
        if not text:
            return 0
        if self._encoder is not None:
            try:
                return len(self._encoder.encode(text, disallowed_special=()))
            except Exception:
                pass
        # Calibrated fallback: ASCII code averages ~3.8 chars/token; Cyrillic ~2.2 chars/token
        cyr_chars = len(_CYRILLIC_RE.findall(text))
        other_chars = len(text) - cyr_chars
        est = (other_chars / 3.8) + (cyr_chars / 2.2)
        return max(1, int(math.ceil(est)))

    def estimate_cost_usd(self, tokens: int) -> float:
        return round((max(0, tokens) / 1_000_000.0) * self.usd_per_1m_input, 6)


@dataclass(frozen=True)
class SectionMetric:
    name: str
    chars: int
    tokens: int
    share_pct: float


@dataclass(frozen=True)
class BudgetAuditReport:
    total_chars: int
    total_tokens: int
    raw_input_tokens: int
    saved_pct: float
    sections: list[SectionMetric] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def format_one_liner(self) -> str:
        parts = [f"{s.name}:{s.share_pct:.0f}%" for s in self.sections[:5]]
        warn_tag = f" | WARN({len(self.warnings)})" if self.warnings else " | OK"
        return (
            f"Tokens: {self.total_tokens} (raw {self.raw_input_tokens}, saved {self.saved_pct:.1f}%) | "
            + " | ".join(parts)
            + warn_tag
        )


class PromptBudgetSimulator:
    """Analyzes per-section token distribution before sending to an LLM."""

    def __init__(
        self,
        max_tokens: int = 6000,
        dominant_non_code_pct: float = 40.0,
        dominant_code_pct: float = 75.0,
        token_counter: Callable[[str], int] | None = None,
    ) -> None:
        self.max_tokens = max_tokens
        self.dominant_non_code_pct = dominant_non_code_pct
        self.dominant_code_pct = dominant_code_pct
        self._meter = ExactTokenMeter()
        self.token_counter = token_counter or self._meter.count_tokens

    def analyze(
        self,
        rendered_prompt: str,
        raw_input_text: str = "",
        raw_input_tokens_override: int | None = None,
    ) -> BudgetAuditReport:
        matches = list(_SECTION_RE.finditer(rendered_prompt))
        raw_sections: list[tuple[str, str]] = []
        if not matches:
            raw_sections.append(("[UNSTRUCTURED]", rendered_prompt))
        else:
            if matches[0].start() > 0:
                preamble = rendered_prompt[: matches[0].start()].strip()
                if preamble:
                    raw_sections.append(("[PREAMBLE]", preamble))
            for idx, m in enumerate(matches):
                start = m.start()
                end = matches[idx + 1].start() if idx + 1 < len(matches) else len(rendered_prompt)
                header = m.group(1).split()[0]
                if not header.endswith("]"):
                    header += "]"
                raw_sections.append((header, rendered_prompt[start:end].strip()))

        total_tokens = max(1, self.token_counter(rendered_prompt))
        if raw_input_tokens_override is not None:
            raw_tokens = max(1, raw_input_tokens_override)
        elif raw_input_text:
            raw_tokens = max(1, self.token_counter(raw_input_text))
        else:
            raw_tokens = total_tokens

        saved_pct = (
            max(0.0, round((1.0 - total_tokens / max(1, raw_tokens)) * 100.0, 1))
            if (raw_input_text or raw_input_tokens_override is not None)
            else 0.0
        )

        metrics: list[SectionMetric] = []
        warnings: list[str] = []
        for name, body in raw_sections:
            toks = self.token_counter(body)
            share = round((toks / total_tokens) * 100.0, 1)
            metrics.append(SectionMetric(name=name, chars=len(body), tokens=toks, share_pct=share))
            if name == "[CODE_SLICES]" and share > self.dominant_code_pct:
                warnings.append(f"{name} consumes {share}% of budget (> {self.dominant_code_pct}%)")
            elif name != "[CODE_SLICES]" and share > self.dominant_non_code_pct:
                warnings.append(f"{name} consumes {share}% of budget (> {self.dominant_non_code_pct}%)")

        if total_tokens > self.max_tokens:
            warnings.append(f"Total tokens ({total_tokens}) exceed soft cap ({self.max_tokens})")

        metrics.sort(key=lambda s: s.tokens, reverse=True)
        return BudgetAuditReport(
            total_chars=len(rendered_prompt),
            total_tokens=total_tokens,
            raw_input_tokens=raw_tokens,
            saved_pct=saved_pct,
            sections=metrics,
            warnings=warnings,
        )
