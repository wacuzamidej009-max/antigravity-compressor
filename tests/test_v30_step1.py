from __future__ import annotations

import json
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path

from antigravity_compressor.agents.compression_tuner import AdaptiveCompressionTuner
from antigravity_compressor.core.budget_simulator import PromptBudgetSimulator
from antigravity_compressor.core.project_registry import ProjectRegistry
from antigravity_compressor.modules.git_hooks import BackgroundIndexerHook
from antigravity_compressor.modules.roi_dashboard import ROIDashboard


class TestV30Step1(unittest.TestCase):
    def test_project_registry_and_git_hooks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            proj_dir = base / "demo_repo"
            (proj_dir / ".git").mkdir(parents=True)
            (proj_dir / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
            (proj_dir / "app.py").write_text("print('ok')\n", encoding="utf-8")

            reg = ProjectRegistry(base / "projects.json")
            entry = reg.register_project(proj_dir, alias="Demo")
            self.assertEqual(entry.alias, "Demo")
            self.assertIn("Python", entry.stack)
            self.assertEqual(entry.git_branch, "main")
            self.assertTrue((proj_dir / ".antigravity" / "STATE.md").is_file())
            self.assertTrue((proj_dir / ".antigravity" / "skills" / "pony-diff.md").is_file())

            switched = reg.switch_project("Demo")
            self.assertEqual(switched.root_path, str(proj_dir.resolve()))

            hooks = BackgroundIndexerHook(proj_dir)
            installed = hooks.install()
            self.assertEqual(set(installed), {"post-commit", "post-checkout", "post-merge"})
            self.assertTrue(all(hooks.status().values()))
            self.assertEqual(len(hooks.uninstall()), 3)
            self.assertFalse(any(hooks.status().values()))

            self.assertTrue(reg.remove_project("Demo"))
            self.assertIsNone(reg.get_active())

    def test_budget_simulator_tuner_and_roi(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            prompt = (
                "[SYSTEM_RULES]\nUse SEARCH/REPLACE\n\n"
                "[CODE_SLICES]\n" + ("def f(): pass\n" * 40) + "\n\n"
                "[COMPRESSED_LOGS]\n" + ("AssertionError: bad status\n" * 60)
            )
            sim = PromptBudgetSimulator(max_tokens=5000, dominant_non_code_pct=40.0)
            report = sim.analyze(prompt, raw_input_text=prompt * 3)
            self.assertGreater(report.saved_pct, 60.0)
            self.assertTrue(any("[COMPRESSED_LOGS]" in w for w in report.warnings))
            self.assertIn("Tokens:", report.format_one_liner())

            ag_dir = base / ".antigravity"
            ag_dir.mkdir()
            db_path = ag_dir / "history.db"
            with sqlite3.connect(db_path) as conn:
                conn.execute(
                    "CREATE TABLE telemetry_runs (id INTEGER PRIMARY KEY, ts REAL, route TEXT, "
                    "raw_tokens INT, compressed_tokens INT, patch_accepted INT, retries INT)"
                )
                for i in range(6):
                    conn.execute(
                        "INSERT INTO telemetry_runs (ts, route, raw_tokens, compressed_tokens, patch_accepted, retries) "
                        "VALUES (?, ?, ?, ?, ?, ?)",
                        (time.time(), "local_ollama" if i < 4 else "antigravity", 10000, 2000, 0 if i < 3 else 1, 1 if i < 3 else 0),
                    )

            tuner = AdaptiveCompressionTuner(db_path)
            rec = tuner.evaluate(current_window_lines=35, current_llmlingua_rate=0.45)
            self.assertEqual(rec.action, "loosen")
            self.assertEqual(rec.new_window_lines, 40)

            toml_path = base / "compressor.toml"
            toml_path.write_text("target_window_lines = 35\nllmlingua_rate = 0.45\n", encoding="utf-8")
            self.assertTrue(tuner.apply_to_toml(toml_path, rec))
            self.assertIn("target_window_lines = 40", toml_path.read_text(encoding="utf-8"))

            (ag_dir / "prefix_cache.json").write_text(json.dumps({"cache_hits": 8, "cache_flushes": 2}), encoding="utf-8")
            roi = ROIDashboard(base).compute()
            self.assertEqual(roi.total_runs, 6)
            self.assertEqual(roi.saving_pct, 80.0)
            self.assertEqual(roi.kv_cache_hit_rate_pct, 80.0)
            self.assertEqual(roi.offloaded_from_antigravity_pct, 66.7)


if __name__ == "__main__":
    unittest.main()
