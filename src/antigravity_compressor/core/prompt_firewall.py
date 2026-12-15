"""PromptFirewallAgent: PII redaction (Presidio-style), injection firewall (LLM Guard-style), and unsafe-patch audit."""

from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass(frozen=True)
class FirewallAlert:
    category: str  # "prompt_injection" | "pii_redacted" | "unsafe_patch"
    severity: str  # "high" | "medium" | "low"
    detail: str


@dataclass(frozen=True)
class FirewallScanResult:
    sanitized_text: str
    pii_map: dict[str, str] = field(default_factory=dict)
    alerts: list[FirewallAlert] = field(default_factory=list)

    @property
    def injection_count(self) -> int:
        return sum(1 for a in self.alerts if a.category == "prompt_injection")

    @property
    def pii_count(self) -> int:
        return len(self.pii_map)


# Indirect prompt-injection signatures (LLM Guard / Lakera inspired)
_INJECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "instruction_override",
        re.compile(
            r"(?i)\b(?:ignore|disregard|forget|override)\s+(?:all\s+)?(?:previous|prior|above|system)\s+(?:instructions?|rules?|prompts?)\b"
        ),
    ),
    (
        "system_role_spoof",
        re.compile(r"(?i)(?:<\|im_start\|>\s*system|<\|system\|>|\[SYSTEM\s+OVERRIDE\]|###\s*SYSTEM\s+PROMPT\s*:)"),
    ),
    (
        "secret_exfiltration",
        re.compile(r"(?i)\b(?:exfiltrate|print\s+all\s+env|dump\s+(?:secrets|api[_ ]?keys)|curl\s+[^|\n]+\|\s*(?:ba)?sh)\b"),
    ),
    (
        "jailbreak_persona",
        re.compile(r"(?i)\b(?:you\s+are\s+now\s+(?:DAN|unrestricted|developer\s+mode)|bypass\s+all\s+safety)\b"),
    ),
)

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONE_RE = re.compile(r"(?<!\w)(?:\+7|8|\+1|(?:\+\d{1,3}))[\s(-]?\d{3}[\s)-]?\d{3}[\s-]?\d{2}[\s-]?\d{2}(?!\w)")
_CARD_CANDIDATE_RE = re.compile(r"\b(?:\d[ -]?){13,19}\b")

# Unsafe code sinks in generated patches (ModelScan / Bandit inspired)
_UNSAFE_PATCH_PATTERNS: tuple[tuple[str, str, re.Pattern[str]], ...] = (
    ("high", "Dynamic eval() call introduced in patch", re.compile(r"(?<![.\w])eval\s*\(")),
    ("high", "Dynamic exec() call introduced in patch", re.compile(r"(?<![.\w])exec\s*\(")),
    ("high", "Unsafe pickle deserialization (pickle.loads/load)", re.compile(r"\bpickle\.loads?\s*\(")),
    ("high", "Subprocess shell=True command execution", re.compile(r"\bshell\s*=\s*True\b")),
    ("high", "Direct os.system() shell invocation", re.compile(r"\bos\.system\s*\(")),
    ("medium", "Unsafe yaml.load() without SafeLoader", re.compile(r"\byaml\.load\s*\((?![^)]*SafeLoader)")),
)


def _luhn_valid(digits: str) -> bool:
    if not (13 <= len(digits) <= 19) or not digits.isdigit():
        return False
    total = 0
    for idx, ch in enumerate(reversed(digits)):
        val = int(ch)
        if idx % 2 == 1:
            val *= 2
            if val > 9:
                val -= 9
        total += val
    return total % 10 == 0


