"""Автоудаление программы по желанию пользователя: только .exe и файлы, которые он сам создал."""
from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from PyQt6.QtCore import QStandardPaths

from config import API_NAMES, APP_DIR, KEY_NAMES, CONFIG_PATH, DEBUG_DIR, ENV_PATH, read_env, save_env

HOURS = 3
NAME = "SELF_DELETE_AT"
# Запущенный .exe удалить нельзя, поэтому cmd ждёт выхода программы. Пути идут через переменные
# окружения: так в них безопасны любые символы.
ERASE_COMMAND = (
    '/d /v:off /c for /l %i in (1,1,60) do @(del /f /q /a "%SA_EXE%" 2>nul & '
    'if not exist "%SA_EXE%" (rd "%SA_DIR%" 2>nul & exit) else ping -n 2 127.0.0.1 >nul)'
)


def available() -> bool:
    """При запуске из исходного кода удалять нечего: это папка проекта."""
    return bool(getattr(sys, "frozen", False))


def schedule() -> None:
    save_env(NAME, str(int(time.time() + HOURS * 3600)))


def cancel() -> None:
    save_env(NAME, "")


def deadline() -> float | None:
    """Время удаления или None, если оно не заказано."""
    if not available():
        return None
    try:
        return float(read_env().get(NAME) or "") or None
    except ValueError:
        return None


def _erase_env() -> None:
    # Чужие строки в .env остаются: файл мог принадлежать не только программе.
    if set(read_env()) <= {*API_NAMES, NAME}:
        ENV_PATH.unlink(missing_ok=True)
    else:
        for name in read_env().keys() & set(KEY_NAMES):
            save_env(name, "")
        cancel()


def _erase_config() -> None:
    data = json.loads(CONFIG_PATH.read_text(encoding="utf-8-sig"))
    if isinstance(data, dict) and {"hotkeys", "answer_mode"} <= data.keys():
        CONFIG_PATH.unlink()


def _erase_debug() -> None:
    logging.shutdown()
    for path in DEBUG_DIR.iterdir():
        if path.name == "debug.log" or re.fullmatch(r"\d{8}-\d{6}\.(png|jpg)", path.name):
            path.unlink()
    DEBUG_DIR.rmdir()


def _own_folder() -> bool:
    """Рабочий стол, «Загрузки» и подобные папки не удаляются, даже если они пусты."""
    places = QStandardPaths.StandardLocation
    known = {Path.home()}
    for place in (places.DesktopLocation, places.DownloadLocation, places.DocumentsLocation):
        known.update(Path(item) for item in QStandardPaths.standardLocations(place))
    return APP_DIR not in {path.resolve() for path in known} and APP_DIR.parent != APP_DIR


def erase() -> None:
    if not available():
        return
    for step in (_erase_env, _erase_config, _erase_debug):
        try:
            step()
        except (OSError, ValueError):
            pass  # файла нет или он занят: остальное всё равно удаляется
    system = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
    env = dict(os.environ, SA_EXE=sys.executable, SA_DIR=str(APP_DIR) if _own_folder() else "")
    subprocess.Popen(
        f'"{system / "cmd.exe"}" {ERASE_COMMAND}',
        cwd=system,
        env=env,
        creationflags=subprocess.CREATE_NO_WINDOW,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
