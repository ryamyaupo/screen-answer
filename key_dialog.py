"""Окно выбора сервиса и ключа: при первом запуске и из меню трея."""
from __future__ import annotations

import re
from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit, QVBoxLayout,
)

import cleanup
from config import ENV_PATH, GROQ_URL, hide_icon, icon_hidden, load_api_settings, save_env
from providers import CLAUDE_VERSION, PROVIDERS

BLOCKED = (
    "Эта сеть перехватывает соединение с сервисом: его сертификат ненастоящий, поэтому ключ не отправлен. "
    "Выберите другой сервис или спросите администратора сети."
)

NOT_SAVED = "Не удалось сохранить настройки рядом с программой. Перенесите её, например, в папку «Документы»."


def save_key(key: str, path: Path = ENV_PATH, name: str = "GROQ_API_KEY") -> None:
    """Записывает ключ в .env, не трогая остальные строки."""
    save_env(name, key, path)


def check_key(key: str, url: str = GROQ_URL, provider: str = "groq") -> str:
    """Пустая строка, если ключ принят или проверить не удалось; иначе текст ошибки."""
    import httpx  # загружается долго, поэтому не при запуске программы

    headers = {"Authorization": f"Bearer {key}"}
    if provider == "gemini":
        headers = {"x-goog-api-key": key}
    elif provider == "claude":
        headers = {"x-api-key": key, "anthropic-version": CLAUDE_VERSION}
    # Список моделей OpenRouter открыт всем, поэтому ключ проверяет другой адрес.
    page = "key" if provider == "openrouter" else "models"
    try:
        response = httpx.get(f"{url}/{page}", headers=headers, timeout=8)
    except (httpx.HTTPError, httpx.InvalidURL) as exc:
        return BLOCKED if "CERTIFICATE_VERIFY_FAILED" in str(exc) else ""  # нет сети — не повод отвергать ключ
    bad = response.status_code == 401 or (provider == "gemini" and "API key not valid" in response.text)
    return f"{PROVIDERS[provider].title} не принял этот ключ. Скопируйте его ещё раз." if bad else ""


