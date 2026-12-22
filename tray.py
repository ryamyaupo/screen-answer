"""Иконка в системном трее и общее контекстное меню."""
from __future__ import annotations

from PyQt6.QtCore import QObject, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QIcon, QPainter, QPixmap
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
}
MODE_NAMES = {"digit": "цифра", "short": "краткий", "detailed": "подробный"}
TOOLTIP_LIMIT = 127  # предел Windows в единицах UTF-16


def make_icon(state: str) -> QIcon:
    pixmap = QPixmap(32, 32)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(COLORS[state]))
    painter.drawEllipse(2, 2, 28, 28)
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
    open_config = pyqtSignal()
    quit_requested = pyqtSignal()

    def __init__(self, visible: bool, mode: str):
        super().__init__()
        self._icons = {state: make_icon(state) for state in COLORS}
        self.menu = QMenu()
        self.menu.addAction("Показать/скрыть бар", self.toggle_bar.emit)
        self._mode_action = self.menu.addAction("", self.toggle_mode.emit)
        self.menu.addAction("Скопировать ответ", self.copy_answer.emit)
        self.menu.addAction("Открыть config.json", self.open_config.emit)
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
        self._icon.setIcon(self._icons[state])
        self._icon.setToolTip(fit_tooltip(text))

    def tooltip(self) -> str:
        return self._icon.toolTip()

    def set_mode(self, mode: str) -> None:
        self._mode_action.setText("Режим: " + MODE_NAMES[mode])

    def hide(self) -> None:
        self._icon.hide()

    def _activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.toggle_bar.emit()
