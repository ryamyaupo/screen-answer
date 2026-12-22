"""Запрос к Vision-модели: Groq, другой OpenAI-совместимый API или Gemini."""
from __future__ import annotations

import asyncio
import base64
import json
import math
import re
from dataclasses import dataclass

import httpx

from config import ApiSettings


class LLMError(Exception):
    """str(exc) — короткий статус для бара, detail — подробности для полного вида."""

    def __init__(self, status: str, detail: str = "", retry_after: float = 0, temporary: bool = False, truncated: bool = False,
                 bad_json: bool = False):
        super().__init__(status)
        self.detail = detail
        self.retry_after = retry_after
        self.temporary = temporary  # есть смысл повторить тот же запрос
        self.truncated = truncated  # модель упёрлась в предел токенов
        self.bad_json = bad_json  # модель сбилась с формата, повторять нужно без строгого JSON


@dataclass
class Answer:
    short: str
    full: str
    raw: str = ""  # исходный ответ модели, только для debug_mode


def parse_retry_after(value: str | None) -> float:
    try:
        seconds = float(value or "")
    except ValueError:
        return 0
    return seconds if math.isfinite(seconds) and seconds > 0 else 0


MAX_OPTION = 20
# Первый список чисел в ответе: "1, 3", "2 и 4", "6". Числа из пояснения после него не берутся.
OPTIONS = re.compile(r"(?<!\d)\d{1,2}(?!\d)(?:(?:\s*[,;]\s*|\s+(?:и|and)\s+|\s+)\d{1,2}(?!\d))*")


def parse_options(text: str) -> str:
    """Номера верных вариантов через запятую или "0", если их нет."""
    match = OPTIONS.search(text)
    numbers = {int(n) for n in re.findall(r"\d+", match.group())} if match else set()
    return ", ".join(str(n) for n in sorted(numbers) if 1 <= n <= MAX_OPTION) or "0"


ANSWERS = re.compile(r'"answers"\s*:\s*(\[[\d\s,"]*\])')


def parse_choice(text: str) -> str:
    """Номера из JSON-ответа. Номер, которого нет среди выписанных вариантов, отбрасывается."""
    start, end = text.find("{"), text.rfind("}")
    try:
        data = json.loads(text[start : end + 1]) if start >= 0 else None
    except ValueError:
        data = None
    if data is None and (match := ANSWERS.search(text)):
        # JSON испорчен кавычкой или формулой в тексте варианта, но сами номера целы.
        data = {"answers": match.group(1)}
    if not isinstance(data, dict) or "answers" not in data:
        return parse_options(text) if start < 0 else "0"
    answers, options = data["answers"], data.get("options")
    limit = len(options) if isinstance(options, list) and options else MAX_OPTION
    numbers = {int(n) for n in re.findall(r"\d+", json.dumps(answers))}
    return ", ".join(str(n) for n in sorted(numbers) if 1 <= n <= min(limit, MAX_OPTION)) or "0"


def make_answer(text: str, mode: str) -> Answer:
    # Некоторые локальные модели присылают рассуждения прямо в тексте ответа.
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()
    if mode == "digit":
        options = parse_choice(text)
        return Answer(short=options, full=options, raw=text)
    if not text:
        raise LLMError("Err: empty answer")
    source = text.splitlines()[0] if mode == "detailed" else text
    return Answer(short=" ".join(source.split()), full=text)


