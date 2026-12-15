from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from antigravity_compressor.agents.state_compactor import StateCompactorAgent
from antigravity_compressor.core.prefix_cache_guard import PrefixCacheGuard
from antigravity_compressor.modules.egress_interceptor import OutputStreamInterceptor
from antigravity_compressor.modules.history_compactor import ConversationDeltaCompactor
from antigravity_compressor.modules.tool_interceptor import ToolOutputInterceptor


class TestV28Sprint1(unittest.TestCase):
    def test_prefix_cache_holds_on_small_update_and_tracks_deletions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            guard = PrefixCacheGuard(Path(tmp) / "prefix_cache.json", ttl_seconds=300, flush_delta_chars=200)
            rules = "Return SEARCH/REPLACE only."
            state_v1 = "Stack: Python 3.15\nRule: use utf-8\nOld rule: remove me"
            state_v2 = "Stack: Python 3.15\nRule: use utf-8\nERR: ImportError -> add __init__.py"

            env1 = guard.build_prefix(rules, state_v1, now=1000.0)
            env2 = guard.build_prefix(rules, state_v2, now=1050.0)

            self.assertFalse(env1.cache_hit)
            self.assertTrue(env2.cache_hit)
            self.assertEqual(env1.prefix_hash, env2.prefix_hash)
            self.assertIn("+ ERR: ImportError -> add __init__.py", env2.delta_state)
            self.assertIn("- Old rule: remove me", env2.delta_state)

            # Expired TTL forces refresh
            env3 = guard.build_prefix(rules, state_v2, now=1400.0)
            self.assertFalse(env3.cache_hit)

    def test_state_compactor_deduplicates_napkin_and_folds_state(self) -> None:
        compactor = StateCompactorAgent(max_state_chars=220, max_napkin_chars=200)
        napkin = (
            "ERR: ModuleNotFoundError pydantic -> install uv sync\n"
            "ERR: ModuleNotFoundError pydantic -> install uv sync --extra pro\n"
            "ERR: cp1251 decode error -> pass encoding=utf-8\n"
        )
        compact_n = compactor.compact_napkin(napkin)
        self.assertEqual(compact_n.count("ModuleNotFoundError"), 1)
        self.assertIn("--extra pro", compact_n)

        long_state = "Stack: Python\n" + "\n".join(f"- [x] Task {i} — long details here" for i in range(15))
        compact_s = compactor.compact_state(long_state)
        self.assertIn("[COMPLETED_MILESTONES]", compact_s)
        self.assertLessEqual(len(compact_s), 220)

    def test_history_and_egress_and_tool_interceptors(self) -> None:
        hist = ConversationDeltaCompactor(keep_recent_messages=2, fold_min_chars=50)
        messages = [
            {"role": "system", "content": "STATIC_RULES"},
            {"role": "assistant", "content": "<<<<<<< SEARCH\n" + ("x" * 100) + "\n=======\ny\n>>>>>>> REPLACE"},
            {"role": "user", "content": "next"},
            {"role": "assistant", "content": "recent"},
        ]
        compacted = hist.compact_messages(messages)
        self.assertEqual(compacted[0]["content"], "STATIC_RULES")
        self.assertTrue(compacted[1]["content"].startswith("[FOLDED role=assistant type=patch"))

        egress = OutputStreamInterceptor()
        raw_llm = (
            "<think>long chain of thought</think>\n"
            "<<<<<<< SEARCH\ndef foo():\n\treturn 1\n=======\ndef foo():\n\treturn 2\n>>>>>>> REPLACE"
        )
        target_file = "class A:\n    def foo():\n        return 1\n"
        patched = egress.prepare_patch(raw_llm, target_file_content=target_file)
        self.assertNotIn("<think>", patched)
        self.assertIn("    def foo():\n        return 1", patched)

        tool = ToolOutputInterceptor(max_summary_lines=5)
        fake_pytest = "\n".join(
            ["collecting ..."] * 40
            + ["FAILED tests/test_app.py::test_login", "E   AssertionError: 401 != 200", "1 failed, 20 passed in 0.4s"]
        )
        summary = tool.compress_output("pytest -q", fake_pytest)
        self.assertIn("FAILED tests/test_app.py::test_login", summary)
        self.assertIn("AssertionError: 401 != 200", summary)
        self.assertLess(len(summary), len(fake_pytest))


if __name__ == "__main__":
    unittest.main()
