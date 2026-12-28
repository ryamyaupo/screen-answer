"""Загрузка config.json и .env."""
from __future__ import annotations

import copy
import json
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import dotenv_values

from providers import PROVIDERS

# В собранном .exe настройки лежат рядом с ним, а не во временной папке PyInstaller.
APP_DIR = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
CONFIG_PATH = APP_DIR / "config.json"
ENV_PATH = APP_DIR / ".env"
DEBUG_DIR = APP_DIR / "debug"

DEFAULTS: dict = {
    "display_mode": "both",
    "answer_mode": "digit",
    "cooldown_sec": 4,
    "hotkeys": {
        "capture_region": "Ctrl+Alt+S",
        "capture_window": "Ctrl+Alt+A",
        "capture_cursor": "RAlt+Space",
        "capture_cursor_mouse": "LMB+RMB",
        "toggle_bar": "Ctrl+Alt+H",
        "copy_answer": "Ctrl+Alt+C",
        "toggle_full": "Ctrl+Alt+E",
    },
    "capture": {
        "cursor_radius_x": 750,
        "cursor_radius_y": 500,
        "max_width": 1600,
        "format": "jpeg",
        "jpeg_quality": 85,
    },
    "llm": {
        "system_prompt_digit": (
            "Ты решаешь тестовый вопрос со скриншота. Работай по шагам. 1) Найди вопрос. Если на "
            "снимке есть розовое кольцо, это место курсора: отвечай только на вопрос, внутри или "
            "рядом с которым оно стоит, остальные вопросы игнорируй. 2) Прочитай условие целиком, "
            "обращая внимание на отрицания (НЕ, кроме, неверно) и на то, сколько ответов просят "
            "выбрать. 3) Выпиши все варианты этого вопроса построчно, как при чтении: верхняя "
            "строка слева направо, затем следующая. 4) Реши вопрос и проверь каждый вариант "
            "отдельно. Если просят один ответ, выбери ровно один; если несколько — все верные. "
            'Верни только JSON: {"question": "суть вопроса кратко", "options": ["вариант 1", '
            '"вариант 2"], "answers": [номера верных вариантов по их месту в options, начиная с '
            "1]}. Если вопроса или вариантов не видно, верни пустой список answers."
        ),
        "user_prompt_digit": "Реши вопрос и верни JSON.",
        "max_tokens_digit": 1000,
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
        "style": "default",
        "position": "bottom_right",
        "offset_x": 0,
        "offset_y": 0,
        "height": 18,
        "max_width": 520,
        "max_expanded_height": 260,
        "opacity": 0,
        "text_opacity": 0.45,
        "background_color": "#1E1E1E",
        "font_color": "#808080",
        "font_size": 11,
        "auto_hide_sec": 5,
    },
    "debug_mode": False,
}

GROQ_URL = PROVIDERS["groq"].base_url
KEY_NAMES = tuple(provider.key_name for provider in PROVIDERS.values())
API_NAMES = (
    "API_PROVIDER", "API_BASE_URL", "MODEL_NAME", "REQUEST_TIMEOUT_SEC",
    *KEY_NAMES, *(provider.model_name for provider in PROVIDERS.values()),
)
ANSWER_MODES = ("digit", "short", "detailed")
BAR_STYLES = ("default", "mini", "chameleon")


@dataclass
class ApiSettings:
    provider: str
    base_url: str
    api_key: str = field(repr=False)  # ключ не должен попасть в лог через repr
    model: str = ""
    timeout: float = 30.0


def _merge(base: dict, override: dict) -> dict:
    for key, value in override.items():
        if isinstance(base.get(key), dict) and isinstance(value, dict):
            _merge(base[key], value)
        else:
            base[key] = value
    return base


