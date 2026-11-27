"""Загрузка документа требований любого поддерживаемого формата в единую модель Document."""

from __future__ import annotations

import hashlib
from pathlib import Path

from reqcheck.ingest.markdown import document_title, normalize_lines, parse_blocks
from reqcheck.models import Document

SUPPORTED = {
    ".md": "md",
    ".markdown": "md",
    ".txt": "txt",
    ".pdf": "pdf",
    ".docx": "docx",
    ".html": "html",
    ".htm": "html",
}


class UnsupportedFormatError(ValueError):
    pass


class EmptyDocumentError(ValueError):
    pass


def load_document(path: str | Path) -> Document:
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"Файл не найден: {p}")
    fmt = SUPPORTED.get(p.suffix.lower())
    if fmt is None:
        raise UnsupportedFormatError(
            f"Формат «{p.suffix}» не поддерживается. Поддерживаются: {', '.join(sorted(SUPPORTED))}"
        )
    data = p.read_bytes()
    page_count: int | None = None
    line_pages: list[int | None]

    if fmt in ("md", "txt"):
        lines = normalize_lines(_decode(data))
        line_pages = [None] * len(lines)
    elif fmt == "pdf":
        from reqcheck.ingest.pdf import pdf_to_markdown

        lines, line_pages, page_count = pdf_to_markdown(p)
    elif fmt == "docx":
        from reqcheck.ingest.docx import docx_to_markdown

        lines = normalize_lines(docx_to_markdown(p))
        line_pages = [None] * len(lines)
    else:  # html
        from reqcheck.ingest.html import html_to_markdown

        lines = normalize_lines(html_to_markdown(_decode(data)))
        line_pages = [None] * len(lines)

    if not any(line.strip() for line in lines):
        raise EmptyDocumentError(
            f"Из файла {p.name} не удалось извлечь текст. Если это скан, нужен PDF с текстовым слоем."
        )

    blocks = parse_blocks(lines, line_pages)
    return Document(
        name=document_title(blocks, p.stem),
        path=str(p),
        format=fmt,
        sha256=hashlib.sha256(data).hexdigest(),
        size_bytes=len(data),
        lines=lines,
        line_pages=line_pages,
        blocks=blocks,
        page_count=page_count,
    )


def _decode(data: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "cp1251"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")
