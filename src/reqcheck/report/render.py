"""Запись отчёта: Markdown (основной), HTML и JSON.

Структура отчёта задаётся шаблоном, а не моделью, — все обязательные разделы присутствуют всегда.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from reqcheck.criteria import load_catalog
from reqcheck.models import (
    READINESS_RU,
    REQ_TYPE_RU,
    SEVERITY_RU,
    Report,
    Severity,
    Verdict,
)

_TEMPLATES = Path(__file__).with_name("templates")

VERDICT_ICON = {Verdict.ok: "✅", Verdict.violation: "❌", Verdict.unclear: "⚠️", Verdict.na: "—"}
VERDICT_RU = {
    Verdict.ok: "Соответствует",
    Verdict.violation: "Нарушение",
    Verdict.unclear: "Требует уточнения",
    Verdict.na: "Не применимо",
}
SEVERITY_ICON = {Severity.critical: "🔴", Severity.major: "🟠", Severity.minor: "🟡"}
SEVERITY_ORDER = {Severity.critical: 0, Severity.major: 1, Severity.minor: 2}

SHORT_NAMES = {
    "necessary": "Необх.",
    "appropriate": "Уместн.",
    "unambiguous": "Однозн.",
    "complete": "Полн.",
    "singular": "Единичн.",
    "feasible": "Выполн.",
    "verifiable": "Провер.",
    "correct": "Корр.",
    "conforming": "Оформл.",
    "traceable": "Трасс.",
}


def cell(text: object) -> str:
    """Безопасный текст для ячейки markdown-таблицы."""
    s = "" if text is None else str(text)
    return s.replace("\\", "\\\\").replace("|", "\\|").replace("\r", " ").replace("\n", " ").strip()


def datetime_utc(dt) -> str:
    """«27.11.2026 21:20:55 (UTC+05:00)» — без локализованных названий поясов Windows."""
    text = dt.strftime("%d.%m.%Y %H:%M:%S")
    off = dt.strftime("%z")
    return f"{text} (UTC{off[:3]}:{off[3:]})" if off else text


def quote_block(text: str) -> str:
    return "\n".join(f"> {line}" if line.strip() else ">" for line in text.strip().splitlines())


def _env() -> Environment:
    env = Environment(
        loader=FileSystemLoader(str(_TEMPLATES)),
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
        keep_trailing_newline=True,
    )
    env.filters["cell"] = cell
    env.filters["quote"] = quote_block
    env.filters["datetime_utc"] = datetime_utc
    return env


def build_context(report: Report) -> dict:
    catalog = load_catalog()
    findings = sorted(report.findings, key=lambda f: (SEVERITY_ORDER[f.severity], f.fid))
    by_fid = {f.fid: f for f in report.findings}
    item_findings = [f for f in findings if f.scope == "item"]
    set_findings = [f for f in findings if f.scope == "set"]

    matrix = []
    assess = {(a.requirement_id, a.criterion): a for a in report.assessments}
    for r in report.requirements:
        row = []
        for c in catalog.item:
            a = assess.get((r.rid, c.key))
            row.append(VERDICT_ICON[a.verdict] if a else "·")
        matrix.append((r, row))

    sev_counts = Counter(f.severity for f in report.findings)
    crit_counts = Counter(f.criterion for f in report.findings)
    req_with_issues = {rid for f in report.findings for rid in f.requirement_ids if f.scope == "item"}

    return {
        "r": report,
        "p": report.passport,
        "catalog": catalog,
        "item_criteria": catalog.item,
        "set_criteria": catalog.set,
        "short": SHORT_NAMES,
        "matrix": matrix,
        "assess": assess,
        "set_assess": {a.criterion: a for a in report.set_assessments},
        "findings": findings,
        "item_findings": item_findings,
        "set_findings": set_findings,
        "by_fid": by_fid,
        "sev_counts": sev_counts,
        "crit_counts": sorted(crit_counts.items(), key=lambda kv: -kv[1]),
        "critical": [f for f in findings if f.severity == Severity.critical],
        "req_with_issues": req_with_issues,
        "SEV": SEVERITY_RU,
        "SEV_ICON": SEVERITY_ICON,
        "VERDICT": VERDICT_RU,
        "VERDICT_ICON": VERDICT_ICON,
        "READINESS": READINESS_RU,
        "TYPE": REQ_TYPE_RU,
        "Severity": Severity,
        "Verdict": Verdict,
    }


def render_markdown(report: Report) -> str:
    return _env().get_template("report.md.j2").render(**build_context(report))


def render_html(report: Report, markdown_text: str | None = None) -> str:
    from markdown_it import MarkdownIt

    md = markdown_text or render_markdown(report)
    body = MarkdownIt("commonmark", {"html": False}).enable("table").render(md)
    css = (_TEMPLATES / "report.css").read_text(encoding="utf-8")
    title = f"Отчёт о проверке требований — {report.passport.document_name}"
    return (
        '<!doctype html>\n<html lang="ru"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{_html_escape(title)}</title><style>{css}</style></head>"
        f'<body><main class="report">{body}</main></body></html>\n'
    )


def _html_escape(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def write_report(report: Report, out_path: str | Path, *, with_json: bool = True) -> list[Path]:
    """Пишет отчёт в формате по расширению (.md/.html/.json) и, по умолчанию, JSON рядом."""
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    ext = out.suffix.lower()
    md = render_markdown(report)
    if ext in (".html", ".htm"):
        out.write_text(render_html(report, md), encoding="utf-8")
    elif ext == ".json":
        out.write_text(report.model_dump_json(indent=2), encoding="utf-8")
    else:
        out.write_text(md, encoding="utf-8")
    written.append(out)
    if with_json and ext != ".json":
        js = out.with_suffix(".json")
        js.write_text(json.dumps(json.loads(report.model_dump_json()), ensure_ascii=False, indent=2),
                      encoding="utf-8")
        written.append(js)
    return written
