"""ag-compress CLI: init, doctor, pack, apply, wrap, index, stats, benchmark, serve, mcp, gui, export-bundle, hooks, calibrate."""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from . import __version__
from .app.bundle_exporter import BundleExporter
from .app.orchestrator import AppOrchestrator
from .core.config import CompressorConfig
from .core.project_registry import ProjectRegistry
from .modules.antigravity_bridge import DeliveryMode
from .modules.command_wrapper import CommandWrapper
from .modules.context_eval import ContextQualityEvaluator
from .modules.document_compactor import PageIndexRetriever
from .modules.gateway import create_gateway_server
from .modules.git_hooks import BackgroundIndexerHook
from .modules.github_agents import GitHubAgentHub
from .modules.mcp_server import run_mcp_stdio
from .modules.memory_store import ProjectMemoryStore
from .modules.pr_reviewer import PRReviewAgent
from .modules.repo_packer import RepoPacker
from .modules.response_catcher import ResponseCatcher
from .modules.roi_dashboard import ROIDashboard
from .modules.shadow_simulator import ShadowSimulator
from .modules.symbol_graph import SymbolGraph
from .modules.trace_exporter import TraceExporter


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ag-compress",
        description=f"Antigravity Compressor & Commander CLI (v{__version__})",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="Initialize .antigravity/ and config/compressor.toml in a repo")
    p_init.add_argument("path", nargs="?", default=".", help="Target repository directory")
    p_init.add_argument("--alias", default=None, help="Optional project alias")

    sub.add_parser("doctor", help="Inspect Python, Tkinter, [pro] deps, Git, and Antigravity bridge")

    p_pack = sub.add_parser("pack", help="Compress a task order + optional logs for a project")
    p_pack.add_argument("order", help="Task prompt/order text")
    p_pack.add_argument("--repo", default=".", help="Target repository path")
    p_pack.add_argument("--logs", default="", help="Optional raw logs text or path to log file")
    p_pack.add_argument(
        "--deliver",
        choices=[m.value for m in DeliveryMode],
        default=None,
        help="Optional delivery mode (omit for stdout dry-run)",
    )

    p_solve = sub.add_parser(
        "solve",
        help="Run speculative draft cascade (Ollama -> Gemini) with sandbox impacted-pytest verification",
    )
    p_solve.add_argument("order", help="Task prompt/order text")
    p_solve.add_argument("--repo", default=".", help="Target repository path")
    p_solve.add_argument("--logs", default="", help="Optional raw logs text or path to log file")
    p_solve.add_argument("--apply", action="store_true", help="Apply verified patch directly to disk")
    p_solve.add_argument(
        "--no-sandbox-tests",
        action="store_true",
        help="Disable automatic impacted pytest execution inside the sandbox",
    )
    p_solve.add_argument(
        "--escalate-mode",
        choices=[m.value for m in DeliveryMode],
        default=None,
        help="Deliver to Antigravity if cheap tiers fail verification",
    )

    p_apply = sub.add_parser("apply", help="Verify and apply a SEARCH/REPLACE or unified diff file")
    p_apply.add_argument("patch_file", help="Path to file containing LLM patch reply")
    p_apply.add_argument("--repo", default=".", help="Target repository path")
    p_apply.add_argument("--pytest", action="store_true", help="Run pytest verification with rollback")

    p_wrap = sub.add_parser("wrap", help="Run a command and build a compact fix packet on failure")
    p_wrap.add_argument("--repo", default=".", help="Target repository path")
    p_wrap.add_argument("--no-clipboard", action="store_true", help="Do not copy fix packet to clipboard")
    p_wrap.add_argument("cmd", nargs=argparse.REMAINDER, help="Command after --")

    p_index = sub.add_parser("index", help="Refresh incremental SQLite SymbolGraph")
    p_index.add_argument("--repo", default=".", help="Target repository path")
    p_index.add_argument("--quiet", action="store_true", help="Suppress output")

    p_stats = sub.add_parser("stats", help="Display ROI token & USD savings dashboard")
    p_stats.add_argument("--repo", default=".", help="Target repository path")
    p_stats.add_argument("--watch", action="store_true", help="Refresh continuously every 2s")

    p_bench = sub.add_parser("benchmark", help="Run offline ShadowSimulator compression benchmark")
    p_bench.add_argument("--repo", default=".", help="Target repository path")
    p_bench.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON report")

    p_serve = sub.add_parser("serve", help="Start local OpenAI-compatible HTTP proxy (:8787) with /metrics")
    p_serve.add_argument("--host", default="127.0.0.1")
    p_serve.add_argument("--port", type=int, default=8787)
    p_serve.add_argument("--upstream", default="", help="Upstream OpenAI base URL (optional)")
    p_serve.add_argument("--preset", default="", help="Upstream preset (lmstudio, vllm, sglang, anthropic, openrouter, deepseek, groq)")
    p_serve.add_argument("--model", default="", help="Default upstream model ID")

    p_eval = sub.add_parser("eval", help="Run ContextQualityEvaluator (Recall@K, MRR, Anchors, Patchability, P95)")
    p_eval.add_argument("--repo", default=".")
    p_eval.add_argument("--max-cases", type=int, default=6)
    p_eval.add_argument("--min-recall", type=float, default=0.0, help="Fail with exit code 1 if Recall@K is below threshold")
    p_eval.add_argument("--json", action="store_true", dest="as_json")

    p_mcp = sub.add_parser("mcp", help="Run stdio MCP server")
    p_mcp.add_argument("--repo", default=".")

    sub.add_parser("gui", help="Launch classic Antigravity Commander Tkinter application")

    p_studio = sub.add_parser("studio", help="Launch modern simplified Antigravity Commander Web Studio window")
    p_studio.add_argument("--port", type=int, default=0, help="Local port (0 = auto free port)")
    p_studio.add_argument("--no-browser", action="store_true", help="Do not auto-open app window")
    p_studio.add_argument("--self-test", action="store_true", help="Run headless verification and exit")
    p_studio.add_argument("--self-test-out", default=None, help="Optional JSON output file for --self-test")

    p_exp = sub.add_parser("export-bundle", help="Build portable v32.0 ZIP bundle with SHA-256 manifest")
    p_exp.add_argument("--repo", default=".")
    p_exp.add_argument("--output", default=None, help="Output .zip path")
    p_exp.add_argument("--verify", action="store_true", help="Verify exported archive immediately")

    p_hooks = sub.add_parser("hooks", help="Install or uninstall background Git indexer hooks")
    p_hooks.add_argument("action", choices=["install", "uninstall", "status"])
    p_hooks.add_argument("--repo", default=".")

    p_cal = sub.add_parser("calibrate", help="Run AdaptiveCompressionTuner on history.db")
    p_cal.add_argument("--repo", default=".")

    p_repomix = sub.add_parser("repomix", help="Pack repository into one compact XML/Markdown/Symbolic-IR file")
    p_repomix.add_argument("--repo", default=".")
    p_repomix.add_argument("--format", choices=["xml", "markdown", "ir"], default="xml", dest="fmt")
    p_repomix.add_argument("--output", default=None, help="Output file path (omit for stdout)")
    p_repomix.add_argument("--max-chars", type=int, default=80000)

    p_agents = sub.add_parser("agents", help="Discover, connect, or run open-source GitHub coding agents")
    p_agents.add_argument("action", choices=["list", "connect", "run"])
    p_agents.add_argument("target", nargs="?", default="all", help="Agent ID (aider, claude-code, codex, opencode, cline, openhands, swe-agent, all)")
    p_agents.add_argument("order", nargs="?", default="", help="Task prompt for 'run' action")
    p_agents.add_argument("--repo", default=".")
    p_agents.add_argument("--proxy-port", type=int, default=8787)
    p_agents.add_argument("--dry-run", action="store_true", help="Build compressed command without executing binary")

    p_doc = sub.add_parser("doc", help="Compact MD/HTML/DOCX/XLSX/PDF with vectorless PageIndex")
    p_doc.add_argument("file", help="Path to document file")
    p_doc.add_argument("--query", default="", help="Query to select relevant sections")
    p_doc.add_argument("--max-chars", type=int, default=3500)

    p_mem = sub.add_parser("memory", help="Manage long-term episodic project memory (SQLite)")
    p_mem.add_argument("action", choices=["add", "search", "list"])
    p_mem.add_argument("text", nargs="?", default="")
    p_mem.add_argument("--kind", default="convention")
    p_mem.add_argument("--repo", default=".")

    p_traces = sub.add_parser("traces", help="Inspect OpenTelemetry/Langfuse-compatible JSONL traces")
    p_traces.add_argument("--repo", default=".")
    p_traces.add_argument("--limit", type=int, default=10)

    p_rev = sub.add_parser("review-pr", help="Run compressed AI PR auto-review via Anthropic or Gemini API")
    p_rev.add_argument("--repo", default=".")
    p_rev.add_argument("--base", default="origin/main", help="Git base ref for diff (default: origin/main)")
    p_rev.add_argument("--diff-file", default=None, help="Read unified diff from file instead of running git diff")
    p_rev.add_argument("--provider", choices=["auto", "anthropic", "gemini"], default="auto")
    p_rev.add_argument("--model", default=None, help="Override LLM model ID")
    p_rev.add_argument("--post-github-pr", type=int, default=None, help="GitHub PR number to upsert review comment")
    p_rev.add_argument("--github-repo", default=None, help="GitHub repository in owner/repo format")
    p_rev.add_argument("--output", default=None, help="Write review Markdown to file")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.command == "init":
        repo = Path(args.path).resolve()
        reg = ProjectRegistry()
        entry = reg.register_project(repo, alias=args.alias, auto_init=True)
        cfg_path = repo / "config" / "compressor.toml"
        if not cfg_path.is_file():
            CompressorConfig().save(cfg_path)
        rules_path = repo / ".antigravityrules"
        if not rules_path.is_file():
            rules_path.write_text(
                "Return minimal SEARCH/REPLACE (with FILE: path) or unified diff only. No prose or recap.\n",
                encoding="utf-8",
            )
        print(f"Initialized project '{entry.alias}' at {entry.root_path} (stack={entry.stack}, branch={entry.git_branch})")
        return 0

    if args.command == "doctor":
        print(AppOrchestrator().doctor_report())
        return 0

    if args.command == "pack":
        repo = Path(args.repo).resolve()
        logs_text = args.logs
        if logs_text and Path(logs_text).is_file():
            logs_text = Path(logs_text).read_text(encoding="utf-8", errors="replace")
        reg = ProjectRegistry(repo / ".antigravity" / "_cli_registry.json")
        reg.register_project(repo, alias=repo.name, auto_init=True)
        reg.switch_project(repo.name)
        orch = AppOrchestrator(registry=reg)
        if args.deliver:
            res = orch.process_and_send(args.order, logs_text, DeliveryMode(args.deliver))
            print(res.budget_report.format_one_liner())
            print(res.delivery_report.message)
        else:
            prev = orch.preview_packet(args.order, logs_text)
            print(prev.compressed_prompt)
            print("\n--- " + prev.budget_report.format_one_liner() + " ---", file=sys.stderr)
        return 0

    if args.command == "solve":
        repo = Path(args.repo).resolve()
        logs_text = args.logs
        if logs_text and Path(logs_text).is_file():
            logs_text = Path(logs_text).read_text(encoding="utf-8", errors="replace")
        reg = ProjectRegistry(repo / ".antigravity" / "_cli_registry.json")
        reg.register_project(repo, alias=repo.name, auto_init=True)
        reg.switch_project(repo.name)
        orch = AppOrchestrator(registry=reg)
        esc_mode = DeliveryMode(args.escalate_mode) if args.escalate_mode else None
        res = orch.try_speculative_solve(
            order_text=args.order,
            logs_text=logs_text,
            apply_on_success=args.apply,
            escalate_mode=esc_mode,
            run_impacted_tests=not args.no_sandbox_tests,
        )
        dec = res.decision
        ok_attempt = next((a for a in reversed(dec.attempt_details) if a.status == "ok"), None)
        tests_info = (
            f" | sandbox_tests={ok_attempt.tests_run} ({ok_attempt.test_runner})"
            if ok_attempt and ok_attempt.tests_run
            else ""
        )
        print(
            f"Speculative result: resolved_by={dec.resolved_by} | "
            f"escalated={dec.escalated_to_antigravity} | attempts={dec.attempts}{tests_info}"
        )
        if not dec.escalated_to_antigravity and dec.patch_text:
            print(dec.patch_text)
            return 0
        if dec.diagnosis_block:
            print(dec.diagnosis_block, file=sys.stderr)
        if res.escalated_delivery:
            print(res.escalated_delivery.message, file=sys.stderr)
        return 1 if dec.escalated_to_antigravity else 0

    if args.command == "apply":
        repo = Path(args.repo).resolve()
        raw_patch = Path(args.patch_file).read_text(encoding="utf-8", errors="replace")
        reg = ProjectRegistry(repo / ".antigravity" / "_cli_registry.json")
        reg.register_project(repo, alias=repo.name, auto_init=False)
        reg.switch_project(repo.name)
        orch = AppOrchestrator(registry=reg)
        caught = ResponseCatcher().parse(raw_patch)
        result = orch.apply_patch(caught, run_pytest=args.pytest)
        print(result.message)
        return 0 if result.ok else 1

    if args.command == "wrap":
        cmd = list(args.cmd)
        if cmd and cmd[0] == "--":
            cmd = cmd[1:]
        if not cmd:
            print("Usage: ag-compress wrap -- <command>", file=sys.stderr)
            return 2
        wrapper = CommandWrapper(Path(args.repo), auto_copy_clipboard=not args.no_clipboard)
        res = wrapper.run_wrapped(cmd)
        if res.returncode == 0:
            print("Command succeeded (exit 0).")
            return 0
        print(res.fix_packet)
        return res.returncode

    if args.command == "index":
        stats = SymbolGraph(Path(args.repo)).refresh()
        if not args.quiet:
            print(
                f"Indexed {stats['total_files']} files "
                f"(updated={stats['updated']}, skipped={stats['skipped']}, removed={stats['removed']})"
            )
        return 0

    if args.command == "stats":
        dash = ROIDashboard(Path(args.repo))
        if not args.watch:
            print(dash.render_text())
            return 0
        try:
            while True:
                print("\033[2J\033[H" + dash.render_text(), flush=True)
                time.sleep(2.0)
        except KeyboardInterrupt:
            return 0

    if args.command == "benchmark":
        report = ShadowSimulator().run(Path(args.repo))
        if args.as_json:
            payload = {
                "repo_root": report.repo_root,
                "mean_saving_pct": report.mean_saving_pct,
                "min_anchor_retention_pct": report.min_anchor_retention_pct,
                "kv_hit_rate_pct": report.kv_hit_rate_pct,
                "mean_latency_ms": report.mean_latency_ms,
                "scenarios": [s.__dict__ for s in report.scenarios],
            }
            print(json.dumps(payload, ensure_ascii=False, indent=2))
            return 0
        print(f"=== ShadowSimulator Benchmark ({report.repo_root}) ===")
        for sc in report.scenarios:
            print(
                f"- {sc.name:28s} | raw={sc.raw_tokens:5d} -> comp={sc.compressed_tokens:4d} "
                f"({sc.saving_pct:5.1f}% saved) | anchors={sc.anchor_retention_pct:5.1f}% "
                f"| kv={'HIT' if sc.kv_cache_hit else 'MISS':4s} | {sc.latency_ms:6.2f} ms"
            )
        print(
            f"Summary: mean_saving={report.mean_saving_pct:.1f}% | "
            f"min_anchor_retention={report.min_anchor_retention_pct:.1f}% | "
            f"kv_hit_rate={report.kv_hit_rate_pct:.1f}% | mean_latency={report.mean_latency_ms:.2f} ms"
        )
        return 0

    if args.command == "serve":
        server = create_gateway_server(
            host=args.host,
            port=args.port,
            upstream_base_url=args.upstream,
            preset=args.preset,
            default_model=args.model,
        )
        print(
            f"Antigravity Gateway v2 listening on http://{args.host}:{args.port}/v1 "
            f"(metrics: /metrics, preset={args.preset or 'loopback'})"
        )
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            server.shutdown()
        return 0

    if args.command == "eval":
        ev = ContextQualityEvaluator().evaluate(Path(args.repo), max_cases=args.max_cases)
        if args.as_json:
            payload = {
                "repo_root": ev.repo_root,
                "mean_recall_at_k": ev.mean_recall_at_k,
                "mrr": ev.mrr,
                "min_anchor_retention_pct": ev.min_anchor_retention_pct,
                "patchability_rate_pct": ev.patchability_rate_pct,
                "mean_saving_pct": ev.mean_saving_pct,
                "p50_latency_ms": ev.p50_latency_ms,
                "p95_latency_ms": ev.p95_latency_ms,
                "cases": [c.__dict__ for c in ev.cases],
            }
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            print(f"=== ContextQualityEvaluator ({ev.repo_root}) ===")
            for c in ev.cases:
                print(
                    f"- {c.name:36s} | recall={c.recall_at_k:.2f} | rr={c.reciprocal_rank:.2f} "
                    f"| patchable={'YES' if c.patchable else 'NO ':3s} | saved={c.saving_pct:5.1f}% | {c.latency_ms:6.2f} ms"
                )
            print(
                f"Summary: Recall@K={ev.mean_recall_at_k:.3f} | MRR={ev.mrr:.3f} | "
                f"Anchors={ev.min_anchor_retention_pct:.1f}% | Patchability={ev.patchability_rate_pct:.1f}% | "
                f"Saving={ev.mean_saving_pct:.1f}% | P50={ev.p50_latency_ms:.2f}ms | P95={ev.p95_latency_ms:.2f}ms"
            )
        if args.min_recall > 0 and ev.mean_recall_at_k < args.min_recall:
            print(f"Eval gate failed: Recall@K {ev.mean_recall_at_k:.3f} < {args.min_recall:.3f}", file=sys.stderr)
            return 1
        return 0

    if args.command == "mcp":
        run_mcp_stdio(Path(args.repo))
        return 0

    if args.command == "gui":
        from .app.commander_gui import launch_commander

        launch_commander(backend=AppOrchestrator())
        return 0

    if args.command == "studio":
        from .app.web_studio import launch_web_studio, run_studio_self_test

        if args.self_test:
            return run_studio_self_test(out_file=args.self_test_out)
        launch_web_studio(port=args.port, open_window=not args.no_browser)
        return 0

    if args.command == "export-bundle":
        exporter = BundleExporter(Path(args.repo))
        out = Path(args.output) if args.output else None
        rep = exporter.export_bundle(output_path=out)
        print(
            f"Exported bundle: {rep.bundle_path} "
            f"(v{rep.version}, {rep.file_count} files, {rep.archive_bytes:,} bytes, sha256={rep.manifest_sha256[:16]})"
        )
        if args.verify:
            vrep = BundleExporter.verify_bundle(Path(rep.bundle_path))
            print(f"Verification: ok={vrep.ok} verified_files={vrep.verified_files} errors={vrep.errors}")
            return 0 if vrep.ok else 1
        return 0

    if args.command == "hooks":
        hooks = BackgroundIndexerHook(Path(args.repo))
        if args.action == "install":
            print("Installed hooks:", hooks.install())
        elif args.action == "uninstall":
            print("Removed hooks:", hooks.uninstall())
        else:
            print("Hooks status:", hooks.status())
        return 0

    if args.command == "calibrate":
        repo = Path(args.repo).resolve()
        reg = ProjectRegistry(repo / ".antigravity" / "_cli_registry.json")
        reg.register_project(repo, alias=repo.name, auto_init=False)
        reg.switch_project(repo.name)
        rec = AppOrchestrator(registry=reg).calibrate_compression()
        print(
            f"Calibration action={rec.action} samples={rec.sample_size} retry_rate={rec.retry_rate:.1%} "
            f"window={rec.new_window_lines} llmlingua_rate={rec.new_llmlingua_rate} ({rec.reason})"
        )
        return 0

    if args.command == "repomix":
        rep = RepoPacker(Path(args.repo), max_total_chars=args.max_chars).pack(output_format=args.fmt)
        if args.output:
            out_p = Path(args.output).resolve()
            out_p.parent.mkdir(parents=True, exist_ok=True)
            out_p.write_text(rep.content, encoding="utf-8")
            print(
                f"Packed {rep.files_included} files ({rep.output_format}) -> {out_p} "
                f"(tokens {rep.raw_tokens} -> {rep.packed_tokens}, saved {rep.saving_pct:.1f}%)"
            )
        else:
            print(rep.content)
        return 0

    if args.command == "doc":
        res = PageIndexRetriever(max_chars=args.max_chars).retrieve_from_file(
            Path(args.file), query=args.query
        )
        print(res.rendered_context)
        print(f"\n--- PageIndex saved {res.saved_pct:.1f}% ({res.raw_chars} -> {len(res.rendered_context)} chars) ---", file=sys.stderr)
        return 0

    if args.command == "memory":
        store = ProjectMemoryStore(Path(args.repo))
        if args.action == "add":
            item = store.remember(args.text, kind=args.kind)
            print(f"Saved memory #{item.id} [{item.kind}]: {item.content}")
        elif args.action == "search":
            for it in store.recall(args.text):
                print(f"#{it.id} [{it.kind}] {it.content}")
        else:
            for it in store.list_all():
                print(f"#{it.id} [{it.kind}] (hits={it.hit_count}) {it.content}")
        return 0

    if args.command == "traces":
        exp = TraceExporter(Path(args.repo))
        print("Trace summary:", exp.summarize())
        for sp in exp.read_recent(limit=args.limit):
            print(f"- {sp.get('name')} | {sp.get('duration_ms')} ms | {sp.get('status')} | {sp.get('attributes')}")
        return 0

    if args.command == "agents":
        hub = GitHubAgentHub(Path(args.repo))
        if args.action == "list":
            print("=== GitHub Coding & Optimization Agents ===")
            for st in hub.discover():
                inst = "INSTALLED" if st.installed else "missing"
                cfg_s = "CONFIGURED" if st.configured else "not-linked"
                print(
                    f"- {st.agent_id:12s} ({st.github_repo:24s}) | {inst:9s} | {cfg_s:10s} | mode={st.integration_mode}"
                )
            return 0
        if args.action == "connect":
            files = hub.connect(target=args.target, proxy_port=args.proxy_port)
            print("Connected GitHub agent configs:")
            for p in files:
                print(f"  - {p}")
            return 0
        if args.action == "run":
            if not args.order.strip():
                print("Provide task text: ag-compress agents run <agent> \"<task>\" [--dry-run]", file=sys.stderr)
                return 2
            res = hub.run_agent(agent_id=args.target, order_text=args.order, dry_run=args.dry_run)
            print(res.message)
            if res.stdout:
                print(res.stdout)
            return 0 if res.returncode == 0 else 1

    if args.command == "review-pr":
        import os

        agent = PRReviewAgent(Path(args.repo))
        if args.diff_file:
            diff_text = Path(args.diff_file).read_text(encoding="utf-8", errors="replace")
        else:
            diff_text = agent.collect_git_diff(base_ref=args.base)
        if not diff_text.strip():
            msg = "No diff changes detected for PR review."
            if args.output:
                Path(args.output).write_text(msg + "\n", encoding="utf-8")
            print(msg)
            return 0

        report = agent.review(diff_text=diff_text, provider=args.provider, model=args.model)
        if args.output:
            out_p = Path(args.output).resolve()
            out_p.parent.mkdir(parents=True, exist_ok=True)
            out_p.write_text(report.review_markdown + "\n", encoding="utf-8")
        else:
            print(report.review_markdown)

        if args.post_github_pr is not None:
            gh_repo = args.github_repo or os.environ.get("GITHUB_REPOSITORY", "")
            gh_token = os.environ.get("GITHUB_TOKEN", "") or os.environ.get("GITHUB_PAT", "")
            if gh_repo and gh_token:
                url = PRReviewAgent.post_github_pr_comment(
                    repo=gh_repo,
                    pr_number=int(args.post_github_pr),
                    markdown_body=report.review_markdown,
                    token=gh_token,
                )
                print(f"Posted PR review comment ({report.provider_used}/{report.model_used}) -> {url}")
            else:
                print("Skipping GitHub comment post: GITHUB_REPOSITORY or GITHUB_TOKEN not set.")
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