class KeyDialog(QDialog):
    def __init__(self, first_run: bool = False):
        super().__init__(None, Qt.WindowType.WindowStaysOnTopHint)
        self.setWindowTitle("Screen Answer — сервис и ключ")
        self.setMinimumWidth(480)
        self.service = QComboBox()
        for name, provider in PROVIDERS.items():
            self.service.addItem(provider.title, name)
        self.link = QLabel()
        self.link.setOpenExternalLinks(True)
        self.link.setWordWrap(True)
        self.url = QLineEdit()
        self.url.setPlaceholderText("https://…/v1")
        self.field = QLineEdit()
        self.field.setEchoMode(QLineEdit.EchoMode.Password)
        self.model = QLineEdit()
        self.error = QLabel()
        self.error.setStyleSheet("color: #D93025;")
        self.error.setWordWrap(True)
        for field in (self.url, self.field, self.model):
            field.textEdited.connect(lambda: self.error.clear())
        hint = QLabel(
            "Снимок экрана отправляется в выбранный сервис. Ключ хранится только на этом компьютере, "
            "в файле .env рядом с программой.<br><br>"
            "<b>Как пользоваться:</b> наведите курсор на вопрос, зажмите правый Alt и нажмите пробел. "
            "Или нажмите левую и правую кнопки мыши вместе.<br>"
            "Выход — правый клик по кружку возле часов."
        )
        hint.setWordWrap(True)
        self.auto_delete = QCheckBox(f"Удалить программу через {cleanup.HOURS} часа или при выключении компьютера")
        self.auto_delete.setToolTip(
            "Удалятся программа, её настройки и сохранённые ключи. Отменить можно в меню кружка возле часов."
        )
        # Без этого Qt красит пустой квадрат в синий, и он похож на отмеченный.
        self.auto_delete.setStyleSheet(
            "QCheckBox::indicator:unchecked { width: 13px; height: 13px; border: 1px solid #909090; }"
        )
        self.auto_delete.setVisible(first_run and cleanup.available())
        self.hide_icon = QCheckBox("Скрыть кружок возле часов (для продвинутых пользователей)")
        self.hide_icon.setStyleSheet(self.auto_delete.styleSheet())
        self.hide_icon.setChecked(icon_hidden())
        self.hide_warning = QLabel(
            "<b>Внимание: программой будет сложно пользоваться.</b> Не будет видно, запущена ли она и сколько "
            "ждать при паузе (X) или лимите (L).<br>Меню, выход и возврат кружка: нажмите Ctrl+Alt+H, затем правой кнопкой мыши "
            "по бледной надписи там, где появляется ответ. Кружок возвращается здесь же, в «Сервис и ключ…»."
        )
        dark = self.palette().window().color().lightness() < 128
        self.hide_warning.setStyleSheet(f"color: {'#FF9E94' if dark else '#C5221F'};")
        self.hide_warning.setWordWrap(True)
        self.hide_warning.setVisible(self.hide_icon.isChecked())
        self.hide_icon.toggled.connect(self.hide_warning.setVisible)
        buttons = QDialogButtonBox()
        buttons.addButton("Сохранить", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton("Отмена", QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.form = QFormLayout()
        self.form.addRow("Сервис:", self.service)
        self.form.addRow("", self.link)
        self.form.addRow("Адрес API:", self.url)
        self.form.addRow("Ключ:", self.field)
        self.form.addRow("Модель:", self.model)
        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.addLayout(self.form)
        for widget in (self.error, hint, self.auto_delete, self.hide_icon, self.hide_warning, buttons):
            layout.addWidget(widget)
        self.service.setCurrentIndex(max(0, self.service.findData(load_api_settings().provider)))
        self.service.currentIndexChanged.connect(self._show_service)
        self._show_service()

    def _show_service(self) -> None:
        name = self.service.currentData()
        provider, saved = PROVIDERS[name], load_api_settings(provider=name)
        link = f'<a href="{provider.keys_url}">Получить ключ</a>. ' if provider.keys_url else ""
        self.link.setText(link + provider.note)
        self.form.setRowVisible(self.url, not provider.base_url)
        self.url.setText(saved.base_url)
        self.model.setText(saved.model)
        self.field.clear()  # набранный ключ одного сервиса не должен уйти в другой
        self.has_key = bool(saved.api_key)
        self.field.setPlaceholderText("Ключ сохранён, менять не обязательно" if self.has_key else "Вставьте ключ")
        self.error.clear()

    def accept(self) -> None:
        name = self.service.currentData()
        provider = PROVIDERS[name]
        key = self.field.text().strip().strip("\"'")
        model = self.model.text().strip()
        url = provider.base_url or self.url.text().strip().rstrip("/")
        # Свои серверы часто принимают любой короткий ключ.
        shortest = 20 if provider.base_url else 1
        if not (key == "" and self.has_key) and not re.fullmatch(rf"[\x21-\x7e]{{{shortest},}}", key):
            self.error.setText("Вставьте ключ целиком, без пробелов.")
            return
        if not re.fullmatch(r"https://[^\s\"'#]+|http://(localhost|127\.0\.0\.1)(:\d+)?(/[^\s\"'#]*)?", url):
            self.error.setText("Адрес должен начинаться с https://")
            return
        if not re.fullmatch(r"[\w./:@~+-]+", model):
            self.error.setText("Впишите название модели без пробелов.")
            return
        if key:
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                problem = check_key(key, url.removesuffix("/chat/completions"), name)
            finally:
                QApplication.restoreOverrideCursor()
            if problem:
                self.error.setText(problem)
                return
        try:
            if self.hide_icon.isChecked() != icon_hidden():
                hide_icon(self.hide_icon.isChecked())
        except ValueError:
            self.error.setText("В файле config.json ошибка, поэтому кружок не изменить. Исправьте или удалите этот файл.")
            return
        except OSError:
            self.error.setText(NOT_SAVED)
            return
        try:
            if key:
                save_key(key, name=provider.key_name)
            if not provider.base_url:
                save_env("API_BASE_URL", url)
            save_env(provider.model_name, model)
            save_env("API_PROVIDER", name)
            if self.auto_delete.isChecked():
                cleanup.schedule()
        except OSError:
            self.error.setText(NOT_SAVED)
            return
        super().accept()


def ask_key(first_run: bool = False) -> bool:
    return KeyDialog(first_run).exec() == QDialog.DialogCode.Accepted
