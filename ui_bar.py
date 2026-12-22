"""Мини-бар: тонкая полоска поверх окон, которая не забирает фокус ввода."""
from __future__ import annotations

from PyQt6.QtCore import QPoint, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QGuiApplication, QPainter
from PyQt6.QtWidgets import QFrame, QLabel, QScrollArea, QVBoxLayout, QWidget

PADDING = 6


class AnswerBar(QWidget):
    clicked = pyqtSignal()
    menu_requested = pyqtSignal(QPoint)

    def __init__(self, options: dict):
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self._options = options
        self._short = "Готов"
        self._full = "Готов"
        self._expanded = False

        self._background = QColor(options["background_color"])
        if not self._background.isValid():
            self._background = QColor("#1E1E1E")
        # Альфа не меньше 1 из 255: фон не виден, но клики по бару не проваливаются в окно под ним.
        self._background.setAlpha(max(1, min(255, round(float(options["opacity"]) * 255))))
        text_color = QColor(options["font_color"])
        if not text_color.isValid():
            text_color = QColor("#808080")
        alpha = min(1.0, max(0.05, float(options["text_opacity"])))
        color = f"rgba({text_color.red()}, {text_color.green()}, {text_color.blue()}, {round(alpha * 255)})"
        style = f"color: {color}; background: transparent; font-size: {int(options['font_size'])}px;"

        self._line = QLabel()
        self._text = QLabel()
        self._text.setWordWrap(True)
        self._text.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        for label in (self._line, self._text):
            label.setTextFormat(Qt.TextFormat.PlainText)  # ответ модели не должен работать как HTML
            label.setStyleSheet(style)
            label.ensurePolished()
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setStyleSheet(
            "QScrollArea { background: transparent; }"
            "QScrollBar:vertical { background: transparent; width: 6px; margin: 0; }"
            "QScrollBar::handle:vertical { background: #808080; border-radius: 3px; min-height: 24px; }"
            "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }"
            "QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }"
        )
        self._scroll.viewport().setAutoFillBackground(False)
        self._scroll.setWidget(self._text)
        self._text.setAutoFillBackground(False)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(PADDING, 0, PADDING, 0)
        layout.addWidget(self._line)
        layout.addWidget(self._scroll)

        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self._auto_hide)

    def set_content(self, short: str, full: str, expanded: bool) -> None:
        self._short, self._full, self._expanded = short, full, expanded
        self._relayout()

    def show_bar(self, auto_hide: bool = True) -> None:
        self._relayout()
        self.show()
        self.raise_()
        self._hide_timer.stop()
        seconds = float(self._options["auto_hide_sec"])
        if auto_hide and seconds > 0:
            self._hide_timer.start(int(seconds * 1000))

    def hide_bar(self) -> None:
        self._hide_timer.stop()
        self.hide()

    def _auto_hide(self) -> None:
        if self.underMouse():
            self._hide_timer.start(1000)  # текст сейчас читают
        else:
            self.hide()

    def _relayout(self) -> None:
        options = self._options
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            return
        area = screen.availableGeometry()  # без панели задач
        max_width = max(40, min(int(options["max_width"]), area.width()))
        inner = max_width - 2 * PADDING
        line_height = max(12, int(options["height"]))

        self._line.setVisible(not self._expanded)
        self._scroll.setVisible(self._expanded)
        if self._expanded:
            self._text.setText(self._full)
            self._scroll.verticalScrollBar().setValue(0)
            margin = 7
            # Запас по ширине под полосу прокрутки.
            text_width = inner - self._scroll.verticalScrollBar().sizeHint().width()
            needed = self._text.heightForWidth(text_width) + 2 * margin
            width = max_width
            limit = min(int(options["max_expanded_height"]), area.height())
            height = max(line_height, min(needed, limit))
        else:
            margin = 0
            metrics = self._line.fontMetrics()
            self._line.setText(metrics.elidedText(self._short, Qt.TextElideMode.ElideRight, inner))
            width = min(max_width, metrics.horizontalAdvance(self._line.text()) + 2 * PADDING + 2)
            height = line_height
        self.layout().setContentsMargins(PADDING, margin, PADDING, margin)
        self.setFixedSize(width, height)

        position = str(options["position"])
        dx, dy = int(options["offset_x"]), int(options["offset_y"])
        if position.endswith("left"):
            x = area.left() + dx
        elif position.endswith("center"):
            x = area.left() + (area.width() - width) // 2 + dx
        else:
            x = area.left() + area.width() - width - dx
        y = area.top() + dy if position.startswith("top") else area.top() + area.height() - height - dy
        self.move(x, y)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self._background)
        painter.drawRoundedRect(self.rect(), 6, 6)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()

    def contextMenuEvent(self, event) -> None:
        self.menu_requested.emit(event.globalPos())
