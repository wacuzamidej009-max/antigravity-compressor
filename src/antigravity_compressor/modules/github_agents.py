"""GitHubAgentHub: discovers, connects, and orchestrates open-source GitHub coding & optimization agents."""

from __future__ import annotations

import json
import shlex
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .trace_exporter import TraceExporter


@dataclass(frozen=True)
class GitHubAgentSpec:
    agent_id: str
    display_name: str
    github_repo: str
    binary: str
    integration_mode: str  # "mcp" | "openai_proxy" | "cli_headless"
    install_hint: str
    description: str


GITHUB_CODING_AGENTS: dict[str, GitHubAgentSpec] = {
    "aider": GitHubAgentSpec(
        agent_id="aider",
        display_name="Aider",
        github_repo="Aider-AI/aider",
        binary="aider",
        integration_mode="openai_proxy",
        install_hint="pip install aider-chat",
        description="CLI pair-programmer routed through ag-compress local OpenAI proxy (:8787).",
    ),
    "claude-code": GitHubAgentSpec(
        agent_id="claude-code",
        display_name="Claude Code",
        github_repo="anthropics/claude-code",
        binary="claude",
        integration_mode="mcp",
        install_hint="npm install -g @anthropic-ai/claude-code",
        description="Anthropic terminal agent connected to ag-compress MCP server (.mcp.json).",
    ),
    "codex": GitHubAgentSpec(
        agent_id="codex",
        display_name="OpenAI Codex CLI",
        github_repo="openai/codex",
        binary="codex",
        integration_mode="mcp",
        install_hint="npm install -g @openai/codex",
        description="OpenAI terminal coding agent connected via .codex/config.toml MCP bridge.",
    ),
    "opencode": GitHubAgentSpec(
        agent_id="opencode",
        display_name="OpenCode",
        github_repo="sst/opencode",
        binary="opencode",
        integration_mode="mcp",
        install_hint="curl -fsSL https://opencode.ai/install | bash",
        description="Open-source multi-provider terminal coding agent using .mcp.json.",
    ),
    "cline": GitHubAgentSpec(
        agent_id="cline",
        display_name="Cline / Roo Code",
        github_repo="cline/cline",
        binary="code",
        integration_mode="mcp",
        install_hint="Install Cline or Roo Code VS Code extension",
        description="IDE coding agents wired to ag-compress MCP tools (pack_context, memory, PageIndex).",
    ),
    "openhands": GitHubAgentSpec(
        agent_id="openhands",
        display_name="OpenHands",
        github_repo="All-Hands-AI/OpenHands",
        binary="openhands",
        integration_mode="openai_proxy",
        install_hint="uv tool install openhands-ai",
        description="Autonomous SWE agent routed via ag-compress OpenAI-compatible proxy.",
    ),
    "swe-agent": GitHubAgentSpec(
        agent_id="swe-agent",
        display_name="SWE-agent",
        github_repo="SWE-agent/SWE-agent",
        binary="sweagent",
        integration_mode="openai_proxy",
        install_hint="pip install sweagent",
        description="GitHub issue/PR optimization agent backed by ag-compress context slicing.",
    ),
}


@dataclass(frozen=True)
class AgentStatus:
    agent_id: str
    display_name: str
    github_repo: str
    binary: str
    installed: bool
    integration_mode: str
    configured: bool
    install_hint: str


@dataclass(frozen=True)
class AgentRunResult:
    agent_id: str
    executed: bool
    returncode: int
    command: list[str]
    stdout: str
    stderr: str
    compressed_tokens: int
    raw_tokens: int
    saving_pct: float
    message: str


