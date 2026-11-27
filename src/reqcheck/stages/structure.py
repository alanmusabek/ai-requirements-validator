"""Детерминированные (без модели) проверки, вытекающие из структуры документа и нарезки."""

from __future__ import annotations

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
