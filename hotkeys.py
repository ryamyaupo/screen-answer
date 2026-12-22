"""Глобальные хоткеи через Win32 RegisterHotKey в отдельном потоке."""
from __future__ import annotations

import ctypes
import threading
from ctypes import wintypes

from PyQt6.QtCore import QObject, pyqtSignal

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
user32.PeekMessageW.argtypes = [
    ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT,
]
user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
kernel32.GetCurrentThreadId.restype = wintypes.DWORD

WM_QUIT = 0x0012
WM_HOTKEY = 0x0312
MOD_NOREPEAT = 0x4000
MODIFIERS = {"alt": 0x1, "ctrl": 0x2, "control": 0x2, "shift": 0x4, "win": 0x8}
NAMED_KEYS = {
    "space": 0x20, "enter": 0x0D, "tab": 0x09, "insert": 0x2D, "delete": 0x2E, "home": 0x24,
    "end": 0x23, "pageup": 0x21, "pagedown": 0x22, "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
}


def parse_hotkey(text: str) -> tuple[int, int]:
    """'Ctrl+Alt+S' -> (модификаторы, виртуальный код). Не зависит от раскладки."""
    *mods, key = [part.strip().lower() for part in text.split("+")]
    flags = 0
    for mod in mods:
        if mod not in MODIFIERS:
            raise ValueError(f"неизвестный модификатор: {mod}")
        flags |= MODIFIERS[mod]
    if not flags:
        raise ValueError("нужен хотя бы один модификатор")
    if len(key) == 1 and key.isascii() and key.isalnum():
        return flags, ord(key.upper())
    if key.startswith("f") and key[1:].isdigit() and 1 <= int(key[1:]) <= 24:
        return flags, 0x6F + int(key[1:])
    if key in NAMED_KEYS:
        return flags, NAMED_KEYS[key]
    raise ValueError(f"неизвестная клавиша: {key}")


class HotkeyManager(QObject):
    triggered = pyqtSignal(str)
    failed = pyqtSignal(str)

    def __init__(self, hotkeys: dict[str, str]):
        super().__init__()
        self._hotkeys = hotkeys
        self._thread_id = 0
        self._ready = threading.Event()
        self._thread = threading.Thread(target=self._run, name="hotkeys", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        if not self._thread.is_alive():
            return
        self._ready.wait(2)
        user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
        self._thread.join(2)

    def is_running(self) -> bool:
        return self._thread.is_alive()

    def _run(self) -> None:
        msg = wintypes.MSG()
        self._thread_id = kernel32.GetCurrentThreadId()
        # PeekMessage создаёт очередь сообщений, иначе ранний WM_QUIT потеряется.
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)
        actions: dict[int, str] = {}
        busy = []
        for number, (action, text) in enumerate(self._hotkeys.items(), start=1):
            if not text:
                continue  # пустая строка в конфиге отключает хоткей
            try:
                flags, key = parse_hotkey(str(text))
            except ValueError as exc:
                busy.append(f"{text} ({exc})")
                continue
            if user32.RegisterHotKey(None, number, flags | MOD_NOREPEAT, key):
                actions[number] = action
            else:
                busy.append(f"{text} занят")
        self._ready.set()
        if busy:
            self.failed.emit("Err: hotkey " + ", ".join(busy))
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == WM_HOTKEY and msg.wParam in actions:
                    self.triggered.emit(actions[msg.wParam])
        finally:
            for number in actions:
                user32.UnregisterHotKey(None, number)
