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
            raise RuntimeError("FakeClient: не задан обработчик ответов")
        out = self.handler(self.current_label, system, user, schema)
        text = out if isinstance(out, str) else json.dumps(out, ensure_ascii=False)
        return RawResponse(text=text, tokens_in=len(system + user) // 4, tokens_out=len(text) // 4)
