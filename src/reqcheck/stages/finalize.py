"""Завершающий этап: окончательная нумерация замечаний F-001… в порядке документа."""

from __future__ import annotations

from reqcheck.models import Severity

_SEV = {Severity.critical: 0, Severity.major: 1, Severity.minor: 2}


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
    mapping: dict[str, str] = {}
    for i, f in enumerate(order, 1):
        mapping[f.fid] = f"F-{i:03d}"
    for f in rep.findings:
        f.fid = mapping[f.fid]
    rep.findings = sorted(rep.findings, key=lambda f: f.fid)

    def remap(ids: list[str]) -> list[str]:
        return [mapping[i] for i in ids if i in mapping]

    for a in rep.assessments:
        a.finding_ids = remap(a.finding_ids)
    for s in rep.set_assessments:
        s.finding_ids = remap(s.finding_ids)
    for c in rep.checklist:
        c.finding_ids = remap(c.finding_ids)
    if rep.conclusion:
        import re

        def sub(text: str) -> str:
            return re.sub(r"\bT\d{5}\b", lambda m: mapping.get(m.group(0), m.group(0)), text)

        rep.conclusion.priorities = [sub(p) for p in rep.conclusion.priorities]
        rep.conclusion.rationale = sub(rep.conclusion.rationale)
