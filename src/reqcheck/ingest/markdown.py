"""Разбор нормализованного markdown на логические блоки с привязкой к строкам.

Все форматы (PDF, DOCX, HTML, TXT) сначала приводятся к markdown, затем проходят через этот
разборщик. Поэтому привязка к месту устроена одинаково для любого входа.
"""

from __future__ import annotations

import re

from reqcheck.models import Block, BlockKind

_HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$")
_LIST_ITEM = re.compile(r"^(\s*)([*+\-•]|\d{1,3}[.)])\s+(.*)$")
_FENCE = re.compile(r"^\s*(```|~~~)")
_HR = re.compile(r"^\s*([-*_])(\s*\1){2,}\s*$")
_TABLE_SEP = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")
_INLINE_MARKUP = re.compile(r"(\*\*|__|`)")
_BR = re.compile(r"<br\s*/?>", re.IGNORECASE)


def clean_inline(text: str) -> str:
    """Убирает markdown-разметку выделения и переносы <br>, оставляя текст."""
    text = _BR.sub(" ", text)
    return re.sub(r"\s{2,}", " ", _INLINE_MARKUP.sub("", text)).strip()


def normalize_lines(raw: str) -> list[str]:
    """Единые переводы строк, табы → пробелы, без хвостовых пробелов. Число строк не меняется."""
    text = raw.replace("\r\n", "\n").replace("\r", "\n").replace("﻿", "")
    return [line.replace("\t", "    ").rstrip() for line in text.split("\n")]


def split_cells(row: str) -> list[str]:
    s = row.strip()
    s = s.removeprefix("|")
    s = s.removesuffix("|")
    # экранированные \| внутри ячеек не делим
    parts = re.split(r"(?<!\\)\|", s)
    return [clean_inline(p.replace("\\|", "|")) for p in parts]


def _is_table_line(line: str) -> bool:
    s = line.strip()
    return s.startswith("|") and s.count("|") >= 2


def parse_blocks(lines: list[str], line_pages: list[int | None] | None = None) -> list[Block]:
    pages = line_pages or [None] * len(lines)
    blocks: list[Block] = []
    section: list[tuple[int, str]] = []  # (уровень, заголовок)
    table_counter = 0
    i = 0
    n = len(lines)

    def add(kind: BlockKind, text: str, start: int, end: int, **extra) -> None:
        blocks.append(
            Block(
                id=f"B-{len(blocks) + 1:03d}",
                kind=kind,
                text=text,
                section_path=[t for _, t in section],
                line_start=start + 1,
                line_end=end + 1,
                page=pages[start] if start < len(pages) else None,
                **extra,
            )
        )

    while i < n:
        line = lines[i]
        if not line.strip() or _HR.match(line):
            i += 1
            continue

        # Блок кода
        if _FENCE.match(line):
            start = i
            i += 1
            while i < n and not _FENCE.match(lines[i]):
                i += 1
            end = min(i, n - 1)
            body = "\n".join(lines[start + 1 : end]).strip()
            if body:
                add(BlockKind.code, body, start, end)
            i += 1
            continue

        # Заголовок
        m = _HEADING.match(line)
        if m:
            level = len(m.group(1))
            title = clean_inline(m.group(2))
            while section and section[-1][0] >= level:
                section.pop()
            add(BlockKind.heading, title, i, i, heading_level=level)
            section.append((level, title))
            i += 1
            continue

        # Таблица
        if _is_table_line(line):
            table_counter += 1
            table_id = f"T-{table_counter:02d}"
            rows: list[int] = []
            while i < n and _is_table_line(lines[i]):
                rows.append(i)
                i += 1
            has_header = len(rows) >= 2 and _TABLE_SEP.match(lines[rows[1]]) is not None
            data_rows = rows
            if has_header:
                add(BlockKind.table_header, lines[rows[0]].strip(), rows[0], rows[0],
                    table_id=table_id, cells=split_cells(lines[rows[0]]))
                data_rows = rows[2:]
            # Пустые строки таблиц тоже сохраняем: незаполненные поля — сигнал неполноты.
            for idx, r in enumerate(data_rows, 1):
                add(BlockKind.table_row, lines[r].strip(), r, r,
                    table_id=table_id, row_index=idx, cells=split_cells(lines[r]))
            continue

        # Элемент списка (с продолжениями)
        m = _LIST_ITEM.match(line)
        if m:
            start = i
            indent = len(m.group(1))
            parts = [m.group(3)]
            i += 1
            while i < n and lines[i].strip() and not _LIST_ITEM.match(lines[i]) \
                    and not _HEADING.match(lines[i]) and not _is_table_line(lines[i]) \
                    and not _FENCE.match(lines[i]) and (len(lines[i]) - len(lines[i].lstrip())) > indent:
                parts.append(lines[i].strip())
                i += 1
            add(BlockKind.list_item, " ".join(parts).strip(), start, i - 1)
            continue

        # Абзац
        start = i
        parts = [line.strip()]
        i += 1
        while i < n and lines[i].strip() and not _HEADING.match(lines[i]) \
                and not _LIST_ITEM.match(lines[i]) and not _is_table_line(lines[i]) \
                and not _FENCE.match(lines[i]) and not _HR.match(lines[i]):
            parts.append(lines[i].strip())
            i += 1
        add(BlockKind.paragraph, " ".join(parts), start, i - 1)

    return blocks


def document_title(blocks: list[Block], fallback: str) -> str:
    for b in blocks:
        if b.kind == BlockKind.heading and b.heading_level == 1:
            return b.text
    for b in blocks:
        if b.kind == BlockKind.heading:
            return b.text
    return fallback
