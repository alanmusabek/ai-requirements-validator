"""Настройки агента: читаются из переменных окружения и файла .env."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

DEFAULT_MODELS = {
    "gemini": "gemini-3.8-flash",
    "openai": "gpt-5-mini",
    "anthropic": "claude-sonnet-5-5",
    "ollama": "qwen3:14b",
    "fake": "fake-model",
}

# Резервные модели: если основная перегружена у провайдера (503/504), агент переходит на следующую.
DEFAULT_FALLBACKS = {
    # gemini-3.5-flash не включена: у Google это псевдоним 3.6-flash с общей квотой.
    "gemini": ["gemini-3.7-flash", "gemini-3.6-flash"],
}

KEY_VARS = {
    "gemini": "GEMINI_API_KEY",
    "openai": "OPENAI_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
}


class ConfigError(RuntimeError):
    pass


@dataclass
class Settings:
    provider: str = "gemini"
    model: str = ""
    fallback_models: list[str] = field(default_factory=list)
    overload_switch_after: int = 1  # сколько ответов «перегружена» подряд терпеть до перехода на резервную
    api_key: str = field(default="", repr=False)  # никогда не выводится
    base_url: str = ""
    temperature: float | None = None  # None — значение провайдера по умолчанию
    thinking: str = "high"  # уровень рассуждений для моделей, которые его поддерживают
    rpm: int = 5  # запросов в минуту (бесплатный тариф Gemini: 5 RPM на модель)
    concurrency: int = 2
    max_retries: int = 6
    request_timeout_s: int = 360
    use_cache: bool = True
    cache_only: bool = False  # только ответы из кэша, без запросов к модели (оценка без затрат квоты)
    cache_any_model: bool = False  # брать из кэша ответы любой модели цепочки (для оценки)
    cache_dir: Path = Path(".cache/llm")
    runs_dir: Path = Path("runs")

    def public(self) -> dict[str, str]:
        """Параметры для паспорта прогона — без секретов."""
        return {
            "provider": self.provider,
            "model": self.model,
            "fallback_models": ", ".join(self.fallback_models) or "нет",
            "temperature": "по умолчанию провайдера" if self.temperature is None else str(self.temperature),
            "thinking": self.thinking,
            "rpm": str(self.rpm),
            "concurrency": str(self.concurrency),
            "cache": "вкл" if self.use_cache else "выкл",
        }


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def load_settings(
    provider: str | None = None,
    model: str | None = None,
    env_file: str | Path | None = None,
    use_cache: bool | None = None,
) -> Settings:
    if env_file:
        load_dotenv(env_file, override=False)
    else:
        load_dotenv(Path.cwd() / ".env", override=False)
        load_dotenv(Path(__file__).resolve().parents[2] / ".env", override=False)

    prov = (provider or _env("LLM_PROVIDER") or "gemini").lower()
    if prov not in DEFAULT_MODELS:
        raise ConfigError(f"Неизвестный провайдер «{prov}». Доступны: {', '.join(DEFAULT_MODELS)}")

    prefix = prov.upper()
    s = Settings(provider=prov)
    s.model = model or _env(f"{prefix}_MODEL") or DEFAULT_MODELS[prov]
    fb = os.environ.get(f"{prefix}_FALLBACK_MODELS")
    fallbacks = [m.strip() for m in fb.split(",") if m.strip()] if fb is not None \
        else DEFAULT_FALLBACKS.get(prov, [])
    s.fallback_models = [m for m in dict.fromkeys(fallbacks) if m != s.model]
    s.api_key = _env(KEY_VARS[prov]) if prov in KEY_VARS else ""
    s.base_url = _env(f"{prefix}_BASE_URL")
    if prov == "ollama" and not s.base_url:
        s.base_url = "http://localhost:11434"

    temp = _env("LLM_TEMPERATURE")
    s.temperature = float(temp) if temp else None
    s.thinking = _env("LLM_THINKING", "high").lower()
    s.rpm = int(_env("LLM_RPM", "5"))
    s.concurrency = max(1, int(_env("LLM_CONCURRENCY", "2")))
    s.max_retries = int(_env("LLM_MAX_RETRIES", "6"))
    s.request_timeout_s = int(_env("LLM_TIMEOUT_S", "360"))
    if use_cache is not None:
        s.use_cache = use_cache
    else:
        s.use_cache = _env("LLM_CACHE", "1") not in ("0", "false", "no")
    s.cache_dir = Path(_env("LLM_CACHE_DIR", ".cache/llm"))
    s.cache_only = _env("LLM_CACHE_ONLY", "0") in ("1", "true", "yes")
    s.cache_any_model = _env("LLM_CACHE_ANY_MODEL", "0") in ("1", "true", "yes")
    s.runs_dir = Path(_env("RUNS_DIR", "runs"))

    if prov in KEY_VARS and not s.api_key:
        raise ConfigError(
            f"Не задан ключ {KEY_VARS[prov]}. Скопируйте .env.example в .env и впишите ключ "
            f"(инструкция в README, раздел «Ключ LLM»)."
        )
    return s