class LLMClient:
    def __init__(self, api: ApiSettings, options: dict):
        self._api = api
        self._options = options
        self._http: httpx.AsyncClient | None = None
        self.limits = ""  # остаток лимитов из последнего ответа
        self.usage = ""  # расход токенов последнего ответа, для лога

    def set_api(self, api: ApiSettings) -> None:
        self._api = api

    def check(self) -> None:
        """Проверка настроек до снимка экрана: без ключа снимать нечего."""
        api = self._api
        if api.provider not in ("groq", "openai_compatible", "gemini"):
            raise LLMError("Err: API_PROVIDER", "Допустимо: groq, openai_compatible или gemini.")
        if not api.api_key:
            name = "GROQ_API_KEY" if api.provider == "groq" else "API_KEY"
            raise LLMError(f"Err: no {name}", f"Заполните {name} в файле .env и перезапустите программу. Ключ Groq можно вписать через меню трея.")
        if not api.model:
            raise LLMError("Err: no MODEL_NAME", "Заполните MODEL_NAME в файле .env и перезапустите программу.")

    async def ask(self, image: bytes, mime: str, mode: str, effort: str | None = None, strict_json: bool = True) -> Answer:
        """effort заменяет llm.reasoning_effort для одного запроса (только Groq)."""
        self.check()
        api = self._api
        encoded = base64.b64encode(image).decode("ascii")
        build = self._gemini if api.provider == "gemini" else self._openai
        url, headers, body = build(mode, encoded, mime)
        if not strict_json:
            body.pop("response_format", None)
        if effort and api.provider == "groq":
            body["reasoning_effort"] = effort
            if effort == "none":
                body.pop("reasoning_format", None)
        try:
            if self._http is None:
                # Общий предел задаёт asyncio.timeout: таймауты httpx действуют на каждый этап отдельно.
                self._http = httpx.AsyncClient(timeout=None)
            async with asyncio.timeout(api.timeout):
                response = await self._http.post(url, headers=headers, json=body)
        except (TimeoutError, httpx.TimeoutException) as exc:
            raise LLMError("Err: timeout", f"Нет ответа за {api.timeout:g} с.") from exc
        except (httpx.InvalidURL, httpx.UnsupportedProtocol) as exc:
            raise LLMError("Err: API_BASE_URL", "Проверьте адрес API в .env.") from exc
        except httpx.HTTPError as exc:
            raise LLMError("Err: network", type(exc).__name__, temporary=True) from exc
        except UnicodeEncodeError as exc:
            raise LLMError("Err: API_KEY", "В ключе есть недопустимые символы.") from exc

        self.limits = self._read_limits(response.headers)
        bad_json = response.status_code == 400 and "json_validate_failed" in response.text
        if bad_json and mode == "digit" and ANSWERS.search(draft := self._failed_generation(response)):
            return make_answer(draft, mode)
        if response.status_code != 200:
            retry_after = (
                parse_retry_after(response.headers.get("retry-after")) if response.status_code == 429 else 0
            )
            raise LLMError(
                f"Err: {response.status_code}",
                self._error_detail(response),
                retry_after,
                temporary=response.status_code >= 500,
                bad_json=bad_json,
                truncated="max completion tokens reached" in response.text,
            )
        try:
            data = response.json()
            self.usage = str(data.get("usage") or "")
            text, limited = (
                self._parse_gemini(data) if api.provider == "gemini" else self._parse_openai(data)
            )
        except (ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
            raise LLMError("Err: bad response", "Ответ сервера не похож на формат выбранного API.") from exc
        # Оборванный список номеров или JSON хуже ошибки: он выглядит как готовый ответ.
        if limited and (mode == "digit" or not text.strip()):
            raise LLMError("Err: token limit", "Модели не хватило предела токенов ответа.", truncated=True)
        return make_answer(text, mode)

    async def close(self) -> None:
        if self._http is not None:
            await self._http.aclose()
            self._http = None

    @staticmethod
    def _read_limits(headers: httpx.Headers) -> str:
        # У Groq запросы считаются за день, токены — за минуту.
        requests = headers.get("x-ratelimit-remaining-requests", "")[:12]
        tokens = headers.get("x-ratelimit-remaining-tokens", "")[:12]
        parts = [f"запросов {requests}"] if requests else []
        if tokens:
            parts.append(f"токенов {tokens}")
        return "Осталось: " + ", ".join(parts) if parts else ""

    def _prompts(self, mode: str) -> tuple[str, str, int]:
        options = self._options
        if mode == "digit":
            return options["system_prompt_digit"], options["user_prompt_digit"], options["max_tokens_digit"]
        system = options["system_prompt_detailed" if mode == "detailed" else "system_prompt"]
        return system, options["user_prompt"], options["max_tokens"]

    def _openai(self, mode: str, encoded: str, mime: str) -> tuple[str, dict, dict]:
        system, user, max_tokens = self._prompts(mode)
        groq = self._api.provider == "groq"
        url = self._api.base_url
        if not url.endswith("/chat/completions"):
            url += "/chat/completions"
        body = {
            "model": self._api.model,
            "messages": [
                {"role": "system", "content": system},
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": user},
                        {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{encoded}"}},
                    ],
                },
            ],
        }
        if self._options["temperature"] is not None:
            body["temperature"] = self._options["temperature"]
        if max_tokens:
            body["max_completion_tokens" if groq else self._options["max_tokens_param"]] = max_tokens
        if groq and mode == "digit":
            body["response_format"] = {"type": "json_object"}
        if groq:
            # chat_template_kwargs Groq отклоняет с ошибкой 400, рассуждения задаёт только этот параметр.
            effort = self._options["reasoning_effort"] or "none"
            body["reasoning_effort"] = effort
            if effort != "none":
                body["reasoning_format"] = "hidden"  # в ответ приходит только итог
        body.update(self._options["extra_body"])
        return url, {"Authorization": f"Bearer {self._api.api_key}"}, body

    def _gemini(self, mode: str, encoded: str, mime: str) -> tuple[str, dict, dict]:
        system, user, max_tokens = self._prompts(mode)
        model = self._api.model.removeprefix("models/")
        generation = {}
        if self._options["temperature"] is not None:
            generation["temperature"] = self._options["temperature"]
        if max_tokens:
            generation["maxOutputTokens"] = max_tokens
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [
                {
                    "role": "user",
                    "parts": [
                        {"inlineData": {"mimeType": mime, "data": encoded}},
                        {"text": user},
                    ],
                }
            ],
            "generationConfig": generation,
        }
        body.update(self._options["extra_body"])
        # Ключ идёт в заголовке: из адреса он мог бы попасть в логи прокси.
        return (
            f"{self._api.base_url}/models/{model}:generateContent",
            {"x-goog-api-key": self._api.api_key},
            body,
        )

    @staticmethod
    def _parse_openai(data: dict) -> tuple[str, bool]:
        choice = data["choices"][0]
        content = choice["message"].get("content") or ""
        if isinstance(content, list):
            content = "".join(part.get("text", "") for part in content)
        return content, choice.get("finish_reason") == "length"

    @staticmethod
    def _parse_gemini(data: dict) -> tuple[str, bool]:
        if not data.get("candidates"):
            reason = data.get("promptFeedback", {}).get("blockReason", "нет вариантов ответа")
            raise LLMError("Err: blocked", str(reason))
        candidate = data["candidates"][0]
        parts = candidate.get("content", {}).get("parts", [])
        text = "".join(part.get("text", "") for part in parts if not part.get("thought"))
        return text, candidate.get("finishReason") == "MAX_TOKENS"

    @staticmethod
    def _failed_generation(response: httpx.Response) -> str:
        """Текст, который модель успела написать до ошибки json_validate_failed."""
        try:
            return str(response.json()["error"].get("failed_generation") or "")
        except (ValueError, KeyError, TypeError, AttributeError):
            return ""

    def _error_detail(self, response: httpx.Response) -> str:
        try:
            data = response.json()
            data = data[0] if isinstance(data, list) else data
            error = data.get("error", data)
            message = error.get("message", "") if isinstance(error, dict) else error
        except (ValueError, IndexError, AttributeError):
            message = ""
        return str(message).replace(self._api.api_key, "***")[:500]
