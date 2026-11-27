"""Конвейер проверки: от файла с требованиями до объекта Report."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from reqcheck.config import Settings
from reqcheck.ingest import load_document
from reqcheck.llm import LLMRunner, make_client
from reqcheck.llm.base import LLMClient
from reqcheck.locate import QuoteLocator
from reqcheck.models import Document, Report, RunPassport
from reqcheck.version import agent_version

Log = Callable[[str], None]


@dataclass
class RunContext:
    """Всё, что нужно этапам конвейера."""

    doc: Document
    locator: QuoteLocator
    llm: LLMRunner
    settings: Settings
    report: Report
    run_dir: Path | None
    log: Log
    data: dict = field(default_factory=dict)  # промежуточные результаты этапов


# Этап: (название для журнала, функция). Функция изменяет ctx.report.
Stage = tuple[str, Callable[[RunContext], None]]


def default_stages() -> list[Stage]:
    """Этапы подключаются по мере реализации."""
    from reqcheck.stages.ambiguity import ambiguity_stage
    from reqcheck.stages.conclusion import conclusion_stage
    from reqcheck.stages.extract import extract_stage
    from reqcheck.stages.finalize import finalize_stage
    from reqcheck.stages.item_check import item_check_stage
    from reqcheck.stages.lint import lint_stage
    from reqcheck.stages.set_check import set_assess_stage, set_issues_stage
    from reqcheck.stages.structure import compound_findings_stage, document_structure_stage
    from reqcheck.stages.verify import verify_stage

    return [
        ("нарезка требований", extract_stage),                 # 1–2 запроса
        ("лексическая проверка", lint_stage),                  # без модели
        ("проверка каждого требования", item_check_stage),     # ~6 запросов
        ("поиск двусмысленностей", ambiguity_stage),           # ~3 запроса
        ("составные пункты", compound_findings_stage),         # без модели
        ("структура документа", document_structure_stage),     # без модели
        ("проверка набора требований", set_issues_stage),      # 1 запрос
        ("перепроверка замечаний", verify_stage),              # 1 запрос
        ("оценка набора и трассировка", set_assess_stage),     # 1 запрос
        ("итог", conclusion_stage),                            # 1 запрос
        ("нумерация замечаний", finalize_stage),
    ]


def _now() -> datetime:
    try:
        return datetime.now(ZoneInfo("Asia/Almaty"))
    except Exception:  # нет базы часовых поясов
        return datetime.now().astimezone()


def run(
    input_path: str | Path,
    settings: Settings,
    *,
    client: LLMClient | None = None,
    stages: list[Stage] | None = None,
    log: Log = lambda m: None,
    trace: bool = True,
) -> Report:
    started = _now()
    log(f"Загрузка документа: {input_path}")
    doc = load_document(input_path)
    log(f"Документ «{doc.name}»: {len(doc.lines)} строк, {len(doc.blocks)} блоков"
        + (f", {doc.page_count} стр." if doc.page_count else ""))

    run_dir: Path | None = None
    if trace:
        run_dir = settings.runs_dir / f"{started:%Y%m%d-%H%M%S}-{Path(input_path).stem}"
        run_dir.mkdir(parents=True, exist_ok=True)
        (run_dir / "document.md").write_text(doc.numbered_text(), encoding="utf-8")

    llm_client = client or make_client(settings)
    runner = LLMRunner(llm_client, settings, trace_dir=(run_dir / "llm") if run_dir else None, log=log)

    passport = RunPassport(
        document_name=doc.name,
        document_file=Path(input_path).name,
        document_format=doc.format,
        document_sha256=doc.sha256,
        started_at=started,
        provider=llm_client.provider,
        model=llm_client.model,
        agent_version=agent_version(),
        params={k: v for k, v in settings.public().items()},
    )
    report = Report(passport=passport, document_pages=doc.page_count, document_lines=len(doc.lines))
    ctx = RunContext(doc=doc, locator=QuoteLocator(doc), llm=runner, settings=settings,
                     report=report, run_dir=run_dir, log=log)

    for name, fn in (stages if stages is not None else default_stages()):
        log(f"Этап: {name}")
        fn(ctx)

    st = runner.stats
    passport.finished_at = _now()
    passport.llm_calls = st.calls
    passport.llm_cache_hits = st.cache_hits
    passport.tokens_in = st.tokens_in
    passport.tokens_out = st.tokens_out
    passport.models_used = dict(st.models_used)
    passport.model_switches = list(st.fallbacks)
    if st.retries:
        report.notes.append(f"Повторных запросов к модели из-за временных ошибок: {st.retries}.")
    if run_dir:
        (run_dir / "report.json").write_text(report.model_dump_json(indent=2), encoding="utf-8")
    return report
