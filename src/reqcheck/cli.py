"""Командная строка: reqcheck <файл требований> <файл отчёта>."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console

from reqcheck import __version__

app = typer.Typer(add_completion=False, help="ИИ-агент проверки документов с требованиями.")
console = Console(stderr=True)


def _version(value: bool) -> None:
    if value:
        from reqcheck.version import agent_version

        console.print(agent_version())
        raise typer.Exit()


@app.command()
def main(
    input_path: Annotated[Path, typer.Argument(help="Документ с требованиями: .pdf, .docx, .md, .txt, .html")],
    output_path: Annotated[Path, typer.Argument(help="Куда записать отчёт: .md (по умолчанию), .html или .json")],
    provider: Annotated[str | None, typer.Option(help="Провайдер LLM: gemini | openai | anthropic | ollama")] = None,
    model: Annotated[str | None, typer.Option(help="Модель (по умолчанию из .env)")] = None,
    env_file: Annotated[Path | None, typer.Option(help="Путь к .env (по умолчанию ./.env)")] = None,
    no_cache: Annotated[bool, typer.Option("--no-cache", help="Не использовать кэш ответов модели")] = False,
    no_json: Annotated[bool, typer.Option("--no-json", help="Не писать JSON рядом с отчётом")] = False,
    no_trace: Annotated[bool, typer.Option("--no-trace", help="Не сохранять журнал прогона в runs/")] = False,
    quiet: Annotated[bool, typer.Option("--quiet", "-q", help="Не выводить ход работы")] = False,
    version: Annotated[bool, typer.Option("--version", callback=_version, is_eager=True,
                                          help="Показать версию и выйти")] = False,
) -> None:
    """Проверяет документ с требованиями и записывает отчёт на русском языке."""
    from reqcheck.config import ConfigError, load_settings
    from reqcheck.ingest import EmptyDocumentError, UnsupportedFormatError
    from reqcheck.llm import LLMError
    from reqcheck.pipeline import run
    from reqcheck.report import write_report

    def log(msg: str) -> None:
        if not quiet:
            console.print(f"[dim]•[/dim] {msg}", highlight=False)

    try:
        settings = load_settings(provider=provider, model=model, env_file=env_file,
                                 use_cache=False if no_cache else None)
    except ConfigError as e:
        console.print(f"[red]Ошибка настройки:[/red] {e}")
        raise typer.Exit(2) from None

    log(f"reqcheck {__version__}: модель {settings.model} ({settings.provider})")
    try:
        report = run(input_path, settings, log=log, trace=not no_trace)
    except (FileNotFoundError, UnsupportedFormatError, EmptyDocumentError) as e:
        console.print(f"[red]Ошибка входного файла:[/red] {e}")
        raise typer.Exit(3) from None
    except LLMError as e:
        console.print(f"[red]Ошибка модели:[/red] {e}")
        raise typer.Exit(4) from None

    written = write_report(report, output_path, with_json=not no_json)
    console.print(f"[green]Готово.[/green] Отчёт: {written[0]}"
                  + (f" (данные: {written[1]})" if len(written) > 1 else ""))
    if report.conclusion:
        from reqcheck.models import READINESS_RU

        console.print(f"Вердикт: {READINESS_RU[report.conclusion.readiness]}")
