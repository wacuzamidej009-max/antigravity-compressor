"""OutputStreamInterceptor & IndentNormalizer: strips <think> and aligns SEARCH/REPLACE."""

from __future__ import annotations

import re

_THINK_BLOCK_RE = re.compile(r"<think>.*?</think>\s*", flags=re.DOTALL | re.IGNORECASE)
_SR_BLOCK_RE = re.compile(
    r"(<<<<<<< SEARCH\n)(.*?)(\n=======\n)(.*?)(\n>>>>>>> REPLACE)",
    flags=re.DOTALL,
)


class IndentNormalizer:
    """Normalizes line endings, tabs, and base indentation in SEARCH/REPLACE blocks."""

    def __init__(self, tab_size: int = 4) -> None:
        self.tab_size = tab_size

    def _clean_block(self, block: str) -> str:
        normalized = block.replace("\r\n", "\n").replace("\r", "\n")
        lines = [line.expandtabs(self.tab_size).rstrip() for line in normalized.split("\n")]
        return "\n".join(lines)

    @staticmethod
    def _min_indent(text: str) -> int:
        indents = [len(ln) - len(ln.lstrip(" ")) for ln in text.splitlines() if ln.strip()]
        return min(indents) if indents else 0

    @staticmethod
    def _shift_indent(text: str, delta: int) -> str:
        if delta == 0:
            return text
        out: list[str] = []
        for ln in text.splitlines():
            if not ln.strip():
                out.append("")
            elif delta > 0:
                out.append((" " * delta) + ln)
            else:
                cut = min(abs(delta), len(ln) - len(ln.lstrip(" ")))
                out.append(ln[cut:])
        return "\n".join(out)

    def normalize_patch(self, patch_text: str, target_file_content: str | None = None) -> str:
        def _repl(match: re.Match[str]) -> str:
            h1, search_raw, mid, replace_raw, h2 = match.groups()
            search_clean = self._clean_block(search_raw)
            replace_clean = self._clean_block(replace_raw)

            if target_file_content and search_clean not in target_file_content:
                first_sig = next((ln.strip() for ln in search_clean.splitlines() if ln.strip()), "")
                if first_sig:
                    for file_ln in target_file_content.splitlines():
                        if file_ln.strip() == first_sig:
                            file_indent = len(file_ln) - len(file_ln.lstrip(" "))
                            patch_indent = self._min_indent(search_clean)
                            delta = file_indent - patch_indent
                            search_clean = self._shift_indent(search_clean, delta)
                            replace_clean = self._shift_indent(replace_clean, delta)
                            break
            return f"{h1}{search_clean}{mid}{replace_clean}{h2}"

        return _SR_BLOCK_RE.sub(_repl, patch_text.replace("\r\n", "\n"))


class OutputStreamInterceptor:
    """Strips <think> reasoning tags and normalizes patches for reliable application."""

    def __init__(self, strip_think_tags: bool = True, tab_size: int = 4) -> None:
        self.strip_think_tags = strip_think_tags
        self.normalizer = IndentNormalizer(tab_size=tab_size)

    def sanitize_for_history(self, llm_output: str) -> str:
        text = llm_output
        if self.strip_think_tags:
            text = _THINK_BLOCK_RE.sub("", text)
        return text.strip()

    def prepare_patch(self, llm_output: str, target_file_content: str | None = None) -> str:
        clean = self.sanitize_for_history(llm_output)
        return self.normalizer.normalize_patch(clean, target_file_content=target_file_content)
