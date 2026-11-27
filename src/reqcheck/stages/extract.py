"""Этап 1. Нарезка документа на атомарные требования.

1. Модель выделяет требования с дословными цитатами и диапазонами строк (крупный документ — по частям).
2. Каждая цитата программно ищется в документе. Не найденная — заменяется текстом указанных строк
   (если он совпадает по смыслу) или требование отбрасывается с пометкой в журнале.
3. Идентификаторы из документа сверяются с текстом: выдуманный идентификатор удаляется.
4. Цикл полноты: фрагменты документа, не попавшие ни в требования, ни в «не требования»,
   отправляются модели повторно — она решает по каждому.
5. Составным пунктам присваиваются подномера (Ф-2.1, Ф-2.2), всем требованиям — ID отчёта (R-01…).
"""

from __future__ import annotations

from collections import Counter

from pydantic import BaseModel, Field
from rapidfuzz import fuzz

from reqcheck.ingest.markdown import clean_inline
from reqcheck.locate import normalize
from reqcheck.models import BlockKind, Document, NonRequirement, ReqType, Requirement
from reqcheck.prompts import render

MAX_CHARS_PER_CALL = 60_000  # больше — режем документ по разделам
GAP_ROUNDS = 1


# ───────────────────────── Схема ответа модели ─────────────────────────


class ExtractedReq(BaseModel):
    source_id: str | None = Field(
        default=None, description="Идентификатор как в документе (например «Ф-1») или null")
    type: ReqType
    summary: str = Field(description="Краткая формулировка сути, до 25 слов, без исправлений")
    quote: str = Field(description="Дословная цитата из документа")
    line_start: int
    line_end: int


class NonReq(BaseModel):
    line_start: int
    line_end: int
    reason: str = Field(description="Почему фрагмент не является требованием")


class ExtractionResult(BaseModel):
    requirements: list[ExtractedReq]
    non_requirements: list[NonReq] = Field(default_factory=list)


# ───────────────────────── Этап ─────────────────────────


def extract_stage(ctx) -> None:
    doc: Document = ctx.doc
    system = render("extract_system.md")

    raw_reqs: list[ExtractedReq] = []
    raw_non: list[NonReq] = []
    chunks = split_for_extraction(doc)
    for i, (label, text) in enumerate(chunks, 1):
        user = render(
            "extract_user.md",
            doc_name=doc.name,
            text=text,
            outline=_outline(doc) if len(chunks) > 1 else "",
            part_label=label,
        )
        res = ctx.llm.call(f"extract-{i}", system, user, ExtractionResult)
        raw_reqs += res.requirements
        raw_non += res.non_requirements
    ctx.log(f"Модель выделила {len(raw_reqs)} требований")

    reqs, dropped = materialize(raw_reqs, ctx)
    non_reqs = list(raw_non)

    for round_no in range(GAP_ROUNDS):
        gaps = find_gaps(doc, reqs, non_reqs)
        if not gaps:
            break
        ctx.log(f"Проверка полноты: фрагментов без решения — {len(gaps)}, повторный разбор")
        user = render(
            "extract_gaps_user.md",
            doc_name=doc.name,
            existing=[{"source_id": r.source_id, "summary": r.summary, "line_start": r.location.line_start,
                       "line_end": r.location.line_end} for r in reqs],
            gaps=[{"line_start": b.line_start, "line_end": b.line_end,
                   "section": " › ".join(b.section_path[1:] or b.section_path), "text": clean_inline(b.text)}
                  for b in gaps],
            text=doc.numbered_text(),
        )
        res = ctx.llm.call(f"extract-gaps-{round_no + 1}", system, user, ExtractionResult)
        more, more_dropped = materialize(res.requirements, ctx)
        reqs = dedupe(reqs + more)
        dropped += more_dropped
        non_reqs += res.non_requirements

    remaining = find_gaps(doc, reqs, non_reqs)
    reqs = finalize_ids(reqs)
    ctx.report.requirements = reqs
    ctx.report.non_requirements = _non_requirements(ctx, non_reqs, reqs)
    for d in dropped:
        ctx.report.notes.append(f"Отброшен фрагмент нарезки: цитата не найдена в документе («{d[:120]}»).")
    if remaining:
        ctx.report.notes.append(
            "Фрагменты без решения после проверки полноты: "
            + "; ".join(f"строки {b.line_start}–{b.line_end}" for b in remaining[:20])
        )
    ctx.data["extraction_gaps"] = remaining
    ctx.log(f"Нарезка: {len(reqs)} требований, не требований: {len(ctx.report.non_requirements)}, "
            f"отброшено: {len(dropped)}, без решения: {len(remaining)}")


