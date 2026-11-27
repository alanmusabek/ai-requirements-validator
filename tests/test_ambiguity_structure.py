from __future__ import annotations

import re

from reqcheck.config import Settings
from reqcheck.llm.fake import FakeClient
from reqcheck.models import Verdict
from reqcheck.pipeline import run
from reqcheck.stages.ambiguity import ambiguity_stage
from reqcheck.stages.extract import extract_stage
from reqcheck.stages.finalize import finalize_stage
from reqcheck.stages.item_check import ITEM_KEYS, item_check_stage
from reqcheck.stages.structure import compound_findings_stage

F2A = "Месяц определяется по дате совершения покупки в Алматы."
F2B = "В расходы входят проведённые покупки."


def _amb(rid, quote, interps, title="t"):
    return {"rid": rid, "criterion": "unambiguous", "severity": "major", "title": title, "quote": quote,
            "line": 38, "interpretations": interps, "consequence": "Разные реализации.",
            "recommendation": "Уточнить.", "question": "Что имелось в виду?"}


def handler(label, system, user, schema):
    if label.startswith("extract-gaps"):
        return {"requirements": [], "non_requirements": [{"line_start": 1, "line_end": 200, "reason": "—"}]}
    if label.startswith("extract"):
        return {"requirements": [
            {"source_id": "Ф-2", "type": "functional", "summary": "м", "quote": F2A, "line_start": 38, "line_end": 38},
            {"source_id": "Ф-2", "type": "functional", "summary": "р", "quote": F2B, "line_start": 38, "line_end": 38},
        ]}
    if label.startswith("item"):
        rids = re.findall(r"^### (R-\d+)", user, flags=re.M)
        res = []
        for rid in rids:
            findings = []
            if rid == "R-01":
                findings = [{"criterion": "unambiguous", "severity": "major", "title": "Пояс",
                             "quote": "в Алматы", "line": 38, "explanation": "—", "recommendation": "—",
                             "question": "—"}]
            res.append({"rid": rid, "verdicts": [{"criterion": k, "verdict": "ok", "note": "-"} for k in ITEM_KEYS],
                        "findings": findings})
        return {"results": res}
    if label.startswith("ambiguity"):
        return {"findings": [
            _amb("R-01", "в Алматы", ["место покупки", "часовой пояс"]),              # дубль этапа проверки
            _amb("R-02", "проведённые покупки", ["авторизация"]),                   # одна трактовка — отсев
            _amb("R-02", "проведённые покупки", ["авторизация", "клиринг"], "Что такое проведение"),  # новое
        ]}
    raise AssertionError(label)


def test_ambiguity_and_compound(tmp_path, example_md):
    s = Settings(provider="fake", model="fake-model", rpm=0, runs_dir=tmp_path, concurrency=1)
    rep = run(example_md, s, client=FakeClient(handler), trace=False, stages=[
        ("extract", extract_stage), ("items", item_check_stage), ("amb", ambiguity_stage),
        ("compound", compound_findings_stage), ("final", finalize_stage)])

    amb = [f for f in rep.findings if f.origin == "llm-ambiguity"]
    assert len(amb) == 1 and amb[0].title == "Что такое проведение"
    assert amb[0].explanation.startswith("Возможные трактовки: (1) авторизация; (2) клиринг.")
    a = {(x.requirement_id, x.criterion): x for x in rep.assessments}
    assert a[("R-02", "unambiguous")].verdict == Verdict.violation

    comp = [f for f in rep.findings if f.criterion == "singular"]
    assert len(comp) == 1
    assert comp[0].requirement_ids == ["R-01", "R-02"]
    assert comp[0].title == "Пункт Ф-2 содержит 2 независимых требования"
    assert comp[0].quote_verified
    assert a[("R-01", "singular")].verdict == Verdict.violation
    # в каждой паре (требование, критерий) — ровно одна оценка
    keys = [(x.requirement_id, x.criterion) for x in rep.assessments]
    assert len(keys) == len(set(keys))


def test_structure_checks_on_second_document():
    """Проверки структуры не подогнаны под один документ: заглушка в ячейке и неполная таблица согласования."""
    from pathlib import Path

    from reqcheck.stages.structure import document_structure_stage

    doc = Path(__file__).resolve().parents[1] / "eval" / "docs" / "autopay.md"
    s = Settings(provider="fake", model="fake-model", rpm=0)
    rep = run(doc, s, trace=False, stages=[("s", document_structure_stage)])
    titles = [f.title for f in rep.findings]
    assert any("TBD" in t for t in titles)
    assert any("«Архитектор», «Информационная безопасность»" in t for t in titles)
    assert not any("Чек-лист" in t for t in titles)  # чек-листа в этом документе нет
