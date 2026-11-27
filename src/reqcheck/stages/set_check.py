"""Этап 4. Проверка набора требований целиком (ISO/IEC/IEEE 29148, 5.2.6; IEEE 830, 4.3).

set_issues_stage (1 запрос) — дефекты набора: противоречия между частями документа, пропуски,
  терминология, выполнимость, модифицируемость и ранжирование.
set_assess_stage (1 запрос, после верификации) — вердикты по критериям набора, трассировка
  требований к критериям приёмки, ответы на чек-лист ревью из самого документа.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from reqcheck.criteria import load_catalog
from reqcheck.models import (
    ChecklistAnswer,
    Finding,
    ReqType,
    SetAssessment,
    Severity,
    TraceRow,
    Verdict,
)
from reqcheck.prompts import render
from reqcheck.stages.common import anchor_quote, req_brief, temp_fid, valid_rids

_CATALOG = load_catalog()
SET_KEYS: tuple[str, ...] = tuple(c.key for c in _CATALOG.set)
SetKey = Literal.__getitem__(SET_KEYS)  # type: ignore[attr-defined]

# Требования, для которых строится трассировка к критериям приёмки
TRACE_TYPES = {ReqType.business, ReqType.functional, ReqType.nonfunctional, ReqType.data,
               ReqType.integration, ReqType.interface, ReqType.constraint}


# ───────────────────────── Дефекты набора ─────────────────────────


class SetFindingLLM(BaseModel):
    criterion: SetKey  # type: ignore[valid-type]
    severity: Severity
    title: str
    quote: str
    line: int
    related_ids: list[str] = Field(default_factory=list)
    explanation: str
    recommendation: str
    question: str


class SetIssues(BaseModel):
    findings: list[SetFindingLLM]


def _finding_brief(f: Finding) -> dict:
    rids = ", ".join(f.requirement_ids[:6]) + (" …" if len(f.requirement_ids) > 6 else "")
    return {"fid": f.fid, "criterion": f.criterion, "severity": f.severity.value, "title": f.title,
            "rids": rids or "документ"}


def set_issues_stage(ctx) -> None:
    reqs = ctx.report.requirements
    system = render("set_issues_system.md", criteria=_CATALOG.set, severity=_CATALOG.severity_guidance)
    user = render(
        "set_issues_user.md",
        doc_name=ctx.doc.name,
        text=ctx.doc.numbered_text(),
        all_reqs=[req_brief(r) for r in reqs],
        existing=[_finding_brief(f) for f in ctx.report.findings],
    )
    res = ctx.llm.call("set-issues", system, user, SetIssues)
    by_rid = {r.rid: r for r in reqs}
    n = 0
    for sf in res.findings:
        rids = valid_rids(ctx, sf.related_ids)
        fallback = by_rid[rids[0]] if rids else None
        quote, loc, verified = anchor_quote(ctx, sf.quote, sf.line, fallback)
        if loc is None:
            ctx.report.notes.append(f"Замечание к набору отброшено: цитата не найдена («{sf.quote[:80]}»).")
            continue
        ctx.report.findings.append(Finding(
            fid=temp_fid(), scope="set", criterion=sf.criterion, severity=sf.severity,
            title=sf.title.strip().rstrip("."), quote=quote, location=loc, requirement_ids=rids,
            explanation=sf.explanation.strip(), recommendation=sf.recommendation.strip(),
            question=sf.question.strip(), origin="llm-set", quote_verified=verified,
        ))
        n += 1
    ctx.log(f"Проверка набора: новых замечаний — {n}")


# ───────────────────────── Оценки набора, трассировка, чек-лист ─────────────────────────


class SetAssessLLM(BaseModel):
    criterion: SetKey  # type: ignore[valid-type]
    verdict: Verdict
    summary: str
    finding_ids: list[str] = Field(default_factory=list)


class TraceLLM(BaseModel):
    rid: str
    covered_by: list[str] = Field(default_factory=list)
    note: str = ""


class ChecklistLLM(BaseModel):
    item: str
    answer: Literal["Да", "Нет", "Не требуется", "Недостаточно данных"]
    rationale: str
    finding_ids: list[str] = Field(default_factory=list)


class SetAssessResult(BaseModel):
    assessments: list[SetAssessLLM]
    traceability: list[TraceLLM] = Field(default_factory=list)
    checklist: list[ChecklistLLM] = Field(default_factory=list)


def set_assess_stage(ctx) -> None:
    rep = ctx.report
    reqs = rep.requirements
    trace_reqs = [r for r in reqs if r.type in TRACE_TYPES]
    acceptance = [r for r in reqs if r.type == ReqType.acceptance]
    checklist_items = [item for cl in ctx.data.get("checklists", []) for item in cl["items"]]

    system = render("set_assess_system.md", criteria=_CATALOG.set, checklist=bool(checklist_items))
    user = render(
        "set_assess_user.md",
        doc_name=ctx.doc.name,
        text=ctx.doc.numbered_text(),
        all_reqs=[req_brief(r) for r in reqs],
        findings=[_finding_brief(f) for f in rep.findings],
        trace_rids=[r.rid for r in trace_reqs],
        acceptance_rids=[r.rid for r in acceptance],
        checklist=checklist_items,
    )
    res = ctx.llm.call("set-assess", system, user, SetAssessResult)

    known_f = {f.fid for f in rep.findings}
    by_crit = {a.criterion: a for a in res.assessments}
    for c in _CATALOG.set:
        a = by_crit.get(c.key)
        fids = [x for x in (a.finding_ids if a else []) if x in known_f]
        # вердикт согласуется с замечаниями: есть замечания по критерию — значит нарушение
        own = [f.fid for f in rep.findings if f.scope == "set" and f.criterion == c.key]
        fids = list(dict.fromkeys(fids + own))
        verdict = a.verdict if a else Verdict.unclear
        if own and verdict in (Verdict.ok, Verdict.na):
            verdict = Verdict.violation
        if verdict == Verdict.violation and not fids:
            verdict = Verdict.unclear
        rep.set_assessments.append(SetAssessment(
            criterion=c.key, verdict=verdict,
            summary=(a.summary.strip() if a else "Модель не дала оценку по этому критерию."),
            finding_ids=fids,
        ))

    acc_ids = {r.rid for r in acceptance}
    trace_by = {t.rid.strip(): t for t in res.traceability}
    for r in trace_reqs:
        t = trace_by.get(r.rid)
        covered = [x for x in (t.covered_by if t else []) if x in acc_ids]
        rep.traceability.append(TraceRow(requirement_id=r.rid, covered_by=covered,
                                         note=(t.note.strip() if t else "")))

    answers = {_norm(c.item): c for c in res.checklist}
    for item in checklist_items:
        c = answers.get(_norm(item))
        if c is None:
            rep.checklist.append(ChecklistAnswer(item=item, answer="Недостаточно данных",
                                                 rationale="Модель не дала ответ на этот пункт."))
            continue
        rep.checklist.append(ChecklistAnswer(
            item=item, answer=c.answer, rationale=c.rationale.strip(),
            finding_ids=[x for x in c.finding_ids if x in known_f]))

    _coverage_finding(ctx, trace_reqs, acceptance)
    ctx.log(f"Оценка набора: критериев — {len(rep.set_assessments)}, трассировка — {len(rep.traceability)}, "
            f"пунктов чек-листа — {len(rep.checklist)}")


def _norm(s: str) -> str:
    from reqcheck.locate import normalize

    return normalize(s)


def _coverage_finding(ctx, trace_reqs, acceptance) -> None:
    """Сводное замечание о требованиях, не покрытых ни одним критерием приёмки (по трассировке)."""
    rep = ctx.report
    uncovered = [t.requirement_id for t in rep.traceability if not t.covered_by]
    if not trace_reqs or not uncovered:
        return
    share = len(uncovered) / len(trace_reqs)
    first = next(r for r in rep.requirements if r.rid == uncovered[0])
    anchor = acceptance[0] if acceptance else first
    f = Finding(
        fid=temp_fid(), scope="set", criterion="set_validatable",
        severity=Severity.critical if share >= 0.5 else Severity.major,
        title=f"Критериями приёмки не покрыто {len(uncovered)} из {len(trace_reqs)} требований",
        quote=anchor.quote, location=anchor.location, requirement_ids=uncovered,
        explanation=(
            f"По трассировке ни один критерий приёмки не проверяет требования: {', '.join(uncovered)}. "
            f"Всего критериев приёмки в документе: {len(acceptance)}. Без них нельзя однозначно принять "
            "реализацию: тестировщикам придётся самим придумывать ожидаемые результаты."
        ),
        recommendation="Добавить критерии приёмки (исходные условия — действие — ожидаемый результат) для каждого "
                       "непокрытого требования, включая граничные значения и негативные сценарии.",
        question="Кто и когда дополнит критерии приёмки для непокрытых требований?",
        origin="structure", quote_verified=anchor.quote_verified,
    )
    rep.findings.append(f)
    for s in rep.set_assessments:
        if s.criterion == "set_validatable":
            s.finding_ids.append(f.fid)
            if s.verdict in (Verdict.ok, Verdict.na, Verdict.unclear):
                s.verdict = Verdict.violation