# ───────────────────────── Шаги ─────────────────────────


def split_for_extraction(doc: Document, max_chars: int = MAX_CHARS_PER_CALL) -> list[tuple[str, str]]:
    """Делит документ с номерами строк на части по границам разделов верхнего уровня."""
    numbered = doc.numbered_text().split("\n")
    if sum(len(x) + 1 for x in numbered) <= max_chars:
        return [("весь документ", "\n".join(numbered))]
    boundaries = sorted({b.line_start for b in doc.blocks
                         if b.kind == BlockKind.heading and (b.heading_level or 9) <= 2} | {1})
    sections = []
    for i, start in enumerate(boundaries):
        end = boundaries[i + 1] - 1 if i + 1 < len(boundaries) else len(numbered)
        sections.append((start, end))
    chunks: list[tuple[str, str]] = []
    cur_start, cur_lines = None, []
    for start, end in sections:
        sec = numbered[start - 1:end]
        if cur_lines and sum(len(x) + 1 for x in cur_lines + sec) > max_chars:
            chunks.append((f"часть документа, строки {cur_start}–{cur_start + len(cur_lines) - 1}",
                           "\n".join(cur_lines)))
            cur_start, cur_lines = None, []
        if cur_start is None:
            cur_start = start
        cur_lines += sec
        while sum(len(x) + 1 for x in cur_lines) > max_chars:  # один раздел больше лимита — режем по строкам
            cut, size = 0, 0
            while cut < len(cur_lines) and size + len(cur_lines[cut]) + 1 <= max_chars:
                size += len(cur_lines[cut]) + 1
                cut += 1
            cut = max(cut, 1)
            chunks.append((f"часть документа, строки {cur_start}–{cur_start + cut - 1}", "\n".join(cur_lines[:cut])))
            cur_start += cut
            cur_lines = cur_lines[cut:]
    if cur_lines:
        chunks.append((f"часть документа, строки {cur_start}–{cur_start + len(cur_lines) - 1}",
                       "\n".join(cur_lines)))
    return chunks


def _outline(doc: Document) -> str:
    return "\n".join(
        f"{'  ' * ((b.heading_level or 1) - 1)}- {b.text} (строка {b.line_start})"
        for b in doc.blocks if b.kind == BlockKind.heading
    )


def _lines_text(doc: Document, start: int, end: int) -> str:
    start = max(1, start)
    end = min(len(doc.lines), max(start, end))
    return " ".join(doc.lines[start - 1:end])


def materialize(raw: list[ExtractedReq], ctx) -> tuple[list[Requirement], list[str]]:
    """Проверяет цитаты и строит Requirement с привязкой к месту."""
    doc: Document = ctx.doc
    out: list[Requirement] = []
    dropped: list[str] = []
    for r in raw:
        quote = r.quote.strip()
        m, loc = ctx.locator.locate(quote, hint_line=r.line_start)
        if not m.found:
            # запасной путь: текст строк, на которые указала модель, если он похож на цитату
            if 1 <= r.line_start <= len(doc.lines):
                lines_text = clean_inline(_lines_text(doc, r.line_start, r.line_end).strip("|* "))
                sim = fuzz.partial_ratio(normalize(quote), normalize(lines_text)) if lines_text else 0
                if lines_text and sim >= 75:
                    quote = lines_text
                    m, loc = ctx.locator.locate(quote, hint_line=r.line_start)
        if not m.found or loc is None:
            dropped.append(r.quote)
            continue
        out.append(Requirement(
            rid="",
            source_id=_check_source_id(r.source_id, doc, loc.line_start, loc.line_end),
            type=r.type,
            summary=r.summary.strip(),
            quote=quote,
            location=loc,
            quote_verified=True,
            quote_match=round(m.score, 1),
        ))
    return dedupe(out), dropped


