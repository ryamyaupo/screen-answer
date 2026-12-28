"""Иконка в системном трее и общее контекстное меню."""
from __future__ import annotations

from PyQt6.QtCore import QObject, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap
from PyQt6.QtWidgets import QMenu, QSystemTrayIcon

COLORS = {
    "idle": "#95A5A6",
    "loading": "#3498DB",
    "error": "#E67E22",
    "done": "#2ECC71",  # готовый текст в режимах short и detailed
    "0": "#95A5A6",
    "1": "#2ECC71",
    "2": "#F1C40F",
    "3": "#E74C3C",
    "4": "#9B59B6",
    "5": "#FFFFFF",
    "6": "#FF7EB6",
    "7": "#00CEC9",
    "8": "#8D5524",
}
OTHER_COLOR = "#FFFFFF"  # варианты 9 и дальше различаются числом на иконке
MODE_NAMES = {"digit": "цифра", "short": "краткий", "detailed": "подробный"}
TOOLTIP_LIMIT = 127  # предел Windows в единицах UTF-16


def make_icon(state: str) -> QIcon:
    """Состояние, номер варианта ("6") или несколько номеров ("1, 3")."""
    parts = state.split(", ")
    colors = [QColor(COLORS.get(part, OTHER_COLOR)) for part in parts]
    pixmap = QPixmap(32, 32)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    if len(parts) == 1:
        painter.setBrush(colors[0])
        painter.drawEllipse(2, 2, 28, 28)
        if state.isdigit() and state != "0":
            font = QFont("Segoe UI")
            font.setBold(True)
            font.setPixelSize(21 if len(state) == 1 else 17)
            painter.setFont(font)
            painter.setPen(QColor("black" if colors[0].lightness() > 110 else "white"))
            painter.drawText(pixmap.rect(), Qt.AlignmentFlag.AlignCenter, state)
    else:
        # Несколько ответов: сектор своего цвета на каждый, по часовой стрелке сверху.
        full = 360 * 16
        for index, color in enumerate(colors):
            start, end = full * index // len(colors), full * (index + 1) // len(colors)
            painter.setBrush(color)
            painter.drawPie(2, 2, 28, 28, 90 * 16 - end, end - start)
    painter.end()
    return QIcon(pixmap)


def fit_tooltip(text: str) -> str:
    if len(text.encode("utf-16-le")) // 2 <= TOOLTIP_LIMIT:
        return text
    cut = text.encode("utf-16-le")[: (TOOLTIP_LIMIT - 1) * 2]
    return cut.decode("utf-16-le", errors="ignore") + "…"


class Tray(QObject):
    toggle_bar = pyqtSignal()
    toggle_mode = pyqtSignal()
    copy_answer = pyqtSignal()
    change_key = pyqtSignal()
    change_settings = pyqtSignal()
    open_config = pyqtSignal()
    cancel_delete = pyqtSignal()
    quit_requested = pyqtSignal()

    def __init__(self, visible: bool, mode: str):
        super().__init__()
        self._icons = {state: make_icon(state) for state in COLORS}
        self.menu = QMenu()
        self.menu.addAction("Показать/скрыть бар", self.toggle_bar.emit)
        self._mode_action = self.menu.addAction("", self.toggle_mode.emit)
        self.menu.addAction("Скопировать ответ", self.copy_answer.emit)
        self.menu.addAction("Сервис и ключ…", self.change_key.emit)
        self.menu.addAction("Настройки…", self.change_settings.emit)
        self.menu.addAction("Открыть config.json", self.open_config.emit)
        self._delete_action = self.menu.addAction("", self.cancel_delete.emit)
        self.set_delete_time("")
        self.menu.addSeparator()
        self.menu.addAction("Выход", self.quit_requested.emit)
        self.set_mode(mode)

        self._icon = QSystemTrayIcon(self._icons["idle"])
        self._icon.setContextMenu(self.menu)
        self._icon.activated.connect(self._activated)
        self.set_state("idle", "Готов")
        if visible:
            self._icon.show()

    def set_state(self, state: str, text: str) -> None:
        if state not in self._icons:
            self._icons[state] = make_icon(state)
        self._icon.setIcon(self._icons[state])
        self._icon.setToolTip(fit_tooltip(text))

    def set_mode(self, mode: str) -> None:
        self._mode_action.setText("Режим: " + MODE_NAMES[mode])

    def set_delete_time(self, text: str) -> None:
        """Пустая строка — автоудаление не заказано."""
        self._delete_action.setText(f"Отменить автоудаление (в {text})")
        self._delete_action.setVisible(bool(text))

    def set_visible(self, visible: bool) -> None:
        self._icon.setVisible(visible)

    def hide(self) -> None:
        self._icon.hide()

    def _activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.toggle_bar.emit()
