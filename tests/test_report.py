from __future__ import annotations

import json

from typer.testing import CliRunner

from reqcheck.cli import app
from reqcheck.report import render_html, render_markdown, write_report

REQUIRED_SECTIONS = [
    "## 1. Паспорт прогона",
    "## 2. Как агент нарезал требования",
    "## 3. Проверка каждого требования",
    "## 4. Проверка всего набора требований",
    "## 5. Сводка",
    "## 6. Итог",
]


def test_markdown_has_all_sections(sample_report):
    md = render_markdown(sample_report)
    for s in REQUIRED_SECTIONS:
        assert s in md
    assert "Уведомление о расходах по карте" in md
    assert "`0.1.0 · test`" in md  # версия агента в паспорте
    assert "| **R-02** | — |" in md  # своё ID, если в документе номера не было
    assert "Месяц определяется по дате совершения покупки в Алматы." in md
    assert "Нельзя начинать" in md
    assert "F-002" in md


def test_pipe_in_text_is_escaped(sample_report):
    md = render_markdown(sample_report)
    assert "место покупки \\| или" in md


def test_html_and_json(tmp_path, sample_report):
    html = render_html(sample_report)
    assert html.startswith("<!doctype html>") and "<table>" in html
    written = write_report(sample_report, tmp_path / "out" / "report.md")
    assert [p.name for p in written] == ["report.md", "report.json"]
    data = json.loads(written[1].read_text(encoding="utf-8"))
    assert data["passport"]["model"] == "fake-model"


def test_cli_end_to_end_with_fake_provider(tmp_path, example_md, monkeypatch):
    monkeypatch.chdir(tmp_path)
    out = tmp_path / "report.md"
    res = CliRunner().invoke(app, [str(example_md), str(out), "--provider", "fake", "--no-trace"])
    assert res.exit_code == 0, res.output
    md = out.read_text(encoding="utf-8")
    for s in REQUIRED_SECTIONS:
        assert s in md


def test_cli_missing_file(tmp_path):
    res = CliRunner().invoke(app, [str(tmp_path / "nope.pdf"), str(tmp_path / "r.md"), "--provider", "fake"])
    assert res.exit_code == 3


def test_cli_missing_key(tmp_path, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    empty_env = tmp_path / "empty.env"
    empty_env.write_text("", encoding="utf-8")
    monkeypatch.setattr("reqcheck.config.load_dotenv", lambda *a, **k: None)
    res = CliRunner().invoke(app, ["x.md", "r.md", "--provider", "gemini", "--env-file", str(empty_env)])
    assert res.exit_code == 2
