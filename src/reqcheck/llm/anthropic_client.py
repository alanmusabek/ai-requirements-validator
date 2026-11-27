"""Anthropic Claude: структурированный ответ через принудительный вызов инструмента."""

from __future__ import annotations

import json

from reqcheck.llm.base import LLMClient, LLMError, RawResponse, TransientLLMError


class AnthropicClient(LLMClient):
    provider = "anthropic"

    def __init__(self, model: str, api_key: str) -> None:
        super().__init__(model)
        try:
            import anthropic
        except ImportError as e:  # pragma: no cover
            raise LLMError("Для этого провайдера установите пакет: pip install anthropic") from e
        self._client = anthropic.Anthropic(api_key=api_key)

    def generate(self, system, user, schema, *, temperature, thinking, timeout_s) -> RawResponse:
        import anthropic

        kwargs: dict = {
            "model": self.model,
            "max_tokens": 32000,
            "system": system,
            "messages": [{"role": "user", "content": user}],
            "tools": [{
                "name": "submit_result",
                "description": "Вернуть результат строго по схеме.",
                "input_schema": schema,
            }],
            "tool_choice": {"type": "tool", "name": "submit_result"},
            "timeout": timeout_s,
        }
        if temperature is not None:
            kwargs["temperature"] = temperature
        try:
            resp = self._client.messages.create(**kwargs)
        except anthropic.RateLimitError as e:
            retry = e.response.headers.get("retry-after") if e.response is not None else None
            raise TransientLLMError(f"anthropic 429: {e}", retry_after=float(retry) if retry else None) from e
        except (anthropic.APITimeoutError, anthropic.APIConnectionError, anthropic.InternalServerError) as e:
            raise TransientLLMError(f"anthropic: {e}") from e
        except anthropic.AuthenticationError as e:
            raise LLMError("anthropic: ключ не принят. Проверьте ANTHROPIC_API_KEY в .env.") from e
        except anthropic.APIStatusError as e:
            if e.status_code == 529:
                raise TransientLLMError(f"anthropic перегружен: {e}", overloaded=True) from e
            raise LLMError(f"anthropic: {e}") from e

        if resp.stop_reason == "max_tokens":
            raise TransientLLMError("anthropic: ответ обрезан по лимиту токенов")
        block = next((b for b in resp.content if b.type == "tool_use"), None)
        if block is None:
            raise TransientLLMError("anthropic: модель не вернула структурированный ответ")
        return RawResponse(
            text=json.dumps(block.input, ensure_ascii=False),
            tokens_in=resp.usage.input_tokens,
            tokens_out=resp.usage.output_tokens,
            finish_reason=resp.stop_reason or "",
        )
