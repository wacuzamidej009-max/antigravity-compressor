"""Antigravity Commander Web Studio: simplified 1-click desktop web app with SmartAutoDispatcher."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import urllib.request
import webbrowser
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from .. import __version__
from ..agents.speculative_router import OPENAI_COMPAT_PRESETS
from ..modules.antigravity_bridge import DeliveryMode
from ..modules.repo_packer import RepoPacker
from ..modules.response_catcher import ResponseCatcher
from ..modules.roi_dashboard import ROIDashboard
from .orchestrator import AppOrchestrator
from .web_studio_ui import STUDIO_HTML

_TRACEBACK_RE = re.compile(
    r"(Traceback \(most recent call last\):|AssertionError|File \"[^\"]+\", line \d+|FAILED\s+tests/|ERROR\s+in\s+)",
    flags=re.IGNORECASE,
)


@dataclass(frozen=True)
class SmartDispatchResult:
    ok: bool
    detected_kind: str  # "patch" | "traceback_or_log" | "task"
    action_taken: str
    headline: str
    route_summary: str
    output_text: str
    raw_tokens: int = 0
    compressed_tokens: int = 0
    saving_pct: float = 0.0
    suggested_patch: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "detected_kind": self.detected_kind,
            "action_taken": self.action_taken,
            "headline": self.headline,
            "route_summary": self.route_summary,
            "output_text": self.output_text,
            "raw_tokens": self.raw_tokens,
            "compressed_tokens": self.compressed_tokens,
            "saving_pct": self.saving_pct,
            "suggested_patch": self.suggested_patch,
        }


class SmartAutoDispatcher:
    """Automatically classifies pasted user input and routes it to the optimal execution channel."""

    def __init__(self, orchestrator: AppOrchestrator) -> None:
        self.orchestrator = orchestrator

    @staticmethod
    def classify_and_split(raw_text: str) -> tuple[str, str, str]:
        """Returns (kind, order_text, logs_text)."""
        text = raw_text.strip()
        if not text:
            raise ValueError("Пустой ввод.")

        caught = ResponseCatcher().parse(text)
        if caught.has_applicable_patch:
            return "patch", "", text

        m = _TRACEBACK_RE.search(text)
        if m:
            before = text[: m.start()].strip()
            log_part = text[m.start() :].strip()
            order = before if len(before) >= 8 else "Найди причину и исправь ошибку из приложенного лога минимальным патчем"
            return "traceback_or_log", order, log_part

        return "task", text, ""

    def channel_status(self) -> dict[str, Any]:
        cfg = self.orchestrator.load_project_config()
        ollama, gemini, compat = self.orchestrator.build_live_clients(cfg)
        ollama_ok = ollama.is_available(timeout=0.35)
        compat_ok = compat.is_available(timeout=0.35) if compat is not None else False
        gemini_ok = gemini.is_available()
        win_ok, _ = self.orchestrator.probe_bridge()
        return {
            "antigravity": bool(win_ok),
            "ollama": bool(ollama_ok),
            "compat": bool(compat_ok),
            "compat_label": compat.provider_name.replace("openai_compat:", "") if compat else "LM Studio / API",
            "gemini": bool(gemini_ok),
            "any_live_llm": bool(ollama_ok or compat_ok or gemini_ok),
        }

    def dispatch(
        self,
        raw_text: str,
        mode: str = "auto",
        auto_apply: bool = False,
    ) -> SmartDispatchResult:
        project = self.orchestrator.get_active_project()
        if not project:
            raise RuntimeError("Сначала выберите папку проекта (Шаг 1).")

        kind, order_text, logs_text = self.classify_and_split(raw_text)
        req_mode = mode.lower().strip()

        # 1. Pasted AI patch -> clean, PromptFirewall-audit, and apply safely with rollback
        if kind == "patch" or req_mode == "patch":
            caught = ResponseCatcher().parse(raw_text)
            apply_res = self.orchestrator.apply_patch(caught, run_pytest=False)
            files_str = ", ".join(apply_res.files_changed) if apply_res.files_changed else "—"
            headline = (
                f"✅ Патч распознан, проверен и применён к файлам: {files_str}"
                if apply_res.ok
                else f"⚠️ Патч отклонён с безопасным откатом: {apply_res.message}"
            )
            return SmartDispatchResult(
                ok=apply_res.ok,
                detected_kind="patch",
                action_taken="patch_apply",
                headline=headline,
                route_summary="PromptFirewall → PatchApplier",
                output_text=f"{apply_res.message}\n\nИзменённые файлы: {files_str}\n\n{caught.cleaned_text}",
            )

        # 2. Preview-only mode
        if req_mode == "preview":
            prev = self.orchestrator.preview_packet(order_text=order_text, logs_text=logs_text)
            return SmartDispatchResult(
                ok=True,
                detected_kind=kind,
                action_taken="preview",
                headline=(
                    f"👁 Предпросмотр готов: сжато на {prev.budget_report.saved_pct:.1f}% "
                    f"(якоря {prev.anchor_retention_pct:.0f}%, секретов скрыто: {prev.redacted_secrets})"
                ),
                route_summary=f"Preview • {prev.route_tier}",
                output_text=prev.compressed_prompt,
                raw_tokens=prev.budget_report.raw_input_tokens,
                compressed_tokens=prev.budget_report.total_tokens,
                saving_pct=prev.budget_report.saved_pct,
            )

        # 3. Auto-route: prefer live sandbox LLM when available (or explicit 'sandbox' mode)
        channels = self.channel_status()
        if req_mode == "sandbox" or (req_mode == "auto" and channels["any_live_llm"]):
            spec = self.orchestrator.try_speculative_solve(
                order_text=order_text,
                logs_text=logs_text,
                apply_on_success=auto_apply,
                escalate_mode=DeliveryMode.WINDOW_PASTE_AND_SEND,
            )
            dec = spec.decision
            if not dec.escalated_to_antigravity:
                applied_note = " и применён к проекту" if spec.applied_to_disk else " (нажмите «Применить» ниже)"
                return SmartDispatchResult(
                    ok=True,
                    detected_kind=kind,
                    action_taken="sandbox_solved",
                    headline=(
                        f"🤖 Решено локально через {dec.resolved_by}, проверено в песочнице с автотестами{applied_note}!"
                    ),
                    route_summary=f"{dec.resolved_by} (песочница OK)",
                    output_text=dec.draft_patch or spec.final_prompt,
                    raw_tokens=spec.preview.budget_report.raw_input_tokens,
                    compressed_tokens=spec.preview.budget_report.total_tokens,
                    saving_pct=spec.preview.budget_report.saved_pct,
                    suggested_patch="" if spec.applied_to_disk else dec.draft_patch,
                )
            esc_msg = (
                spec.escalated_delivery.message
                if spec.escalated_delivery
                else "Сжатый пакет с диагностикой готов для вставки в Antigravity."
            )
            return SmartDispatchResult(
                ok=True,
                detected_kind=kind,
                action_taken="escalated_to_antigravity",
                headline=f"🎯 Песочница собрала диагностику → перенаправлено в Antigravity: {esc_msg}",
                route_summary=f"Эскалация → Antigravity ({', '.join(dec.attempts)})",
                output_text=spec.final_prompt,
                raw_tokens=spec.preview.budget_report.raw_input_tokens,
                compressed_tokens=spec.preview.budget_report.total_tokens,
                saving_pct=spec.preview.budget_report.saved_pct,
            )

        # 4. Direct compress & deliver to Antigravity IDE window (with automatic clipboard + queue fallback)
        exec_res = self.orchestrator.process_and_send(
            order_text=order_text,
            logs_text=logs_text,
            mode=DeliveryMode.WINDOW_PASTE_AND_SEND,
        )
        deliv = exec_res.delivery_report
        kind_ru = "Ошибка/лог" if kind == "traceback_or_log" else "Задача"
        dest_ru = (
            "вставлено прямо в окно Antigravity IDE"
            if deliv.ok and not deliv.fallback_triggered
            else "скопировано в буфер обмена (просто нажмите Ctrl+V в Antigravity)"
        )
        return SmartDispatchResult(
            ok=deliv.ok,
            detected_kind=kind,
            action_taken="delivered_antigravity",
            headline=(
                f"🚀 {kind_ru} сжата на {exec_res.budget_report.saved_pct:.1f}% → {dest_ru}"
            ),
            route_summary=f"Symbolic-IR → {deliv.mode_used}",
            output_text=exec_res.compressed_prompt,
            raw_tokens=exec_res.budget_report.raw_input_tokens,
            compressed_tokens=exec_res.budget_report.total_tokens,
            saving_pct=exec_res.budget_report.saved_pct,
        )


def _pick_folder_native() -> str:
    """Opens native OS folder picker dialog via tkinter (stdlib)."""
    try:
        import tkinter as tk
        from tkinter import filedialog

        root = tk.Tk()
        root.withdraw()
        try:
            root.attributes("-topmost", True)
        except Exception:
            pass
        folder = filedialog.askdirectory(title="Выберите папку проекта для Antigravity Commander")
        root.destroy()
        return str(folder or "")
    except Exception as exc:
        raise RuntimeError(f"Нативный диалог выбора папки недоступен: {exc}") from exc


def create_studio_server(
    host: str = "127.0.0.1",
    port: int = 0,
    orchestrator: AppOrchestrator | None = None,
) -> ThreadingHTTPServer:
    """Creates local Pure-Python HTTP server powering Antigravity Commander Web Studio."""
    orch = orchestrator or AppOrchestrator()
    dispatcher = SmartAutoDispatcher(orch)

    class _Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def _send_json(self, status: int, body: dict[str, Any]) -> None:
            raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _send_html(self, html: str) -> None:
            raw = html.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _read_json(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b"{}"
            return json.loads(raw.decode("utf-8", errors="replace")) if raw.strip() else {}

        def do_GET(self) -> None:
            path = self.path.split("?", 1)[0].rstrip("/")
            if path in {"", "/"}:
                self._send_html(STUDIO_HTML)
                return
            if path == "/api/health":
                self._send_json(200, {"status": "ok", "version": __version__, "service": "antigravity-web-studio"})
                return
            if path == "/api/state":
                active = orch.get_active_project()
                cfg = orch.load_project_config()
                roi_data = None
                if active:
                    snap = ROIDashboard(Path(active.root_path)).compute()
                    roi_data = {
                        "runs": snap.total_runs,
                        "saving_pct": snap.saving_pct,
                        "saved_tokens": snap.saved_tokens,
                        "saved_usd": snap.estimated_usd_saved,
                        "offload_pct": snap.offloaded_from_antigravity_pct,
                    }
                self._send_json(
                    200,
                    {
                        "version": __version__,
                        "projects": [
                            {
                                "alias": p.alias,
                                "root_path": p.root_path,
                                "stack": p.stack,
                                "git_branch": p.git_branch,
                            }
                            for p in orch.list_projects()
                        ],
                        "active_project": (
                            {
                                "alias": active.alias,
                                "root_path": active.root_path,
                                "stack": active.stack,
                                "git_branch": active.git_branch,
                            }
                            if active
                            else None
                        ),
                        "channels": dispatcher.channel_status(),
                        "presets": sorted(OPENAI_COMPAT_PRESETS.keys()),
                        "settings": {
                            "openai_compat_preset": str(cfg.get("router", "openai_compat_preset", "")),
                            "openai_compat_model": str(cfg.get("router", "openai_compat_model", "")),
                            "ollama_model": str(cfg.get("router", "ollama_model", "qwen2.5-coder:7b")),
                            "gemini_model": str(cfg.get("router", "gemini_model", "gemini-2.5-flash")),
                            "run_impacted_tests": bool(cfg.get("speculative_router", "run_impacted_tests", True)),
                        },
                        "roi": roi_data,
                    },
                )
                return
            self._send_json(404, {"error": "not_found"})

        def do_POST(self) -> None:
            path = self.path.split("?", 1)[0].rstrip("/")
            try:
                body = self._read_json()
                if path == "/api/projects/pick":
                    folder = _pick_folder_native()
                    if not folder:
                        self._send_json(200, {"cancelled": True})
                        return
                    entry = orch.register_project(Path(folder))
                    self._send_json(
                        200,
                        {
                            "cancelled": False,
                            "project": {"alias": entry.alias, "root_path": entry.root_path},
                        },
                    )
                    return

                if path == "/api/projects/add":
                    entry = orch.register_project(Path(str(body.get("path", ""))))
                    self._send_json(
                        200,
                        {"project": {"alias": entry.alias, "root_path": entry.root_path}},
                    )
                    return

                if path == "/api/projects/switch":
                    entry = orch.switch_project(str(body.get("alias", "")))
                    self._send_json(200, {"project": {"alias": entry.alias, "root_path": entry.root_path}})
                    return

                if path == "/api/clipboard/read":
                    active = orch.get_active_project()
                    root = Path(active.root_path) if active else Path.cwd()
                    bridge = orch._make_bridge(root, orch.load_project_config())
                    self._send_json(200, {"text": bridge.clipboard.read_text()})
                    return

                if path == "/api/clipboard/copy":
                    active = orch.get_active_project()
                    root = Path(active.root_path) if active else Path.cwd()
                    bridge = orch._make_bridge(root, orch.load_project_config())
                    ok = bridge.clipboard.copy_text(str(body.get("text", "")))
                    self._send_json(200, {"ok": ok})
                    return

                if path == "/api/auto":
                    res = dispatcher.dispatch(
                        raw_text=str(body.get("text", "")),
                        mode=str(body.get("mode", "auto")),
                        auto_apply=bool(body.get("auto_apply", False)),
                    )
                    self._send_json(200, res.to_dict())
                    return

                if path == "/api/patch/catch":
                    caught = orch.catch_reply_from_clipboard()
                    self._send_json(
                        200,
                        {
                            "patch_format": caught.patch_format,
                            "cleaned_text": caught.cleaned_text,
                            "target_files": caught.target_files,
                            "has_applicable_patch": caught.has_applicable_patch,
                        },
                    )
                    return

                if path == "/api/patch/apply":
                    caught = ResponseCatcher().parse(str(body.get("patch_text", "")))
                    res = orch.apply_patch(caught, run_pytest=False)
                    self._send_json(
                        200,
                        {
                            "ok": res.ok,
                            "message": res.message,
                            "files_changed": res.files_changed,
                            "rolled_back": res.rolled_back,
                        },
                    )
                    return

                if path == "/api/settings":
                    cfg = orch.load_project_config()
                    cfg.set("router", "openai_compat_preset", str(body.get("openai_compat_preset", "")))
                    cfg.set("router", "openai_compat_model", str(body.get("openai_compat_model", "")))
                    cfg.set("router", "ollama_model", str(body.get("ollama_model", "qwen2.5-coder:7b")))
                    cfg.set("router", "gemini_model", str(body.get("gemini_model", "gemini-2.5-flash")))
                    cfg.set("speculative_router", "run_impacted_tests", bool(body.get("run_impacted_tests", True)))
                    saved = orch.save_project_config(cfg)
                    self._send_json(200, {"ok": True, "path": str(saved)})
                    return

                if path == "/api/repomix":
                    active = orch.get_active_project()
                    if not active:
                        raise RuntimeError("Сначала выберите проект.")
                    root = Path(active.root_path)
                    rep = RepoPacker(root).pack(output_format="ir")
                    out_file = root / ".antigravity" / f"{active.alias}-symbolic-ir.txt"
                    out_file.parent.mkdir(parents=True, exist_ok=True)
                    out_file.write_text(rep.content, encoding="utf-8")
                    bridge = orch._make_bridge(root, orch.load_project_config())
                    bridge.clipboard.copy_text(rep.content)
                    self._send_json(
                        200,
                        {
                            "files_included": rep.files_included,
                            "raw_tokens": rep.raw_tokens,
                            "packed_tokens": rep.packed_tokens,
                            "saving_pct": rep.saving_pct,
                            "output_path": out_file.name,
                            "preview": rep.content[:8000],
                        },
                    )
                    return

                self._send_json(404, {"error": "unknown_endpoint"})
            except Exception as exc:
                self._send_json(400, {"error": str(exc)})

    return ThreadingHTTPServer((host, port), _Handler)


def _find_app_browser() -> str | None:
    """Locates Edge or Chrome on Windows/Linux/macOS for clean borderless --app window mode."""
    candidates: list[str] = []
    if sys.platform == "win32":
        prog86 = os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")
        prog = os.environ.get("PROGRAMFILES", r"C:\Program Files")
        local = os.environ.get("LOCALAPPDATA", "")
        candidates.extend(
            [
                os.path.join(prog86, "Microsoft", "Edge", "Application", "msedge.exe"),
                os.path.join(prog, "Microsoft", "Edge", "Application", "msedge.exe"),
                os.path.join(prog, "Google", "Chrome", "Application", "chrome.exe"),
                os.path.join(prog86, "Google", "Chrome", "Application", "chrome.exe"),
                os.path.join(local, "Google", "Chrome", "Application", "chrome.exe"),
            ]
        )
    for name in ("msedge", "google-chrome", "chromium", "chromium-browser", "brave-browser"):
        found = shutil.which(name)
        if found:
            candidates.append(found)
    for c in candidates:
        if c and Path(c).is_file():
            return c
    return None


def open_studio_window(url: str) -> subprocess.Popen | None:
    """Opens Web Studio as a clean standalone desktop app window (or falls back to default browser)."""
    browser = _find_app_browser()
    if browser:
        try:
            return subprocess.Popen(
                [browser, f"--app={url}", "--window-size=1280,860"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except Exception:
            pass
    webbrowser.open(url)
    return None


def run_studio_self_test(out_file: str | None = None) -> int:
    """Headless verification used by CI and Windows .exe smoke test (`--self-test`)."""
    server = create_studio_server(host="127.0.0.1", port=0)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=5) as r:
            health = json.loads(r.read().decode("utf-8"))
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5) as r:
            html = r.read().decode("utf-8")
        assert health.get("status") == "ok", f"Bad health: {health}"
        assert "Antigravity Commander Studio" in html, "Missing studio HTML title"
        payload = {"status": "ok", "version": health.get("version"), "port": port, "html_bytes": len(html)}
        if out_file:
            Path(out_file).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"SELF_TEST_OK version={health.get('version')} port={port} html_bytes={len(html)}")
        return 0
    finally:
        server.shutdown()
        server.server_close()


def launch_web_studio(host: str = "127.0.0.1", port: int = 0, open_window: bool = True) -> None:
    """Starts Web Studio HTTP server and opens a standalone desktop app window."""
    server = create_studio_server(host=host, port=port)
    actual_port = server.server_address[1]
    url = f"http://{host}:{actual_port}/"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    proc = open_studio_window(url) if open_window else None
    try:
        if proc is not None:
            proc.wait()
        else:
            thread.join()
    except KeyboardInterrupt:
        pass
    finally:
        server.shutdown()
        server.server_close()
