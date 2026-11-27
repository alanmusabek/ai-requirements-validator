"""Модели данных агента.

Все сущности, которые проходят через конвейер и попадают в отчёт, описаны здесь.
Ответы LLM валидируются отдельными схемами (см. stages/*), а затем переводятся в эти модели.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum

from pydantic import BaseModel, Field

# ───────────────────────────── Документ ─────────────────────────────


class BlockKind(str, Enum):
    heading = "heading"
    paragraph = "paragraph"
    list_item = "list_item"
    table_header = "table_header"
    table_row = "table_row"
    code = "code"


class Block(BaseModel):
    """Логический элемент документа с привязкой к месту."""

    id: str  # B-001
    kind: BlockKind
    text: str  # текст элемента (для таблиц — исходная markdown-строка)
    section_path: list[str] = Field(default_factory=list)  # заголовки от корня
    line_start: int  # 1-based, по нормализованному тексту
    line_end: int
    page: int | None = None  # для PDF
    heading_level: int | None = None
    table_id: str | None = None  # T-01 для строк одной таблицы
    row_index: int | None = None  # номер строки данных в таблице (1-based)
    cells: list[str] | None = None


class Document(BaseModel):
    name: str  # отображаемое имя (заголовок или имя файла)
    path: str
    format: str  # md | txt | pdf | docx | html
    sha256: str
    size_bytes: int
    lines: list[str]  # нормализованный markdown построчно
    line_pages: list[int | None] = Field(default_factory=list)  # страница каждой строки
    blocks: list[Block] = Field(default_factory=list)
    page_count: int | None = None

    @property
    def text(self) -> str:
        return "\n".join(self.lines)

    def numbered_text(self) -> str:
        """Текст с номерами строк — так модель может ссылаться на место."""
        width = len(str(len(self.lines)))
        return "\n".join(f"{i:>{width}}| {line}" for i, line in enumerate(self.lines, 1))

    def block(self, block_id: str) -> Block | None:
        return next((b for b in self.blocks if b.id == block_id), None)

    def blocks_in_lines(self, start: int, end: int) -> list[Block]:
        return [b for b in self.blocks if b.line_start <= end and b.line_end >= start]


class Location(BaseModel):
    """Место в документе, на которое ссылается отчёт."""

    line_start: int
    line_end: int
    section_path: list[str] = Field(default_factory=list)
    page: int | None = None
    table_row: int | None = None

    def label(self) -> str:
        parts: list[str] = []
        if self.section_path:
            parts.append(" › ".join(self.section_path))
        if self.table_row:
            parts.append(f"строка таблицы {self.table_row}")
        if self.page:
            parts.append(f"стр. {self.page}")
        if self.line_start == self.line_end:
            parts.append(f"строка {self.line_start}")
        else:
            parts.append(f"строки {self.line_start}–{self.line_end}")
        return ", ".join(parts)


# ───────────────────────────── Требования ─────────────────────────────


class ReqType(str, Enum):
    business = "business"  # цель / бизнес-требование
    functional = "functional"
    nonfunctional = "nonfunctional"
    data = "data"
    integration = "integration"
    interface = "interface"  # UI
    process = "process"  # BPMN / sequence / архитектура
    api = "api"  # спецификация метода API
    acceptance = "acceptance"  # критерий приёмки
    constraint = "constraint"
    other = "other"


REQ_TYPE_RU: dict[ReqType, str] = {
    ReqType.business: "Бизнес-цель",
    ReqType.functional: "Функциональное",
    ReqType.nonfunctional: "Нефункциональное",
    ReqType.data: "Данные",
    ReqType.integration: "Интеграция",
    ReqType.interface: "Интерфейс (UI)",
    ReqType.process: "Процесс / архитектура",
    ReqType.api: "API",
    ReqType.acceptance: "Критерий приёмки",
    ReqType.constraint: "Ограничение",
    ReqType.other: "Прочее",
}


class Requirement(BaseModel):
    rid: str  # R-01 — идентификатор в отчёте
    source_id: str | None = None  # идентификатор в документе (Ф-1), если был
    type: ReqType
    summary: str  # краткая формулировка
    quote: str  # дословная цитата из документа
    location: Location
    quote_verified: bool = False  # цитата найдена в документе программно
    quote_match: float = 0.0  # 0..100, качество совпадения


class NonRequirement(BaseModel):
    """Фрагмент документа, который агент сознательно не счёл требованием."""

    location: Location
    excerpt: str
    reason: str


# ───────────────────────────── Замечания ─────────────────────────────


class Severity(str, Enum):
    critical = "critical"
    major = "major"
    minor = "minor"


SEVERITY_RU: dict[Severity, str] = {
    Severity.critical: "Критично",
    Severity.major: "Существенно",
    Severity.minor: "Незначительно",
}


class Verdict(str, Enum):
    ok = "ok"  # соответствует
    violation = "violation"  # нарушение
    unclear = "unclear"  # требует уточнения у автора
    na = "na"  # критерий не применим


class Finding(BaseModel):
    fid: str  # F-001
    scope: str  # item | set
    criterion: str  # ключ из каталога критериев
    severity: Severity
    title: str
    quote: str  # дословный фрагмент — доказательство
    location: Location | None = None
    requirement_ids: list[str] = Field(default_factory=list)
    explanation: str
    recommendation: str = ""  # как исправить / предлагаемая формулировка
    question: str = ""  # вопрос автору документа
    origin: str = "llm"  # llm | lint | structure
    quote_verified: bool = False
    confidence: float | None = None


class RejectedFinding(BaseModel):
    """Замечание, снятое верификатором (для прозрачности отчёта)."""

    title: str
    criterion: str
    requirement_ids: list[str] = Field(default_factory=list)
    decision: str  # drop | duplicate
    reason: str
    duplicate_of: str | None = None


class CriterionAssessment(BaseModel):
    """Вердикт по одному критерию для одного требования."""

    requirement_id: str
    criterion: str
    verdict: Verdict
    finding_ids: list[str] = Field(default_factory=list)
    note: str = ""


class SetAssessment(BaseModel):
    """Вердикт по критерию набора требований."""

    criterion: str
    verdict: Verdict
    summary: str
    finding_ids: list[str] = Field(default_factory=list)


class ChecklistAnswer(BaseModel):
    """Ответ агента на пункт чек-листа ревью, найденного в самом документе."""

    item: str
    answer: str  # Да | Нет | Не требуется | Недостаточно данных
    rationale: str
    finding_ids: list[str] = Field(default_factory=list)


class TraceRow(BaseModel):
    """Трассировка: какими критериями приёмки покрыто требование."""

    requirement_id: str
    covered_by: list[str] = Field(default_factory=list)  # rid критериев приёмки
    note: str = ""


class Readiness(str, Enum):
    ready = "ready"
    ready_with_remarks = "ready_with_remarks"
    not_ready = "not_ready"


READINESS_RU: dict[Readiness, str] = {
    Readiness.ready: "Можно начинать разработку и тестирование",
    Readiness.ready_with_remarks: "Можно начинать с оговорками: сначала устранить существенные замечания",
    Readiness.not_ready: "Нельзя начинать разработку и тестирование до исправления критичных дефектов",
}


class Conclusion(BaseModel):
    readiness: Readiness
    rule: str  # формальное правило, по которому вынесен вердикт
    rationale: str
    priorities: list[str] = Field(default_factory=list)  # что исправить в первую очередь
    questions: list[str] = Field(default_factory=list)  # вопросы к автору


# ───────────────────────────── Прогон ─────────────────────────────


class RunPassport(BaseModel):
    document_name: str
    document_file: str
    document_format: str
    document_sha256: str
    started_at: datetime
    finished_at: datetime | None = None
    provider: str
    model: str  # модель, указанная в настройках
    models_used: dict[str, int] = Field(default_factory=dict)  # какие модели фактически дали ответы
    model_switches: list[str] = Field(default_factory=list)  # переходы на резервные модели
    agent_version: str
    params: dict[str, str] = Field(default_factory=dict)
    llm_calls: int = 0
    llm_cache_hits: int = 0
    tokens_in: int = 0
    tokens_out: int = 0

    @property
    def duration_s(self) -> float | None:
        if self.finished_at is None:
            return None
        return (self.finished_at - self.started_at).total_seconds()


class Report(BaseModel):
    passport: RunPassport
    requirements: list[Requirement] = Field(default_factory=list)
    non_requirements: list[NonRequirement] = Field(default_factory=list)
    assessments: list[CriterionAssessment] = Field(default_factory=list)
    findings: list[Finding] = Field(default_factory=list)
    set_assessments: list[SetAssessment] = Field(default_factory=list)
    checklist: list[ChecklistAnswer] = Field(default_factory=list)
    traceability: list[TraceRow] = Field(default_factory=list)
    rejected: list[RejectedFinding] = Field(default_factory=list)
    conclusion: Conclusion | None = None
    document_pages: int | None = None
    document_lines: int = 0
    notes: list[str] = Field(default_factory=list)  # служебные заметки прогона (предупреждения)

    def finding(self, fid: str) -> Finding | None:
        return next((f for f in self.findings if f.fid == fid), None)

    def findings_for(self, rid: str) -> list[Finding]:
        return [f for f in self.findings if rid in f.requirement_ids]
