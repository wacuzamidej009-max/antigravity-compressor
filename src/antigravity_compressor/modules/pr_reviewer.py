"""PRReviewAgent: compressed Symbolic-IR & PromptFirewall PR auto-reviewer via Anthropic or Gemini API."""

from __future__ import annotations

import json
import os
import re
import subprocess
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

from ..agents.speculative_router import GeminiClient, OpenAICompatibleClient
from ..core.budget_simulator import ExactTokenMeter
from ..core.prompt_firewall import PromptFirewallAgent
from ..core.secret_sanitizer import SecretSanitizerAgent
from .ast_slicer import StructuralASTEngine
from .test_impact import TestImpactMapper

PR_COMMENT_MARKER = "<!-- antigravity-pr-review -->"

_DIFF_FILE_RE = re.compile(r"^\+\+\+\s+b/(.+)$", re.MULTILINE)

_REVIEW_SYSTEM_PROMPT = (
    "You are a senior code reviewer inside an automated CI pipeline. "
    "Review the compressed PR diff and Symbolic Machine-IR context concisely in Markdown. "
    "Report: (1) Bugs / logic regressions, (2) Security / safety issues, (3) Token/performance improvements, "
    "(4) Verdict: APPROVE or REQUEST_CHANGES. Cite exact file paths and line hints. No filler."
)


@dataclass(frozen=True)
class PRReviewReport:
    provider_used: str  # "anthropic" | "gemini" | "static_fallback"
    model_used: str
    changed_files: list[str]
    impacted_tests: list[str]
    security_alerts: list[str]
    redacted_secrets: int
    raw_tokens: int
    compressed_tokens: int
    saving_pct: float
    review_markdown: str
    comment_url: str = ""
    warnings: list[str] = field(default_factory=list)


