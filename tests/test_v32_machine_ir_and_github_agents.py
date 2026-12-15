"""Tests for Symbolic Machine-IR compaction and GitHubAgentHub integrations."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from antigravity_compressor import cli
from antigravity_compressor.core.budget_simulator import ExactTokenMeter
from antigravity_compressor.core.packet_ir import PacketIR
from antigravity_compressor.modules.ast_slicer import ASTSlicer, StructuralASTEngine
from antigravity_compressor.modules.github_agents import GITHUB_CODING_AGENTS, GitHubAgentHub
from antigravity_compressor.modules.repo_packer import RepoPacker

REPO_ROOT = Path(__file__).resolve().parents[1]


class TestMachineIRAndGitHubAgents(unittest.TestCase):
    def test_symbolic_machine_ir_tighter_than_skeleton_and_preserves_target_verbatim(self) -> None:
        meter = ExactTokenMeter()
        target_file = REPO_ROOT / "src" / "antigravity_compressor" / "modules" / "symbol_graph.py"
        src = target_file.read_text(encoding="utf-8")

        skel = StructuralASTEngine.skeletonize(target_file, src, max_lines=120)
        ir = StructuralASTEngine.to_symbolic_ir(target_file, src, max_chars=2000)

        self.assertTrue(ir.startswith("@F symbol_graph.py|"))
        self.assertIn("C SymbolGraph{", ir)
        self.assertIn("rank_files(", ir)
        self.assertLess(meter.count_tokens(ir), meter.count_tokens(skel))

        # Non-Python IR fallback
        ts_ir = StructuralASTEngine.to_symbolic_ir(
            Path("api.ts"), "export interface Order { id: string }\nexport function charge(x: number) { return x; }"
        )
        self.assertIn("@F api.ts|D:", ts_ir)
        self.assertIn("export function charge", ts_ir)

        # ASTSlicer keeps editable targets verbatim and encodes read-only references in symbolic IR
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "target.py").write_text("def fix_me(x):\n    return x - 1\n", encoding="utf-8")
            (root / "ref.py").write_text(
                "class Helper:\n    def compute(self, a: int, b: int) -> int:\n        return a + b\n",
                encoding="utf-8",
            )
            slicer = ASTSlicer(root, reference_format="symbolic_ir")
            res = slicer.build_slices(
                ranked_rel_paths=["target.py", "ref.py"],
                symbols_by_file={},
                query_and_logs="fix_me",
                max_target_files=1,
                max_skeleton_files=1,
            )
            self.assertIn("### target.py (target)", res.rendered_slices)
            self.assertIn("2:     return x - 1", res.rendered_slices)
            self.assertIn("### ref.py (ir)", res.rendered_slices)
            self.assertIn("@F ref.py|C Helper{compute(a,b)->int}", res.rendered_slices)

    def test_packet_ir_compact_wire_and_repomix_ir_format(self) -> None:
        meter = ExactTokenMeter()
        pkt = PacketIR(
            raw_prompt="Fix billing rounding",
            goal="Fix billing rounding in billing.py",
            constraints=["Return unified diff only"],
            system_rules="Minimal patch only.",
            state_snapshot="# State\nStack: Python",
            target_slices=["### billing.py (target)\n1: return 1"],
            project_alias="Billing",
            project_stack=["Python"],
            project_branch="main",
        )
        std = pkt.render_for_llm("standard")
        compact = pkt.render_for_llm("compact_ir")
        self.assertLess(len(compact), len(std))
        self.assertIn("@T ", compact)
        self.assertIn("billing.py", compact)

        rep_xml = RepoPacker(REPO_ROOT, max_total_chars=80000).pack(output_format="xml")
        rep_ir = RepoPacker(REPO_ROOT, max_total_chars=80000).pack(output_format="ir")
        self.assertTrue(rep_ir.content.startswith("@REPO "))
        self.assertGreater(rep_ir.saving_pct, rep_xml.saving_pct)
        self.assertLess(meter.count_tokens(rep_ir.content), meter.count_tokens(rep_xml.content))

    def test_github_agent_hub_discover_connect_and_dry_run(self) -> None:
        for expected in ("aider", "claude-code", "codex", "opencode", "cline", "openhands", "swe-agent"):
            self.assertIn(expected, GITHUB_CODING_AGENTS)

        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "demo_repo"
            (repo / "src").mkdir(parents=True)
            (repo / "src" / "app.py").write_text("def score(x: int) -> int:\n    return x * 2\n", encoding="utf-8")
            # Pre-existing MCP server should be preserved on merge
            (repo / ".mcp.json").write_text(
                json.dumps({"mcpServers": {"existing-tool": {"command": "echo"}}}), encoding="utf-8"
            )

            hub = GitHubAgentHub(repo)
            created = hub.connect(target="all", proxy_port=8787)
            self.assertEqual(len(created), 4)

            mcp_data = json.loads((repo / ".mcp.json").read_text(encoding="utf-8"))
            self.assertIn("existing-tool", mcp_data["mcpServers"])
            self.assertIn("antigravity-compressor", mcp_data["mcpServers"])

            self.assertIn("http://127.0.0.1:8787/v1", (repo / ".aider.conf.yml").read_text(encoding="utf-8"))
            self.assertIn(
                "[mcp_servers.antigravity_compressor]",
                (repo / ".codex" / "config.toml").read_text(encoding="utf-8"),
            )
            wf = (repo / ".github" / "workflows" / "ag-compress-optimizer.yml").read_text(encoding="utf-8")
            self.assertIn("ShadowSimulator", wf)
            self.assertIn("--format ir", wf)
            self.assertIn("ai-pr-review:", wf)
            self.assertIn("publish-release:", wf)
            self.assertIn('tags: ["v*"]', wf)
            self.assertIn("gh release create", wf)
            self.assertIn("SHA256SUMS.txt", wf)

            statuses = {s.agent_id: s for s in hub.discover()}
            self.assertTrue(statuses["claude-code"].configured)
            self.assertTrue(statuses["aider"].configured)
            self.assertTrue(statuses["codex"].configured)
            self.assertTrue(statuses["openhands"].configured)

            run_res = hub.run_agent("aider", "Optimize score() in src/app.py", dry_run=True)
            self.assertFalse(run_res.executed)
            self.assertEqual(run_res.returncode, 0)
            self.assertEqual(run_res.command[0], "aider")
            self.assertGreater(run_res.compressed_tokens, 0)

            # CLI smoke check for agents list / connect / run --dry-run
            self.assertEqual(cli.main(["agents", "list", "--repo", str(repo)]), 0)
            self.assertEqual(cli.main(["agents", "connect", "mcp", "--repo", str(repo)]), 0)
            self.assertEqual(
                cli.main(["agents", "run", "claude-code", "Optimize src/app.py", "--repo", str(repo), "--dry-run"]),
                0,
            )


if __name__ == "__main__":
    unittest.main()
