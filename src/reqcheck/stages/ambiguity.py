"""Этап 3б. Целевой поиск двусмысленностей (ISO/IEC/IEEE 29148, 5.2.5 и 5.2.7).

Общая проверка по десяти критериям хорошо находит пропуски и противоречия, но пропускает тонкую
двусмысленность отдельных слов. Этот проход смотрит только на неё: модель обязана назвать минимум
две конкретные трактовки оборота — без второй трактовки замечание не принимается.
Замечания, совпадающие с уже найденными на этапе 3 (то же требование, пересекающаяся цитата),
не дублируются.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from reqcheck.locate import normalize
from reqcheck.models import CriterionAssessment, Finding, Requirement, Severity, Verdict
from reqcheck.prompts import render
from reqcheck.stages.common import anchor_quote, parallel_map, req_brief, temp_fid, valid_rids
from reqcheck.stages.item_check import make_batches

BATCH_SIZE = 10


class AmbiguityFinding(BaseModel):
    rid: str
    criterion: Literal["unambiguous", "verifiable"]
    severity: Severity
    title: str = Field(description="Суть одной фразой, до 15 слов")
    quote: str = Field(description="Дословно сам неоднозначный оборот или короткая фраза с ним")
    line: int
    interpretations: list[str] = Field(description="Минимум две конкретные трактовки")
    consequence: str
    recommendation: str
    question: str
    related_ids: list[str] = Field(default_factory=list)


class AmbiguityBatch(BaseModel):
    findings: list[AmbiguityFinding]


def ambiguity_stage(ctx) -> None:
    reqs = ctx.report.requirements
    if not reqs:
        return
    system = render("ambiguity_system.md")
    all_briefs = [req_brief(r) for r in reqs]
    text = ctx.doc.numbered_text()
    by_rid = {r.rid: r for r in reqs}

    def run_batch(args: tuple[int, list[Requirement]]) -> AmbiguityBatch:
        i, batch = args
        user = render("ambiguity_user.md", doc_name=ctx.doc.name, text=text, all_reqs=all_briefs,
                      batch=[req_brief(r) for r in batch])
        return ctx.llm.call(f"ambiguity-{i:02d}-{batch[0].rid}-{batch[-1].rid}", system, user, AmbiguityBatch)

    batches = make_batches(reqs, size=BATCH_SIZE)
    ctx.log(f"Поиск двусмысленностей: пакетов — {len(batches)}")
    results = parallel_map(run_batch, list(enumerate(batches, 1)), ctx.settings.concurrency)

    index = {(a.requirement_id, a.criterion): a for a in ctx.report.assessments}
    added = skipped = 0
    for res in results:
        for af in res.findings:
            req = by_rid.get(af.rid.strip())
            if req is None:
                continue
            interps = [x.strip() for x in af.interpretations if x.strip()]
            if af.criterion == "unambiguous" and len(interps) < 2:
                skipped += 1  # без второй трактовки двусмысленность не доказана
                continue
            quote, loc, verified = anchor_quote(ctx, af.quote, af.line, req)
            if _duplicate(ctx, req.rid, quote):
                skipped += 1
                continue
            explanation = af.consequence.strip()
            if interps:
                explanation = "Возможные трактовки: " + "; ".join(
                    f"({i}) {t.rstrip('.')}" for i, t in enumerate(interps, 1)) + ". " + explanation
            f = Finding(
                fid=temp_fid(),
                scope="item",
                criterion=af.criterion,
                severity=af.severity,
                title=af.title.strip().rstrip("."),
                quote=quote,
                location=loc,
                requirement_ids=[req.rid, *[x for x in valid_rids(ctx, af.related_ids) if x != req.rid]],
                explanation=explanation,
                recommendation=af.recommendation.strip(),
                question=af.question.strip(),
                origin="llm-ambiguity",
                quote_verified=verified,
            )
            ctx.report.findings.append(f)
            a = index.get((req.rid, af.criterion))
            if a is None:
                a = index[(req.rid, af.criterion)] = CriterionAssessment(
                    requirement_id=req.rid, criterion=af.criterion, verdict=Verdict.violation)
                ctx.report.assessments.append(a)
            if a.verdict != Verdict.violation:
                a.verdict = Verdict.violation
                a.note = "двусмысленный оборот: " + af.quote.strip()[:60]
            a.finding_ids.append(f.fid)
            added += 1
    ctx.log(f"Поиск двусмысленностей: новых замечаний — {added}, отсеяно как дубли/недоказанные — {skipped}")


def _duplicate(ctx, rid: str, quote: str) -> bool:
    """То же требование и пересекающаяся цитата по критериям однозначности/проверяемости — дубль."""
    q = normalize(quote)
    for f in ctx.report.findings:
        if not f.requirement_ids or f.requirement_ids[0] != rid:
            continue
        if f.criterion not in ("unambiguous", "verifiable"):
            continue
        fq = normalize(f.quote)
        if q and fq and (q in fq or fq in q):
            return True
    return False