class PRReviewAgent:
    """Compresses PR diffs with Symbolic Machine-IR + PromptFirewall and reviews via Anthropic or Gemini."""

    def __init__(
        self,
        repo_root: Path,
        max_diff_chars: int = 12000,
        max_ir_chars: int = 3000,
    ) -> None:
        self.repo_root = repo_root.resolve()
        self.max_diff_chars = max_diff_chars
        self.max_ir_chars = max_ir_chars
        self.meter = ExactTokenMeter()

    def collect_git_diff(self, base_ref: str = "origin/main") -> str:
        """Extracts unified diff against base_ref (falls back to HEAD~1 if base_ref missing)."""
        candidates = [
            ["git", "diff", "--unified=3", f"{base_ref}...HEAD"],
            ["git", "diff", "--unified=3", "HEAD~1..HEAD"],
            ["git", "diff", "--unified=3"],
        ]
        for cmd in candidates:
            proc = subprocess.run(
                cmd,
                cwd=self.repo_root,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            if proc.returncode == 0 and proc.stdout.strip():
                return proc.stdout
        return ""

    @staticmethod
    def extract_changed_files(diff_text: str) -> list[str]:
        seen: set[str] = set()
        out: list[str] = []
        for match in _DIFF_FILE_RE.findall(diff_text):
            path = match.strip()
            if path and path != "/dev/null" and path not in seen:
                seen.add(path)
                out.append(path)
        return out

    def _build_symbolic_ir_context(self, changed_files: list[str]) -> tuple[str, int]:
        parts: list[str] = []
        raw_chars = 0
        used = 0
        for rel in changed_files[:8]:
            p = (self.repo_root / rel).resolve()
            if not p.is_relative_to(self.repo_root) or not p.is_file():
                continue
            src = p.read_text(encoding="utf-8", errors="replace")
            raw_chars += len(src)
            ir = StructuralASTEngine.to_symbolic_ir(p, src, max_chars=500)
            if used + len(ir) + 2 > self.max_ir_chars:
                break
            parts.append(ir)
            used += len(ir) + 2
        return "\n".join(parts), raw_chars

    def review(
        self,
        diff_text: str,
        provider: str = "auto",
        anthropic_client: OpenAICompatibleClient | None = None,
        gemini_client: GeminiClient | None = None,
        model: str | None = None,
    ) -> PRReviewReport:
        changed_files = self.extract_changed_files(diff_text)
        sanitizer = SecretSanitizerAgent()
        san_res = sanitizer.sanitize(diff_text)

        firewall = PromptFirewallAgent(redact_pii=True, neutralize_injections=True)
        fw_scan = firewall.scan_untrusted_text(san_res.sanitized_text)
        unsafe_alerts = PromptFirewallAgent.audit_patch_safety(diff_text)
        alert_lines = [f"[{a.severity.upper()}] {a.detail}" for a in unsafe_alerts]

        ir_block, ir_raw_chars = self._build_symbolic_ir_context(changed_files)
        impacted = TestImpactMapper(self.repo_root).find_impacted_tests(changed_files)
        impacted_paths = [t.rel_path for t in impacted]

        compact_diff = fw_scan.sanitized_text[: self.max_diff_chars]
        if len(fw_scan.sanitized_text) > self.max_diff_chars:
            compact_diff += "\n... [diff truncated to token budget]"

        prompt_sections = [
            f"[PR_CHANGED_FILES]\n{', '.join(changed_files) or 'none'}",
            f"[IMPACTED_TESTS]\n{', '.join(impacted_paths) or 'none'}",
        ]
        if alert_lines:
            prompt_sections.append("[FIREWALL_STATIC_ALERTS]\n" + "\n".join(f"- {a}" for a in alert_lines))
        if ir_block:
            prompt_sections.append(f"[SYMBOLIC_MACHINE_IR]\n{ir_block}")
        prompt_sections.append(f"[PR_DIFF]\n{compact_diff}")
        compressed_prompt = "\n\n".join(prompt_sections)

        raw_tokens = max(1, (len(diff_text) + ir_raw_chars) // 4)
        compressed_tokens = self.meter.count_tokens(compressed_prompt)
        saving_pct = max(0.0, round((1.0 - compressed_tokens / raw_tokens) * 100.0, 1))

        ant = anthropic_client or OpenAICompatibleClient.from_preset(
            "anthropic", model=model if provider == "anthropic" else None
        )
        gem = gemini_client or GeminiClient(
            model=model or os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
        )

        chosen_provider = "static_fallback"
        chosen_model = "none"
        llm_body = ""
        warnings: list[str] = []

        order: list[str]
        pref = provider.lower().strip()
        if pref == "anthropic":
            order = ["anthropic"]
        elif pref == "gemini":
            order = ["gemini"]
        else:
            order = ["anthropic", "gemini"]

        for cand in order:
            if cand == "anthropic" and ant.is_available():
                try:
                    res = ant.generate(compressed_prompt, system_prompt=_REVIEW_SYSTEM_PROMPT)
                    chosen_provider = "anthropic"
                    chosen_model = res.model
                    llm_body = res.text.strip()
                    break
                except Exception as exc:
                    warnings.append(f"Anthropic failed: {exc}")
            elif cand == "gemini" and gem.is_available():
                try:
                    res = gem.generate(compressed_prompt, system_prompt=_REVIEW_SYSTEM_PROMPT)
                    chosen_provider = "gemini"
                    chosen_model = res.model
                    llm_body = res.text.strip()
                    break
                except Exception as exc:
                    warnings.append(f"Gemini failed: {exc}")

        if not llm_body:
            verdict = "REQUEST_CHANGES" if unsafe_alerts else "APPROVE (static checks only)"
            llm_body = (
                "No LLM API key (`ANTHROPIC_API_KEY` or `GEMINI_API_KEY`) configured in CI Secrets; "
                "completed deterministic static review.\n\n"
                f"- **Verdict**: {verdict}\n"
                f"- **Changed files**: {', '.join(f'`{f}`' for f in changed_files) or 'none'}\n"
                f"- **Impacted tests**: {', '.join(f'`{t}`' for t in impacted_paths) or 'none'}\n"
            )
            if alert_lines:
                llm_body += "- **PromptFirewall alerts**:\n" + "\n".join(f"  - {a}" for a in alert_lines) + "\n"
            if warnings:
                llm_body += "- **Provider fallback notes**: " + "; ".join(warnings) + "\n"

        header = (
            f"{PR_COMMENT_MARKER}\n"
            f"## Antigravity PR Auto-Review (`{chosen_provider}` / `{chosen_model}`)\n\n"
            f"> Context compressed: **{raw_tokens} → {compressed_tokens} tokens** (**{saving_pct:.1f}% saved** via Symbolic Machine-IR) "
            f"| Secrets redacted: **{len(sanitizer.active_map)}** | Firewall alerts: **{len(alert_lines)}**\n\n"
        )
        if alert_lines and chosen_provider != "static_fallback":
            header += "**PromptFirewall static findings:**\n" + "\n".join(f"- {a}" for a in alert_lines) + "\n\n"

        return PRReviewReport(
            provider_used=chosen_provider,
            model_used=chosen_model,
            changed_files=changed_files,
            impacted_tests=impacted_paths,
            security_alerts=alert_lines,
            redacted_secrets=len(sanitizer.active_map),
            raw_tokens=raw_tokens,
            compressed_tokens=compressed_tokens,
            saving_pct=saving_pct,
            review_markdown=header + llm_body,
            warnings=warnings,
        )

    @staticmethod
    def post_github_pr_comment(
        repo: str,
        pr_number: int,
        markdown_body: str,
        token: str,
        api_base_url: str = "https://api.github.com",
        timeout_seconds: float = 20.0,
    ) -> str:
        """Creates or updates the marked Antigravity review comment on a GitHub PR."""
        clean_token = token.strip()
        if not clean_token:
            raise ValueError("GitHub token is required to post PR comment")

        base = api_base_url.rstrip("/")
        headers = {
            "Authorization": f"Bearer {clean_token}",
            "Accept": "application/vnd.github+json",
            "Content-Type": "application/json",
            "User-Agent": "antigravity-compressor",
        }

        def _scrub(text: str) -> str:
            return text.replace(clean_token, "<REDACTED_TOKEN>")

        comments_url = f"{base}/repos/{repo}/issues/{pr_number}/comments"
        existing_id: int | None = None
        try:
            req_list = urllib.request.Request(comments_url + "?per_page=50", headers=headers, method="GET")
            with urllib.request.urlopen(req_list, timeout=timeout_seconds) as resp:
                existing = json.loads(resp.read().decode("utf-8"))
                if isinstance(existing, list):
                    for item in existing:
                        if isinstance(item, dict) and PR_COMMENT_MARKER in str(item.get("body", "")):
                            existing_id = int(item["id"])
                            break
        except Exception:
            existing_id = None

        payload = json.dumps({"body": markdown_body}, ensure_ascii=False).encode("utf-8")
        if existing_id is not None:
            url = f"{base}/repos/{repo}/issues/comments/{existing_id}"
            method = "PATCH"
        else:
            url = comments_url
            method = "POST"

        req = urllib.request.Request(url, data=payload, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout_seconds) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                return str(data.get("html_url") or url)
        except urllib.error.HTTPError as exc:
            err = _scrub(exc.read().decode("utf-8", errors="replace")[:300])
            raise RuntimeError(f"GitHub PR comment HTTP {exc.code}: {err}") from exc
        except Exception as exc:
            raise RuntimeError(f"GitHub PR comment failed: {_scrub(str(exc))}") from exc
