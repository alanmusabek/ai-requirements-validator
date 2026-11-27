"""Полный конвейер на фейковой модели: проверка набора, перепроверка, итог, отчёт."""

from __future__ import annotations

import re

from reqcheck.config import Settings
from reqcheck.llm.fake import FakeClient
from reqcheck.models import Readiness, Severity, Verdict
from reqcheck.pipeline import default_stages, run
from reqcheck.report import render_markdown

F2A = "Месяц определяется по дате совершения покупки в Алматы."
F3B = "На карту приходится максимум один такой push за календарный месяц."
F4B = "Если она ниже нового порога, следующее достижение вызывает push независимо от истории предыдущей настройки."
AC2 = "Покупка 31 января в 23:58 на 4 000 ₸"


def _req(sid, typ, quote, line):
    return {"source_id": sid, "type": typ, "summary": quote[:40], "quote": quote, "line_start": line, "line_end": line}


def _f(crit, sev, title, quote, line, related=()):
    return {"criterion": crit, "severity": sev, "title": title, "quote": quote, "line": line,
            "explanation": f"Пояснение: {title}.", "recommendation": "Исправить.", "question": "Как?",
            "related_ids": list(related)}


def handler(label, system, user, schema):
    if label.startswith("extract-gaps"):
        return {"requirements": [], "non_requirements": [{"line_start": 1, "line_end": 200, "reason": "—"}]}
    if label.startswith("extract"):
        return {"requirements": [
            _req("Ф-2", "functional", F2A, 38), _req("Ф-3", "functional", F3B, 39),
            _req("Ф-4", "functional", F4B, 40), _req(None, "acceptance", AC2, 64)]}
    if label.startswith("item"):
        rids = re.findall(r"^### (R-\d+)", user, flags=re.M)
        out = []
        for rid in rids:
            fs = []
            if rid == "R-01":
                fs = [_f("correct", "major", "Противоречие с критерием приёмки №2", F2A, 38, ["R-04"])]
            if rid == "R-04":
                fs = [_f("correct", "major", "Критерий №2 противоречит Ф-2", AC2, 64, ["R-01"]),  # дубль
                      _f("conforming", "minor", "Стиль таблицы", AC2, 64)]                       # будет снят
            out.append({"rid": rid, "verdicts": [], "findings": fs})
        return {"results": out}
    if label.startswith("ambiguity"):
        return {"findings": []}
    if label == "set-issues":
        return {"findings": [_f("set_consistent", "major", "Ф-3 противоречит Ф-4", F3B, 39, ["R-02", "R-03"])]}
    if label.startswith("verify"):
        ids = re.findall(r"^\[(T\d{5})\] критерий: (\w+)", user, flags=re.M)
        by_crit = {}
        for fid, crit in ids:
            by_crit.setdefault(crit, []).append(fid)
        decisions = []
        for fid, crit in ids:
            if crit == "conforming":
                decisions.append({"fid": fid, "decision": "drop", "severity": "minor",
                                  "reason": "Стиль без последствий."})
            elif crit == "correct" and fid == by_crit["correct"][1]:
                decisions.append({"fid": fid, "decision": "duplicate", "duplicate_of": by_crit["correct"][0],
                                  "severity": "critical", "reason": "То же противоречие с другой стороны."})
            else:
                decisions.append({"fid": fid, "decision": "keep", "severity": "critical"})
        return {"decisions": decisions}
    if label == "set-assess":
        fids = re.findall(r"^- (T\d{5}) — set_consistent", user, flags=re.M)
        return {
            "assessments": [{"criterion": "set_consistent", "verdict": "violation", "summary": f"См. {fids[0]}.",
                             "finding_ids": fids},
                            {"criterion": "set_comprehensible", "verdict": "ok", "summary": "Понятно."}],
            "traceability": [{"rid": "R-01", "covered_by": ["R-04"], "note": "проверяется №2"},
                             {"rid": "R-02", "covered_by": ["R-01"], "note": "неверная ссылка"}],
            "checklist": [{"item": "Требование может быть протестировано", "answer": "Нет",
                           "rationale": "Есть противоречия.", "finding_ids": fids}],
        }
    if label == "conclusion":
        fid = re.findall(r"^- (T\d{5}) —", user, flags=re.M)[0]
        return {"rationale": f"Главная причина — {fid}.", "priorities": [f"Устранить противоречие ({fid})."],
                "questions": ["Какой месяц учитывать?"]}
    raise AssertionError(label)


def test_full_pipeline(tmp_path, example_md):
    s = Settings(provider="fake", model="fake-model", rpm=0, runs_dir=tmp_path, concurrency=1)
    client = FakeClient(handler)
    rep = run(example_md, s, client=client, trace=False, stages=default_stages())

    labels = [c["label"] for c in client.calls]
    assert labels.count("set-issues") == 1 and labels.count("conclusion") == 1
    assert len(labels) <= 10  # бюджет запросов на маленьком документе

    titles = {f.title for f in rep.findings}
    assert "Стиль таблицы" not in titles                       # снято верификатором
    assert "Критерий №2 противоречит Ф-2" not in titles        # слито как дубль
    contra = next(f for f in rep.findings if f.title == "Противоречие с критерием приёмки №2")
    assert contra.severity == Severity.critical                # серьёзность пересмотрена
    assert set(contra.requirement_ids) >= {"R-01", "R-04"}
    assert {x.decision for x in rep.rejected} == {"drop", "duplicate"}
    dup = next(x for x in rep.rejected if x.decision == "duplicate")
    assert dup.duplicate_of == contra.fid                      # ссылка на окончательный ID

    # оценки R-04 по «корректности» теперь ссылаются на оставшееся замечание
    a = {(x.requirement_id, x.criterion): x for x in rep.assessments}
    assert contra.fid in a[("R-04", "correct")].finding_ids
    assert a[("R-04", "conforming")].verdict == Verdict.ok     # снятое замечание не оставляет «нарушения»

    # структура документа: заглушка, пустая таблица согласования, незаполненный чек-лист
    structure = [f for f in rep.findings if f.origin == "structure" and f.scope == "set"]
    assert any("заглушка" in f.title for f in structure)
    assert any("не заполнена" in f.title for f in structure)
    assert any("Чек-лист" in f.title for f in structure)

    # оценка набора, трассировка, чек-лист из документа
    sa = {x.criterion: x for x in rep.set_assessments}
    assert sa["set_consistent"].verdict == Verdict.violation and sa["set_consistent"].finding_ids
    assert "T0" not in sa["set_consistent"].summary            # временные ID заменены
    tr = {t.requirement_id: t for t in rep.traceability}
    assert tr["R-01"].covered_by == ["R-04"] and tr["R-02"].covered_by == []  # R-01 не критерий приёмки
    assert len(rep.checklist) == 14
    tested = next(c for c in rep.checklist if c.item == "Требование может быть протестировано")
    assert tested.answer == "Нет" and tested.finding_ids
    assert any(c.answer == "Недостаточно данных" for c in rep.checklist)
    assert any(f.criterion == "set_validatable" and "не покрыто" in f.title for f in rep.findings)

    # итог: вердикт по правилу, ID в тексте — окончательные
    assert rep.conclusion.readiness == Readiness.not_ready
    assert re.search(r"F-\d{3}", rep.conclusion.rationale) and "T0" not in rep.conclusion.priorities[0]

    md = render_markdown(rep)
    assert "Самоконтроль: замечания, снятые при перепроверке" in md
    assert "### 4.3. Покрытие требований критериями приёмки" in md
    assert "Чек-лист ревью из документа, заполненный агентом" in md
    assert "Нельзя начинать разработку" in md
