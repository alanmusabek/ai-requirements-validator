"""Поиск цитат в документе — защита от выдуманных цитат и источник привязки к месту.

Каждая цитата, которую возвращает модель, ищется в нормализованном тексте документа.
Сначала точное совпадение, затем нечёткое (с порогом). Цитата с многоточием ищется
по частям. Результат — диапазон строк исходного текста и оценка совпадения 0..100.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from rapidfuzz import fuzz

from reqcheck.models import BlockKind, Document, Location

_QUOTES = str.maketrans({c: '"' for c in "«»“”„‟\"'‘’‚‛"})
_DASHES = str.maketrans({c: "-" for c in "–—−‐‑‒―­"})
_SPACES = re.compile(r"\s+")
_MARKUP = re.compile(r"(\*\*|__|`|\||<br\s*/?>)", re.IGNORECASE)
_ELLIPSIS = re.compile(r"\s*(?:\.\.\.|…|\[\.\.\.\])\s*")

FUZZY_THRESHOLD = 90.0


def normalize(s: str) -> str:
    s = s.lower().replace("ё", "е")
    s = s.translate(_QUOTES).translate(_DASHES)
    s = s.replace(" ", " ").replace(" ", " ").replace(" ", " ")
    s = _MARKUP.sub(" ", s)
    return _SPACES.sub(" ", s).strip()


@dataclass
class Match:
    found: bool
    score: float
    line_start: int = 0
    line_end: int = 0


class QuoteLocator:
    """Индекс документа: нормализованный текст + отображение символов на строки."""

    def __init__(self, doc: Document) -> None:
        self.doc = doc
        chars: list[str] = []
        char_line: list[int] = []
        for lineno, line in enumerate(doc.lines, 1):
            norm = normalize(line)
            if not norm:
                continue
            if chars:
                chars.append(" ")
                char_line.append(lineno)
            chars.extend(norm)
            char_line.extend([lineno] * len(norm))
        self.text = "".join(chars)
        self.char_line = char_line

    def _span_lines(self, start: int, end: int) -> tuple[int, int]:
        end = max(start, end - 1)
        return self.char_line[start], self.char_line[min(end, len(self.char_line) - 1)]

    def _find_one(self, quote: str, from_pos: int = 0, hint_line: int | None = None) -> tuple[float, int, int]:
        q = normalize(quote)
        if not q:
            return 0.0, -1, -1
        positions = []
        pos = self.text.find(q, from_pos)
        while pos >= 0:
            positions.append(pos)
            pos = self.text.find(q, pos + 1)
        if positions:
            # цитата встречается несколько раз — берём вхождение, ближайшее к подсказанной строке
            best = positions[0] if hint_line is None else min(
                positions, key=lambda p: abs(self.char_line[p] - hint_line))
            return 100.0, best, best + len(q)
        if len(q) < 12:  # короткие фрагменты нечётко не ищем — слишком много ложных совпадений
            return 0.0, -1, -1
        if hint_line is not None:
            # сначала ищем рядом с подсказанной строкой, затем по всему документу
            lo = self._line_char(max(1, hint_line - 3), from_pos)
            hi = self._line_char(hint_line + 4, len(self.text))
            if hi > lo:
                al = fuzz.partial_ratio_alignment(q, self.text[lo:hi], score_cutoff=FUZZY_THRESHOLD)
                if al is not None:
                    return al.score, lo + al.dest_start, lo + al.dest_end
        al = fuzz.partial_ratio_alignment(q, self.text[from_pos:], score_cutoff=FUZZY_THRESHOLD - 15)
        if al is None:
            return 0.0, -1, -1
        return al.score, from_pos + al.dest_start, from_pos + al.dest_end

    def _line_char(self, line: int, default: int) -> int:
        """Позиция первого символа строки line (или ближайшей следующей) в нормализованном тексте."""
        for i, ln in enumerate(self.char_line):
            if ln >= line:
                return i
        return default

    def find(self, quote: str, hint_line: int | None = None) -> Match:
        parts = [p for p in _ELLIPSIS.split(quote) if normalize(p)]
        if not parts:
            return Match(False, 0.0)
        pos = 0
        scores: list[float] = []
        first = last = -1
        for idx, part in enumerate(parts):
            score, s, e = self._find_one(part, pos, hint_line if idx == 0 else None)
            if s < 0:
                return Match(False, 0.0)
            scores.append(score)
            if first < 0:
                first = s
            last, pos = e, e
        score = min(scores)
        ls, le = self._span_lines(first, last)
        return Match(score >= FUZZY_THRESHOLD, score, ls, le)

    def location(self, line_start: int, line_end: int) -> Location:
        blocks = self.doc.blocks_in_lines(line_start, line_end)
        content = [b for b in blocks if b.kind != BlockKind.heading] or blocks
        first = content[0] if content else None
        section = list(first.section_path) if first else []
        if first is not None and first.kind == BlockKind.heading:
            section = [*first.section_path, first.text]
        if len(section) > 1 and section[0] == self.doc.name:
            section = section[1:]  # заголовок документа в каждом пути только удлиняет ссылку
        table_row = first.row_index if first is not None and first.kind == BlockKind.table_row else None
        page = None
        if self.doc.line_pages and 0 < line_start <= len(self.doc.line_pages):
            page = self.doc.line_pages[line_start - 1]
        return Location(line_start=line_start, line_end=line_end, section_path=section,
                        page=page, table_row=table_row)

    def locate(self, quote: str, hint_line: int | None = None) -> tuple[Match, Location | None]:
        m = self.find(quote, hint_line)
        if not m.line_start:
            return m, None
        return m, self.location(m.line_start, m.line_end)
