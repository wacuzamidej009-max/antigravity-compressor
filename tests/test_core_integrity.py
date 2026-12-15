from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from antigravity_compressor.core.anchor_guard import AnchorGuard, AnchorType, IntegrityGate
from antigravity_compressor.core.config import CompressorConfig, load_config
from antigravity_compressor.core.packet_ir import PacketIR
from antigravity_compressor.core.skill_loader import LazySkillLoader
from antigravity_compressor.core.storage import compress_blob, decompress_blob


class TestCoreIntegrity(unittest.TestCase):
    def test_anchor_guard_and_integrity_gate_restoration(self) -> None:
        guard = AnchorGuard()
        prompt = (
            "Fix `calc_vat` in src/billing/tax.py:42 when --strict-mode=1 raises ValueError "
            "at /v1/invoices with commit a1b2c3d4"
        )
        anchors = guard.extract(prompt)
        types = {a.anchor_type for a in anchors}
        force_tokens = AnchorGuard.to_force_tokens(anchors)

        self.assertIn(AnchorType.FILE_PATH, types)
        self.assertIn(AnchorType.CLI_FLAG, types)
        self.assertIn(AnchorType.ERROR_CODE, types)
        self.assertIn("src/billing/tax.py:42", force_tokens)
        self.assertIn("--strict-mode=1", force_tokens)
        self.assertIn("ValueError", force_tokens)
        self.assertIn("calc_vat", force_tokens)

        # Simulate aggressive compression that dropped two anchors
        compressed = "[TASK_SPEC]\nFix calc_vat in tax module"
        report = IntegrityGate.enforce(compressed, anchors)
        self.assertEqual(report.retention_pct, 100.0)
        self.assertIn("[MUST_KEEP_ANCHORS]", report.final_text)
        self.assertIn("--strict-mode=1", report.final_text)
        self.assertIn("src/billing/tax.py:42", report.final_text)

    def test_packet_ir_renders_strict_prefix_cache_order(self) -> None:
        packet = PacketIR(
            raw_prompt="Fix login bug",
            goal="Fix login bug in auth.py",
            constraints=["Minimal diff"],
            frozen_prefix="[SYSTEM_RULES]\nDiff only.\n\n[PROJECT_STATE]\nStack: Python",
            delta_state="[DELTA_STATE]\n+ new rule",
            active_skill="[SKILL: pony-diff]\nUse SEARCH/REPLACE",
            target_slices=["### src/auth.py\ndef login(): pass"],
            compressed_logs="FAILED test_login",
            project_alias="Demo",
        )
        rendered = packet.render_for_llm()
        idx_sys = rendered.index("[SYSTEM_RULES]")
        idx_state = rendered.index("[PROJECT_STATE]")
        idx_delta = rendered.index("[DELTA_STATE]")
        idx_skill = rendered.index("[ACTIVE_SKILL]")
        idx_code = rendered.index("[CODE_SLICES]")
        idx_logs = rendered.index("[COMPRESSED_LOGS]")
        idx_task = rendered.index("[TASK_SPEC]")
        self.assertTrue(idx_sys < idx_state < idx_delta < idx_skill < idx_code < idx_logs < idx_task)

    def test_storage_compression_roundtrip_and_skill_loader(self) -> None:
        payload = "Привет, Antigravity!\n" + ("def f(x): return x + 1\n" * 50)
        blob = compress_blob(payload)
        self.assertLess(len(blob), len(payload.encode("utf-8")))
        self.assertEqual(decompress_blob(blob), payload)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            skills_dir = root / ".antigravity" / "skills"
            skills_dir.mkdir(parents=True)
            (skills_dir / "sec-audit.md").write_text("[SKILL: sec-audit]\nCheck paths.", encoding="utf-8")
            (skills_dir / "pony-diff.md").write_text("[SKILL: pony-diff]\nMinimal diff.", encoding="utf-8")
            loader = LazySkillLoader(root, max_skill_chars=400)
            sec = loader.select_skill("Run security audit on auth")
            self.assertIsNotNone(sec)
            self.assertEqual(sec.name, "sec-audit")

    def test_config_roundtrip_toml(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = CompressorConfig()
            cfg.set("slicer", "target_window_lines", 42)
            cfg_path = root / "config" / "compressor.toml"
            cfg.save(cfg_path)
            loaded = load_config(root)
            self.assertEqual(loaded.get("slicer", "target_window_lines"), 42)
            self.assertEqual(loaded.get("state", "max_napkin_chars"), 600)


if __name__ == "__main__":
    unittest.main()