_WORKFLOW_YAML = """name: Antigravity Compressor CI & Optimization Agent

on:
  pull_request:
  push:
    branches: [main, master]
    tags: ["v*"]
  workflow_dispatch:

permissions:
  contents: read
  pull-requests: write

jobs:
  verify-and-optimize:
    runs-on: ubuntu-latest
    steps:
      - name: Checkout repository
        uses: actions/checkout@v4

      - name: Setup Python 3.12
        uses: actions/setup-python@v5
        with:
          python-version: "3.12"

      - name: Run Pure-Python unit & integration tests
        env:
          PYTHONPATH: src
        run: python -m unittest discover -s tests -p "test_*.py" -v

      - name: Run ShadowSimulator compression regression gate
        env:
          PYTHONPATH: src
        run: |
          python -m antigravity_compressor.cli benchmark --repo . --json > shadow_report.json
          python - <<'PY'
          import json
          rep = json.load(open("shadow_report.json", encoding="utf-8"))
          assert rep["min_anchor_retention_pct"] == 100.0, f"Anchor loss detected: {rep}"
          assert rep["mean_saving_pct"] >= 50.0, f"Compression regression: {rep}"
          print(f"Compression gate OK: saving={rep['mean_saving_pct']}%, anchors={rep['min_anchor_retention_pct']}%")
          PY

      - name: Audit repository with PromptFirewall, run ContextQualityEvaluator & export Symbolic Machine-IR
        env:
          PYTHONPATH: src
        run: |
          python -m antigravity_compressor.cli eval --repo . --min-recall 0.90 --json > eval_report.json
          python -m antigravity_compressor.cli repomix --repo . --format ir --output repo_symbolic_ir.txt
          python -m antigravity_compressor.cli export-bundle --repo . --verify

      - name: Upload Symbolic Machine-IR & Benchmark artifacts
        uses: actions/upload-artifact@v4
        with:
          name: ag-compress-optimization-report
          path: |
            shadow_report.json
            eval_report.json
            repo_symbolic_ir.txt

  ai-pr-review:
    if: github.event_name == 'pull_request' && github.event.pull_request.head.repo.full_name == github.repository
    needs: verify-and-optimize
    runs-on: ubuntu-latest
    permissions:
      contents: read
      pull-requests: write
    steps:
      - name: Checkout PR with history
        uses: actions/checkout@v4
        with:
          fetch-depth: 0

      - name: Setup Python 3.12
        uses: actions/setup-python@v5
        with:
          python-version: "3.12"

      - name: Run compressed AI PR Auto-Review (Anthropic / Gemini / Static Fallback)
        env:
          PYTHONPATH: src
          ANTHROPIC_API_KEY: ${{ secrets.ANTHROPIC_API_KEY }}
          GEMINI_API_KEY: ${{ secrets.GEMINI_API_KEY }}
          GITHUB_TOKEN: ${{ secrets.GITHUB_TOKEN }}
        run: |
          python -m antigravity_compressor.cli review-pr \
            --repo . \
            --base "origin/${{ github.base_ref }}" \
            --provider auto \
            --post-github-pr "${{ github.event.pull_request.number }}" \
            --github-repo "${{ github.repository }}" \
            --output pr_review.md
          cat pr_review.md >> "$GITHUB_STEP_SUMMARY"

      - name: Upload PR Review Markdown artifact
        uses: actions/upload-artifact@v4
        with:
          name: ag-compress-pr-review
          path: pr_review.md

  build-windows-exe:
    if: startsWith(github.ref, 'refs/tags/v') || github.event_name == 'workflow_dispatch'
    needs: verify-and-optimize
    runs-on: windows-latest
    steps:
      - name: Checkout repository
        uses: actions/checkout@v4

      - name: Setup Python 3.12 on Windows
        uses: actions/setup-python@v5
        with:
          python-version: "3.12"

      - name: Install PyInstaller
        run: python -m pip install --upgrade pip pyinstaller

      - name: Build, optionally Authenticode-sign & self-test standalone AntigravityCommander.exe
        env:
          WINDOWS_CERT_PFX_BASE64: ${{ secrets.WINDOWS_CERT_PFX_BASE64 }}
          WINDOWS_CERT_PASSWORD: ${{ secrets.WINDOWS_CERT_PASSWORD }}
        run: python scripts/build_windows_exe.py

      - name: Upload Windows executable artifact
        uses: actions/upload-artifact@v4
        with:
          name: AntigravityCommander-windows-exe
          path: |
            dist/AntigravityCommander.exe
            dist/exe_selftest.json

  publish-release:
    if: startsWith(github.ref, 'refs/tags/v')
    needs: [verify-and-optimize, build-windows-exe]
    runs-on: ubuntu-latest
    permissions:
      contents: write
      id-token: write
      attestations: write
    steps:
      - name: Checkout tagged commit
        uses: actions/checkout@v4

      - name: Setup Python 3.12
        uses: actions/setup-python@v5
        with:
          python-version: "3.12"

      - name: Download built AntigravityCommander.exe from Windows runner
        uses: actions/download-artifact@v4
        with:
          name: AntigravityCommander-windows-exe
          path: dist

      - name: Build & verify portable ZIP bundle + SHA-256 checksums + Symbolic Machine-IR
        env:
          PYTHONPATH: src
        run: |
          python -m antigravity_compressor.cli export-bundle --repo . --verify
          python -m antigravity_compressor.cli repomix --repo . --format ir --output dist/repo-symbolic-ir.txt
          (cd dist && sha256sum AntigravityCommander.exe *.zip > SHA256SUMS.txt)
          ls -lh dist/
          cat dist/SHA256SUMS.txt

      - name: Generate GitHub SLSA Build Provenance Attestation for .exe and .zip
        uses: actions/attest-build-provenance@v2
        with:
          subject-path: |
            dist/AntigravityCommander.exe
            dist/*.zip

      - name: Publish or update GitHub Release with Windows .exe & verified ZIP archive
        env:
          GH_TOKEN: ${{ secrets.GITHUB_TOKEN }}
          TAG_NAME: ${{ github.ref_name }}
        run: |
          if gh release view "$TAG_NAME" >/dev/null 2>&1; then
            gh release upload "$TAG_NAME" dist/AntigravityCommander.exe dist/*.zip dist/SHA256SUMS.txt dist/repo-symbolic-ir.txt --clobber
          else
            gh release create "$TAG_NAME" \
              dist/AntigravityCommander.exe dist/*.zip dist/SHA256SUMS.txt dist/repo-symbolic-ir.txt \
              --title "Antigravity Commander $TAG_NAME" \
              --generate-notes
          fi
"""


