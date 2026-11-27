"""Оценка качества прогона агента по эталонной разметке.

Использование:
    python eval/run_eval.py <report.json> [--doc <документ>] [--golden <эталон.yaml>]

Номера строк в эталоне относятся к examples/requirements.md. Если отчёт построен по другому формату
(PDF, DOCX), строки эталона переносятся на документ отчёта через поиск текста строки.

Метрики:
  Нарезка:  покрытие обязательных мест, доля подтверждённых цитат, число требований, дубликаты ID.
  Дефекты (когда появятся замечания): полнота (recall) по эталону с учётом серьёзности,
           доля замечаний, попавших в эталонные места, ложные срабатывания на «не дефектах».
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from reqcheck.ingest import load_document  # noqa: E402
from reqcheck.ingest.markdown import clean_inline  # noqa: E402
from reqcheck.locate import QuoteLocator  # noqa: E402
from reqcheck.models import Report  # noqa: E402


class LineMapper:
    """Переводит номера строк эталона (по .md) в номера строк документа отчёта."""

    def __init__(self, golden_doc: Path, target_doc: Path) -> None:
        self.src = load_document(golden_doc)
        self.same = golden_doc.resolve() == target_doc.resolve()
        self.loc = None if self.same else QuoteLocator(load_document(target_doc))
        self._cache: dict[int, tuple[int, int] | None] = {}

    def map(self, line: int) -> tuple[int, int] | None:
        if self.same:
            return line, line
        if line not in self._cache:
            text = clean_inline(self.src.lines[line - 1]).strip("| ")
            m = self.loc.find(text) if text else None
            self._cache[line] = (m.line_start, m.line_end) if m and m.found else None
        return self._cache[line]

    def map_many(self, lines: list[int]) -> set[int]:
        out: set[int] = set()
        for ln in lines:
            r = self.map(ln)
            if r:
                out.update(range(r[0], r[1] + 1))
        return out


def _span(loc) -> set[int]:
    return set(range(loc.line_start, loc.line_end + 1)) if loc else set()


def eval_extraction(rep: Report, golden: dict, mapper: LineMapper) -> dict:
    reqs = rep.requirements
    covered_labels, missed = [], []
    for item in golden.get("expected_coverage", []):
        lines = mapper.map_many(item["lines"])
        hit = any(_span(r.location) & lines for r in reqs)
        (covered_labels if hit else missed).append(item["label"])
    sids = [r.source_id for r in reqs if r.source_id]
    dup_sids = [s for s, n in Counter(sids).items() if n > 1]
    return {
        "requirements": len(reqs),
        "coverage": f"{len(covered_labels)}/{len(covered_labels) + len(missed)}",
        "coverage_missed": missed,
        "quotes_verified": f"{sum(r.quote_verified for r in reqs)}/{len(reqs)}",
        "avg_quote_match": round(sum(r.quote_match for r in reqs) / max(1, len(reqs)), 1),
        "types": dict(Counter(r.type.value for r in reqs)),
        "source_ids": sids,
        "duplicate_source_ids": dup_sids,
        "non_requirements": len(rep.non_requirements),
    }


def eval_findings(rep: Report, golden: dict, mapper: LineMapper) -> dict | None:
    """Сопоставление замечаний агента с эталоном по месту (пересечение строк).

    Это приближённая автоматическая метрика: точное сопоставление по смыслу делает
    eval/judge (LLM-судья) или ручная разметка.
    """
    if not rep.findings:
        return None
    findings = rep.findings
    spans = {f.fid: _span(f.location) for f in findings}
    for f in findings:  # замечание может касаться нескольких требований — расширяем место
        if f.origin == "structure" or len(f.requirement_ids) > 4:
            continue  # сводные замечания («нет ID у 46 требований») не должны засчитываться за всё подряд
        for rid in f.requirement_ids:
            r = next((x for x in rep.requirements if x.rid == rid), None)
            if r:
                spans[f.fid] |= _span(r.location)

    defects = golden["defects"]
    found, by_sev = [], Counter()
    total_sev = Counter(d["severity"] for d in defects)
    matched_findings: set[str] = set()
    for d in defects:
        lines = mapper.map_many(d["lines"])
        hits = [f.fid for f in findings if spans[f.fid] & lines]
        if hits:
            found.append(d["id"])
            by_sev[d["severity"]] += 1
            matched_findings.update(hits)
    fp_on_non_defects = []
    for n in golden.get("non_defects", []):
        lines = mapper.map_many(n["lines"])
        hits = [f.fid for f in findings if spans[f.fid] & lines and f.fid not in matched_findings]
        if hits:
            fp_on_non_defects.append((n["id"], hits))
    return {
        "findings": len(findings),
        "golden_hit_by_location": f"{len(found)}/{len(defects)}",
        "golden_hit_by_severity": {s: f"{by_sev[s]}/{total_sev[s]}" for s in ("critical", "major", "minor")},
        "golden_missed": [d["id"] for d in defects if d["id"] not in found],
        "findings_outside_golden_places": [f.fid for f in findings if f.fid not in matched_findings],
        "findings_on_non_defect_places": fp_on_non_defects,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("report", type=Path)
    ap.add_argument("--doc", type=Path, default=None, help="документ, по которому построен отчёт")
    ap.add_argument("--golden", type=Path, default=ROOT / "eval/golden/requirements.golden.yaml")
    args = ap.parse_args()

    rep = Report.model_validate_json(args.report.read_text(encoding="utf-8"))
    golden = yaml.safe_load(args.golden.read_text(encoding="utf-8"))
    golden_doc = ROOT / golden["document"]
    doc = args.doc or (ROOT / "examples" / rep.passport.document_file)
    mapper = LineMapper(golden_doc, doc)

    result = {"extraction": eval_extraction(rep, golden, mapper)}
    fr = eval_findings(rep, golden, mapper)
    if fr:
        result["findings"] = fr
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
