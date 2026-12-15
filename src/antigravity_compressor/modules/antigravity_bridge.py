"""AntigravityBridge: delivers compressed prompts into the Antigravity desktop window or clipboard/queue."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Protocol


class DeliveryMode(str, Enum):
    WINDOW_PASTE_AND_SEND = "window_paste_and_send"
    WINDOW_PASTE_ONLY = "window_paste_only"
    CLIPBOARD_ONLY = "clipboard_only"
    QUEUE_ONLY = "queue_only"


@dataclass(frozen=True)
class DeliveryReport:
    ok: bool
    mode_used: str
    target_window_title: str
    chars_delivered: int
    fallback_triggered: bool
    message: str


class ClipboardBackend(Protocol):
    def copy_text(self, text: str) -> bool: ...
    def read_text(self) -> str: ...


class WindowBackend(Protocol):
    def find_window(self, title_hints: tuple[str, ...]) -> tuple[int, str] | None: ...
    def focus_and_paste(
        self, hwnd: int, focus_delay_ms: int, paste_delay_ms: int, press_enter: bool
    ) -> bool: ...


class Win32Clipboard:
    """Native Windows UTF-16LE clipboard (Cyrillic-safe) with macOS/Linux fallbacks."""

    def copy_text(self, text: str) -> bool:
        if sys.platform.startswith("win"):
            if self._win32_set_unicode(text):
                return True
            return self._subprocess_copy(["clip"], text)
        if sys.platform == "darwin" and shutil.which("pbcopy"):
            return self._subprocess_copy(["pbcopy"], text)
        if shutil.which("wl-copy"):
            return self._subprocess_copy(["wl-copy"], text)
        if shutil.which("xclip"):
            return self._subprocess_copy(["xclip", "-selection", "clipboard"], text)
        if shutil.which("xsel"):
            return self._subprocess_copy(["xsel", "--clipboard", "--input"], text)
        return False

    def read_text(self) -> str:
        if sys.platform.startswith("win"):
            return self._win32_get_unicode()
        if sys.platform == "darwin" and shutil.which("pbpaste"):
            return self._subprocess_read(["pbpaste"])
        if shutil.which("wl-paste"):
            return self._subprocess_read(["wl-paste"])
        if shutil.which("xclip"):
            return self._subprocess_read(["xclip", "-selection", "clipboard", "-o"])
        if shutil.which("xsel"):
            return self._subprocess_read(["xsel", "--clipboard", "--output"])
        return ""

    @staticmethod
    def _subprocess_copy(cmd: list[str], text: str) -> bool:
        try:
            subprocess.run(cmd, input=text, text=True, encoding="utf-8", errors="replace", check=True)
            return True
        except Exception:
            return False

    @staticmethod
    def _subprocess_read(cmd: list[str]) -> str:
        try:
            proc = subprocess.run(
                cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False
            )
            return proc.stdout if proc.returncode == 0 else ""
        except Exception:
            return ""

    @staticmethod
    def _win32_set_unicode(text: str) -> bool:
        import ctypes
        from ctypes import wintypes

        cf_unicodetext = 13
        gmem_moveable = 0x0002
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32

        kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
        kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
        kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
        kernel32.GlobalLock.restype = ctypes.c_void_p
        kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
        kernel32.GlobalUnlock.restype = wintypes.BOOL
        kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
        kernel32.GlobalFree.restype = wintypes.HGLOBAL

        user32.OpenClipboard.argtypes = [wintypes.HWND]
        user32.OpenClipboard.restype = wintypes.BOOL
        user32.EmptyClipboard.argtypes = []
        user32.EmptyClipboard.restype = wintypes.BOOL
        user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
        user32.SetClipboardData.restype = wintypes.HANDLE
        user32.CloseClipboard.argtypes = []
        user32.CloseClipboard.restype = wintypes.BOOL

        raw = (text + "\x00").encode("utf-16-le")
        hglobal = kernel32.GlobalAlloc(gmem_moveable, len(raw))
        if not hglobal:
            return False
        ptr = kernel32.GlobalLock(hglobal)
        if not ptr:
            kernel32.GlobalFree(hglobal)
            return False
        try:
            ctypes.memmove(ptr, raw, len(raw))
        finally:
            kernel32.GlobalUnlock(hglobal)

        opened = False
        for _ in range(5):
            if user32.OpenClipboard(None):
                opened = True
                break
            time.sleep(0.03)
        if not opened:
            kernel32.GlobalFree(hglobal)
            return False
        try:
            user32.EmptyClipboard()
            if not user32.SetClipboardData(cf_unicodetext, hglobal):
                kernel32.GlobalFree(hglobal)
                return False
            return True
        finally:
            user32.CloseClipboard()

    @staticmethod
    def _win32_get_unicode() -> str:
        import ctypes
        from ctypes import wintypes

        cf_unicodetext = 13
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32

        user32.OpenClipboard.argtypes = [wintypes.HWND]
        user32.OpenClipboard.restype = wintypes.BOOL
        user32.GetClipboardData.argtypes = [wintypes.UINT]
        user32.GetClipboardData.restype = wintypes.HANDLE
        user32.CloseClipboard.argtypes = []
        user32.CloseClipboard.restype = wintypes.BOOL
        kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
        kernel32.GlobalLock.restype = ctypes.c_void_p
        kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
        kernel32.GlobalUnlock.restype = wintypes.BOOL

        if not user32.OpenClipboard(None):
            return ""
        try:
            handle = user32.GetClipboardData(cf_unicodetext)
            if not handle:
                return ""
            ptr = kernel32.GlobalLock(handle)
            if not ptr:
                return ""
            try:
                return ctypes.wstring_at(ptr)
            finally:
                kernel32.GlobalUnlock(handle)
        finally:
            user32.CloseClipboard()


class Win32WindowController:
    """Native Windows window discovery, AttachThreadInput focus elevation, and Ctrl+V / Enter."""

    def list_matching_windows(self, title_hints: tuple[str, ...]) -> list[tuple[int, str]]:
        if not sys.platform.startswith("win"):
            return []
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        hints_lower = tuple(h.lower() for h in title_hints)
        matched: list[tuple[int, str]] = []
        enum_proc_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def _callback(hwnd: int, _lparam: int) -> bool:
            if not user32.IsWindowVisible(hwnd):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return True
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value.strip()
            title_l = title.lower()
            if "commander" in title_l:
                return True
            if any(h in title_l for h in hints_lower):
                matched.append((int(hwnd), title))
            return True

        user32.EnumWindows(enum_proc_type(_callback), 0)
        return matched

    def find_window(self, title_hints: tuple[str, ...]) -> tuple[int, str] | None:
        matches = self.list_matching_windows(title_hints)
        return matches[0] if matches else None

    def focus_and_paste(
        self,
        hwnd: int,
        focus_delay_ms: int = 220,
        paste_delay_ms: int = 120,
        press_enter: bool = True,
    ) -> bool:
        if not sys.platform.startswith("win"):
            return False
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        sw_restore = 9
        vk_control = 0x11
        vk_v = 0x56
        vk_return = 0x0D
        keyeventf_keyup = 0x0002

        user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.SetForegroundWindow.argtypes = [wintypes.HWND]
        user32.SetForegroundWindow.restype = wintypes.BOOL
        user32.BringWindowToTop.argtypes = [wintypes.HWND]
        user32.IsIconic.argtypes = [wintypes.HWND]
        user32.IsIconic.restype = wintypes.BOOL

        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, sw_restore)

        # Reliable foreground switch across processes using AttachThreadInput
        attached = False
        fg_hwnd = user32.GetForegroundWindow()
        fg_tid = user32.GetWindowThreadProcessId(fg_hwnd, None) if fg_hwnd else 0
        cur_tid = kernel32.GetCurrentThreadId()
        try:
            if fg_tid and fg_tid != cur_tid:
                attached = bool(user32.AttachThreadInput(cur_tid, fg_tid, True))
            user32.BringWindowToTop(hwnd)
            ok = bool(user32.SetForegroundWindow(hwnd))
        finally:
            if attached:
                user32.AttachThreadInput(cur_tid, fg_tid, False)

        if not ok:
            return False

        time.sleep(max(0.05, focus_delay_ms / 1000.0))

        # Ctrl + V
        user32.keybd_event(vk_control, 0, 0, 0)
        user32.keybd_event(vk_v, 0, 0, 0)
        user32.keybd_event(vk_v, 0, keyeventf_keyup, 0)
        user32.keybd_event(vk_control, 0, keyeventf_keyup, 0)

        if press_enter:
            time.sleep(max(0.05, paste_delay_ms / 1000.0))
            user32.keybd_event(vk_return, 0, 0, 0)
            user32.keybd_event(vk_return, 0, keyeventf_keyup, 0)
        return True


class CommandQueueChannel:
    """Durable local command queue stored in .antigravity/command_queue.json."""

    def __init__(self, repo_root: Path) -> None:
        self.queue_file = repo_root.resolve() / ".antigravity" / "command_queue.json"

    def push(self, project_alias: str, prompt_text: str, mode: str) -> int:
        self.queue_file.parent.mkdir(parents=True, exist_ok=True)
        items = self.list_recent(limit=20)
        items.append(
            {
                "ts": time.time(),
                "project": project_alias,
                "mode": mode,
                "chars": len(prompt_text),
                "payload": prompt_text,
            }
        )
        items = items[-20:]
        self.queue_file.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
        return len(items)

    def list_recent(self, limit: int = 20) -> list[dict]:
        if not self.queue_file.is_file():
            return []
        try:
            items = json.loads(self.queue_file.read_text(encoding="utf-8", errors="replace"))
            return items[-limit:] if isinstance(items, list) else []
        except Exception:
            return []


class AntigravityBridge:
    """Unified delivery bridge into Antigravity IDE with safe clipboard & queue fallbacks."""

    def __init__(
        self,
        repo_root: Path,
        window_title_hints: tuple[str, ...] = ("Antigravity", "Anti-Gravity"),
        focus_delay_ms: int = 220,
        paste_delay_ms: int = 120,
        clipboard: ClipboardBackend | None = None,
        window_ctrl: WindowBackend | None = None,
    ) -> None:
        self.repo_root = repo_root.resolve()
        self.window_title_hints = window_title_hints
        self.focus_delay_ms = focus_delay_ms
        self.paste_delay_ms = paste_delay_ms
        self.clipboard = clipboard or Win32Clipboard()
        self.window_ctrl = window_ctrl or Win32WindowController()
        self.queue = CommandQueueChannel(self.repo_root)

    def probe_target_window(self) -> tuple[int, str] | None:
        return self.window_ctrl.find_window(self.window_title_hints)

    def deliver(
        self,
        compressed_prompt: str,
        project_alias: str,
        mode: DeliveryMode = DeliveryMode.WINDOW_PASTE_AND_SEND,
    ) -> DeliveryReport:
        self.queue.push(project_alias=project_alias, prompt_text=compressed_prompt, mode=mode.value)

        if mode == DeliveryMode.QUEUE_ONLY:
            return DeliveryReport(
                ok=True,
                mode_used=DeliveryMode.QUEUE_ONLY.value,
                target_window_title="",
                chars_delivered=len(compressed_prompt),
                fallback_triggered=False,
                message="Пакет сохранён в локальную очередь проекта.",
            )

        copied = self.clipboard.copy_text(compressed_prompt)
        if mode == DeliveryMode.CLIPBOARD_ONLY:
            return DeliveryReport(
                ok=copied,
                mode_used=DeliveryMode.CLIPBOARD_ONLY.value,
                target_window_title="",
                chars_delivered=len(compressed_prompt),
                fallback_triggered=False,
                message=(
                    "Сжатый запрос скопирован в буфер обмена — нажмите Ctrl+V в Antigravity."
                    if copied
                    else "Не удалось записать в буфер обмена; пакет сохранён в очередь проекта."
                ),
            )

        found = self.window_ctrl.find_window(self.window_title_hints)
        if not found:
            return DeliveryReport(
                ok=copied,
                mode_used=DeliveryMode.CLIPBOARD_ONLY.value,
                target_window_title="",
                chars_delivered=len(compressed_prompt),
                fallback_triggered=True,
                message=(
                    "Окно Antigravity не найдено. Сжатый запрос уже в буфере обмена — просто вставьте его (Ctrl+V)."
                ),
            )

        hwnd, title = found
        press_enter = mode == DeliveryMode.WINDOW_PASTE_AND_SEND
        pasted = self.window_ctrl.focus_and_paste(
            hwnd=hwnd,
            focus_delay_ms=self.focus_delay_ms,
            paste_delay_ms=self.paste_delay_ms,
            press_enter=press_enter,
        )
        if pasted:
            action = "вставлен и отправлен" if press_enter else "вставлен (проверьте и нажмите Enter)"
            return DeliveryReport(
                ok=True,
                mode_used=mode.value,
                target_window_title=title,
                chars_delivered=len(compressed_prompt),
                fallback_triggered=False,
                message=f"Сжатый запрос {action} в окно «{title}».",
            )

        return DeliveryReport(
            ok=copied,
            mode_used=DeliveryMode.CLIPBOARD_ONLY.value,
            target_window_title=title,
            chars_delivered=len(compressed_prompt),
            fallback_triggered=True,
            message=f"Не удалось переключить фокус на «{title}». Запрос в буфере обмена (Ctrl+V).",
        )
