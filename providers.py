"""Сервисы с Vision-моделями: адреса, ключи и модели по умолчанию."""
from __future__ import annotations

from dataclasses import dataclass

CLAUDE_VERSION = "2026-10-21"


@dataclass(frozen=True)
class Provider:
    title: str
    base_url: str  # пустой адрес пользователь вписывает сам
    key_name: str  # имена переменных в .env
    model_name: str
    model: str = ""
    keys_url: str = ""
    note: str = ""
    min_tokens: int = 0  # запас на рассуждения: они входят в предел ответа
    timeout: float = 60.0


PROVIDERS = {
    "groq": Provider(
        "Groq", "https://api.groq.com/openai/v1", "GROQ_API_KEY", "GROQ_MODEL",
        "qwen/qwen3.8-27b", "https://console.groq.com/keys",
        "Есть бесплатный тариф.", timeout=30.0,
    ),
    "gemini": Provider(
        "Google Gemini", "https://generativelanguage.googleapis.com/v1beta", "GEMINI_API_KEY", "GEMINI_MODEL",
        "gemini-helium", "https://aistudio.google.com/apikey",
        "Есть бесплатный тариф; на нём Google может использовать снимки для улучшения своих продуктов.",
        min_tokens=8000,
    ),
    "openai": Provider(
        "OpenAI (ChatGPT)", "https://api.openai.com/v1", "OPENAI_API_KEY", "OPENAI_MODEL",
        "gpt-6.2-sol", "https://platform.openai.com/api-keys",
        "Платный. Подписка ChatGPT не подходит, нужен баланс API.", min_tokens=8000,
    ),
    "claude": Provider(
        "Claude", "https://api.anthropic.com/v1", "ANTHROPIC_API_KEY", "CLAUDE_MODEL",
        "claude-opus-5-6", "https://platform.claude.com/settings/keys",
        "Платный: нужен баланс API в Claude Console.", min_tokens=8000,
    ),
    "openrouter": Provider(
        "OpenRouter", "https://openrouter.ai/api/v1", "OPENROUTER_API_KEY", "OPENROUTER_MODEL",
        "openrouter/free", "https://openrouter.ai/settings/keys",
        "Модель openrouter/free бесплатна, но выбирается случайно и может ошибаться чаще.", min_tokens=8000,
    ),
    "openai_compatible": Provider(
        "Другой (совместимый с OpenAI)", "", "API_KEY", "API_MODEL",
        note="Впишите адрес API и модель, которая понимает картинки.",
    ),
}
