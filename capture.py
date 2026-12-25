"""Выбор области, активное окно и снимок экрана.

Все прямоугольники (left, top, width, height) — в физических пикселях виртуального
рабочего стола. Qt включает режим Per-Monitor V2, поэтому GetCursorPos, GetWindowRect
и mss работают в одной системе координат при любом масштабе и числе мониторов.
Логические координаты Qt используются только для рисования рамки.
"""
from __future__ import annotations

import ctypes
import io
from ctypes import wintypes

from PyQt6.QtCore import QObject, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QGuiApplication, QPainter, QPen
from PyQt6.QtWidgets import QWidget

user32 = ctypes.WinDLL("user32", use_last_error=True)
dwmapi = ctypes.WinDLL("dwmapi")
user32.GetForegroundWindow.restype = wintypes.HWND
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.IsIconic.argtypes = [wintypes.HWND]
user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
dwmapi.DwmGetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]



class MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
    ]


user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
user32.MonitorFromPoint.restype = wintypes.HMONITOR
user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MONITORINFO)]

MONITOR_DEFAULTTONEAREST = 2
DWMWA_EXTENDED_FRAME_BOUNDS = 9
MIN_SIZE = 6

Rect = tuple[int, int, int, int]


class CaptureError(Exception):
    pass


def cursor_pos() -> tuple[int, int]:
    point = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(point))
    return point.x, point.y


def rect_from_points(a: tuple[int, int], b: tuple[int, int]) -> Rect:
    return min(a[0], b[0]), min(a[1], b[1]), abs(a[0] - b[0]), abs(a[1] - b[1])


