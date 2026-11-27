from __future__ import annotations

from reqcheck.ingest import load_document
from reqcheck.locate import QuoteLocator, normalize


def _loc(example_md):
    return QuoteLocator(load_document(example_md))


def test_normalize():
    assert normalize("«Порог, ₸» — **ёж** 1 000") == '"порог, ₸" - еж 1 000'


def test_exact_and_location(example_md):
    m, loc = _loc(example_md).locate("Переводы и снятие наличных исключаются.")
    assert m.found and m.score == 100
    assert (m.line_start, m.line_end) == (38, 38)
    assert loc.section_path[-1] == "Функциональные требования"
    assert "строка 38" in loc.label()


def test_table_quote_with_pipes(example_md):
    m, loc = _loc(example_md).locate("Расходы 19 900 ₸, порог 20 000 ₸ | Перевести 500 ₸")
    assert m.found and m.line_start == 65
    assert loc.table_row == 3


def test_fuzzy_typo(example_md):
    m = _loc(example_md).find("Повторная доставка одного события процесинга сохраняет исходный итог")
    assert m.found and 90 <= m.score < 100


def test_ellipsis_spans_lines(example_md):
    m = _loc(example_md).find("Держатель активной карты KZT … Переводы и снятие наличных исключаются")
    assert m.found and m.line_start == 37 and m.line_end == 38


def test_missing_quote(example_md):
    m = _loc(example_md).find("Кредитный лимит пересчитывается ежедневно в полночь по Москве")
    assert not m.found


def test_short_quote_requires_exact(example_md):
    assert _loc(example_md).find("GET").found
    assert not _loc(example_md).find("POSTX").found
