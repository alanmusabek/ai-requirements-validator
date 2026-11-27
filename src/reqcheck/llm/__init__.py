"""Слой работы с LLM."""

from __future__ import annotations

from reqcheck.config import Settings
from reqcheck.llm.base import LLMClient, LLMError, QuotaExhaustedError, TransientLLMError
from reqcheck.llm.runner import LLMRunner, LLMStats

__all__ = [
    "LLMClient", "LLMError", "LLMRunner", "LLMStats", "QuotaExhaustedError", "TransientLLMError",
    "make_client",
]


def make_client(settings: Settings) -> LLMClient:
    p = settings.provider
    if p == "gemini":
        from reqcheck.llm.gemini import GeminiClient

        return GeminiClient(settings.model, settings.api_key)
    if p in ("openai", "ollama"):
        from reqcheck.llm.openai_compat import OpenAICompatClient

        return OpenAICompatClient(settings.model, settings.api_key, settings.base_url, provider=p)
    if p == "anthropic":
        from reqcheck.llm.anthropic_client import AnthropicClient

        return AnthropicClient(settings.model, settings.api_key)
    if p == "fake":
        from reqcheck.llm.fake import FakeClient

        return FakeClient(model=settings.model)
    raise LLMError(f"Неизвестный провайдер: {p}")