def fit_around(point: tuple[int, int], radius: tuple[int, int], area: Rect) -> Rect:
    """Прямоугольник вокруг точки. У края экрана сдвигается внутрь, а не обрезается."""
    width = min(max(MIN_SIZE, 2 * radius[0]), area[2])
    height = min(max(MIN_SIZE, 2 * radius[1]), area[3])
    left = min(max(point[0] - width // 2, area[0]), area[0] + area[2] - width)
    top = min(max(point[1] - height // 2, area[1]), area[1] + area[3] - height)
    return left, top, width, height


def cursor_rect(radius_x: float, radius_y: float) -> Rect:
    """Область вокруг курсора в пределах его монитора."""
    point = cursor_pos()
    info = MONITORINFO(cbSize=ctypes.sizeof(MONITORINFO))
    monitor = user32.MonitorFromPoint(wintypes.POINT(*point), MONITOR_DEFAULTTONEAREST)
    if not user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
        raise CaptureError("Err: no monitor")
    box = info.rcMonitor
    area = (box.left, box.top, box.right - box.left, box.bottom - box.top)
    return fit_around(point, (int(radius_x), int(radius_y)), area)


def foreground_window() -> int | None:
    return user32.GetForegroundWindow()


def restore_foreground(hwnd: int | None) -> None:
    if hwnd:
        user32.SetForegroundWindow(hwnd)


def window_rect(hwnd: int | None) -> Rect:
    if not hwnd or user32.IsIconic(hwnd):
        raise CaptureError("Err: no window")
    rect = wintypes.RECT()
    # Границы DWM не включают невидимую рамку, которую добавляет GetWindowRect.
    if dwmapi.DwmGetWindowAttribute(
        hwnd, DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(rect), ctypes.sizeof(rect)
    ) != 0 and not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        raise CaptureError("Err: no window")
    return rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top


def warm_up() -> None:
    """Загружает библиотеки снимка заранее, чтобы первый снимок был таким же быстрым, как следующие."""
    import mss
    from PIL import Image, ImageDraw  # noqa: F401 — ImageDraw понадобится в grab

    Image.preinit()  # кодеки JPEG и PNG
    mss.MSS().close()  # внутри — запрос версии Windows, медленный только в первый раз


def grab(
    rect: Rect,
    max_width: int = 0,
    fmt: str = "jpeg",
    quality: int = 85,
    marker: tuple[int, int] | None = None,
) -> tuple[bytes, str]:
    """Снимает область и возвращает (байты, MIME-тип). На диск ничего не пишет.

    marker — точка экрана, которую нужно обвести кольцом, чтобы модель знала место курсора.
    """
    import mss
    from PIL import Image, ImageDraw

    dwmapi.DwmFlush()  # дождаться кадра, в котором рамка и бар уже скрыты
    try:
        with mss.MSS() as screen:
            desk = screen.monitors[0]
            left = max(rect[0], desk["left"])
            top = max(rect[1], desk["top"])
            right = min(rect[0] + rect[2], desk["left"] + desk["width"])
            bottom = min(rect[1] + rect[3], desk["top"] + desk["height"])
            if right - left < 1 or bottom - top < 1:
                raise CaptureError("Err: empty area")
            shot = screen.grab({"left": left, "top": top, "width": right - left, "height": bottom - top})
            image = Image.frombytes("RGB", shot.size, shot.raw, "raw", "BGRX")
    except mss.exception.ScreenShotError as exc:
        raise CaptureError("Err: capture") from exc
    if marker:
        x, y = marker[0] - left, marker[1] - top
        # Кольцо пустое внутри, чтобы не закрывать текст под курсором.
        ImageDraw.Draw(image).ellipse((x - 16, y - 16, x + 16, y + 16), outline=(255, 0, 170), width=3)
    if max_width and image.width > max_width:
        height = max(1, round(image.height * max_width / image.width))
        image = image.resize((int(max_width), height), Image.Resampling.LANCZOS)
    buffer = io.BytesIO()
    if fmt.lower() == "png":
        image.save(buffer, "PNG")
        return buffer.getvalue(), "image/png"
    image.save(buffer, "JPEG", quality=int(quality))
    return buffer.getvalue(), "image/jpeg"


class _Overlay(QWidget):
    """Затемнение одного монитора. Одно окно на все мониторы ломается при разном масштабе."""

    def __init__(self, screen, selector: "RegionSelector"):
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowStaysOnTopHint,
        )
        self._selector = selector
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setScreen(screen)
        self.setGeometry(screen.geometry())

    def _to_local(self, rect: Rect) -> QRectF:
        own = wintypes.RECT()
        user32.GetWindowRect(int(self.winId()), ctypes.byref(own))
        ratio = self.devicePixelRatioF()
        return QRectF(
            (rect[0] - own.left) / ratio, (rect[1] - own.top) / ratio, rect[2] / ratio, rect[3] / ratio
        )

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(0, 0, 0, 90))
        rect = self._selector.current_rect()
        if rect:
            local = self._to_local(rect)
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
            # Альфа 1, а не 0: полностью прозрачные пиксели пропускают клики насквозь.
            painter.fillRect(local, QColor(0, 0, 0, 1))
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
            painter.setPen(QPen(QColor("#4DA3FF"), 1))
            painter.drawRect(local)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._selector.begin()
        else:
            self._selector.cancel()

    def mouseMoveEvent(self, event) -> None:
        self._selector.update_view()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._selector.finish()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self._selector.cancel()


class RegionSelector(QObject):
    selected = pyqtSignal(tuple)

    def __init__(self):
        super().__init__()
        self._overlays: list[_Overlay] = []
        self._start: tuple[int, int] | None = None
        self._previous: int | None = None

    def is_active(self) -> bool:
        return bool(self._overlays)

    def open(self) -> None:
        if self._overlays:
            return
        self._previous = foreground_window()
        self._start = None
        self._overlays = [_Overlay(screen, self) for screen in QGuiApplication.screens()]
        for overlay in self._overlays:
            overlay.show()
        # Фокус нужен, чтобы Esc пришёл сюда; прежнее окно вернём при закрытии.
        self._overlays[0].activateWindow()
        user32.SetForegroundWindow(int(self._overlays[0].winId()))

    def current_rect(self) -> Rect | None:
        return rect_from_points(self._start, cursor_pos()) if self._start else None

    def begin(self) -> None:
        self._start = cursor_pos()

    def update_view(self) -> None:
        if self._start:
            for overlay in self._overlays:
                overlay.update()

    def finish(self) -> None:
        rect = self.current_rect()
        self.cancel()
        if rect and rect[2] >= MIN_SIZE and rect[3] >= MIN_SIZE:
            self.selected.emit(rect)

    def cancel(self) -> None:
        if not self._overlays:
            return
        overlays, self._overlays = self._overlays, []
        self._start = None
        for overlay in overlays:
            overlay.hide()
            overlay.deleteLater()
        restore_foreground(self._previous)
