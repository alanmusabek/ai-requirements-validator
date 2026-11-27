from __future__ import annotations

import pytest
import yaml

from reqcheck.ingest import UnsupportedFormatError, load_document
from reqcheck.ingest.markdown import parse_blocks, split_cells
from reqcheck.locate import QuoteLocator
from reqcheck.models import BlockKind

from .conftest import EXAMPLES, GOLDEN


def test_markdown_structure(example_md):
    doc = load_document(example_md)
    assert doc.name == "Уведомление о расходах по карте"
    assert doc.format == "md"
    # номера строк совпадают с исходным файлом: число строк не меняется при нормализации
    assert doc.lines[:198] == [x.rstrip() for x in example_md.read_text(encoding="utf-8").splitlines()[:198]]

    f1 = next(b for b in doc.blocks if b.text.startswith("**Ф-1.**"))
    assert f1.kind == BlockKind.list_item
    assert f1.line_start == 37
    assert f1.section_path[-1] == "Функциональные требования"

    rows = [b for b in doc.blocks if b.kind == BlockKind.table_row and b.line_start == 64]
    assert rows and rows[0].row_index == 2
    assert rows[0].cells[0] == "Покупка 31 января в 23:58 на 4 000 ₸"


def test_empty_table_row_is_kept(example_md):
    doc = load_document(example_md)
    empty = [b for b in doc.blocks if b.kind == BlockKind.table_row and not any(b.cells or [])]
    assert empty, "пустая строка блока согласующих должна сохраниться как сигнал неполноты"


def test_parse_lists_and_code():
    lines = ["# Т", "", "1. Первый", "   продолжение", "2. Второй", "", "```", "код", "```", "Абзац"]
    blocks = parse_blocks(lines)
    kinds = [b.kind for b in blocks]
    assert kinds == [BlockKind.heading, BlockKind.list_item, BlockKind.list_item, BlockKind.code,
                     BlockKind.paragraph]
    assert blocks[1].text == "Первый продолжение"
    assert blocks[1].line_end == 4


def test_split_cells_escaped_pipe():
    assert split_cells("| a \\| b | **c** |") == ["a | b", "c"]


@pytest.mark.parametrize("name,min_found", [
    ("requirements.md", 50), ("requirements.pdf", 49), ("requirements.docx", 50), ("requirements.html", 50),
])
def test_golden_quotes_found_in_every_format(name, min_found):
    path = EXAMPLES / name
    if not path.exists():
        pytest.skip(f"нет {name}; создайте: python scripts/make_formats.py examples/requirements.md examples/")
    doc = load_document(path)
    loc = QuoteLocator(doc)
    golden = yaml.safe_load(GOLDEN.read_text(encoding="utf-8"))
    found = sum(loc.find(d["quote"]).found for d in golden["defects"])
    assert found >= min_found


def test_pdf_has_pages():
    path = EXAMPLES / "requirements.pdf"
    if not path.exists():
        pytest.skip("нет PDF")
    doc = load_document(path)
    assert doc.page_count and doc.page_count >= 2
    assert all(p is not None for p in doc.line_pages)


def test_unsupported_format(tmp_path):
    p = tmp_path / "x.xyz"
    p.write_text("a", encoding="utf-8")
    with pytest.raises(UnsupportedFormatError):
        load_document(p)


def test_txt_cp1251(tmp_path):
    p = tmp_path / "req.txt"
    p.write_bytes("Система должна отправлять уведомление.".encode("cp1251"))
    doc = load_document(p)
    assert "уведомление" in doc.text
