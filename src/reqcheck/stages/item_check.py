"""Этап 3. Проверка каждого требования по критериям ISO/IEC/IEEE 29148 (5.2.5) и IEEE 830 (4.3).

Требования проверяются пакетами (соседние требования одного раздела вместе — так модель видит
контекст), документ передаётся целиком. Для каждого требования модель даёт вердикт по каждому
критерию и список замечаний с дословной цитатой. Затем ответ сверяется программно:
- цитата замечания ищется в документе (не нашлась — берётся цитата требования);
- вердикт «нарушение» без замечания понижается до «требует уточнения»;
- замечание по критерию с вердиктом «соответствует» переводит вердикт в «нарушение»;
- требования, пропущенные моделью, перепроверяются отдельным запросом.
Отсутствие собственных идентификаторов оценивается одним сводным замечанием, а не по каждому требованию.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from reqcheck.criteria import load_catalog
from reqcheck.models import (
    CriterionAssessment,
    Finding,
    Requirement,
    Severity,
    Verdict,
)
from reqcheck.prompts import render
from reqcheck.stages.common import anchor_quote, parallel_map, req_brief, temp_fid, valid_rids

BATCH_SIZE = 8

_CATALOG = load_catalog()
ITEM_KEYS: tuple[str, ...] = tuple(c.key for c in _CATALOG.item)
ItemKey = Literal.__getitem__(ITEM_KEYS)  # type: ignore[attr-defined]


class LLMVerdict(BaseModel):
    criterion: ItemKey  # type: ignore[valid-type]
    verdict: Verdict
    note: str = Field(description="3–15 слов: почему такой вердикт")


class LLMFinding(BaseModel):
    criterion: ItemKey  # type: ignore[valid-type]
    severity: Severity
    title: str
    quote: str
    line: int
    explanation: str
    recommendation: str
    question: str
    related_ids: list[str] = Field(default_factory=list)


class LLMItemResult(BaseModel):
    rid: str
    verdicts: list[LLMVerdict]
    findings: list[LLMFinding] = Field(default_factory=list)


class LLMItemBatch(BaseModel):
    results: list[LLMItemResult]


def make_batches(reqs: list[Requirement], size: int = BATCH_SIZE) -> list[list[Requirement]]:
    """Пакеты по порядку документа; новый пакет начинается на границе раздела, если текущий заполнен наполовину."""
    batches: list[list[Requirement]] = []
    cur: list[Requirement] = []
    for r in reqs:
        section = tuple(r.location.section_path)
        if cur and (len(cur) >= size or (tuple(cur[-1].location.section_path) != section and len(cur) >= size // 2)):
            batches.append(cur)
            cur = []
        cur.append(r)
    if cur:
        batches.append(cur)
    return batches


def item_check_stage(ctx) -> None:
    reqs = ctx.report.requirements
    if not reqs:
        return
    system = render("item_system.md", criteria=_CATALOG.item, severity=_CATALOG.severity_guidance)
    all_briefs = [req_brief(r) for r in reqs]
    lint = ctx.data.get("lint", {})
    text = ctx.doc.numbered_text()

    def run_batch(args: tuple[int, list[Requirement]]) -> tuple[list[Requirement], LLMItemBatch]:
        i, batch = args
        briefs = []
        for r in batch:
            b = req_brief(r)
            b["lint"] = lint.get(r.rid, [])
            briefs.append(b)
        user = render("item_user.md", doc_name=ctx.doc.name, text=text, all_reqs=all_briefs, batch=briefs)
        label = f"item-{i:02d}-{batch[0].rid}-{batch[-1].rid}"
        return batch, ctx.llm.call(label, system, user, LLMItemBatch)

    batches = make_batches(reqs)
    ctx.log(f"Проверка требований: {len(reqs)} требований, пакетов — {len(batches)}")
    results = parallel_map(run_batch, list(enumerate(batches, 1)), ctx.settings.concurrency)

    by_rid: dict[str, LLMItemResult] = {}
    for _, res in results:
        for item in res.results:
            by_rid.setdefault(item.rid.strip(), item)

    missing = [r for r in reqs if r.rid not in by_rid]
    if missing:
        ctx.log(f"Модель пропустила требования {', '.join(r.rid for r in missing)} — повторная проверка")
        for _, res in parallel_map(run_batch, [(100 + k, [r]) for k, r in enumerate(missing)],
                                   ctx.settings.concurrency):
            for item in res.results:
                by_rid.setdefault(item.rid.strip(), item)

    for r in reqs:
        item = by_rid.get(r.rid)
        if item is None:
            ctx.report.notes.append(f"Требование {r.rid} не удалось проверить: модель не вернула результат.")
            continue
        apply_item_result(ctx, r, item)

    add_identifier_finding(ctx)
    n_find = sum(1 for f in ctx.report.findings if f.scope == "item")
    ctx.log(f"Проверка требований: замечаний — {n_find}")


def apply_item_result(ctx, req: Requirement, item: LLMItemResult) -> None:
    verdicts: dict[str, CriterionAssessment] = {}
    for v in item.verdicts:
        if v.criterion not in verdicts:
            verdicts[v.criterion] = CriterionAssessment(
                requirement_id=req.rid, criterion=v.criterion, verdict=v.verdict, note=v.note.strip())

    for lf in item.findings:
        quote, loc, verified = anchor_quote(ctx, lf.quote, lf.line, req)
        f = Finding(
            fid=temp_fid(),
            scope="item",
            criterion=lf.criterion,
            severity=lf.severity,
            title=lf.title.strip().rstrip("."),
            quote=quote,
            location=loc,
            requirement_ids=[req.rid, *[x for x in valid_rids(ctx, lf.related_ids) if x != req.rid]],
            explanation=lf.explanation.strip(),
            recommendation=lf.recommendation.strip(),
            question=lf.question.strip(),
            origin="llm",
            quote_verified=verified,
        )
        ctx.report.findings.append(f)
        a = verdicts.get(lf.criterion)
        if a is None or a.verdict in (Verdict.ok, Verdict.na):
            a = verdicts[lf.criterion] = CriterionAssessment(
                requirement_id=req.rid, criterion=lf.criterion, verdict=Verdict.violation,
                note=(a.note if a else ""))
        a.finding_ids.append(f.fid)

    for a in verdicts.values():
        if a.verdict == Verdict.violation and not a.finding_ids:
            a.verdict = Verdict.unclear  # нарушение без доказательства в отчёт как нарушение не идёт

    missing = [k for k in ITEM_KEYS if k not in verdicts]
    if missing:
        ctx.report.notes.append(f"{req.rid}: модель не дала вердикт по критериям {', '.join(missing)}.")
    ctx.report.assessments.extend(verdicts[k] for k in ITEM_KEYS if k in verdicts)


def add_identifier_finding(ctx) -> None:
    """Одно сводное замечание о требованиях без собственных идентификаторов в документе."""
    reqs = ctx.report.requirements
    without = [r for r in reqs if not r.source_id]
    if not without:
        return
    share = len(without) / len(reqs)
    f = Finding(
        fid=temp_fid(),
        scope="set",
        criterion="traceable",
        severity=Severity.major if share >= 0.5 else Severity.minor,
        title=f"У {len(without)} из {len(reqs)} требований нет собственного идентификатора в документе",
        quote=without[0].quote,
        location=without[0].location,
        requirement_ids=[r.rid for r in without],
        explanation=(
            "На эти требования нельзя однозначно сослаться из дизайна, тест-кейсов и замечаний ревью: "
            "идентификаторы в отчёте (R-…) присвоены агентом и не существуют в самом документе. "
            f"Затронуты требования: {', '.join(r.rid for r in without)}."
        ),
        recommendation="Присвоить каждому требованию, критерию приёмки и элементу спецификации API "
                       "уникальный устойчивый идентификатор (например, НФТ-1, ДАН-1, КП-1, API-1).",
        question="Какую схему идентификаторов использовать для требований вне раздела функциональных требований?",
        origin="structure",
        quote_verified=without[0].quote_verified,
    )
    ctx.report.findings.append(f)
    index = {(a.requirement_id, a.criterion): a for a in ctx.report.assessments}
    for r in without:
        a = index.get((r.rid, "traceable"))
        if a is None:
            a = CriterionAssessment(requirement_id=r.rid, criterion="traceable", verdict=Verdict.violation)
            ctx.report.assessments.append(a)
        a.verdict = Verdict.violation
        if f.fid not in a.finding_ids:
            a.finding_ids.append(f.fid)
        if not a.note:
            a.note = "нет идентификатора в документе"
