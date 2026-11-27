"""PDF → markdown с сохранением таблиц и номеров страниц."""

from __future__ import annotations

from pathlib import Path

from reqcheck.ingest.markdown import normalize_lines


def pdf_to_markdown(path: Path) -> tuple[list[str], list[int | None], int]:
    """Возвращает строки markdown, номер страницы для каждой строки и число страниц."""
    import contextlib
    import io

    # библиотека печатает служебные сообщения (в том числе при импорте) — не засоряем вывод агента
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        import pymupdf4llm

        chunks = pymupdf4llm.to_markdown(str(path), page_chunks=True, show_progress=False)
    lines: list[str] = []
    pages: list[int | None] = []
    for idx, chunk in enumerate(chunks, 1):
        meta = chunk.get("metadata", {}) if isinstance(chunk, dict) else {}
        page_no = meta.get("page_number") or meta.get("page") or idx
        text = chunk["text"] if isinstance(chunk, dict) else str(chunk)
        # мягкий перенос (U+00AD) в извлечённом тексте обычно стоит на месте дефиса — делаем его видимым
        page_lines = normalize_lines(text.replace("­", "-"))
        # убираем пустые строки на стыке страниц, чтобы не плодить разрывы
        while page_lines and not page_lines[-1].strip():
            page_lines.pop()
        if lines:
            lines.append("")
            pages.append(page_no)
        lines.extend(page_lines)
        pages.extend([page_no] * len(page_lines))
    return lines, pages, len(chunks)
