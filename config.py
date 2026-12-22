"""Загрузка config.json и .env."""
from __future__ import annotations

import copy
import json
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import dotenv_values

# В собранном .exe настройки лежат рядом с ним, а не во временной папке PyInstaller.
APP_DIR = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
CONFIG_PATH = APP_DIR / "config.json"
ENV_PATH = APP_DIR / ".env"
DEBUG_DIR = APP_DIR / "debug"

DEFAULTS: dict = {
    "display_mode": "both",
    "answer_mode": "digit",
    "cooldown_sec": 10,
    "hotkeys": {
        "capture_region": "Ctrl+Alt+S",
        "capture_window": "Ctrl+Alt+A",
        "capture_cursor": "Ctrl+Alt+D",
        "toggle_bar": "Ctrl+Alt+H",
        "copy_answer": "Ctrl+Alt+C",
        "toggle_full": "Ctrl+Alt+E",
    },
    "capture": {
        "cursor_radius_x": 500,
        "cursor_radius_y": 450,
        "max_width": 1280,
        "format": "jpeg",
        "jpeg_quality": 80,
    },
    "llm": {
        "system_prompt_digit": (
            "Реши вопрос на скриншоте и верни номера ВСЕХ правильных вариантов ответа. Если "
            "варианты пронумерованы, используй их номера; иначе (буквы, кружки, флажки, карточки) "
            "считай варианты с 1 построчно, как при чтении: верхняя строка слева направо, затем "
            "следующая строка. В сетке 2×2 вверху варианты 1 и 2, внизу 3 и 4. Вариантов может "
            "быть больше четырёх. Если правильный вариант один, верни одно число; если несколько — "
            "числа через запятую, например: 1, 3. Если вариантов нет или определить не удалось, "
            "верни 0. Только числа, без пояснений."
        ),
        "user_prompt_digit": "Верни только номера правильных вариантов.",
        "max_tokens_digit": 2500,
        "reasoning_effort": "low",
        "system_prompt": (
            "Определи вопрос на скриншоте. Ответь максимально кратко и точно, на языке вопроса, "
            "без вступлений, пояснений и markdown-оформления. Для тестов с вариантами выведи только "
            "правильную букву/число и короткий текст варианта (до 60 символов). Для открытого "
            "вопроса — суть ответа в одно короткое предложение."
        ),
        "system_prompt_detailed": (
            "Определи вопрос на скриншоте и ответь на языке вопроса, без markdown-оформления. "
            "Первая строка — только краткий ответ (до 60 символов). Затем пустая строка и "
            "понятное пояснение в 2–5 предложениях."
        ),
        "user_prompt": "Ответь на вопрос на этом изображении.",
        "temperature": 0,
        "max_tokens": 2000,
        "max_tokens_param": "max_tokens",
        "extra_body": {},
    },
    "bar": {
        "position": "bottom_right",
        "offset_x": 12,
        "offset_y": 8,
        "height": 30,
        "max_width": 520,
        "max_expanded_height": 260,
        "opacity": 0.85,
        "background_color": "#1E1E1E",
        "font_color": "#F2F2F2",
        "font_size": 13,
        "auto_hide_sec": 5,
    },
    "debug_mode": False,
}

GROQ_URL = "https://api.groq.com/openai/v1"
GROQ_MODEL = "qwen/qwen3.8-27b"
ANSWER_MODES = ("digit", "short", "detailed")

DEFAULT_URLS = {
    "openai_compatible": "https://api.openai.com/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta",
}


@dataclass
class ApiSettings:
    provider: str
    base_url: str
    api_key: str = field(repr=False)  # ключ не должен попасть в лог через repr
    model: str = ""
    timeout: float = 15.0


def _merge(base: dict, override: dict) -> dict:
    for key, value in override.items():
        if isinstance(base.get(key), dict) and isinstance(value, dict):
            _merge(base[key], value)
        else:
            base[key] = value
    return base


def load_config(path: Path = CONFIG_PATH) -> tuple[dict, str | None]:
    """Возвращает (настройки, ошибка). При ошибке в файле берутся значения по умолчанию."""
    config = copy.deepcopy(DEFAULTS)
    try:
        if not path.exists():
            path.write_text(json.dumps(DEFAULTS, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            return config, None
        # utf-8-sig: Блокнот может сохранить файл с BOM.
        user = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(user, dict):
            raise ValueError("ожидается объект JSON")
        _merge(config, user)
        for section, default in DEFAULTS.items():
            if isinstance(default, dict) and not isinstance(config[section], dict):
                raise ValueError(f"{section}: ожидается объект")
        if config["display_mode"] not in ("bar", "tray", "both"):
            raise ValueError("display_mode: bar, tray или both")
        if config["answer_mode"] not in ANSWER_MODES:
            raise ValueError("answer_mode: digit, short или detailed")
        cooldown = config["cooldown_sec"]
        if isinstance(cooldown, bool) or not isinstance(cooldown, (int, float)) or cooldown < 0:
            raise ValueError("cooldown_sec: ожидается число не меньше 0")
        for section in ("bar", "capture"):
            for key, default in DEFAULTS[section].items():
                value = config[section][key]
                if isinstance(default, (int, float)) and (
                    isinstance(value, bool) or not isinstance(value, (int, float))
                ):
                    raise ValueError(f"{section}.{key}: ожидается число")
        return config, None
    except (OSError, ValueError) as exc:
        return copy.deepcopy(DEFAULTS), f"Err: config.json ({exc})"


def load_api_settings(path: Path = ENV_PATH) -> ApiSettings:
    values = dotenv_values(path, encoding="utf-8-sig") if path.exists() else {}

    def get(name: str, default: str = "") -> str:
        # .env важнее системных переменных: имя API_KEY может быть занято другой программой.
        return (values.get(name) or os.environ.get(name) or default).strip()

    provider = get("API_PROVIDER", "groq").lower()
    try:
        timeout = max(1.0, float(get("REQUEST_TIMEOUT_SEC", "15")))
    except ValueError:
        timeout = 15.0
    if provider == "groq":
        # Адрес постоянный: чужой API_BASE_URL не должен получить ключ Groq.
        return ApiSettings(provider, GROQ_URL, get("GROQ_API_KEY"), get("MODEL_NAME", GROQ_MODEL), timeout)
    return ApiSettings(
        provider=provider,
        base_url=get("API_BASE_URL", DEFAULT_URLS.get(provider, "")).rstrip("/"),
        api_key=get("API_KEY"),
        model=get("MODEL_NAME"),
        timeout=timeout,
    )
