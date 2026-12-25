"""Глобальные хоткеи в отдельном потоке: RegisterHotKey, а для правого Alt и кнопок мыши — хуки."""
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
kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
kernel32.GetModuleHandleW.restype = wintypes.HMODULE

LRESULT = ctypes.c_ssize_t
HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
user32.SetWindowsHookExW.restype = wintypes.HHOOK
user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
user32.CallNextHookEx.restype = LRESULT
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short
user32.keybd_event.argtypes = [wintypes.BYTE, wintypes.BYTE, wintypes.DWORD, ctypes.c_size_t]


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("pt", wintypes.POINT),
        ("mouseData", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


WM_QUIT = 0x0012
WM_HOTKEY = 0x0312
WM_CHORD = 0x8001  # WM_APP + 1: сочетание с правым Alt
WH_KEYBOARD_LL = 13
WH_MOUSE_LL = 14
MOUSE_DOWN = {0x0201: "left", 0x0204: "right"}
MOUSE_UP = {0x0202: "left", 0x0205: "right"}
MOUSE_CHORD = {"lmb+rmb", "rmb+lmb"}  # левая и правая кнопки мыши вместе
CHORD_MS = 1000  # вторая кнопка должна быть нажата не позже этого срока после первой
KEY_DOWN = (0x0100, 0x0104)  # WM_KEYDOWN, WM_SYSKEYDOWN
KEYEVENTF_KEYUP = 0x2
VK_SPACE = 0x20
VK_RMENU = 0xA5
VK_UNUSED = 0xE8  # ни за чем не закреплён
RALT_SPACE = {"ralt+space", "space+ralt"}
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


class RightAltSpace:
    """Замечает правый Alt + пробел в любом порядке.

    RegisterHotKey не отличает правый Alt от левого и отнял бы системное Alt+пробел.
    Остальные клавиши не читаются и не запоминаются.
    """

    def __init__(self, is_down):
        self._is_down = is_down  # нажата ли клавиша до текущего события
        self._fired = False
        self._hidden = False  # нажатие пробела скрыто, значит, нужно скрыть и отпускание

    def handle(self, key: int, pressed: bool) -> tuple[bool, bool]:
        """Возвращает (сработало ли сочетание, скрыть ли событие от других программ)."""
        if not pressed:
            self._fired = False
            hide = key == VK_SPACE and self._hidden
            if key == VK_SPACE:
                self._hidden = False
            return False, hide
        if key == VK_SPACE:
            if not self._is_down(VK_RMENU):
                return False, self._hidden  # автоповтор после отпущенного Alt
            if not self._is_down(VK_SPACE):
                self._hidden = True
            hide = True
        else:
            if not self._is_down(VK_SPACE):
                return False, False
            hide = False
        fired = not self._fired  # удержание срабатывает один раз
        self._fired = True
        return fired, hide


class MouseChord:
    """Замечает одновременное нажатие левой и правой кнопок. Обычные клики не меняет.

    Первая кнопка уже дошла до окна под курсором, поэтому глотается только вторая:
    так при порядке «левая, затем правая» не открывается контекстное меню.
    """

    def __init__(self):
        self._down: dict[str, int] = {}
        self._swallow = ""

    def handle(self, message: int, time_ms: int) -> tuple[bool, bool]:
        """Возвращает (сработало ли сочетание, скрыть ли событие от других программ)."""
        if message in MOUSE_DOWN:
            button = MOUSE_DOWN[message]
            pressed = self._down.pop("right" if button == "left" else "left", None)
            # DWORD времени переполняется раз в 49 дней.
            if pressed is not None and (time_ms - pressed) & 0xFFFFFFFF <= CHORD_MS:
                self._swallow = button
                return True, True
            self._down[button] = time_ms
        elif message in MOUSE_UP:
            button = MOUSE_UP[message]
            self._down.pop(button, None)
            if self._swallow == button:
                self._swallow = ""
                return False, True
        return False, False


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
        chord_action = ""
        hook = mouse_hook = mouse_callback = None
        callback = HOOKPROC(self._keyboard_callback())  # ссылки нужны, пока живы хуки
        for number, (action, text) in enumerate(self._hotkeys.items(), start=1):
            if not text:
                continue  # пустая строка в конфиге отключает хоткей
            compact = str(text).replace(" ", "").lower()
            if compact in MOUSE_CHORD:
                if mouse_hook is None:
                    mouse_callback = HOOKPROC(self._mouse_callback(action))
                    module = kernel32.GetModuleHandleW(None)
                    mouse_hook = user32.SetWindowsHookExW(WH_MOUSE_LL, mouse_callback, module, 0)
                    if mouse_hook:
                        continue
                busy.append(f"{text} занят")
                continue
            if compact in RALT_SPACE:
                if hook is None:
                    module = kernel32.GetModuleHandleW(None)
                    hook = user32.SetWindowsHookExW(WH_KEYBOARD_LL, callback, module, 0)
                    if hook:
                        chord_action = action
                        continue
                busy.append(f"{text} занят")
                continue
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
                elif msg.message == WM_CHORD:
                    # Без другой клавиши между нажатием и отпусканием Alt окно открыло бы меню.
                    user32.keybd_event(VK_UNUSED, 0, 0, 0)
                    user32.keybd_event(VK_UNUSED, 0, KEYEVENTF_KEYUP, 0)
                    self.triggered.emit(chord_action)
        finally:
            for number in actions:
                user32.UnregisterHotKey(None, number)
            if hook:
                user32.UnhookWindowsHookEx(hook)
            if mouse_hook:
                user32.UnhookWindowsHookEx(mouse_hook)

    def _mouse_callback(self, action: str):
        chord = MouseChord()

        def callback(code: int, message: int, data: int) -> int:
            # Вызывается на каждое движение мыши, поэтому лишнее отсекается сразу.
            if code == 0 and (message in MOUSE_DOWN or message in MOUSE_UP):
                time_ms = ctypes.cast(data, ctypes.POINTER(MSLLHOOKSTRUCT)).contents.time
                fired, hide = chord.handle(message, time_ms)
                if fired:
                    self.triggered.emit(action)
                if hide:
                    return 1
            return user32.CallNextHookEx(None, code, message, data)

        return callback

    def _keyboard_callback(self):
        chord = RightAltSpace(lambda key: user32.GetAsyncKeyState(key) < 0)

        def callback(code: int, message: int, data: int) -> int:
            if code == 0:
                key = ctypes.cast(data, ctypes.POINTER(wintypes.DWORD))[0]  # KBDLLHOOKSTRUCT.vkCode
                if key == VK_SPACE or key == VK_RMENU:
                    fired, hide = chord.handle(key, message in KEY_DOWN)
                    if fired:
                        user32.PostThreadMessageW(self._thread_id, WM_CHORD, 0, 0)
                    if hide:
                        return 1
            return user32.CallNextHookEx(None, code, message, data)

        return callback
