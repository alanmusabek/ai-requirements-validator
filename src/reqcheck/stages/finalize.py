"""Завершающий этап: окончательная нумерация замечаний F-001… в порядке документа.

Во время работы этапы используют временные ID (T00001…). Здесь они заменяются на окончательные
во всех местах отчёта: оценках, трассировке, чек-листе, итогах и текстах.
"""

from __future__ import annotations

import re

from reqcheck.models import Severity

_SEV = {Severity.critical: 0, Severity.major: 1, Severity.minor: 2}
_TMP = re.compile(r"\bT\d{5}\b")


def finalize_stage(ctx) -> None:
    rep = ctx.report
    order = sorted(
        rep.findings,
        key=lambda f: (
            0 if f.scope == "item" else 1,
            f.location.line_start if f.location else 10**9,
            _SEV[f.severity],
            f.criterion,
        ),
    )
    mapping = {f.fid: f"F-{i:03d}" for i, f in enumerate(order, 1)}
    for f in rep.findings:
        f.fid = mapping[f.fid]
    rep.findings = sorted(rep.findings, key=lambda f: f.fid)

    def remap(ids: list[str]) -> list[str]:
        return list(dict.fromkeys(mapping[i] for i in ids if i in mapping))

    def sub(text: str) -> str:
        return _TMP.sub(lambda m: mapping.get(m.group(0), m.group(0)), text)

    for a in rep.assessments:
        a.finding_ids = remap(a.finding_ids)
    for s in rep.set_assessments:
        s.finding_ids = remap(s.finding_ids)
        s.summary = sub(s.summary)
    for c in rep.checklist:
        c.finding_ids = remap(c.finding_ids)
        c.rationale = sub(c.rationale)
    for x in rep.rejected:
        x.duplicate_of = mapping.get(x.duplicate_of) if x.duplicate_of else None
        x.reason = sub(x.reason)
    for f in rep.findings:
        f.explanation = sub(f.explanation)
    if rep.conclusion:
        rep.conclusion.rationale = sub(rep.conclusion.rationale)
        rep.conclusion.priorities = [sub(p) for p in rep.conclusion.priorities]
        rep.conclusion.questions = [sub(q) for q in rep.conclusion.questions]