class GitHubAgentHub:
    """Connects open-source GitHub coding agents (MCP, OpenAI proxy, headless CLI, GitHub Actions)."""

    def __init__(self, repo_root: Path) -> None:
        self.repo_root = repo_root.resolve()

    def _is_configured(self, agent_id: str) -> bool:
        if agent_id in {"claude-code", "opencode", "cline"}:
            return (self.repo_root / ".mcp.json").is_file()
        if agent_id == "aider":
            return (self.repo_root / ".aider.conf.yml").is_file()
        if agent_id == "codex":
            return (self.repo_root / ".codex" / "config.toml").is_file()
        return (self.repo_root / ".github" / "workflows" / "ag-compress-optimizer.yml").is_file()

    def discover(self) -> list[AgentStatus]:
        statuses: list[AgentStatus] = []
        for spec in GITHUB_CODING_AGENTS.values():
            statuses.append(
                AgentStatus(
                    agent_id=spec.agent_id,
                    display_name=spec.display_name,
                    github_repo=spec.github_repo,
                    binary=spec.binary,
                    installed=shutil.which(spec.binary) is not None,
                    integration_mode=spec.integration_mode,
                    configured=self._is_configured(spec.agent_id),
                    install_hint=spec.install_hint,
                )
            )
        return statuses

    def generate_mcp_config(self, python_executable: str = "python") -> Path:
        """Creates or merges .mcp.json for Claude Code, OpenCode, Cline, Roo Code, and Gemini CLI."""
        mcp_path = self.repo_root / ".mcp.json"
        data: dict[str, Any] = {}
        if mcp_path.is_file():
            try:
                loaded = json.loads(mcp_path.read_text(encoding="utf-8", errors="replace"))
                if isinstance(loaded, dict):
                    data = loaded
            except Exception:
                data = {}
        servers = data.setdefault("mcpServers", {})
        if not isinstance(servers, dict):
            servers = {}
            data["mcpServers"] = servers

        servers["antigravity-compressor"] = {
            "command": python_executable,
            "args": ["-m", "antigravity_compressor.cli", "mcp", "--repo", "."],
            "env": {"PYTHONPATH": "src"},
        }
        mcp_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return mcp_path

    def generate_aider_config(self, proxy_port: int = 8787) -> Path:
        """Writes .aider.conf.yml routing Aider through ag-compress serve OpenAI proxy."""
        cfg_path = self.repo_root / ".aider.conf.yml"
        content = (
            "# Generated by Antigravity Commander v32.0 (GitHubAgentHub)\n"
            f"# Start proxy first: python -m antigravity_compressor.cli serve --port {proxy_port}\n"
            f"openai-api-base: http://127.0.0.1:{proxy_port}/v1\n"
            "auto-commits: false\n"
            "map-tokens: 1024\n"
            "read:\n"
            "  - .antigravityrules\n"
            "  - .antigravity/STATE.md\n"
        )
        cfg_path.write_text(content, encoding="utf-8")
        return cfg_path

    def generate_codex_config(self, python_executable: str = "python") -> Path:
        """Writes .codex/config.toml MCP bridge entry for OpenAI Codex CLI."""
        codex_dir = self.repo_root / ".codex"
        codex_dir.mkdir(parents=True, exist_ok=True)
        cfg_path = codex_dir / "config.toml"
        py_exec = python_executable.replace("\\", "/")
        block = (
            "# Generated by Antigravity Commander v32.0 (GitHubAgentHub)\n"
            "[mcp_servers.antigravity_compressor]\n"
            f'command = "{py_exec}"\n'
            'args = ["-m", "antigravity_compressor.cli", "mcp", "--repo", "."]\n'
            'env = { PYTHONPATH = "src" }\n'
        )
        if cfg_path.is_file():
            existing = cfg_path.read_text(encoding="utf-8", errors="replace")
            if "[mcp_servers.antigravity_compressor]" in existing:
                return cfg_path
            cfg_path.write_text(existing.rstrip() + "\n\n" + block, encoding="utf-8")
        else:
            cfg_path.write_text(block, encoding="utf-8")
        return cfg_path

    def generate_github_workflow(self) -> Path:
        """Writes .github/workflows/ag-compress-optimizer.yml autonomous CI verification & optimization agent."""
        wf_dir = self.repo_root / ".github" / "workflows"
        wf_dir.mkdir(parents=True, exist_ok=True)
        wf_path = wf_dir / "ag-compress-optimizer.yml"
        wf_path.write_text(_WORKFLOW_YAML, encoding="utf-8")
        return wf_path

    def connect(self, target: str = "all", proxy_port: int = 8787) -> list[Path]:
        """Connects one or all GitHub coding agents by generating their local bridge configs."""
        t = target.lower().strip()
        created: list[Path] = []
        if t in {"all", "mcp", "claude-code", "opencode", "cline"}:
            created.append(self.generate_mcp_config())
        if t in {"all", "aider"}:
            created.append(self.generate_aider_config(proxy_port=proxy_port))
        if t in {"all", "codex"}:
            created.append(self.generate_codex_config())
        if t in {"all", "github-actions", "ci", "openhands", "swe-agent"}:
            created.append(self.generate_github_workflow())
        if not created:
            raise ValueError(
                f"Unknown agent target: {target!r}. Supported: all, mcp, claude-code, aider, codex, opencode, cline, openhands, swe-agent, github-actions"
            )
        return created

    def build_headless_command(self, agent_id: str, compressed_prompt: str) -> list[str]:
        aid = agent_id.lower().strip()
        if aid == "aider":
            return ["aider", "--yes-always", "--no-auto-commits", "--message", compressed_prompt]
        if aid == "claude-code":
            return ["claude", "-p", compressed_prompt]
        if aid == "codex":
            return ["codex", "exec", compressed_prompt]
        if aid == "opencode":
            return ["opencode", "run", compressed_prompt]
        if aid == "openhands":
            return ["openhands", "--task", compressed_prompt]
        raise ValueError(f"Headless CLI execution not supported for agent_id={agent_id!r}")

    def run_agent(
        self,
        agent_id: str,
        order_text: str,
        logs_text: str = "",
        dry_run: bool = False,
        timeout_seconds: int = 180,
    ) -> AgentRunResult:
        """Compresses the task with Symbolic Machine-IR then invokes (or prepares) the chosen GitHub CLI agent."""
        from ..app.orchestrator import AppOrchestrator
        from ..core.project_registry import ProjectRegistry

        t0 = time.perf_counter()
        reg = ProjectRegistry(self.repo_root / ".antigravity" / "_agent_registry.json")
        reg.register_project(self.repo_root, alias=self.repo_root.name, auto_init=True)
        reg.switch_project(self.repo_root.name)
        preview = AppOrchestrator(registry=reg).preview_packet(order_text=order_text, logs_text=logs_text)

        cmd = self.build_headless_command(agent_id, preview.compressed_prompt)
        binary = cmd[0]
        binary_path = shutil.which(binary)
        raw_t = preview.budget_report.raw_input_tokens
        comp_t = preview.budget_report.total_tokens
        saved = preview.budget_report.saved_pct

        if dry_run or binary_path is None:
            reason = (
                "Dry-run mode: command prepared with compressed Symbolic Machine-IR prompt."
                if dry_run
                else f"Binary '{binary}' not found on PATH. Install it ({GITHUB_CODING_AGENTS.get(agent_id, GITHUB_CODING_AGENTS['aider']).install_hint}) and re-run."
            )
            return AgentRunResult(
                agent_id=agent_id,
                executed=False,
                returncode=0 if dry_run else 127,
                command=cmd,
                stdout="",
                stderr="",
                compressed_tokens=comp_t,
                raw_tokens=raw_t,
                saving_pct=saved,
                message=f"{reason} Command: {shlex.join(cmd[:3])} <compressed_prompt:{comp_t}_tok>",
            )

        proc = subprocess.run(
            cmd,
            cwd=self.repo_root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_seconds,
        )
        TraceExporter(self.repo_root).record_span(
            name=f"github_agent.{agent_id}",
            duration_ms=(time.perf_counter() - t0) * 1000.0,
            status="OK" if proc.returncode == 0 else "ERROR",
            attributes={
                "agent": agent_id,
                "raw_tokens": raw_t,
                "compressed_tokens": comp_t,
                "saving_pct": saved,
                "returncode": proc.returncode,
            },
        )
        return AgentRunResult(
            agent_id=agent_id,
            executed=True,
            returncode=proc.returncode,
            command=cmd,
            stdout=proc.stdout[-4000:],
            stderr=proc.stderr[-2000:],
            compressed_tokens=comp_t,
            raw_tokens=raw_t,
            saving_pct=saved,
            message=f"{agent_id} exited with code {proc.returncode} (prompt compressed {raw_t}->{comp_t} tok, {saved:.1f}% saved).",
        )