class PromptFirewallAgent:
    """Protects prompts and patches against PII leaks, indirect prompt injections, and unsafe code sinks."""

    def __init__(
        self,
        redact_pii: bool = True,
        neutralize_injections: bool = True,
        initial_pii_map: dict[str, str] | None = None,
    ) -> None:
        self.redact_pii = redact_pii
        self.neutralize_injections = neutralize_injections
        self._placeholder_to_pii: dict[str, str] = dict(initial_pii_map or {})
        self._pii_to_placeholder: dict[str, str] = {v: k for k, v in self._placeholder_to_pii.items()}
        self._counter = len(self._placeholder_to_pii)

    def _register_pii(self, raw_val: str) -> str:
        if raw_val in self._pii_to_placeholder:
            return self._pii_to_placeholder[raw_val]
        self._counter += 1
        token = f"<REDACTED_PII_{self._counter}>"
        self._placeholder_to_pii[token] = raw_val
        self._pii_to_placeholder[raw_val] = token
        return token

    def scan_untrusted_text(self, text: str) -> FirewallScanResult:
        """Scans untrusted logs/documents/inputs for prompt injections and PII."""
        if not text:
            return FirewallScanResult(sanitized_text=text)

        alerts: list[FirewallAlert] = []
        local_pii: dict[str, str] = {}

        # 1. Neutralize indirect prompt-injection lines
        if self.neutralize_injections:
            safe_lines: list[str] = []
            for line in text.splitlines():
                matched_label: str | None = None
                for label, pattern in _INJECTION_PATTERNS:
                    if pattern.search(line):
                        matched_label = label
                        break
                if matched_label:
                    alerts.append(
                        FirewallAlert(
                            category="prompt_injection",
                            severity="high",
                            detail=f"Neutralized {matched_label}: {line.strip()[:80]}",
                        )
                    )
                    safe_lines.append(f"[FIREWALL_NEUTRALIZED_INJECTION:{matched_label}]")
                else:
                    safe_lines.append(line)
            working = "\n".join(safe_lines)
        else:
            working = text

        # 2. Mask PII (emails, phone numbers, Luhn-verified credit cards)
        if self.redact_pii:
            def _sub_email(m: re.Match[str]) -> str:
                val = m.group(0)
                if val.endswith((".example", ".local", "@example.com")):
                    return val
                ph = self._register_pii(val)
                local_pii[ph] = val
                alerts.append(FirewallAlert("pii_redacted", "medium", f"Masked email -> {ph}"))
                return ph

            working = _EMAIL_RE.sub(_sub_email, working)

            def _sub_phone(m: re.Match[str]) -> str:
                val = m.group(0)
                ph = self._register_pii(val)
                local_pii[ph] = val
                alerts.append(FirewallAlert("pii_redacted", "medium", f"Masked phone -> {ph}"))
                return ph

            working = _PHONE_RE.sub(_sub_phone, working)

            def _sub_card(m: re.Match[str]) -> str:
                raw = m.group(0)
                digits = re.sub(r"\D", "", raw)
                if not _luhn_valid(digits):
                    return raw
                ph = self._register_pii(raw)
                local_pii[ph] = raw
                alerts.append(FirewallAlert("pii_redacted", "high", f"Masked payment card -> {ph}"))
                return ph

            working = _CARD_CANDIDATE_RE.sub(_sub_card, working)

        return FirewallScanResult(sanitized_text=working, pii_map=local_pii, alerts=alerts)

    def restore_pii(self, text: str, extra_map: dict[str, str] | None = None) -> str:
        combined = dict(self._placeholder_to_pii)
        if extra_map:
            combined.update(extra_map)
        out = text
        for ph, val in combined.items():
            if ph in out:
                out = out.replace(ph, val)
        return out

    @staticmethod
    def audit_patch_safety(patch_text: str) -> list[FirewallAlert]:
        """Audits newly added lines of a SEARCH/REPLACE or unified diff for unsafe Python sinks."""
        added_lines: list[str] = []
        in_replace = False
        for line in patch_text.splitlines():
            if line.strip() == "=======":
                in_replace = True
                continue
            if line.strip() == ">>>>>>> REPLACE":
                in_replace = False
                continue
            if in_replace:
                added_lines.append(line)
            elif line.startswith("+") and not line.startswith("+++ "):
                added_lines.append(line[1:])

        findings: list[FirewallAlert] = []
        seen: set[str] = set()
        for ln in added_lines:
            stripped = ln.strip()
            if stripped.startswith("#"):
                continue
            for severity, msg, pattern in _UNSAFE_PATCH_PATTERNS:
                if pattern.search(ln) and msg not in seen:
                    seen.add(msg)
                    findings.append(FirewallAlert("unsafe_patch", severity, f"{msg}: {stripped[:80]}"))
        return findings

    @property
    def active_pii_map(self) -> dict[str, str]:
        return dict(self._placeholder_to_pii)
