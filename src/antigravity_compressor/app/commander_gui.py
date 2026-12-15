"""Antigravity Commander v32.0: Pure-Python dark-mode Tkinter desktop app."""

from __future__ import annotations

import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk

from .. import __version__
from ..agents.speculative_router import OPENAI_COMPAT_PRESETS
from ..modules.antigravity_bridge import DeliveryMode
from ..modules.memory_store import ProjectMemoryStore
from ..modules.repo_packer import RepoPacker
from ..modules.response_catcher import CaughtResponse, ResponseCatcher
from .backend_protocol import (
    CommanderBackend,
    CommandExecutionResult,
    PreviewResult,
    SpeculativeRunResult,
)
from .bundle_exporter import BundleExporter
from .orchestrator import AppOrchestrator

_BG_DARK = "#14161a"
_BG_CARD = "#1e222a"
_BG_INPUT = "#0f1115"
_FG_TEXT = "#e5e7eb"
_FG_MUTED = "#9ca3af"
_ACCENT = "#3b82f6"
_SUCCESS = "#22c55e"
_WARN = "#f59e0b"

_MODE_LABELS: dict[str, DeliveryMode] = {
    "Вставить в Antigravity и отправить (Enter)": DeliveryMode.WINDOW_PASTE_AND_SEND,
    "Вставить в Antigravity (без Enter)": DeliveryMode.WINDOW_PASTE_ONLY,
    "Только скопировать в буфер обмена": DeliveryMode.CLIPBOARD_ONLY,
    "Только сохранить в очередь проекта": DeliveryMode.QUEUE_ONLY,
}

# Windows/Linux keycodes for Latin C, V, X, A so Ctrl+C/V/X/A work under Russian keyboard layout
_KEYCODE_EVENT_MAP: dict[int, str] = {
    67: "<<Copy>>",     # Windows C
    86: "<<Paste>>",    # Windows V
    88: "<<Cut>>",      # Windows X
    65: "<<SelectAll>>",  # Windows A
    54: "<<Copy>>",     # Linux X11 C
    55: "<<Paste>>",    # Linux X11 V
    53: "<<Cut>>",      # Linux X11 X
    38: "<<SelectAll>>",  # Linux X11 A
}


