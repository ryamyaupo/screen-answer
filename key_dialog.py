"""Окно ввода ключа Groq: при первом запуске и из меню трея."""
from __future__ import annotations

import re
from pathlib import Path

import httpx
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication, QDialog, QDialogButtonBox, QLabel, QLineEdit, QVBoxLayout

from config import ENV_PATH, GROQ_URL

KEYS_URL = "https://console.groq.com/keys"


def save_key(key: str, path: Path = ENV_PATH) -> None:
    """Записывает ключ в .env, не трогая остальные строки."""
    text = path.read_text(encoding="utf-8-sig") if path.exists() else "API_PROVIDER=groq\n"
    line = f"GROQ_API_KEY={key}"
    text, found = re.subn(r"(?m)^[ \t]*GROQ_API_KEY[ \t]*=.*$", lambda _: line, text)
    if not found:
        text = text.rstrip("\n") + f"\n{line}\n"
    path.write_text(text, encoding="utf-8")


def check_key(key: str, url: str = GROQ_URL) -> str:
    """Пустая строка, если ключ принят или проверить не удалось; иначе текст ошибки."""
    try:
        response = httpx.get(f"{url}/models", headers={"Authorization": f"Bearer {key}"}, timeout=8)
    except httpx.HTTPError:
        return ""  # нет сети — это не повод отвергать ключ
    return "Groq не принял этот ключ. Скопируйте его ещё раз." if response.status_code == 401 else ""


class KeyDialog(QDialog):
    def __init__(self):
        super().__init__(None, Qt.WindowType.WindowStaysOnTopHint)
        self.setWindowTitle("Screen Answer — ключ Groq")
        self.setMinimumWidth(440)
        intro = QLabel(
            f'1. Создайте бесплатный ключ: <a href="{KEYS_URL}">console.groq.com/keys</a><br>'
            "2. Вставьте его сюда:"
        )
        intro.setOpenExternalLinks(True)
        self.field = QLineEdit()
        self.field.setEchoMode(QLineEdit.EchoMode.Password)
        self.field.setPlaceholderText("gsk_...")
        self.error = QLabel()
        self.error.setStyleSheet("color: #D93025;")
        self.error.setWordWrap(True)
        self.field.textEdited.connect(lambda: self.error.clear())
        hint = QLabel(
            "Ключ хранится только на этом компьютере, в файле .env рядом с программой.<br><br>"
            "<b>Как пользоваться:</b> наведите курсор на вопрос и нажмите Ctrl+Alt+D.<br>"
            "Выход — правый клик по кружку возле часов."
        )
        hint.setWordWrap(True)
        buttons = QDialogButtonBox()
        buttons.addButton("Сохранить", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton("Отмена", QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        for widget in (intro, self.field, self.error, hint, buttons):
            layout.addWidget(widget)

    def accept(self) -> None:
        key = self.field.text().strip().strip("\"'")
        if not re.fullmatch(r"[\x21-\x7e]{20,}", key):
            self.error.setText("Вставьте ключ целиком, без пробелов. Обычно он начинается с gsk_.")
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            problem = check_key(key)
        finally:
            QApplication.restoreOverrideCursor()
        if problem:
            self.error.setText(problem)
            return
        try:
            save_key(key)
        except OSError:
            self.error.setText(
                "Не удалось сохранить ключ рядом с программой. Перенесите её, например, в папку «Документы»."
            )
            return
        super().accept()


def ask_key() -> bool:
    return KeyDialog().exec() == QDialog.DialogCode.Accepted
