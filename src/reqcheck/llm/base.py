"""Общий интерфейс провайдеров LLM."""

from __future__ import annotations

import copy
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any


@dataclass
class RawResponse:
    text: str  # JSON-текст ответа
    tokens_in: int = 0
    tokens_out: int = 0
    finish_reason: str = ""


class LLMError(RuntimeError):
    """Неустранимая ошибка (неверный ключ, модель не найдена и т. п.)."""


class TransientLLMError(LLMError):
    """Временная ошибка: имеет смысл повторить запрос."""

    def __init__(self, message: str, retry_after: float | None = None, overloaded: bool = False) -> None:
        super().__init__(message)
        self.retry_after = retry_after
        self.overloaded = overloaded  # модель перегружена у провайдера — повод перейти на резервную


class QuotaExhaustedError(LLMError):
    """Исчерпана дневная квота — повтор в ближайшее время не поможет."""


class LLMClient(ABC):
    provider: str = ""

    def __init__(self, model: str) -> None:
        self.model = model

    @abstractmethod
    def generate(
        self,
        system: str,
        user: str,
        schema: dict[str, Any],
        *,
        temperature: float | None,
        thinking: str,
        timeout_s: int,
    ) -> RawResponse:
        """Один запрос к модели с требованием вернуть JSON по схеме."""


def inline_refs(schema: dict[str, Any]) -> dict[str, Any]:
    """Подставляет $defs вместо $ref — не все провайдеры понимают ссылки в схемах."""
    schema = copy.deepcopy(schema)
    defs = schema.pop("$defs", {})

    def resolve(node: Any, depth: int = 0) -> Any:
        if depth > 30:
            return node
        if isinstance(node, dict):
            if "$ref" in node:
                name = node["$ref"].rsplit("/", 1)[-1]
                target = copy.deepcopy(defs.get(name, {}))
                extra = {k: v for k, v in node.items() if k != "$ref"}
                target.update(extra)
                return resolve(target, depth + 1)
            return {k: resolve(v, depth + 1) for k, v in node.items()}
        if isinstance(node, list):
            return [resolve(v, depth + 1) for v in node]
        return node

    return resolve(schema)


def strip_json_fences(text: str) -> str:
    t = text.strip()
    if t.startswith("```"):
        t = t.split("\n", 1)[1] if "\n" in t else ""
        if t.rstrip().endswith("```"):
            t = t.rstrip()[:-3]
    return t.strip()
