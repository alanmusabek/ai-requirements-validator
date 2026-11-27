"""OpenAI и любые OpenAI-совместимые API (OpenRouter, vLLM, Ollama)."""

from __future__ import annotations

from reqcheck.llm.base import LLMClient, LLMError, RawResponse, TransientLLMError


class OpenAICompatClient(LLMClient):
    provider = "openai"

    def __init__(self, model: str, api_key: str, base_url: str = "", provider: str = "openai") -> None:
        super().__init__(model)
        try:
            from openai import OpenAI
        except ImportError as e:  # pragma: no cover
            raise LLMError("Для этого провайдера установите пакет: pip install openai") from e
        self.provider = provider
        if provider == "ollama":
            base_url = base_url.rstrip("/") + "/v1"
            api_key = api_key or "ollama"
        self._client = OpenAI(api_key=api_key, base_url=base_url or None)

    def generate(self, system, user, schema, *, temperature, thinking, timeout_s) -> RawResponse:
        import openai

        kwargs: dict = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "response", "schema": schema, "strict": False},
            },
            "timeout": timeout_s,
        }
        if temperature is not None:
            kwargs["temperature"] = temperature
        if self.provider == "openai" and thinking and thinking != "off" \
                and self.model.startswith(("o", "gpt-5")):
            kwargs["reasoning_effort"] = thinking
        try:
            resp = self._client.chat.completions.create(**kwargs)
        except openai.RateLimitError as e:
            raise TransientLLMError(f"{self.provider} 429: {e}") from e
        except openai.InternalServerError as e:
            raise TransientLLMError(f"{self.provider}: {e}", overloaded=e.status_code in (503, 504, 529)) from e
        except (openai.APITimeoutError, openai.APIConnectionError) as e:
            raise TransientLLMError(f"{self.provider}: {e}") from e
        except openai.BadRequestError as e:
            # часть совместимых серверов не поддерживает json_schema — пробуем json_object
            if "response_format" in str(e) or "json_schema" in str(e):
                kwargs["response_format"] = {"type": "json_object"}
                kwargs["messages"][0]["content"] += "\n\nВерни только JSON строго по схеме."
                resp = self._client.chat.completions.create(**kwargs)
            else:
                raise LLMError(f"{self.provider}: {e}") from e
        except openai.AuthenticationError as e:
            raise LLMError(f"{self.provider}: ключ не принят. Проверьте .env.") from e

        choice = resp.choices[0]
        text = choice.message.content or ""
        if choice.finish_reason == "length":
            raise TransientLLMError(f"{self.provider}: ответ обрезан по лимиту токенов")
        usage = resp.usage
        return RawResponse(
            text=text,
            tokens_in=getattr(usage, "prompt_tokens", 0) or 0,
            tokens_out=getattr(usage, "completion_tokens", 0) or 0,
            finish_reason=choice.finish_reason or "",
        )
