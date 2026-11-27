"""Детерминированные (без модели) проверки, вытекающие из структуры документа и нарезки."""

from __future__ import annotations

import re
from collections import defaultdict

from reqcheck.models import BlockKind, CriterionAssessment, Finding, ReqType, Requirement, Severity, Verdict
from reqcheck.stages.common import temp_fid

# Абзац, разрезанный на несколько требований этих типов, — признак нарушения единичности.
# Последовательности шагов процесса и строки критериев приёмки сюда не относятся.
_COMPOUND_TYPES = {
    ReqType.business, ReqType.functional, ReqType.nonfunctional, ReqType.data,
    ReqType.integration, ReqType.interface, ReqType.api, ReqType.constraint,
}


def _block_key(ctx, r: Requirement) -> str | None:
    blocks = [b for b in ctx.doc.blocks_in_lines(r.location.line_start, r.location.line_end)
              if b.kind != BlockKind.heading]
    return blocks[0].id if blocks else None


def compound_findings_stage(ctx) -> None:
    """Пункт документа, который пришлось разрезать на несколько требований, нарушает единичность."""
    groups: dict[str, list[Requirement]] = defaultdict(list)
    for r in ctx.report.requirements:
        if r.source_id and "." in r.source_id:
            base = r.source_id.rsplit(".", 1)[0]
            if r.source_id.rsplit(".", 1)[1].isdigit():
                groups[f"sid:{base}"].append(r)
                continue
        if r.type in _COMPOUND_TYPES:
            key = _block_key(ctx, r)
            if key:
                groups[f"blk:{key}"].append(r)

    index = {(a.requirement_id, a.criterion): a for a in ctx.report.assessments}
    n = 0
    for key, members in groups.items():
        if len(members) < 2:
            continue
        members.sort(key=lambda x: x.location.line_start)
        first, last = members[0], members[-1]
        label = key.split(":", 1)[1] if key.startswith("sid:") else None
        name = f"Пункт {label}" if label else "Один абзац"
        quote = first.quote if first.quote == last.quote else f"{first.quote} … {last.quote}"
        m, loc = ctx.locator.locate(quote, hint_line=first.location.line_start)
        f = Finding(
            fid=temp_fid(),
            scope="item",
            criterion="singular",
            severity=Severity.minor,
            title=f"{name} содержит {len(members)} независимых требования" if len(members) < 5
            else f"{name} содержит {len(members)} независимых требований",
            quote=quote if m.found else first.quote,
            location=loc if m.found else first.location,
            requirement_ids=[x.rid for x in members],
            explanation=(
                f"Агенту пришлось разделить формулировку на {len(members)} самостоятельных правила "
                f"({', '.join(x.rid + (' / ' + x.source_id if x.source_id else '') for x in members)}). "
                "Каждое из них проверяется отдельным тестом и может быть изменено независимо; "
                "в одном пункте их нельзя по отдельности трассировать, приоритизировать и отметить как выполненные."
            ),
            recommendation="Разделить пункт на отдельные требования с собственными идентификаторами "
                           "(по одному проверяемому правилу на требование).",
            question="",
            origin="structure",
            quote_verified=m.found or first.quote_verified,
        )
        ctx.report.findings.append(f)
        n += 1
        for r in members:
            a = index.get((r.rid, "singular"))
            if a is None:
                a = index[(r.rid, "singular")] = CriterionAssessment(
                    requirement_id=r.rid, criterion="singular", verdict=Verdict.violation)
                ctx.report.assessments.append(a)
            a.verdict = Verdict.violation
            a.note = a.note or "часть составного пункта"
            a.finding_ids.append(f.fid)
    ctx.log(f"Составные пункты: {n}")


# ───────────────────────── Структура документа ─────────────────────────

_CHOICE = re.compile(r"^\s*да\s*/\s*нет(\s*/\s*не требуется)?\s*$", re.IGNORECASE)


