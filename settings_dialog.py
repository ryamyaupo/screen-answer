"""Окно настроек: вид ответа с примерами на разном фоне, место на экране и пауза между вопросами."""
from __future__ import annotations

from PyQt6.QtCore import QRectF, QSize, Qt
from PyQt6.QtGui import QColor, QPainter
from PyQt6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFormLayout, QGridLayout, QLabel, QRadioButton, QSpinBox,
    QVBoxLayout, QWidget,
)

from config import save_settings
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
    "random": "Случайный угол",
    "center": "Центр экрана",
    "bottom_center": "Внизу посередине",
}
MAX_COOLDOWN = 120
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


class SettingsDialog(QDialog):
    def __init__(self, config: dict):
        options = config["bar"]
        super().__init__(None, Qt.WindowType.WindowStaysOnTopHint)
        self.setWindowTitle("Screen Answer — настройки")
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
        self._cooldown = config["cooldown_sec"]
        self.cooldown = QSpinBox()
        self.cooldown.setRange(0, max(MAX_COOLDOWN, round(self._cooldown)))
        self.cooldown.setSuffix(" с")
        self.cooldown.setValue(round(self._cooldown))
        limits = QLabel(
            "У сервисов есть свои лимиты в минуту. Если спрашивать слишком часто, программа покажет L и подождёт сама."
        )
        limits.setWordWrap(True)
        form = QFormLayout()
        form.addRow("Где показывать:", self.place)
        form.addRow("Пауза между вопросами:", self.cooldown)
        form.addRow(limits)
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
        layout.addLayout(form)
        layout.addWidget(self.error)
        layout.addWidget(box)

    def chosen(self) -> tuple[str, str, float]:
        """Вид, место и пауза."""
        style = next(name for name, button in self.buttons.items() if button.isChecked())
        # Дробная пауза из config.json не округляется, пока её не поменяли в окне.
        same = self.cooldown.value() == round(self._cooldown)
        return style, self.place.currentData(), self._cooldown if same else self.cooldown.value()

    def accept(self) -> None:
        try:
            save_settings(*self.chosen())
        except ValueError:
            self.error.setText("В файле config.json ошибка. Исправьте или удалите этот файл.")
            return
        except OSError:
            self.error.setText("Не удалось сохранить настройки рядом с программой.")
            return
        super().accept()


def ask_settings(config: dict) -> tuple[str, str, float] | None:
    """Выбранные вид, место и пауза или None, если окно закрыли без сохранения."""
    dialog = SettingsDialog(config)
    return dialog.chosen() if dialog.exec() == QDialog.DialogCode.Accepted else None