class AntigravityCommanderApp:
    """Standalone desktop control panel for antigravity-compressor v32.0 (Pure-Python tkinter)."""

    def __init__(self, backend: CommanderBackend | None = None) -> None:
        self.backend: CommanderBackend = backend or AppOrchestrator()
        self._last_caught: CaughtResponse | None = None

        self.root = tk.Tk()
        self.root.title(f"Antigravity Commander v{__version__} — Пульт сжатия и доставки")
        self.root.geometry("900x720")
        self.root.minsize(760, 600)
        self.root.configure(bg=_BG_DARK)

        self._topmost_var = tk.BooleanVar(value=False)
        self._project_var = tk.StringVar(value="")
        self._mode_var = tk.StringVar(value="Вставить в Antigravity и отправить (Enter)")
        self._status_var = tk.StringVar(value="Готов к работе. Выберите проект и введите приказ.")
        self._budget_var = tk.StringVar(value="Бюджет: ожидание первого запроса...")
        self._meta_var = tk.StringVar(value="Стек: — | Ветка: —")
        self._run_pytest_var = tk.BooleanVar(value=False)

        # Settings vars
        self._hints_var = tk.StringVar(value="Antigravity, Anti-Gravity")
        self._win_lines_var = tk.StringVar(value="35")
        self._slice_chars_var = tk.StringVar(value="14000")
        self._sanitize_var = tk.BooleanVar(value=True)
        self._ollama_url_var = tk.StringVar(value="http://127.0.0.1:11434")
        self._ollama_model_var = tk.StringVar(value="qwen2.5-coder:7b")
        self._compat_preset_var = tk.StringVar(value="")
        self._compat_model_var = tk.StringVar(value="")
        self._gemini_model_var = tk.StringVar(value="gemini-2.5-flash")
        self._sandbox_tests_var = tk.BooleanVar(value=True)

        self._setup_styles()
        self._build_layout()
        self._bind_shortcuts()
        self._refresh_projects()
        self._maybe_show_first_run_hint()

    def _setup_styles(self) -> None:
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure(".", background=_BG_DARK, foreground=_FG_TEXT, font=("Segoe UI", 10))
        style.configure("Card.TFrame", background=_BG_CARD)
        style.configure("TLabel", background=_BG_DARK, foreground=_FG_TEXT)
        style.configure("Muted.TLabel", background=_BG_DARK, foreground=_FG_MUTED, font=("Segoe UI", 9))
        style.configure("Card.TLabel", background=_BG_CARD, foreground=_FG_TEXT)
        style.configure(
            "Accent.TButton",
            background=_ACCENT,
            foreground="#ffffff",
            font=("Segoe UI", 10, "bold"),
            padding=8,
        )
        style.map("Accent.TButton", background=[("active", "#2563eb")])
        style.configure("TButton", background=_BG_CARD, foreground=_FG_TEXT, padding=6)
        style.configure("TNotebook", background=_BG_DARK, borderwidth=0)
        style.configure("TNotebook.Tab", background=_BG_CARD, foreground=_FG_MUTED, padding=(14, 6))
        style.map(
            "TNotebook.Tab",
            background=[("selected", _ACCENT)],
            foreground=[("selected", "#ffffff")],
        )

    def _build_layout(self) -> None:
        top = ttk.Frame(self.root, style="Card.TFrame", padding=10)
        top.pack(fill="x", padx=10, pady=(10, 6))

        ttk.Label(top, text="Проект:", style="Card.TLabel", font=("Segoe UI", 10, "bold")).pack(
            side="left", padx=(0, 6)
        )
        self.project_combo = ttk.Combobox(top, textvariable=self._project_var, state="readonly", width=26)
        self.project_combo.pack(side="left", padx=(0, 6))
        self.project_combo.bind("<<ComboboxSelected>>", lambda _e: self._on_project_selected())

        ttk.Button(top, text="+ Добавить папку", command=self._on_add_project).pack(side="left", padx=(0, 4))
        ttk.Button(top, text="✕", width=3, command=self._on_remove_project).pack(side="left", padx=(0, 8))
        ttk.Button(top, text="Найти Antigravity", command=self._on_probe_window).pack(side="left", padx=(0, 10))

        ttk.Label(top, textvariable=self._meta_var, style="Card.TLabel", foreground=_FG_MUTED).pack(
            side="left", fill="x", expand=True
        )
        ttk.Checkbutton(
            top,
            text="Поверх окон",
            variable=self._topmost_var,
            command=lambda: self.root.attributes("-topmost", self._topmost_var.get()),
        ).pack(side="right")

        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill="both", expand=True, padx=10, pady=4)
        self._build_tab_order()
        self._build_tab_reply()
        self._build_tab_roi()
        self._build_tab_settings()

        status_bar = ttk.Frame(self.root, padding=(10, 4, 10, 8))
        status_bar.pack(fill="x")
        ttk.Label(status_bar, textvariable=self._budget_var, style="Muted.TLabel").pack(anchor="w")
        self.status_label = ttk.Label(status_bar, textvariable=self._status_var, foreground=_SUCCESS)
        self.status_label.pack(anchor="w", pady=(2, 0))

    def _build_tab_order(self) -> None:
        tab = ttk.Frame(self.notebook, padding=10)
        self.notebook.add(tab, text="1. Приказ → Antigravity")

        ttk.Label(
            tab, text="Текст приказа (Ctrl+Enter — сжать в проекте и отправить в Antigravity):"
        ).pack(anchor="w")
        self.order_text = scrolledtext.ScrolledText(
            tab,
            height=7,
            bg=_BG_INPUT,
            fg=_FG_TEXT,
            insertbackground=_FG_TEXT,
            font=("Consolas", 10),
            relief="flat",
            wrap="word",
        )
        self.order_text.pack(fill="both", expand=True, pady=(4, 8))

        log_hdr = ttk.Frame(tab)
        log_hdr.pack(fill="x")
        ttk.Label(log_hdr, text="Логи / Ошибки терминала (опционально):", style="Muted.TLabel").pack(
            side="left"
        )
        ttk.Button(log_hdr, text="Очистить", command=lambda: self.logs_text.delete("1.0", "end")).pack(
            side="right"
        )
        ttk.Button(log_hdr, text="Вставить из буфера", command=self._paste_logs_from_clipboard).pack(
            side="right", padx=(0, 6)
        )

        self.logs_text = scrolledtext.ScrolledText(
            tab,
            height=4,
            bg=_BG_INPUT,
            fg=_FG_MUTED,
            insertbackground=_FG_TEXT,
            font=("Consolas", 9),
            relief="flat",
            wrap="word",
        )
        self.logs_text.pack(fill="x", pady=(4, 10))

        controls = ttk.Frame(tab)
        controls.pack(fill="x", pady=(0, 8))
        ttk.Label(controls, text="Доставка:").pack(side="left", padx=(0, 6))
        ttk.Combobox(
            controls,
            textvariable=self._mode_var,
            values=list(_MODE_LABELS.keys()),
            state="readonly",
            width=38,
        ).pack(side="left", padx=(0, 8))

        self.send_btn = ttk.Button(
            controls,
            text="▶ В проект → Antigravity",
            style="Accent.TButton",
            command=self._on_send_order,
        )
        self.send_btn.pack(side="right")

        self.spec_btn = ttk.Button(
            controls,
            text="⚡ Черновик (Ollama→Gemini)",
            command=self._on_speculative_solve,
        )
        self.spec_btn.pack(side="right", padx=(0, 6))

        self.preview_btn = ttk.Button(
            controls,
            text="Предпросмотр",
            command=self._on_preview_order,
        )
        self.preview_btn.pack(side="right", padx=(0, 6))

        ttk.Label(tab, text="Сжатый пакет (предпросмотр перед/после отправки):", style="Muted.TLabel").pack(
            anchor="w"
        )
        self.preview_text = scrolledtext.ScrolledText(
            tab,
            height=7,
            bg=_BG_CARD,
            fg=_FG_MUTED,
            font=("Consolas", 9),
            relief="flat",
            state="disabled",
            wrap="word",
        )
        self.preview_text.pack(fill="both", expand=False, pady=(4, 0))

    def _build_tab_reply(self) -> None:
        tab = ttk.Frame(self.notebook, padding=10)
        self.notebook.add(tab, text="2. Ответ и Патч")

        bar = ttk.Frame(tab)
        bar.pack(fill="x", pady=(0, 8))
        ttk.Button(bar, text="Забрать ответ из буфера (Ctrl+Shift+V)", command=self._on_catch_reply).pack(
            side="left", padx=(0, 8)
        )
        ttk.Checkbutton(
            bar, text="Проверить pytest (автооткат при сбое)", variable=self._run_pytest_var
        ).pack(side="left", padx=(6, 8))
        ttk.Button(bar, text="Проверить и применить", style="Accent.TButton", command=self._on_apply_patch).pack(
            side="right"
        )

        self.reply_info = ttk.Label(
            tab,
            text="Скопируйте ответ Antigravity и нажмите «Забрать ответ из буфера».",
            style="Muted.TLabel",
        )
        self.reply_info.pack(anchor="w", pady=(0, 6))

        self.reply_text = scrolledtext.ScrolledText(
            tab,
            bg=_BG_INPUT,
            fg=_FG_TEXT,
            insertbackground=_FG_TEXT,
            font=("Consolas", 10),
            relief="flat",
            wrap="none",
        )
        self.reply_text.pack(fill="both", expand=True)

    def _build_tab_roi(self) -> None:
        tab = ttk.Frame(self.notebook, padding=10)
        self.notebook.add(tab, text="3. Экономия (ROI)")

        bar = ttk.Frame(tab)
        bar.pack(fill="x", pady=(0, 8))
        ttk.Button(bar, text="Обновить статистику", command=self._refresh_roi).pack(side="left", padx=(0, 8))
        ttk.Button(bar, text="Автокалибровка сжатия", command=self._on_calibrate).pack(side="left", padx=(0, 8))
        ttk.Button(bar, text="Показать очередь команд", command=self._refresh_queue_preview).pack(side="left", padx=(0, 8))
        ttk.Button(bar, text="Память проекта", command=self._refresh_memory_preview).pack(side="left")

        self.roi_text = scrolledtext.ScrolledText(
            tab,
            height=12,
            bg=_BG_INPUT,
            fg=_SUCCESS,
            font=("Consolas", 11),
            relief="flat",
            state="disabled",
        )
        self.roi_text.pack(fill="both", expand=True)

    def _build_tab_settings(self) -> None:
        tab = ttk.Frame(self.notebook, padding=10)
        self.notebook.add(tab, text="4. Настройки и Диагностика")

        form = ttk.Frame(tab, style="Card.TFrame", padding=10)
        form.pack(fill="x", pady=(0, 10))

        row1 = ttk.Frame(form, style="Card.TFrame")
        row1.pack(fill="x", pady=3)
        ttk.Label(row1, text="Подсказки заголовка окна Antigravity:", style="Card.TLabel", width=34).pack(
            side="left"
        )
        ttk.Entry(row1, textvariable=self._hints_var, width=40).pack(side="left", fill="x", expand=True)

        row2 = ttk.Frame(form, style="Card.TFrame")
        row2.pack(fill="x", pady=3)
        ttk.Label(row2, text="Окно AST (±строк) / Лимит срезов (симв.):", style="Card.TLabel", width=34).pack(
            side="left"
        )
        ttk.Entry(row2, textvariable=self._win_lines_var, width=10).pack(side="left", padx=(0, 8))
        ttk.Entry(row2, textvariable=self._slice_chars_var, width=12).pack(side="left", padx=(0, 12))
        ttk.Checkbutton(row2, text="Маскировать секреты (API-ключи)", variable=self._sanitize_var).pack(
            side="left"
        )

        row3 = ttk.Frame(form, style="Card.TFrame")
        row3.pack(fill="x", pady=3)
        ttk.Label(row3, text="Ollama URL / Модель:", style="Card.TLabel", width=34).pack(side="left")
        ttk.Entry(row3, textvariable=self._ollama_url_var, width=26).pack(side="left", padx=(0, 8))
        ttk.Entry(row3, textvariable=self._ollama_model_var, width=22).pack(side="left")

        row3b = ttk.Frame(form, style="Card.TFrame")
        row3b.pack(fill="x", pady=3)
        ttk.Label(row3b, text="OpenAI-compat пресет / Модель:", style="Card.TLabel", width=34).pack(side="left")
        ttk.Combobox(
            row3b,
            textvariable=self._compat_preset_var,
            values=["", *sorted(OPENAI_COMPAT_PRESETS.keys())],
            state="readonly",
            width=16,
        ).pack(side="left", padx=(0, 8))
        ttk.Entry(row3b, textvariable=self._compat_model_var, width=30).pack(side="left")

        row4 = ttk.Frame(form, style="Card.TFrame")
        row4.pack(fill="x", pady=3)
        ttk.Label(row4, text="Gemini модель (ключ из GEMINI_API_KEY):", style="Card.TLabel", width=34).pack(
            side="left"
        )
        ttk.Entry(row4, textvariable=self._gemini_model_var, width=26).pack(side="left", padx=(0, 12))
        ttk.Checkbutton(
            row4,
            text="Автозапуск pytest по затронутым тестам в песочнице",
            variable=self._sandbox_tests_var,
        ).pack(side="left")

        actions = ttk.Frame(tab)
        actions.pack(fill="x", pady=(0, 8))
        ttk.Button(actions, text="Сохранить config/compressor.toml", style="Accent.TButton", command=self._on_save_settings).pack(
            side="left", padx=(0, 6)
        )
        ttk.Button(actions, text="Установить Git-хуки", command=lambda: self._on_git_hooks(True)).pack(
            side="left", padx=(0, 6)
        )
        ttk.Button(actions, text="Удалить Git-хуки", command=lambda: self._on_git_hooks(False)).pack(
            side="left", padx=(0, 6)
        )
        ttk.Button(actions, text="Собрать ZIP-пакет (v32.0)", command=self._on_export_bundle).pack(
            side="left", padx=(0, 6)
        )
        ttk.Button(actions, text="Repomix XML", command=self._on_export_repomix).pack(side="left", padx=(0, 6))
        ttk.Button(actions, text="Диагностика (Doctor)", command=self._on_run_doctor).pack(side="right")

        self.doctor_text = scrolledtext.ScrolledText(
            tab,
            bg=_BG_INPUT,
            fg=_FG_TEXT,
            font=("Consolas", 10),
            relief="flat",
            state="disabled",
        )
        self.doctor_text.pack(fill="both", expand=True)

    def _bind_shortcuts(self) -> None:
        self.root.bind("<Control-Return>", lambda _e: self._on_send_order())
        self.root.bind("<Control-Shift-V>", lambda _e: self._on_catch_reply())
        self.root.bind("<Control-Shift-v>", lambda _e: self._on_catch_reply())
        self.root.bind_all("<Control-KeyPress>", self._handle_cyrillic_shortcuts)

    @staticmethod
    def _handle_cyrillic_shortcuts(event: tk.Event) -> str | None:
        # Only intervene when keysym is non-ASCII (e.g. Russian layout) so normal Ctrl+C/V stay untouched
        if event.keysym and event.keysym.isascii():
            return None
        virtual_ev = _KEYCODE_EVENT_MAP.get(event.keycode)
        if not virtual_ev:
            return None
        widget = event.widget
        if virtual_ev == "<<SelectAll>>" and isinstance(widget, (tk.Text, tk.Entry, ttk.Entry)):
            if isinstance(widget, tk.Text):
                widget.tag_add("sel", "1.0", "end-1c")
            else:
                widget.selection_range(0, "end")
            return "break"
        widget.event_generate(virtual_ev)
        return "break"

    def _maybe_show_first_run_hint(self) -> None:
        if not self.backend.list_projects():
            self._set_status(
                "Первый запуск: нажмите «+ Добавить папку» и выберите ваш проект для подключения.",
                ok=True,
            )

    def _load_settings_from_project(self) -> None:
        if not hasattr(self.backend, "load_project_config"):
            return
        cfg = self.backend.load_project_config()
        hints = cfg.get("bridge", "window_title_hints", ["Antigravity", "Anti-Gravity"])
        self._hints_var.set(", ".join(str(h) for h in hints))
        self._win_lines_var.set(str(cfg.get("slicer", "target_window_lines", 35)))
        self._slice_chars_var.set(str(cfg.get("slicer", "max_total_slice_chars", 14000)))
        self._sanitize_var.set(bool(cfg.get("security", "sanitize_secrets", True)))
        self._ollama_url_var.set(str(cfg.get("router", "ollama_url", "http://127.0.0.1:11434")))
        self._ollama_model_var.set(str(cfg.get("router", "ollama_model", "qwen2.5-coder:7b")))
        self._compat_preset_var.set(str(cfg.get("router", "openai_compat_preset", "")))
        self._compat_model_var.set(str(cfg.get("router", "openai_compat_model", "")))
        self._gemini_model_var.set(str(cfg.get("router", "gemini_model", "gemini-2.5-flash")))
        self._sandbox_tests_var.set(bool(cfg.get("speculative_router", "run_impacted_tests", True)))

    def _refresh_projects(self) -> None:
        projects = self.backend.list_projects()
        aliases = [p.alias for p in projects]
        self.project_combo["values"] = aliases
        active = self.backend.get_active_project()
        if active:
            self._project_var.set(active.alias)
            self._meta_var.set(f"Стек: {', '.join(active.stack)} | Ветка: {active.git_branch}")
            self._load_settings_from_project()
        else:
            self._project_var.set("")
            self._meta_var.set("Нет активного проекта — нажмите «+ Добавить папку»")
        self._refresh_roi()

    def _on_add_project(self) -> None:
        folder = filedialog.askdirectory(title="Выберите корневую папку проекта")
        if not folder:
            return
        try:
            entry = self.backend.register_project(Path(folder))
            self._refresh_projects()
            self._set_status(f"Проект «{entry.alias}» добавлен и активирован.", ok=True)
        except Exception as exc:
            messagebox.showerror("Ошибка добавления проекта", str(exc))

    def _on_remove_project(self) -> None:
        alias = self._project_var.get()
        if not alias:
            return
        if self.backend.remove_project(alias):
            self._refresh_projects()
            self._set_status(f"Проект «{alias}» удалён из реестра (файлы на диске не затронуты).", ok=True)

    def _on_probe_window(self) -> None:
        if hasattr(self.backend, "probe_bridge"):
            ok, msg = self.backend.probe_bridge()
            self._set_status(msg, ok=ok)

    def _on_project_selected(self) -> None:
        alias = self._project_var.get()
        if not alias:
            return
        try:
            entry = self.backend.switch_project(alias)
            self._meta_var.set(f"Стек: {', '.join(entry.stack)} | Ветка: {entry.git_branch}")
            self._load_settings_from_project()
            self._refresh_roi()
            self._set_status(f"Активный проект переключён на «{entry.alias}».", ok=True)
        except Exception as exc:
            self._set_status(f"Ошибка переключения: {exc}", ok=False)

    def _paste_logs_from_clipboard(self) -> None:
        try:
            clip = self.root.clipboard_get()
            self.logs_text.delete("1.0", "end")
            self.logs_text.insert("1.0", clip)
        except Exception:
            self._set_status("Буфер обмена пуст или не содержит текста.", ok=False)

    def _set_buttons_state(self, state: str) -> None:
        self.send_btn.configure(state=state)
        self.preview_btn.configure(state=state)
        self.spec_btn.configure(state=state)

    def _on_speculative_solve(self) -> None:
        if not hasattr(self.backend, "try_speculative_solve"):
            self._set_status("Спекулятивный роутер доступен только с AppOrchestrator.", ok=False)
            return
        order = self.order_text.get("1.0", "end").strip()
        logs = self.logs_text.get("1.0", "end").strip()
        mode = _MODE_LABELS.get(self._mode_var.get(), DeliveryMode.WINDOW_PASTE_AND_SEND)
        self._set_buttons_state("disabled")
        self._set_status("Запускаю черновик: Ollama → Gemini (песочница AST/Ruff)...", ok=True)

        def _worker() -> None:
            try:
                res = self.backend.try_speculative_solve(
                    order_text=order,
                    logs_text=logs,
                    apply_on_success=False,
                    escalate_mode=mode,
                    run_impacted_tests=self._sandbox_tests_var.get(),
                )
                self.root.after(0, lambda: self._on_speculative_done(res))
            except Exception as exc:
                self.root.after(0, lambda err=str(exc): self._on_send_error(err))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_speculative_done(self, res: SpeculativeRunResult) -> None:
        self._set_buttons_state("normal")
        dec = res.decision
        self._set_preview_text(res.compressed_prompt)
        attempts_str = ", ".join(dec.attempts) if dec.attempts else "none"
        self._budget_var.set(
            f"[SPECULATIVE | {res.project_alias} | resolved={dec.resolved_by} | {attempts_str}] "
            f"{res.budget_report.format_one_liner()}"
        )
        if not dec.escalated_to_antigravity and dec.patch_text:
            caught = ResponseCatcher().parse(dec.patch_text)
            self._last_caught = caught
            self.reply_text.delete("1.0", "end")
            self.reply_text.insert("1.0", caught.cleaned_text)
            files_str = ", ".join(caught.target_files) if caught.target_files else "не определены"
            ok_attempt = next((a for a in reversed(dec.attempt_details) if a.status == "ok"), None)
            tests_note = (
                f" | Тесты OK ({ok_attempt.test_runner}): {', '.join(ok_attempt.tests_run)}"
                if ok_attempt and ok_attempt.tests_run
                else ""
            )
            self.reply_info.configure(
                text=f"Решено на {dec.resolved_by} (песочница){tests_note} | Формат: {caught.patch_format} | Файлы: {files_str}"
            )
            self.notebook.select(1)
            self._set_status(
                f"Решено на {dec.resolved_by} (0 токенов Antigravity{tests_note}). Нажмите «Проверить и применить».",
                ok=True,
            )
        else:
            msg = (
                res.escalated_delivery.message
                if res.escalated_delivery
                else "Черновики не прошли проверку; сформирован пакет эскалации для Antigravity."
            )
            self._set_status(f"Эскалация в Antigravity ({attempts_str}): {msg}", ok=False)
        self._refresh_roi()

    def _on_preview_order(self) -> None:
        order = self.order_text.get("1.0", "end").strip()
        logs = self.logs_text.get("1.0", "end").strip()
        self._set_buttons_state("disabled")
        self._set_status("Сухой прогон сжатия и аудита бюджета...", ok=True)

        def _worker() -> None:
            try:
                res = self.backend.preview_packet(order_text=order, logs_text=logs)
                self.root.after(0, lambda: self._on_preview_done(res))
            except Exception as exc:
                self.root.after(0, lambda err=str(exc): self._on_send_error(err))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_preview_done(self, res: PreviewResult) -> None:
        self._set_buttons_state("normal")
        kv_tag = "KV-HIT" if res.kv_cache_hit else "KV-REFRESH"
        sec_tag = f" | Secrets:{res.redacted_secrets}" if res.redacted_secrets else ""
        self._budget_var.set(
            f"[DRY-RUN | {res.project_alias} | {kv_tag} | Anchors:{res.anchor_retention_pct:.0f}%{sec_tag}] "
            f"{res.budget_report.format_one_liner()}"
        )
        self._set_preview_text(res.compressed_prompt)
        self._set_status("Предпросмотр готов. Ничего не отправлено — проверьте пакет и нажмите Отправить.", ok=True)

    def _on_send_order(self) -> None:
        order = self.order_text.get("1.0", "end").strip()
        logs = self.logs_text.get("1.0", "end").strip()
        mode = _MODE_LABELS.get(self._mode_var.get(), DeliveryMode.WINDOW_PASTE_AND_SEND)
        self._set_buttons_state("disabled")
        self._set_status("Обрабатываю приказ в проекте и сжимаю контекст...", ok=True)

        def _worker() -> None:
            try:
                res = self.backend.process_and_send(order_text=order, logs_text=logs, mode=mode)
                self.root.after(0, lambda: self._on_send_done(res))
            except Exception as exc:
                self.root.after(0, lambda err=str(exc): self._on_send_error(err))

        threading.Thread(target=_worker, daemon=True).start()

    def _set_preview_text(self, text: str) -> None:
        self.preview_text.configure(state="normal")
        self.preview_text.delete("1.0", "end")
        self.preview_text.insert("1.0", text)
        self.preview_text.configure(state="disabled")

    def _on_send_done(self, res: CommandExecutionResult) -> None:
        self._set_buttons_state("normal")
        kv_tag = "KV-HIT" if res.kv_cache_hit else "KV-REFRESH"
        sec_tag = f" | Secrets:{res.redacted_secrets}" if res.redacted_secrets else ""
        self._budget_var.set(
            f"[{res.project_alias} | {res.route_tier} | {kv_tag} | Anchors:{res.anchor_retention_pct:.0f}%{sec_tag}] "
            f"{res.budget_report.format_one_liner()}"
        )
        self._set_preview_text(res.compressed_prompt)
        self._set_status(
            res.delivery_report.message,
            ok=res.delivery_report.ok and not res.delivery_report.fallback_triggered,
        )
        self._refresh_roi()

    def _on_send_error(self, err: str) -> None:
        self._set_buttons_state("normal")
        self._set_status(f"Ошибка: {err}", ok=False)

    def _on_catch_reply(self) -> None:
        caught = self.backend.catch_reply_from_clipboard()
        self._last_caught = caught
        self.reply_text.delete("1.0", "end")
        self.reply_text.insert("1.0", caught.cleaned_text)
        files_str = ", ".join(caught.target_files) if caught.target_files else "не определены"
        self.reply_info.configure(text=f"Формат: {caught.patch_format} | Файлы: {files_str}")
        self.notebook.select(1)
        self._set_status(
            "Ответ из буфера очищен от <think> и готов к проверке.", ok=caught.has_applicable_patch
        )

    def _on_apply_patch(self) -> None:
        text = self.reply_text.get("1.0", "end").strip()
        if not text:
            self._set_status("Поле ответа пусто.", ok=False)
            return
        if self._last_caught and self._last_caught.cleaned_text == text:
            caught = self._last_caught
        else:
            caught = ResponseCatcher().parse(text)
        res = self.backend.apply_patch(caught, run_pytest=self._run_pytest_var.get())
        self._set_status(res.message, ok=res.ok)
        self._refresh_roi()

    def _set_roi_text(self, text: str) -> None:
        self.roi_text.configure(state="normal")
        self.roi_text.delete("1.0", "end")
        self.roi_text.insert("1.0", text)
        self.roi_text.configure(state="disabled")

    def _refresh_roi(self) -> None:
        self._set_roi_text(self.backend.get_roi_report())

    def _refresh_queue_preview(self) -> None:
        if not hasattr(self.backend, "get_recent_queue"):
            return
        items = self.backend.get_recent_queue(limit=10)
        if not items:
            self._set_roi_text("Очередь команд текущего проекта пока пуста.")
            return
        lines = ["=== Последние сжатые приказы в очереди ==="]
        for idx, it in enumerate(reversed(items), start=1):
            preview_line = str(it.get("payload", "")).splitlines()[-1][:80]
            lines.append(
                f"{idx}. [{it.get('project')}] mode={it.get('mode')} chars={it.get('chars')} | {preview_line}"
            )
        self._set_roi_text("\n".join(lines))

    def _refresh_memory_preview(self) -> None:
        active = self.backend.get_active_project()
        if not active:
            self._set_roi_text("Выберите проект для просмотра памяти.")
            return
        items = ProjectMemoryStore(Path(active.root_path)).list_all(limit=30)
        if not items:
            self._set_roi_text("Эпизодическая память проекта пока пуста. Добавляйте факты через `ag-compress memory add`.")
            return
        lines = [f"=== Память проекта «{active.alias}» ({len(items)} записей) ==="]
        for it in items:
            ent = f" ({', '.join(it.entities)})" if it.entities else ""
            lines.append(f"#{it.id} [{it.kind}]{ent} (hits={it.hit_count}): {it.content}")
        self._set_roi_text("\n".join(lines))

    def _on_calibrate(self) -> None:
        try:
            rec = self.backend.calibrate_compression()
            self._load_settings_from_project()
            self._set_status(f"Калибровка ({rec.action}): {rec.reason}", ok=True)
        except Exception as exc:
            self._set_status(f"Ошибка калибровки: {exc}", ok=False)

    def _on_save_settings(self) -> None:
        if not hasattr(self.backend, "load_project_config"):
            return
        try:
            cfg = self.backend.load_project_config()
            hints = [h.strip() for h in self._hints_var.get().split(",") if h.strip()]
            cfg.set("bridge", "window_title_hints", hints or ["Antigravity"])
            cfg.set("slicer", "target_window_lines", max(10, int(self._win_lines_var.get())))
            cfg.set("slicer", "max_total_slice_chars", max(2000, int(self._slice_chars_var.get())))
            cfg.set("security", "sanitize_secrets", bool(self._sanitize_var.get()))
            cfg.set("router", "ollama_url", self._ollama_url_var.get().strip() or "http://127.0.0.1:11434")
            cfg.set("router", "ollama_model", self._ollama_model_var.get().strip() or "qwen2.5-coder:7b")
            cfg.set("router", "openai_compat_preset", self._compat_preset_var.get().strip())
            cfg.set("router", "openai_compat_model", self._compat_model_var.get().strip())
            cfg.set("router", "gemini_model", self._gemini_model_var.get().strip() or "gemini-2.5-flash")
            cfg.set("speculative_router", "run_impacted_tests", bool(self._sandbox_tests_var.get()))
            saved = self.backend.save_project_config(cfg)
            self._set_status(f"Настройки сохранены в {saved}", ok=True)
        except Exception as exc:
            self._set_status(f"Ошибка сохранения настроек: {exc}", ok=False)

    def _on_git_hooks(self, install: bool) -> None:
        if not hasattr(self.backend, "manage_git_hooks"):
            return
        try:
            changed = self.backend.manage_git_hooks(install=install)
            action = "Установлены" if install else "Удалены"
            if changed:
                self._set_status(f"{action} Git-хуки: {', '.join(changed)}", ok=True)
            else:
                self._set_status("Git-репозиторий не обнаружен или хуки не требовали изменений.", ok=False)
        except Exception as exc:
            self._set_status(f"Ошибка Git-хуков: {exc}", ok=False)

    def _on_export_bundle(self) -> None:
        try:
            repo_root = Path(__file__).resolve().parents[3]
            report = BundleExporter(repo_root).export_bundle()
            self._set_status(
                f"Собран пакет {Path(report.bundle_path).name} ({report.file_count} файлов, {report.archive_bytes:,} байт).",
                ok=True,
            )
        except Exception as exc:
            self._set_status(f"Ошибка упаковки: {exc}", ok=False)

    def _on_export_repomix(self) -> None:
        active = self.backend.get_active_project()
        if not active:
            self._set_status("Сначала выберите проект.", ok=False)
            return
        try:
            root = Path(active.root_path)
            rep = RepoPacker(root).pack(output_format="xml")
            out_file = root / ".antigravity" / f"{active.alias}-repomix.xml"
            out_file.parent.mkdir(parents=True, exist_ok=True)
            out_file.write_text(rep.content, encoding="utf-8")
            self._set_status(
                f"Repomix XML сохранён в {out_file.name} ({rep.files_included} файлов, экономия {rep.saving_pct:.1f}%).",
                ok=True,
            )
        except Exception as exc:
            self._set_status(f"Ошибка Repomix: {exc}", ok=False)

    def _on_run_doctor(self) -> None:
        if not hasattr(self.backend, "doctor_report"):
            return
        report = self.backend.doctor_report()
        self.doctor_text.configure(state="normal")
        self.doctor_text.delete("1.0", "end")
        self.doctor_text.insert("1.0", report)
        self.doctor_text.configure(state="disabled")
        self._set_status("Диагностика окружения завершена.", ok=True)

    def _set_status(self, message: str, ok: bool = True) -> None:
        self._status_var.set(message)
        self.status_label.configure(foreground=_SUCCESS if ok else _WARN)

    def run(self) -> None:
        self.root.mainloop()


def launch_commander(backend: CommanderBackend | None = None) -> None:
    AntigravityCommanderApp(backend=backend).run()