def _section_name(path: list[str], doc_name: str) -> str:
    p = [x for x in path if x != doc_name] or path
    return " › ".join(p) if p else "документ"


def find_checklists(doc) -> list[dict]:
    """Таблицы-чек-листы с неотмеченными вариантами «Да / Нет» (шаблон ревью без ответов)."""
    by_section: dict[tuple, list] = defaultdict(list)  # таблица, разорванная переносом страницы PDF, — одна
    for b in doc.blocks:
        is_row = b.kind == BlockKind.table_row
        # при переносе таблицы на новую страницу PDF первая строка продолжения распознаётся как шапка
        is_split_header = b.kind == BlockKind.table_header and any(_CHOICE.match(c or "") for c in (b.cells or []))
        if b.table_id and (is_row or is_split_header):
            by_section[tuple(b.section_path)].append(b)
    out = []
    for tid, rows in by_section.items():
        unanswered = [r for r in rows if any(_CHOICE.match(c or "") for c in (r.cells or []))]
        if rows and len(unanswered) >= max(2, len(rows) // 2):
            out.append({
                "table_id": tid,
                "rows": rows,
                "items": [(r.cells or [""])[0] for r in rows if (r.cells or [""])[0].strip()],
                "unanswered": len(unanswered),
            })
    return out


def document_structure_stage(ctx) -> None:
    """Пустые разделы, заглушки, незаполненные таблицы и чек-листы — без модели, по структуре документа."""
    from reqcheck.ingest.markdown import clean_inline
    from reqcheck.stages.lint import lint_text

    doc = ctx.doc
    found: list[Finding] = []

    def add(criterion, severity, title, block, explanation, recommendation, quote=None):
        q = quote or clean_inline(block.text)
        m, loc = ctx.locator.locate(q, hint_line=block.line_start)
        found.append(Finding(
            fid=temp_fid(), scope="set", criterion=criterion, severity=severity, title=title,
            quote=q, location=loc if m.found else ctx.locator.location(block.line_start, block.line_end),
            requirement_ids=[], explanation=explanation, recommendation=recommendation, question="",
            origin="structure", quote_verified=m.found,
        ))

    # 1. Заглушки вместо содержимого раздела
    for b in doc.blocks:
        if b.kind != BlockKind.paragraph:
            continue
        text = clean_inline(b.text)
        if len(text) <= 80 and any(h.category == "незавершённость" for h in lint_text(text)):
            sec = _section_name(b.section_path, doc.name)
            add("set_complete", Severity.major, f"Раздел «{b.section_path[-1] if b.section_path else sec}» "
                f"не заполнен: вместо содержания заглушка", b,
                f"В разделе «{sec}» вместо требований стоит заглушка «{text}». Раздел обязателен по структуре "
                "документа; пока он не заполнен, документ нельзя считать полным.",
                "Заполнить раздел содержательно или явно указать, что он не требуется, с обоснованием.")

    # 2. Заголовки без содержимого (пустые разделы)
    heads = [b for b in doc.blocks if b.kind == BlockKind.heading]
    for i, h in enumerate(heads):
        nxt = heads[i + 1] if i + 1 < len(heads) else None
        if nxt is not None and (nxt.heading_level or 9) > (h.heading_level or 9):
            continue  # у раздела есть подразделы
        end = nxt.line_start - 1 if nxt else len(doc.lines)
        content = [b for b in doc.blocks_in_lines(h.line_end + 1, end) if b.kind != BlockKind.heading]
        if not content and (h.heading_level or 1) > 1:
            add("set_complete", Severity.major, f"Раздел «{h.text}» пуст", h,
                f"Под заголовком «{h.text}» нет содержимого.", "Заполнить раздел или удалить его.", quote=h.text)

    # 3. Таблицы, все строки данных которых пусты (например, блок согласования)
    by_table: dict[str, list] = defaultdict(list)
    headers: dict[str, object] = {}
    for b in doc.blocks:
        if b.table_id and b.kind == BlockKind.table_row:
            by_table[b.table_id].append(b)
        elif b.table_id and b.kind == BlockKind.table_header:
            headers[b.table_id] = b
    for tid in list(headers):
        by_table.setdefault(tid, [])
    for tid, rows in by_table.items():
        hdr = headers.get(tid) or (rows[0] if rows else None)
        if hdr is None:
            continue
        sec = _section_name(hdr.section_path, doc.name)
        hdr_cells = [c for c in (getattr(hdr, "cells", None) or []) if c]
        if all(not any((c or "").strip() for c in (r.cells or [])) for r in rows):
            add("set_feasible", Severity.major, f"Таблица в разделе «{sec}» не заполнена", hdr,
                f"Таблица{f' ({chr(44).join(hdr_cells)})' if hdr_cells else ''} в разделе «{sec}» "
                "содержит только пустые строки.",
                "Заполнить таблицу (ответственные, согласования) до передачи документа в разработку.",
                quote=" | ".join(hdr_cells) or None)
            continue
        # строки, где заполнен только первый столбец (например, роль без ФИО и даты согласования)
        width = max((len(r.cells or []) for r in rows), default=0)
        stubs = [r for r in rows if width >= 3 and r.cells and r.cells[0].strip()
                 and not any((c or "").strip() for c in r.cells[1:])]
        if stubs:
            names = ", ".join(f"«{clean_inline(r.cells[0])}»" for r in stubs)
            add("set_feasible", Severity.major,
                f"Таблица в разделе «{sec}» заполнена не полностью: пустые строки {names}", stubs[0],
                f"В таблице{f' ({chr(44).join(hdr_cells)})' if hdr_cells else ''} раздела «{sec}» для строк "
                f"{names} заполнен только первый столбец, остальные данные отсутствуют.",
                "Заполнить недостающие данные (ответственные лица, даты, согласования).",
                quote=clean_inline(stubs[0].cells[0]))

    # 3б. Заглушки в ячейках таблиц (TBD, «уточняется» и т. п.)
    for b in doc.blocks:
        if b.kind != BlockKind.table_row:
            continue
        for c in b.cells or []:
            cell = clean_inline(c)
            if cell and len(cell) <= 120 and any(h.category == "незавершённость" for h in lint_text(cell)):
                sec = _section_name(b.section_path, doc.name)
                add("set_complete", Severity.major, f"В разделе «{sec}» вместо содержания заглушка: «{cell}»", b,
                    f"Ячейка таблицы раздела «{sec}» содержит заглушку «{cell}»: значение не определено, "
                    "реализовать и проверить это правило нельзя.",
                    "Заполнить значение или указать срок и ответственного за его определение.", quote=cell)
                break

    # 4. Чек-листы с неотмеченными вариантами ответа
    checklists = find_checklists(doc)
    ctx.data["checklists"] = checklists
    for cl in checklists:
        first = cl["rows"][0]
        sec = _section_name(first.section_path, doc.name)
        add("set_validatable", Severity.major,
            f"Чек-лист «{sec}» не заполнен: {plural(cl['unanswered'], 'пункт', 'пункта', 'пунктов')} без отметок",
            first,
            f"В таблице раздела «{sec}» у {cl['unanswered']} из {len(cl['rows'])} пунктов оставлены варианты ответа "
            "шаблона («Да / Нет») без выбора. Документ формально не прошёл ревью по этому чек-листу.",
            "Провести ревью и проставить отметки по каждому пункту с примечаниями.",
            quote=clean_inline(first.cells[0]) if first.cells else None)

    ctx.report.findings.extend(found)
    ctx.log(f"Структура документа: замечаний — {len(found)}, чек-листов найдено — {len(checklists)}")


def plural(n: int, one: str, few: str, many: str) -> str:
    """Число с существительным в правильной форме: 1 пункт, 3 пункта, 14 пунктов."""
    if n % 10 == 1 and n % 100 != 11:
        w = one
    elif 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        w = few
    else:
        w = many
    return f"{n} {w}"
