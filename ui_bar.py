"""Мини-бар: тонкая полоска поверх окон, которая не забирает фокус ввода."""
from __future__ import annotations

import random

from PyQt6.QtCore import QPoint, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QGuiApplication, QPainter
from PyQt6.QtWidgets import QFrame, QLabel, QScrollArea, QVBoxLayout, QWidget

PADDING = 6
EDGE = 1  # отступ текста от того края экрана, к которому прижат бар
CORNERS = ("bottom_right", "bottom_left", "top_right", "top_left")
MATCHING = ("mini", "chameleon")  # виды, которые берут цвет фона
MINI_SCALE = 0.8  # «мини» меньше обычного размера
CONTRAST = 30  # насколько цифра отличается от светлого фона по яркости 0–255
DARK_CONTRAST = 14  # то же для чёрного: на тёмном та же разница заметнее
LIGHT = 170  # с этой яркости фона действует полный CONTRAST
DARK = 90  # на фоне темнее этого цифра делается светлее, а не темнее
RESAMPLE_MS = 400  # страницу под цифрой могут прокрутить


def blend_in(background: QColor) -> QColor:
    """Тот же оттенок, но чуть темнее. На тёмном фоне темнее уже не видно, поэтому чуть светлее."""
    channels = background.red(), background.green(), background.blue()
    light = 0.299 * channels[0] + 0.587 * channels[1] + 0.114 * channels[2]
    contrast = DARK_CONTRAST + (CONTRAST - DARK_CONTRAST) * min(1.0, light / LIGHT) ** 2
    if light >= DARK:
        return QColor(*(round(c * (light - contrast) / light) for c in channels))
    return QColor(*(round(c + (255 - c) * contrast / (255 - light)) for c in channels))


def text_look(options: dict, background: QColor | None = None) -> tuple[QColor, int]:
    """Цвет и размер текста. background нужен видам из MATCHING; без него — обычный цвет."""
    size = int(options["font_size"])
    if options["style"] == "mini":
        size = max(7, round(size * MINI_SCALE))
    if options["style"] in MATCHING and background is not None:
        return blend_in(background), size
    color = QColor(options["font_color"])
    if not color.isValid():
        color = QColor("#808080")
    color.setAlphaF(min(1.0, max(0.05, float(options["text_opacity"]))))
    return color, size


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
        self._corner = random.choice(CORNERS)  # для position "random"

        self._background = QColor(options["background_color"])
        if not self._background.isValid():
            self._background = QColor("#1E1E1E")
        # Альфа не меньше 1 из 255: фон не виден, но клики по бару не проваливаются в окно под ним.
        self._background.setAlpha(max(1, min(255, round(float(options["opacity"]) * 255))))

        self._line = QLabel()
        self._text = QLabel()
        self._text.setWordWrap(True)
        self._text.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        for label in (self._line, self._text):
            label.setTextFormat(Qt.TextFormat.PlainText)  # ответ модели не должен работать как HTML
        # Развёрнутый текст читают, поэтому он всегда обычного вида.
        self._paint(self._text, *text_look({**options, "style": "default"}))
        self._paint(self._line, *text_look(options))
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
        self._sample_timer = QTimer(self)
        self._sample_timer.setInterval(RESAMPLE_MS)
        self._sample_timer.timeout.connect(self._match_background)

    @staticmethod
    def _paint(label: QLabel, color: QColor, size: int) -> None:
        rgba = f"rgba({color.red()}, {color.green()}, {color.blue()}, {color.alpha()})"
        style = f"color: {rgba}; background: transparent; font-size: {size}px;"
        if label.styleSheet() != style:
            label.setStyleSheet(style)
            label.ensurePolished()

    def set_look(self, style: str, position: str) -> None:
        self._options.update(style=style, position=position)
        self._paint(self._line, *text_look(self._options))
        self._relayout()
        if self.isVisible():
            self._start_matching()

    def next_corner(self) -> None:
        """Другой угол для следующего ответа. Нужен только при position "random"."""
        self._corner = random.choice([corner for corner in CORNERS if corner != self._corner])

    def _start_matching(self) -> None:
        if self._options["style"] in MATCHING:
            self._match_background()
            self._sample_timer.start()
        else:
            self._sample_timer.stop()

    def _match_background(self) -> None:
        self._paint(self._line, *text_look(self._options, self._background_color()))

    def _background_color(self) -> QColor | None:
        """Преобладающий цвет экрана под баром. Снимок остаётся в памяти и сразу забывается."""
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            return None
        place = self.geometry().translated(-screen.geometry().topLeft())
        image = screen.grabWindow(0, place.x(), place.y(), place.width(), place.height()).toImage()
        if image.isNull():
            return None
        image = image.scaled(24, 12)  # без сглаживания: точки берутся как есть
        points = [image.pixelColor(x, y) for x in range(24) for y in range(12)]
        # Медиана: сама цифра и чужой текст под баром занимают меньше половины точек.
        middle = len(points) // 2
        return QColor(*(sorted(values)[middle] for values in zip(*(p.getRgb()[:3] for p in points))))

    def set_content(self, short: str, full: str, expanded: bool) -> None:
        self._short, self._full, self._expanded = short, full, expanded
        self._relayout()

    def show_bar(self, auto_hide: bool = True) -> None:
        self._relayout()
        self._start_matching()  # до показа, чтобы цифра сразу появилась нужного цвета
        self.show()
        self.raise_()
        self._hide_timer.stop()
        seconds = float(self._options["auto_hide_sec"])
        if auto_hide and seconds > 0:
            self._hide_timer.start(int(seconds * 1000))

    def hide_bar(self) -> None:
        self._hide_timer.stop()
        self._sample_timer.stop()
        self.hide()

    def _auto_hide(self) -> None:
        if self.underMouse():
            self._hide_timer.start(1000)  # текст сейчас читают
        else:
            self.hide_bar()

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
        position = self._corner if options["position"] == "random" else str(options["position"])
        at_left, at_center = position.endswith("left"), position.endswith("center")
        left = right = PADDING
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
            if at_left:
                left = EDGE
            elif not at_center:
                right = EDGE
            width = min(max_width, metrics.horizontalAdvance(self._line.text()) + left + right + 2)
            height = line_height
            side = Qt.AlignmentFlag.AlignLeft if at_left else Qt.AlignmentFlag.AlignRight
            if position == "center":
                edge = Qt.AlignmentFlag.AlignVCenter
            else:
                edge = Qt.AlignmentFlag.AlignTop if position.startswith("top") else Qt.AlignmentFlag.AlignBottom
            self._line.setAlignment((Qt.AlignmentFlag.AlignHCenter if at_center else side) | edge)
        self.layout().setContentsMargins(left, margin, right, margin)
        self.setFixedSize(width, height)

        dx, dy = int(options["offset_x"]), int(options["offset_y"])
        if at_left:
            x = area.left() + dx
        elif at_center:
            x = area.left() + (area.width() - width) // 2 + dx
        else:
            x = area.left() + area.width() - width - dx
        if position == "center":
            y = area.top() + (area.height() - height) // 2 + dy
        else:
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
