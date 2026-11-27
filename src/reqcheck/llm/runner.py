"""Обёртка над провайдером: кэш, ограничение частоты, повторы, проверка схемы, журнал вызовов."""

from __future__ import annotations

import hashlib
import json
import random
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from reqcheck.config import Settings
from reqcheck.llm.base import (
    LLMClient,
    LLMError,
    QuotaExhaustedError,
    TransientLLMError,
    inline_refs,
    strip_json_fences,
)

T = TypeVar("T", bound=BaseModel)


class CacheMissError(LLMError):
    """Режим «только кэш»: ответа нет в кэше, запрос к модели запрещён."""

CACHE_VERSION = "1"


@dataclass
class LLMStats:
    calls: int = 0  # реальные запросы к провайдеру (включая повторы)
    cache_hits: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    retries: int = 0
    validation_retries: int = 0
    models_used: dict[str, int] = field(default_factory=dict)  # сколько ответов дала каждая модель
    fallbacks: list[str] = field(default_factory=list)  # журнал переключений на резервные модели


class RateLimiter:
    """Не чаще rpm запросов в минуту: равномерный интервал между стартами запросов."""

    def __init__(self, rpm: int) -> None:
        self.interval = 60.0 / rpm if rpm > 0 else 0.0
        self._lock = threading.Lock()
        self._next = 0.0

    def wait(self) -> None:
        if not self.interval:
            return
        with self._lock:
            now = time.monotonic()
            start = max(now, self._next)
            self._next = start + self.interval
        delay = start - now
        if delay > 0:
            time.sleep(delay)


