"""ResponseCatcher: strips <think>, restores redacted secrets, and extracts patches."""

from __future__ import annotations

import re
from dataclasses import dataclass

from ..core.secret_sanitizer import SecretSanitizerAgent
from .egress_interceptor import OutputStreamInterceptor

_UNIFIED_FILE_RE = re.compile(r"^\+\+\+\s+(?:b/)?(.+)$", flags=re.MULTILINE)
_SR_FILE_RE = re.compile(
    r"^(?:FILE:\s*|###\s*`?|//\s*file:\s*)([\w./\\-]+\.\w+)`?",
    flags=re.MULTILINE | re.IGNORECASE,
)


@dataclass(frozen=True)
class CaughtResponse:
    patch_format: str  # "search_replace" | "unified_diff" | "plain_text"
    cleaned_text: str
    target_files: list[str]
    has_applicable_patch: bool


class ResponseCatcher:
    """Cleans Antigravity replies of <think> tags, restores local secrets, and detects patch format."""

    def __init__(
        self,
        strip_think_tags: bool = True,
        sanitizer: SecretSanitizerAgent | None = None,
    ) -> None:
        self.interceptor = OutputStreamInterceptor(strip_think_tags=strip_think_tags)
        self.sanitizer = sanitizer

    def parse(
        self,
        raw_reply: str,
        target_file_content: str | None = None,
        secret_map: dict[str, str] | None = None,
    ) -> CaughtResponse:
        cleaned = self.interceptor.prepare_patch(raw_reply, target_file_content=target_file_content)
        if self.sanitizer is not None or secret_map:
            restorer = self.sanitizer or SecretSanitizerAgent(initial_map=secret_map)
            cleaned = restorer.restore(cleaned, extra_map=secret_map)

        if "<<<<<<< SEARCH" in cleaned and ">>>>>>> REPLACE" in cleaned:
            files = sorted(set(m.strip() for m in _SR_FILE_RE.findall(cleaned)))
            return CaughtResponse(
                patch_format="search_replace",
                cleaned_text=cleaned,
                target_files=files,
                has_applicable_patch=True,
            )

        if "+++ " in cleaned and "@@ " in cleaned:
            files = sorted(set(m.strip() for m in _UNIFIED_FILE_RE.findall(cleaned)))
            return CaughtResponse(
                patch_format="unified_diff",
                cleaned_text=cleaned,
                target_files=files,
                has_applicable_patch=True,
            )

        return CaughtResponse(
            patch_format="plain_text",
            cleaned_text=cleaned,
            target_files=[],
            has_applicable_patch=False,
        )