def _upgrade(user: dict) -> None:
    """Заменяет прежние значения по умолчанию, записанные в файл до версии 1.7. Свои значения не меняются."""
    bar = user.setdefault("bar", {})
    if not isinstance(bar, dict):
        raise ValueError("bar: ожидается объект")
    if "style" in bar:
        return  # файл уже новый: 10 секунд или отступ в нём выбраны намеренно
    bar["style"] = "default"
    if (bar.get("offset_x"), bar.get("offset_y")) == (12, 8):
        bar.update(offset_x=0, offset_y=0)
    if user.get("cooldown_sec") == 10:
        user["cooldown_sec"] = DEFAULTS["cooldown_sec"]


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
        _upgrade(user)
        _merge(config, user)
        for section, default in DEFAULTS.items():
            if isinstance(default, dict) and not isinstance(config[section], dict):
                raise ValueError(f"{section}: ожидается объект")
        if config["display_mode"] not in ("bar", "tray", "both"):
            raise ValueError("display_mode: bar, tray или both")
        if config["answer_mode"] not in ANSWER_MODES:
            raise ValueError("answer_mode: digit, short или detailed")
        if config["bar"]["style"] not in BAR_STYLES:
            raise ValueError("bar.style: default, mini или chameleon")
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


def icon_hidden(path: Path = CONFIG_PATH) -> bool:
    """Скрыта ли иконка возле часов. Файл не создаёт: окно ключа могут закрыть без сохранения."""
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))["display_mode"] == "bar"
    except (OSError, ValueError, KeyError, TypeError):
        return False


def _edit_config(change, path: Path) -> None:
    """Меняет часть config.json, не трогая остальное. Испорченный файл не перезаписывает: ValueError."""
    user = json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else copy.deepcopy(DEFAULTS)
    if not isinstance(user, dict):
        raise ValueError("ожидается объект JSON")
    _upgrade(user)
    change(user)
    path.write_text(json.dumps(user, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def hide_icon(hide: bool, path: Path = CONFIG_PATH) -> None:
    _edit_config(lambda user: user.update(display_mode="bar" if hide else "both"), path)


def save_settings(style: str, position: str, cooldown: float, path: Path = CONFIG_PATH) -> None:
    def change(user: dict) -> None:
        user["bar"].update(style=style, position=position)
        user["cooldown_sec"] = cooldown

    _edit_config(change, path)


def read_env(path: Path = ENV_PATH) -> dict[str, str | None]:
    return dict(dotenv_values(path, encoding="utf-8-sig")) if path.exists() else {}


def save_env(name: str, value: str, path: Path = ENV_PATH) -> None:
    """Записывает одну переменную в .env, не трогая остальные строки."""
    text = path.read_text(encoding="utf-8-sig") if path.exists() else "API_PROVIDER=groq\n"
    line = f"{name}={value}"
    text, found = re.subn(rf"(?m)^[ \t]*{name}[ \t]*=.*$", lambda _: line, text)
    if not found:
        text = text.rstrip("\n") + f"\n{line}\n"
    path.write_text(text, encoding="utf-8")


def load_api_settings(path: Path = ENV_PATH, provider: str = "") -> ApiSettings:
    """Настройки выбранного сервиса; provider позволяет прочитать настройки другого."""
    values = read_env(path)

    def get(name: str, default: str = "") -> str:
        # .env важнее системных переменных: имя API_KEY может быть занято другой программой.
        return (values.get(name) or os.environ.get(name) or default).strip()

    active = get("API_PROVIDER", "groq").lower()
    name = provider or active
    known = PROVIDERS.get(name)
    if known is None:
        return ApiSettings(name, "", "")
    try:
        timeout = max(1.0, float(get("REQUEST_TIMEOUT_SEC") or known.timeout))
    except ValueError:
        timeout = known.timeout
    # MODEL_NAME из версий до 1.2 относится только к сервису, который тогда был выбран.
    model = get(known.model_name) or (get("MODEL_NAME") if name == active else "") or known.model
    key, url = get(known.key_name), known.base_url
    if name == "gemini" and not key and name == active:
        # Прежний формат: общий API_KEY и, возможно, свой адрес. Адрес берётся только вместе с этим ключом.
        key, url = get("API_KEY"), get("API_BASE_URL", url)
    elif not url:
        url = get("API_BASE_URL")
    # У остальных сервисов адрес постоянный: чужой API_BASE_URL не должен получить их ключ.
    return ApiSettings(name, url.rstrip("/"), key, model, timeout)
