from __future__ import annotations

import warnings
from datetime import datetime
from pathlib import Path

import pytest

from reqcheck.models import (
    ChecklistAnswer,
    Conclusion,
    CriterionAssessment,
    Finding,
    Location,
    Readiness,
    Report,
    ReqType,
    Requirement,
    RunPassport,
    SetAssessment,
    Severity,
    TraceRow,
    Verdict,
)

warnings.filterwarnings("ignore", category=DeprecationWarning)
warnings.filterwarnings("ignore", category=FutureWarning)

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
GOLDEN = ROOT / "eval" / "golden" / "requirements.golden.yaml"


@pytest.fixture
def example_md() -> Path:
    return EXAMPLES / "requirements.md"


@pytest.fixture
def sample_report() -> Report:
    return make_sample_report()


def make_sample_report() -> Report:
    """Небольшой, но полный отчёт — для проверки шаблона."""
    loc = Location(line_start=38, line_end=38, section_path=["Функциональные требования"])
    reqs = [
        Requirement(rid="R-01", source_id="Ф-2.1", type=ReqType.functional,
                    summary="Месяц учёта определяется датой покупки по времени Алматы",
                    quote="Месяц определяется по дате совершения покупки в Алматы.",
                    location=loc, quote_verified=True, quote_match=100),
        Requirement(rid="R-02", source_id=None, type=ReqType.acceptance,
                    summary="Покупка 31 января, проведённая 1 февраля, увеличивает февральский счётчик",
                    quote="Покупка 31 января в 23:58 на 4 000 ₸",
                    location=Location(line_start=64, line_end=64, section_path=["Критерии приемки"], table_row=2),
                    quote_verified=True, quote_match=100),
    ]
    findings = [
        Finding(fid="F-001", scope="item", criterion="unambiguous", severity=Severity.major,
                title="Часовой пояс задан неоднозначно", quote="в Алматы", location=loc,
                requirement_ids=["R-01"], explanation="Можно прочитать как место покупки | или как пояс.",
                recommendation="Указать часовой пояс Asia/Almaty.", question="Какой часовой пояс?",
                quote_verified=True),
        Finding(fid="F-002", scope="set", criterion="set_consistent", severity=Severity.critical,
                title="Ф-2 противоречит критерию приёмки №2",
                quote="Месяц определяется по дате совершения покупки в Алматы.", location=loc,
                requirement_ids=["R-01", "R-02"], explanation="Противоречие.", quote_verified=True),
    ]
    return Report(
        passport=RunPassport(
            document_name="Уведомление о расходах по карте", document_file="requirements.pdf",
            document_format="pdf", document_sha256="ab" * 32,
            started_at=datetime(2026, 11, 27, 18, 0, 0), finished_at=datetime(2026, 11, 27, 18, 3, 0),
            provider="fake", model="fake-model", agent_version="0.1.0 · test",
            params={"thinking": "high"}, llm_calls=12, tokens_in=10000, tokens_out=2000,
        ),
        requirements=reqs,
        assessments=[
            CriterionAssessment(requirement_id="R-01", criterion="unambiguous", verdict=Verdict.violation,
                                finding_ids=["F-001"]),
            CriterionAssessment(requirement_id="R-01", criterion="verifiable", verdict=Verdict.ok),
        ],
        findings=findings,
        set_assessments=[SetAssessment(criterion="set_consistent", verdict=Verdict.violation,
                                       summary="Есть противоречие.", finding_ids=["F-002"])],
        checklist=[ChecklistAnswer(item="Требование может быть протестировано", answer="Нет",
                                   rationale="Есть противоречие.", finding_ids=["F-002"])],
        traceability=[TraceRow(requirement_id="R-01", covered_by=["R-02"], note="")],
        conclusion=Conclusion(readiness=Readiness.not_ready, rule="Есть критичные дефекты.",
                              rationale="Противоречие блокирует тестирование.",
                              priorities=["Устранить противоречие F-002."], questions=["Какой часовой пояс?"]),
        document_pages=5, document_lines=230,
    )
