"""Окно выбора вида ответа (три готовые настройки с примерами на разном фоне) и его места на экране."""
from __future__ import annotations

from PyQt6.QtCore import QRectF, QSize, Qt
from PyQt6.QtGui import QColor, QPainter
from PyQt6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFormLayout, QGridLayout, QLabel, QRadioButton, QVBoxLayout, QWidget,
)

from config import set_bar_look
from ui_bar import text_look

STYLES = {
    "default": ("Обычный", "Серая полупрозрачная цифра."),
    "chameleon": ("Хамелеон", "Берёт цвет фона под цифрой и делает чуть темнее. На тёмном фоне — чуть светлее."),
    "mini": ("Мини", "Как «Хамелеон», но цифра меньше."),
}
PLACES = {
    "bottom_right": "Правый нижний угол",
    "bottom_left": "Левый нижний угол",
    "top_right": "Правый верхний угол",
    "top_left": "Левый верхний угол",
    "center": "Центр экрана",
    "bottom_center": "Внизу посередине",
}
BACKGROUNDS = ("#FFFFFF", "#8FB8DE", "#1E1E1E")


class Example(QWidget):
    """Цифра в настоящем размере на трёх фонах."""

    def __init__(self, style: str, options: dict):
        super().__init__()
        self._looks = [(QColor(b), *text_look({**options, "style": style}, QColor(b))) for b in BACKGROUNDS]
        self.setFixedSize(QSize(44 * len(BACKGROUNDS), 28))

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        for index, (background, color, size) in enumerate(self._looks):
            cell = QRectF(44 * index, 0, 44, 28)
            painter.fillRect(cell, background)
            font = self.font()
            font.setPixelSize(size)
            painter.setFont(font)
            painter.setPen(color)
            painter.drawText(cell, Qt.AlignmentFlag.AlignCenter, "3")


class LookDialog(QDialog):
    def __init__(self, options: dict):
        super().__init__(None, Qt.WindowType.WindowStaysOnTopHint)
        self.setWindowTitle("Screen Answer — вид ответа")
        self.setMinimumWidth(440)
        # Без этого Qt красит пустой кружок в синий, и он похож на отмеченный.
        self.setStyleSheet(
            "QRadioButton::indicator:unchecked { width: 13px; height: 13px; border: 1px solid #909090; border-radius: 7px; }"
        )
        self.buttons: dict[str, QRadioButton] = {}
        grid = QGridLayout()
        grid.setColumnStretch(0, 1)
        grid.setHorizontalSpacing(16)
        for row, (name, (title, about)) in enumerate(STYLES.items()):
            button = QRadioButton(title)
            button.setChecked(name == options["style"])
            self.buttons[name] = button
            note = QLabel(about)
            note.setWordWrap(True)
            note.setContentsMargins(20, 0, 0, 10)
            grid.addWidget(button, 2 * row, 0)
            grid.addWidget(note, 2 * row + 1, 0)
            grid.addWidget(Example(name, options), 2 * row, 1, 2, 1, Qt.AlignmentFlag.AlignVCenter)
        self.place = QComboBox()
        for name, title in PLACES.items():
            self.place.addItem(title, name)
        self.place.setCurrentIndex(max(0, self.place.findData(options["position"])))
        places = QFormLayout()
        places.addRow("Где показывать:", self.place)
        self.error = QLabel()
        self.error.setStyleSheet("color: #D93025;")
        self.error.setWordWrap(True)
        box = QDialogButtonBox()
        box.addButton("Сохранить", QDialogButtonBox.ButtonRole.AcceptRole)
        box.addButton("Отмена", QDialogButtonBox.ButtonRole.RejectRole)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(grid)
        layout.addLayout(places)
        layout.addWidget(self.error)
        layout.addWidget(box)

    def chosen(self) -> tuple[str, str]:
        """Вид и место."""
        style = next(name for name, button in self.buttons.items() if button.isChecked())
        return style, self.place.currentData()

    def accept(self) -> None:
        try:
            set_bar_look(*self.chosen())
        except ValueError:
            self.error.setText("В файле config.json ошибка. Исправьте или удалите этот файл.")
            return
        except OSError:
            self.error.setText("Не удалось сохранить настройки рядом с программой.")
            return
        super().accept()


def ask_look(options: dict) -> tuple[str, str] | None:
    """Выбранные вид и место или None, если окно закрыли без сохранения."""
    dialog = LookDialog(options)
    return dialog.chosen() if dialog.exec() == QDialog.DialogCode.Accepted else None