def _check_source_id(sid: str | None, doc: Document, start: int, end: int) -> str | None:
    """Идентификатор должен встречаться в тексте пункта (или его блока), иначе он выдуман."""
    if not sid:
        return None
    sid = sid.strip().strip("*.: ")
    if not sid:
        return None
    blocks = doc.blocks_in_lines(start, end)
    text = " ".join(b.text for b in blocks) or _lines_text(doc, start, end)
    norm_sid = normalize(sid)
    return sid if norm_sid and norm_sid in normalize(text) else None


def dedupe(reqs: list[Requirement]) -> list[Requirement]:
    seen: set[str] = set()
    out = []
    for r in reqs:
        key = normalize(r.quote)
        if key in seen:
            continue
        seen.add(key)
        out.append(r)
    return out


def find_gaps(doc: Document, reqs: list[Requirement], non: list[NonReq]):
    """Блоки с содержимым, которые не покрыты ни требованиями, ни решениями «не требование»."""
    covered: set[int] = set()
    for r in reqs:
        covered.update(range(r.location.line_start, r.location.line_end + 1))
    for n in non:
        covered.update(range(n.line_start, n.line_end + 1))
    gaps = []
    for b in doc.blocks:
        if b.kind in (BlockKind.heading, BlockKind.table_header):
            continue
        if b.kind == BlockKind.table_row and not any(c.strip() for c in (b.cells or [])):
            continue  # пустая строка таблицы — не фрагмент для нарезки (её оценит проверка набора)
        if not clean_inline(b.text).strip("|-: "):
            continue
        if any(ln in covered for ln in range(b.line_start, b.line_end + 1)):
            continue
        gaps.append(b)
    return gaps


def finalize_ids(reqs: list[Requirement]) -> list[Requirement]:
    reqs = sorted(reqs, key=lambda r: (r.location.line_start, r.location.line_end))
    counts = Counter(r.source_id for r in reqs if r.source_id)
    seen: Counter = Counter()
    width = 3 if len(reqs) >= 100 else 2
    for i, r in enumerate(reqs, 1):
        r.rid = f"R-{i:0{width}d}"
        if r.source_id and counts[r.source_id] > 1:
            seen[r.source_id] += 1
            r.source_id = f"{r.source_id}.{seen[r.source_id]}"
    return reqs


def _non_requirements(ctx, non: list[NonReq], reqs: list[Requirement]) -> list[NonRequirement]:
    doc: Document = ctx.doc
    taken = {ln for r in reqs for ln in range(r.location.line_start, r.location.line_end + 1)}
    out = []
    seen = set()
    for n in sorted(non, key=lambda x: x.line_start):
        start = max(1, min(n.line_start, len(doc.lines)))
        end = max(start, min(n.line_end, len(doc.lines)))
        if (start, end) in seen:
            continue
        seen.add((start, end))
        # в таблицу «не требований» попадает только содержимое: заголовки и шапки таблиц — не фрагменты
        content = [b for b in doc.blocks_in_lines(start, end)
                   if b.kind not in (BlockKind.heading, BlockKind.table_header)
                   and not any(ln in taken for ln in range(b.line_start, b.line_end + 1))]
        if not content:
            continue
        parts = []
        for b in content:
            parts.append(" | ".join(c for c in (b.cells or []) if c) if b.kind == BlockKind.table_row
                         else clean_inline(b.text))
        excerpt = " · ".join(p for p in parts if p.strip("|-: "))
        if not excerpt:
            excerpt = "(пустые строки таблицы)"
        out.append(NonRequirement(
            location=ctx.locator.location(start, end),
            excerpt=excerpt[:200] + ("…" if len(excerpt) > 200 else ""),
            reason=n.reason.strip(),
        ))
    return out
