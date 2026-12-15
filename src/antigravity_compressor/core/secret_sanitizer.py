"""SecretSanitizerAgent: masks credentials into <REDACTED_SECRET_N> and restores locally."""

from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass(frozen=True)
class SanitizationResult:
    sanitized_text: str
    secret_map: dict[str, str] = field(default_factory=dict)

    @property
    def redacted_count(self) -> int:
        return len(self.secret_map)


# Ordered from most specific to generic assignment patterns
_SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    # Private key blocks
    re.compile(
        r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]+?-----END [A-Z0-9 ]*PRIVATE KEY-----"
    ),
    # OpenAI / Anthropic / Stripe / Google / GitHub / Slack / AWS known prefixes
    re.compile(r"\bsk-(?:proj-|ant-)?[A-Za-z0-9_-]{20,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z\-_]{30,}\b"),
    re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr|github_pat)_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bxox[baprs]-[0-9A-Za-z-]{16,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    # JWT tokens (3 dot-separated base64url segments)
    re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"),
    # Authorization: Bearer <token>
    re.compile(r"(?i)(Bearer\s+)([A-Za-z0-9._~+/=-]{16,})"),
    # Database / URL credentials scheme://user:password@host
    re.compile(r"([a-zA-Z][a-zA-Z0-9+.-]*://[^/\s:@]+:)([^/\s@]{6,})(@)"),
    # Explicit key/token/secret/password assignments
    re.compile(
        r"""(?i)((?:api[_-]?key|secret[_-]?key|access[_-]?token|auth[_-]?token|password|passwd|gemini_api_key|openai_api_key)\s*[:=]\s*["']?)([A-Za-z0-9._/+=-]{10,})(["']?)"""
    ),
)


class SecretSanitizerAgent:
    """Masks secrets before sending prompts to external LLMs and restores them locally."""

    def __init__(self, initial_map: dict[str, str] | None = None) -> None:
        self._placeholder_to_secret: dict[str, str] = dict(initial_map or {})
        self._secret_to_placeholder: dict[str, str] = {
            v: k for k, v in self._placeholder_to_secret.items()
        }
        self._counter = len(self._placeholder_to_secret)

    def _register(self, raw_secret: str) -> str:
        if raw_secret in self._secret_to_placeholder:
            return self._secret_to_placeholder[raw_secret]
        self._counter += 1
        token = f"<REDACTED_SECRET_{self._counter}>"
        self._placeholder_to_secret[token] = raw_secret
        self._secret_to_placeholder[raw_secret] = token
        return token

    def sanitize(self, text: str) -> SanitizationResult:
        if not text:
            return SanitizationResult(sanitized_text=text, secret_map={})

        working = text
        local_map: dict[str, str] = {}

        for pattern in _SECRET_PATTERNS:
            def _replace(match: re.Match[str]) -> str:
                if match.lastindex == 2:
                    prefix, secret = match.group(1), match.group(2)
                    if secret.startswith("<REDACTED_SECRET_"):
                        return match.group(0)
                    placeholder = self._register(secret)
                    local_map[placeholder] = secret
                    return f"{prefix}{placeholder}"
                if match.lastindex == 3:
                    prefix, secret, suffix = match.group(1), match.group(2), match.group(3)
                    if secret.startswith("<REDACTED_SECRET_"):
                        return match.group(0)
                    placeholder = self._register(secret)
                    local_map[placeholder] = secret
                    return f"{prefix}{placeholder}{suffix}"
                secret = match.group(0)
                if secret.startswith("<REDACTED_SECRET_"):
                    return secret
                placeholder = self._register(secret)
                local_map[placeholder] = secret
                return placeholder

            working = pattern.sub(_replace, working)

        return SanitizationResult(sanitized_text=working, secret_map=local_map)

    def restore(self, text: str, extra_map: dict[str, str] | None = None) -> str:
        if not text:
            return text
        combined = dict(self._placeholder_to_secret)
        if extra_map:
            combined.update(extra_map)
        restored = text
        for placeholder, secret in combined.items():
            if placeholder in restored:
                restored = restored.replace(placeholder, secret)
        return restored

    @property
    def active_map(self) -> dict[str, str]:
        return dict(self._placeholder_to_secret)
