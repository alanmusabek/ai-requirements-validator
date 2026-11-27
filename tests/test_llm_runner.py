from __future__ import annotations

import pytest
from pydantic import BaseModel

from reqcheck.config import Settings
from reqcheck.llm import LLMError, LLMRunner
from reqcheck.llm.base import QuotaExhaustedError, TransientLLMError, inline_refs
from reqcheck.llm.fake import FakeClient


class Item(BaseModel):
    name: str


class Answer(BaseModel):
    items: list[Item]


def _settings(tmp_path, **kw) -> Settings:
    s = Settings(provider="fake", model="fake-model", rpm=0, cache_dir=tmp_path / "cache", max_retries=2)
    for k, v in kw.items():
        setattr(s, k, v)
    return s


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr("reqcheck.llm.runner.time.sleep", lambda s: None)


def test_valid_response(tmp_path):
    client = FakeClient(lambda *a: {"items": [{"name": "x"}]})
    out = LLMRunner(client, _settings(tmp_path)).call("t", "sys", "user", Answer)
    assert out.items[0].name == "x"


def test_validation_retry_then_success(tmp_path):
    answers = iter(['{"items": [{"nam": 1}]}', '```json\n{"items": [{"name": "ok"}]}\n```'])
    client = FakeClient(lambda *a: next(answers))
    runner = LLMRunner(client, _settings(tmp_path))
    out = runner.call("t", "sys", "user", Answer)
    assert out.items[0].name == "ok"
    assert runner.stats.validation_retries == 1
    assert "не прошёл проверку" in client.calls[1]["user"]


def test_validation_fails_twice(tmp_path):
    client = FakeClient(lambda *a: "{}")
    with pytest.raises(LLMError):
        LLMRunner(client, _settings(tmp_path)).call("t", "sys", "user", Answer)


def test_transient_retry(tmp_path):
    state = {"n": 0}

    def handler(*a):
        state["n"] += 1
        if state["n"] < 3:
            raise TransientLLMError("429", retry_after=1)
        return {"items": []}

    runner = LLMRunner(FakeClient(handler), _settings(tmp_path))
    runner.call("t", "s", "u", Answer)
    assert runner.stats.retries == 2 and runner.stats.calls == 3


def test_quota_exhausted_is_not_retried(tmp_path):
    def handler(*a):
        raise QuotaExhaustedError("день")

    with pytest.raises(QuotaExhaustedError):
        LLMRunner(FakeClient(handler), _settings(tmp_path)).call("t", "s", "u", Answer)


def test_cache(tmp_path):
    client = FakeClient(lambda *a: {"items": [{"name": "c"}]})
    client.provider = "cached-test"  # кэш отключён только для провайдера fake
    s = _settings(tmp_path)
    r1 = LLMRunner(client, s)
    r1.call("t", "s", "u", Answer)
    r2 = LLMRunner(client, s)
    r2.call("t", "s", "u", Answer)
    assert len(client.calls) == 1 and r2.stats.cache_hits == 1


def test_trace_written(tmp_path):
    runner = LLMRunner(FakeClient(lambda *a: {"items": []}), _settings(tmp_path), trace_dir=tmp_path / "tr")
    runner.call("этап/1", "s", "u", Answer)
    files = list((tmp_path / "tr").glob("*.json"))
    assert len(files) == 1


def test_fallback_on_overload(tmp_path):
    seen = []

    def handler(*a):
        seen.append(client.model)
        if client.model == "main":
            raise TransientLLMError("503 high demand", overloaded=True)
        return {"items": [{"name": client.model}]}

    client = FakeClient(handler, model="main")
    runner = LLMRunner(client, _settings(tmp_path, fallback_models=["backup"], overload_switch_after=2))
    out = runner.call("t", "s", "u", Answer)
    assert out.items[0].name == "backup"
    assert seen == ["main", "main", "backup"]
    assert runner.stats.models_used == {"backup": 1}
    assert runner.stats.fallbacks and "main" in runner.stats.fallbacks[0]
    # переключение «липкое»: следующий запрос сразу идёт в резервную модель
    runner.call("t2", "s", "u2", Answer)
    assert seen[-1] == "backup" and seen.count("main") == 2


def test_no_fallback_left_raises(tmp_path):
    def handler(*a):
        raise TransientLLMError("503", overloaded=True)

    runner = LLMRunner(FakeClient(handler, model="main"), _settings(tmp_path, fallback_models=[]))
    with pytest.raises(LLMError):
        runner.call("t", "s", "u", Answer)


def test_cache_hit_from_fallback_model(tmp_path):
    def handler(*a):
        if client.model == "main":
            raise TransientLLMError("503", overloaded=True)
        return {"items": []}

    client = FakeClient(handler, model="main")
    client.provider = "cached-test"
    s = _settings(tmp_path, fallback_models=["backup"], overload_switch_after=1, cache_any_model=True)
    LLMRunner(client, s).call("t", "s", "u", Answer)
    client.model = "main"  # новый прогон снова начинает с основной модели
    r2 = LLMRunner(client, s)
    r2.call("t", "s", "u", Answer)
    assert r2.stats.cache_hits == 1 and r2.stats.models_used == {"backup": 1}


def test_inline_refs():
    schema = inline_refs(Answer.model_json_schema())
    assert "$defs" not in schema
    assert schema["properties"]["items"]["items"]["properties"]["name"]["type"] == "string"


def test_quota_exhausted_switches_to_fallback(tmp_path):
    def handler(*a):
        if client.model == "main":
            raise QuotaExhaustedError("день")
        return {"items": [{"name": client.model}]}

    client = FakeClient(handler, model="main")
    runner = LLMRunner(client, _settings(tmp_path, fallback_models=["backup"]))
    assert runner.call("t", "s", "u", Answer).items[0].name == "backup"
    assert "дневную квоту" in runner.stats.fallbacks[0]


def test_cache_is_model_specific_by_default(tmp_path):
    client = FakeClient(lambda *a: {"items": [{"name": client.model}]}, model="m1")
    client.provider = "cached-test"
    s = _settings(tmp_path, fallback_models=["m2"])
    LLMRunner(client, s).call("t", "s", "u", Answer)
    client.model = "m2"
    r2 = LLMRunner(client, s)
    assert r2.call("t", "s", "u", Answer).items[0].name == "m2"  # ответ m1 не подмешан
    assert r2.stats.cache_hits == 0


def test_overload_rotates_back_and_skips_exhausted(tmp_path):
    seen = []
    state = {"backup_calls": 0}

    def handler(*a):
        m = client.model
        seen.append(m)
        if m == "c":
            raise QuotaExhaustedError("день")
        if m == "backup":
            state["backup_calls"] += 1
            raise TransientLLMError("503", overloaded=True)
        if m == "main" and seen.count("main") == 1:
            raise TransientLLMError("503", overloaded=True)
        return {"items": [{"name": m}]}

    client = FakeClient(handler, model="main")
    runner = LLMRunner(client, _settings(tmp_path, fallback_models=["backup", "c"], overload_switch_after=1))
    out = runner.call("t", "s", "u", Answer)
    # main перегружена → backup перегружена → c без квоты (исключена) → снова main, она уже свободна
    assert out.items[0].name == "main"
    assert seen == ["main", "backup", "c", "main"]
    assert "c" in runner._exhausted
