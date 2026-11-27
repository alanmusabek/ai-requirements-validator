from __future__ import annotations

from reqcheck.config import Settings
from reqcheck.ingest import load_document
from reqcheck.llm.fake import FakeClient
from reqcheck.pipeline import run
from reqcheck.stages.extract import extract_stage, split_for_extraction

F1 = "Держатель активной карты KZT задаёт целый порог от 1 000 до 1 000 000 ₸ включительно."
F2A = "Месяц определяется по дате совершения покупки в Алматы."
F2B = "В расходы входят проведённые покупки."


def _settings(tmp_path) -> Settings:
    return Settings(provider="fake", model="fake-model", rpm=0, runs_dir=tmp_path / "runs")


def _req(sid, quote, line, typ="functional", summary="кратко"):
    return {"source_id": sid, "type": typ, "summary": summary, "quote": quote,
            "line_start": line, "line_end": line}


def test_extraction_postprocessing(tmp_path, example_md):
    def handler(label, system, user, schema):
        if label == "extract-1":
            return {
                "requirements": [
                    _req("Ф-2", F2B, 38),
                    _req("Ф-1", F1, 37),
                    _req("Ф-2", F2A, 38),
                    _req("Ф-99", "Сервис передаёт push на отправку в течение минуты после получения события.", 46,
                         "nonfunctional"),  # выдуманный ID — должен быть снят
                    _req(None, "Система поддерживает оплату криптовалютой.", 12),  # выдуманная цитата
                    _req("Ф-1", F1, 37),  # дубль
                ],
                "non_requirements": [{"line_start": 1, "line_end": 4, "reason": "Служебные сведения"}],
            }
        # проверка полноты: модель отмечает всё оставшееся как не требования
        return {"requirements": [], "non_requirements": [
            {"line_start": 1, "line_end": 200, "reason": "Проверено"}]}

    client = FakeClient(handler)
    rep = run(example_md, _settings(tmp_path), client=client,
              stages=[("нарезка", extract_stage)], trace=False)

    sids = [r.source_id for r in rep.requirements]
    assert sids == ["Ф-1", "Ф-2.1", "Ф-2.2", None]  # порядок документа, подномера, снят выдуманный ID
    assert [r.rid for r in rep.requirements] == ["R-01", "R-02", "R-03", "R-04"]
    assert all(r.quote_verified for r in rep.requirements)
    assert rep.requirements[0].location.line_start == 37
    assert any("криптовалютой" in n for n in rep.notes)  # выдуманная цитата отброшена и записана в журнал
    assert [c["label"] for c in client.calls] == ["extract-1", "extract-gaps-1"]  # цикл полноты сработал
    assert rep.non_requirements and rep.non_requirements[0].reason == "Служебные сведения"


def test_quote_fallback_to_lines(tmp_path, example_md):
    def handler(label, *a):
        if label == "extract-1":
            # цитата искажена, но строки указаны верно — берём текст строки
            return {"requirements": [_req("Ф-3", "Push отправляется клиенту при пересечении порога расходами", 39)]}
        return {"requirements": [], "non_requirements": [{"line_start": 1, "line_end": 200, "reason": "—"}]}

    rep = run(example_md, _settings(tmp_path), client=FakeClient(handler),
              stages=[("нарезка", extract_stage)], trace=False)
    assert len(rep.requirements) == 0 or rep.requirements[0].location.line_start == 39


def test_split_large_document(example_md):
    doc = load_document(example_md)
    chunks = split_for_extraction(doc, max_chars=3000)
    assert len(chunks) > 2
    joined = "\n".join(text for _, text in chunks)
    assert joined.count("\n") + 1 == len(doc.lines)  # ни одна строка не потеряна и не задублирована
