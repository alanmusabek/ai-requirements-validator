"""Этап 6. Итог: вердикт по формальному правилу + обоснование, приоритеты и вопросы (1 запрос).

Вердикт выносит код, а не модель, — правило воспроизводимо и указано в отчёте:
- есть хотя бы один критичный дефект → нельзя начинать разработку и тестирование;
- критичных нет, но есть существенные → можно с оговорками (сначала устранить существенные);
- иначе → можно начинать.
"""

from __future__ import annotations

from collections import Counter

from pydantic import BaseModel, Field

from reqcheck.models import READINESS_RU, Conclusion, Readiness, Severity
from reqcheck.prompts import render

RULE_TEXT = (
    "если есть хотя бы один критичный дефект (противоречие, непроверяемое ключевое требование, отсутствующий "
    "обязательный интерфейс или данные, дефект безопасности) — начинать разработку и тестирование нельзя; "
    "если критичных нет, но есть существенные — можно с оговорками; иначе — можно."
)


class ConclusionLLM(BaseModel):
    rationale: str
    priorities: list[str] = Field(default_factory=list)
    questions: list[str] = Field(default_factory=list)


def readiness_by_rule(counts: Counter) -> Readiness:
    if counts[Severity.critical] > 0:
        return Readiness.not_ready
    if counts[Severity.major] > 0:
        return Readiness.ready_with_remarks
    return Readiness.ready


def conclusion_stage(ctx) -> None:
    rep = ctx.report
    counts = Counter(f.severity for f in rep.findings)
    readiness = readiness_by_rule(counts)
    rule = (f"Критичных дефектов: {counts[Severity.critical]}, существенных: {counts[Severity.major]}. "
            f"Правило агента: {RULE_TEXT}")
    important = [f for f in rep.findings if f.severity in (Severity.critical, Severity.major)]
    important.sort(key=lambda f: (0 if f.severity == Severity.critical else 1, f.fid))

    if not important:
        rep.conclusion = Conclusion(readiness=readiness, rule=rule,
                                    rationale="Критичных и существенных дефектов не выявлено.")
        return

    system = render("conclusion_system.md")
    user = render(
        "conclusion_user.md",
        doc_name=ctx.doc.name, n_reqs=len(rep.requirements), n_findings=len(rep.findings),
        n_crit=counts[Severity.critical], n_major=counts[Severity.major], n_minor=counts[Severity.minor],
        readiness=READINESS_RU[readiness], rule=RULE_TEXT,
        findings=[{"fid": f.fid, "criterion": f.criterion, "severity": f.severity.value, "title": f.title,
                   "rids": ", ".join(f.requirement_ids[:6]) or "документ", "question": f.question}
                  for f in important],
    )
    res = ctx.llm.call("conclusion", system, user, ConclusionLLM)
    rep.conclusion = Conclusion(
        readiness=readiness, rule=rule, rationale=res.rationale.strip(),
        priorities=[p.strip() for p in res.priorities if p.strip()],
        questions=[q.strip() for q in res.questions if q.strip()],
    )
    ctx.log(f"Итог: {READINESS_RU[readiness]}")
