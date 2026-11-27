from __future__ import annotations

import json
import re

from reqcheck.config import Settings
from reqcheck.llm.fake import FakeClient
from reqcheck.models import Verdict
from reqcheck.pipeline import run
from reqcheck.stages.extract import extract_stage
from reqcheck.stages.finalize import finalize_stage
from reqcheck.stages.item_check import ITEM_KEYS, item_check_stage, make_batches
from reqcheck.stages.lint import lint_stage, lint_text

F2A = "Месяц определяется по дате совершения покупки в Алматы."
GOAL = "Дать клиенту возможность узнать о достижении личного бюджета в момент покупки."


def _settings(tmp_path) -> Settings:
    return Settings(provider="fake", model="fake-model", rpm=0, runs_dir=tmp_path, concurrency=1)


def _all_ok(rid, overrides=None):
    overrides = overrides or {}
    return [{"criterion": k, "verdict": overrides.get(k, "ok"), "note": "ок"} for k in ITEM_KEYS]


def _handler(label, system, user, schema):
    if label.startswith("extract-gaps"):
        return {"requirements": [], "non_requirements": [{"line_start": 1, "line_end": 200, "reason": "—"}]}
    if label.startswith("extract"):
        return {"requirements": [
            {"source_id": None, "type": "business", "summary": "Цель", "quote": GOAL,
             "line_start": 23, "line_end": 23},
            {"source_id": "Ф-2", "type": "functional", "summary": "Месяц", "quote": F2A,
             "line_start": 38, "line_end": 38},
        ]}
    # проверка требований: в пакете оба требования
    rids = re.findall(r"^### (R-\d+)", user, flags=re.M)
    results = []
    for rid in rids:
        if rid == "R-02":
            results.append({
                "rid": rid,
                "verdicts": _all_ok(rid, {"unambiguous": "ok", "verifiable": "violation"}),
                "findings": [{
                    "criterion": "unambiguous", "severity": "major", "title": "Часовой пояс неоднозначен",
                    "quote": "в Алматы", "line": 38, "explanation": "Две трактовки.",
                    "recommendation": "Указать Asia/Almaty.", "question": "Какой пояс?",
                    "related_ids": ["R-01", "R-99"],
                }, {
                    "criterion": "correct", "severity": "minor", "title": "Цитата выдумана",
                    "quote": "этой фразы нет в документе вообще никак", "line": 38, "explanation": "—",
                    "recommendation": "—", "question": "—",
                }],
            })
        else:
            results.append({"rid": rid, "verdicts": _all_ok(rid)[:-1], "findings": []})  # без одного вердикта
    return {"results": results}


def test_item_check_reconciliation(tmp_path, example_md):
    rep = run(example_md, _settings(tmp_path), client=FakeClient(_handler), trace=False, stages=[
        ("extract", extract_stage), ("lint", lint_stage), ("items", item_check_stage), ("final", finalize_stage),
    ])
    a = {(x.requirement_id, x.criterion): x for x in rep.assessments}
    # замечание по критерию с вердиктом ok переводит его в «нарушение»
    assert a[("R-02", "unambiguous")].verdict == Verdict.violation
    # «нарушение» без замечания понижается до «требует уточнения»
    assert a[("R-02", "verifiable")].verdict == Verdict.unclear
    f_unamb = next(f for f in rep.findings if f.criterion == "unambiguous")
    assert f_unamb.quote_verified and f_unamb.location.line_start == 38
    assert f_unamb.requirement_ids == ["R-02", "R-01"]  # несуществующий R-99 отброшен
    # выдуманная цитата замечания заменяется цитатой требования
    f_corr = next(f for f in rep.findings if f.criterion == "correct")
    assert f_corr.quote == F2A and f_corr.quote_verified
    # сводное замечание о требованиях без ID: R-01 (у R-02 есть Ф-2)
    ids = next(f for f in rep.findings if f.criterion == "traceable")
    assert ids.scope == "set" and ids.requirement_ids == ["R-01"]
    assert a[("R-01", "traceable")].verdict == Verdict.violation
    # критерии, которые модель не назвала, считаются выполненными
    assert a[("R-01", "feasible")].verdict == Verdict.ok
    assert len([x for x in rep.assessments if x.requirement_id == "R-01"]) == len(ITEM_KEYS)
    # окончательная нумерация и ссылки
    assert sorted(f.fid for f in rep.findings) == [f"F-{i:03d}" for i in range(1, len(rep.findings) + 1)]
    assert all(fid.startswith("F-") for x in rep.assessments for fid in x.finding_ids)


def test_lint_prompt_hint_reaches_model(tmp_path, example_md):
    client = FakeClient(_handler)
    run(example_md, _settings(tmp_path), client=client, trace=False, stages=[
        ("extract", extract_stage), ("lint", lint_stage), ("items", item_check_stage)])
    item_call = next(c for c in client.calls if c["label"].startswith("item"))
    assert "«в момент» — неточный момент времени" in item_call["user"]


def test_make_batches_respects_size(sample_report):
    reqs = sample_report.requirements * 10
    batches = make_batches(reqs, size=8)
    assert all(len(b) <= 8 for b in batches)
    assert sum(len(b) for b in batches) == len(reqs)


def test_lint_examples():
    terms = {h.term for h in lint_text("Система должна быстро и удобно, по возможности, отвечать и т.д.")}
    assert {"быстро", "удобно", "по возможности", "и т.д."} <= terms
    assert not lint_text("Держатель задаёт порог от 1 000 до 1 000 000 ₸ включительно.")


def test_item_schema_has_criteria_enum():
    from reqcheck.llm.base import inline_refs
    from reqcheck.stages.item_check import LLMItemBatch

    schema = json.dumps(inline_refs(LLMItemBatch.model_json_schema()), ensure_ascii=False)
    assert all(k in schema for k in ITEM_KEYS)
