"""Этап 5. Независимая перепроверка замечаний (самоконтроль агента).

Отдельный запрос с ролью «независимый старший ревьюер» перепроверяет каждое замечание по тексту
документа: оставить, снять как неверное или объединить с дублем; заново выставляет серьёзность по
единой шкале. Детерминированные замечания (структура документа) не перепроверяются — они доказаны
программно. Снятые замечания сохраняются в отчёте с причиной.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from reqcheck.criteria import load_catalog
from reqcheck.models import Finding, RejectedFinding, Severity, Verdict
from reqcheck.prompts import render
from reqcheck.stages.common import req_brief

MAX_PER_CALL = 90  # все замечания в одном запросе — чтобы видеть дубли между ними


class Decision(BaseModel):
    fid: str
    decision: Literal["keep", "drop", "duplicate"]
    duplicate_of: str | None = None
    severity: Severity
    reason: str = Field(default="", description="Одно предложение; обязательно для drop и duplicate")


class VerifyResult(BaseModel):
    decisions: list[Decision]


def _brief(f: Finding) -> dict:
    expl = f.explanation if len(f.explanation) <= 600 else f.explanation[:600] + " …"
    return {
        "fid": f.fid, "criterion": f.criterion, "severity": f.severity.value, "title": f.title,
        "quote": f.quote if len(f.quote) <= 300 else f.quote[:300] + " …",
        "line": f.location.line_start if f.location else "—",
        "rids": ", ".join(f.requirement_ids[:6]) or "документ",
        "explanation": expl,
    }


def verify_stage(ctx) -> None:
    rep = ctx.report
    to_check = [f for f in rep.findings if f.origin != "structure"]
    if not to_check:
        return
    system = render("verify_system.md", severity=load_catalog().severity_guidance)
    decisions: dict[str, Decision] = {}
    for i in range(0, len(to_check), MAX_PER_CALL):
        part = to_check[i:i + MAX_PER_CALL]
        user = render("verify_user.md", doc_name=ctx.doc.name, text=ctx.doc.numbered_text(),
                      all_reqs=[req_brief(r) for r in rep.requirements], findings=[_brief(f) for f in part])
        res = ctx.llm.call(f"verify-{i // MAX_PER_CALL + 1}", system, user, VerifyResult)
        for d in res.decisions:
            decisions.setdefault(d.fid.strip(), d)
    apply_decisions(ctx, decisions)


def apply_decisions(ctx, decisions: dict[str, Decision]) -> None:
    rep = ctx.report
    by_fid = {f.fid: f for f in rep.findings}

    def final_target(fid: str, seen: set[str] | None = None) -> str | None:
        """Куда в итоге сливается дубль (цепочки дублей разворачиваются)."""
        seen = seen or set()
        d = decisions.get(fid)
        if fid in seen or fid not in by_fid:
            return None
        if d is None or d.decision == "keep":
            return fid
        if d.decision == "duplicate" and d.duplicate_of:
            seen.add(fid)
            return final_target(d.duplicate_of.strip(), seen)
        return None

    removed: dict[str, str | None] = {}  # fid -> куда слит (None — снят)
    dropped = dup = resev = 0
    for f in list(rep.findings):
        d = decisions.get(f.fid)
        if d is None or f.origin == "structure":
            continue
        if d.decision == "keep":
            if d.severity != f.severity:
                f.severity = d.severity
                resev += 1
            continue
        target = final_target(d.duplicate_of.strip()) if d.decision == "duplicate" and d.duplicate_of else None
        if d.decision == "duplicate" and (target is None or target == f.fid):
            continue  # дубль «самого себя» или без живой цели — оставляем замечание
        removed[f.fid] = target
        rep.rejected.append(RejectedFinding(
            title=f.title, criterion=f.criterion, requirement_ids=f.requirement_ids,
            decision="duplicate" if target else "drop",
            reason=d.reason.strip() or ("Повторяет другое замечание." if target else "Не подтверждено текстом."),
            duplicate_of=target,
        ))
        if target:
            t = by_fid[target]
            for rid in f.requirement_ids:
                if rid not in t.requirement_ids:
                    t.requirement_ids.append(rid)
            dup += 1
        else:
            dropped += 1

    rep.findings = [f for f in rep.findings if f.fid not in removed]

    # переносим ссылки в оценках критериев
    for a in rep.assessments:
        new_ids: list[str] = []
        for fid in a.finding_ids:
            if fid in removed:
                if removed[fid] and removed[fid] not in new_ids:
                    new_ids.append(removed[fid])
            elif fid not in new_ids:
                new_ids.append(fid)
        a.finding_ids = new_ids
        if a.verdict == Verdict.violation and not a.finding_ids:
            a.verdict = Verdict.ok
            a.note = "замечание снято при перепроверке"
    ctx.log(f"Перепроверка: снято {dropped}, объединено дублей {dup}, изменена серьёзность у {resev}; "
            f"осталось замечаний — {len(rep.findings)}")
