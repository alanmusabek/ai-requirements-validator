"""Фейковая модель для тестов: отвечает без сети через функцию-обработчик."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from reqcheck.llm.base import LLMClient, RawResponse

# handler(label, system, user, schema) -> dict | str
Handler = Callable[[str, str, str, dict[str, Any]], Any]


class FakeClient(LLMClient):
    provider = "fake"

    def __init__(self, handler: Handler | None = None, model: str = "fake-model") -> None:
        super().__init__(model)
        self.handler = handler
        self.calls: list[dict[str, Any]] = []
        self.current_label = ""

    def generate(self, system, user, schema, *, temperature, thinking, timeout_s) -> RawResponse:
        self.calls.append({"label": self.current_label, "system": system, "user": user})
        if self.handler is None:
            out = empty_from_schema(schema)  # «пустой» допустимый ответ — для дымовых прогонов без сети
        else:
            out = self.handler(self.current_label, system, user, schema)
        text = out if isinstance(out, str) else json.dumps(out, ensure_ascii=False)
        return RawResponse(text=text, tokens_in=len(system + user) // 4, tokens_out=len(text) // 4)


def empty_from_schema(schema: dict[str, Any]) -> Any:
    """Минимальное значение, проходящее JSON-схему (схема уже без $ref)."""
    if "enum" in schema:
        return schema["enum"][0]
    if "anyOf" in schema:
        options = schema["anyOf"]
        null = next((o for o in options if o.get("type") == "null"), None)
        return None if null is not None else empty_from_schema(options[0])
    t = schema.get("type")
    if t == "object":
        props = schema.get("properties", {})
        return {k: empty_from_schema(props[k]) for k in schema.get("required", []) if k in props}
    if t == "array":
        return []
    if t == "string":
        return ""
    if t in ("integer", "number"):
        return 0
    if t == "boolean":
        return False
    return None
