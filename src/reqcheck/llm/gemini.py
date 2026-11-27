"""Google Gemini (google-genai)."""

from __future__ import annotations

import re
from typing import Any

from reqcheck.llm.base import (
    LLMClient,
    LLMError,
    QuotaExhaustedError,
    RawResponse,
    TransientLLMError,
)


class GeminiClient(LLMClient):
    provider = "gemini"

    def __init__(self, model: str, api_key: str) -> None:
        super().__init__(model)
        from google import genai

        self._client = genai.Client(api_key=api_key)

    def _thinking(self, level: str):
        from google.genai import types

        if not level or level == "off":
            return None
        if self.model.startswith("gemini-2"):
            # модели 2.x управляются бюджетом токенов; -1 — динамический бюджет
            return types.ThinkingConfig(thinking_budget=-1)
        return types.ThinkingConfig(thinking_level=level)

    def generate(self, system, user, schema, *, temperature, thinking, timeout_s) -> RawResponse:
        from google.genai import errors, types

        config = types.GenerateContentConfig(
            system_instruction=system,
            response_mime_type="application/json",
            response_json_schema=schema,
            thinking_config=self._thinking(thinking),
            max_output_tokens=65536,
            http_options=types.HttpOptions(timeout=timeout_s * 1000),
        )
        if temperature is not None:
            config.temperature = temperature
        try:
            resp = self._client.models.generate_content(model=self.model, contents=user, config=config)
        except errors.ClientError as e:  # 4xx
            raise _map_client_error(e) from e
        except errors.ServerError as e:  # 5xx
            raise TransientLLMError(f"Gemini {e.code}: {e.message}", overloaded=e.code in (503, 504)) from e
        except Exception as e:  # сетевые ошибки и таймауты
            if _is_network(e):
                raise TransientLLMError(f"Gemini: сетевая ошибка: {e}") from e
            raise

        finish = ""
        if resp.candidates:
            fr = resp.candidates[0].finish_reason
            finish = getattr(fr, "name", str(fr or ""))
        text = resp.text or ""
        if not text:
            feedback = getattr(resp, "prompt_feedback", None)
            raise TransientLLMError(f"Gemini вернул пустой ответ (finish={finish}, feedback={feedback})")
        if finish == "MAX_TOKENS":
            raise TransientLLMError("Gemini: ответ обрезан по лимиту токенов")
        usage = resp.usage_metadata
        tokens_in = (usage.prompt_token_count or 0) if usage else 0
        tokens_out = ((usage.candidates_token_count or 0) + (usage.thoughts_token_count or 0)) if usage else 0
        return RawResponse(text=text, tokens_in=tokens_in, tokens_out=tokens_out, finish_reason=finish)


def _is_network(e: Exception) -> bool:
    name = type(e).__name__.lower()
    return any(s in name for s in ("timeout", "connect", "network", "remoteprotocol", "readerror"))


def _retry_delay(details: Any) -> float | None:
    """Достаёт рекомендованную паузу из деталей ошибки 429 (поле retryDelay, например «17s»)."""
    text = str(details)
    m = re.search(r"retryDelay['\"]?\s*[:=]\s*['\"]?(\d+(?:\.\d+)?)s", text)
    return float(m.group(1)) if m else None


def _map_client_error(e) -> Exception:
    code = getattr(e, "code", None)
    msg = getattr(e, "message", "") or str(e)
    details = getattr(e, "details", "")
    if code == 429:
        text = f"{msg} {details}"
        if re.search(r"PerDay|per day|daily", text, re.IGNORECASE):
            return QuotaExhaustedError(
                "Исчерпана дневная квота Gemini для этой модели. Подождите сброса квоты "
                "(полночь по тихоокеанскому времени) или укажите другую модель в GEMINI_MODEL."
            )
        return TransientLLMError(f"Gemini 429: превышен лимит запросов: {msg}", retry_after=_retry_delay(details))
    if code in (401, 403):
        return LLMError(f"Gemini {code}: ключ не принят ({msg}). Проверьте GEMINI_API_KEY в .env.")
    if code == 404:
        return LLMError(f"Gemini 404: модель «{msg}» не найдена. Проверьте GEMINI_MODEL.")
    if code == 408:
        return TransientLLMError(f"Gemini 408: {msg}")
    return LLMError(f"Gemini {code}: {msg}")