class LLMRunner:
    def __init__(
        self,
        client: LLMClient,
        settings: Settings,
        trace_dir: Path | None = None,
        log=None,
    ) -> None:
        self.client = client
        self.settings = settings
        self._primary = client.model
        self._exhausted: set[str] = set()  # модели с исчерпанной дневной квотой — в этом прогоне не используются
        self.stats = LLMStats()
        self.trace_dir = trace_dir
        self.log = log or (lambda msg: None)
        self._limiter = RateLimiter(settings.rpm if client.provider != "fake" else 0)
        self._lock = threading.Lock()
        self._seq = 0
        if trace_dir:
            trace_dir.mkdir(parents=True, exist_ok=True)

    # ── публичный метод ──────────────────────────────────────────────

    def call(self, label: str, system: str, user: str, schema: type[T]) -> T:
        """Запрос к модели, ответ проверяется pydantic-схемой. Повторяет при временных ошибках."""
        json_schema = inline_refs(schema.model_json_schema())

        # Кэш: по умолчанию только ответы текущей модели — отчёт строит одна модель. В режиме
        # LLM_CACHE_ANY_MODEL=1 (для оценки) годятся и ответы других моделей цепочки; в паспорте каждый
        # ответ учитывается под своей моделью.
        chain = [self.client.model]
        if self.settings.cache_any_model:
            chain = list(dict.fromkeys([self.client.model, self._primary, *self.settings.fallback_models]))
        for cm in chain:
            cached = self._cache_get(self._cache_key(cm, system, user, json_schema))
            if cached is None:
                continue
            try:
                data = schema.model_validate_json(cached)
            except ValidationError:
                continue  # схема изменилась — этот ответ не годится
            with self._lock:
                self.stats.cache_hits += 1
                self.stats.models_used[cm] = self.stats.models_used.get(cm, 0) + 1
            self._trace(label, system, user, cached, cached=True, model=cm)
            return data

        if self.settings.cache_only:
            raise CacheMissError(f"[{label}] ответа нет в кэше, а включён режим «только кэш» (LLM_CACHE_ONLY=1)")

        prompt = user
        last_error: Exception | None = None
        for attempt in range(2):  # вторая попытка — если ответ не прошёл схему
            text, model = self._generate_with_retries(label, system, prompt, json_schema)
            try:
                data = schema.model_validate_json(strip_json_fences(text))
            except ValidationError as e:
                last_error = e
                with self._lock:
                    self.stats.validation_retries += 1
                self.log(f"[{label}] ответ не прошёл проверку схемы, повтор")
                prompt = (
                    f"{user}\n\n---\nПредыдущий ответ не прошёл проверку JSON-схемы:\n{_short(str(e))}\n"
                    "Верни ответ заново строго по схеме."
                )
                continue
            # в кэш — под исходным запросом и моделью, которая фактически ответила
            self._cache_put(self._cache_key(model, system, user, json_schema), data.model_dump_json())
            self._trace(label, system, prompt, text, cached=False, attempt=attempt, model=model)
            return data
        raise LLMError(f"[{label}] модель дважды вернула ответ не по схеме: {_short(str(last_error))}")

    # ── внутреннее ───────────────────────────────────────────────────

    def _chain(self) -> list[str]:
        return list(dict.fromkeys([self._primary, *self.settings.fallback_models]))

    def _switch_model(self, failed_model: str, *, exhausted: bool) -> bool:
        """Переход на другую модель цепочки для всех последующих запросов прогона.

        Исчерпанная квота исключает модель до конца прогона. Перегрузка временна: переход идёт по кругу,
        и к перегруженной ранее модели можно вернуться. Возвращает False, если переходить некуда.
        """
        with self._lock:
            if exhausted:
                self._exhausted.add(failed_model)
            if self.client.model != failed_model:
                return True  # другой поток уже переключил
            chain = self._chain()
            start = chain.index(failed_model) + 1 if failed_model in chain else 0
            ordered = chain[start:] + chain[:start]
            candidates = [m for m in ordered if m != failed_model and m not in self._exhausted]
            if not candidates:
                return False
            self.client.model = candidates[0]
            reason = "исчерпала дневную квоту" if exhausted else "перегружена у провайдера"
            note = f"{failed_model} {reason} — переход на {self.client.model}"
            self.stats.fallbacks.append(note)
        self.log(note)
        return True

    def _generate_with_retries(self, label: str, system: str, user: str, schema: dict) -> tuple[str, str]:
        s = self.settings
        attempt = 0
        overloaded_in_row = 0
        switches = 0
        while True:
            self._limiter.wait()
            model = self.client.model
            if hasattr(self.client, "current_label"):
                self.client.current_label = label
            try:
                raw = self.client.generate(
                    system, user, schema,
                    temperature=s.temperature, thinking=s.thinking, timeout_s=s.request_timeout_s,
                )
            except QuotaExhaustedError:
                with self._lock:
                    self.stats.calls += 1
                # у каждой модели своя дневная квота — переходим на модель, у которой квота есть
                if self._switch_model(model, exhausted=True):
                    overloaded_in_row = 0
                    attempt = 0
                    continue
                raise
            except TransientLLMError as e:
                with self._lock:
                    self.stats.calls += 1
                    self.stats.retries += 1
                overloaded_in_row = overloaded_in_row + 1 if e.overloaded else 0
                chain_len = len(self._chain())
                if (overloaded_in_row >= s.overload_switch_after and switches < 3 * chain_len
                        and self._switch_model(model, exhausted=False)):
                    overloaded_in_row = 0
                    switches += 1
                    if switches % chain_len == 0:
                        # обошли все модели по кругу — даём провайдеру время разгрузиться
                        delay = min(90.0, 15.0 * (switches // chain_len)) + random.uniform(0, 3)
                        self.log(f"[{label}] все модели перегружены — пауза {delay:.0f} с")
                        time.sleep(delay)
                    continue
                if attempt >= s.max_retries:
                    raise LLMError(f"[{label}] не удалось получить ответ после {attempt + 1} попыток: {e}") from e
                delay = e.retry_after or min(60.0, 2.0 * (2 ** attempt))
                delay += random.uniform(0, 1.5)
                self.log(f"[{label}] {e} — повтор через {delay:.0f} с")
                time.sleep(delay)
                attempt += 1
                continue
            with self._lock:
                self.stats.calls += 1
                self.stats.tokens_in += raw.tokens_in
                self.stats.tokens_out += raw.tokens_out
                self.stats.models_used[model] = self.stats.models_used.get(model, 0) + 1
            return raw.text, model
        raise LLMError(f"[{label}] не удалось получить ответ")  # pragma: no cover

    def _cache_key(self, model: str, system: str, user: str, schema: dict) -> str:
        s = self.settings
        payload = json.dumps(
            {
                "v": CACHE_VERSION,
                "provider": self.client.provider,
                "model": model,
                "temperature": s.temperature,
                "thinking": s.thinking,
                "system": system,
                "user": user,
                "schema": schema,
            },
            ensure_ascii=False,
            sort_keys=True,
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def _cache_path(self, key: str) -> Path:
        return self.settings.cache_dir / key[:2] / f"{key}.json"

    def _cache_get(self, key: str) -> str | None:
        if not self.settings.use_cache or self.client.provider == "fake":
            return None
        p = self._cache_path(key)
        return p.read_text(encoding="utf-8") if p.is_file() else None

    def _cache_put(self, key: str, value: str) -> None:
        if not self.settings.use_cache or self.client.provider == "fake":
            return
        p = self._cache_path(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(value, encoding="utf-8")
        tmp.replace(p)

    def _trace(self, label: str, system: str, user: str, response: str, *, cached: bool,
               attempt: int = 0, model: str = "") -> None:
        if not self.trace_dir:
            return
        with self._lock:
            self._seq += 1
            seq = self._seq
        safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in label)[:60]
        (self.trace_dir / f"{seq:03d}-{safe}.json").write_text(
            json.dumps(
                {"label": label, "model": model, "cached": cached, "attempt": attempt, "system": system,
                 "user": user, "response": _try_json(response)},
                ensure_ascii=False, indent=2,
            ),
            encoding="utf-8",
        )


def _short(s: str, limit: int = 1500) -> str:
    return s if len(s) <= limit else s[:limit] + " …"


def _try_json(s: str):
    try:
        return json.loads(strip_json_fences(s))
    except Exception:
        return s
