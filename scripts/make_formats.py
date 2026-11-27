"""Готовит PDF, DOCX и HTML из markdown-документа — для проверки загрузки разных форматов.

Использование:
    python scripts/make_formats.py examples/requirements.md examples/
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

from markdown_it import MarkdownIt

CSS = """
* { font-family: sans-serif; }
body { font-size: 10pt; line-height: 1.35; }
h1 { font-size: 18pt; } h2 { font-size: 14pt; } h3 { font-size: 12pt; } h4 { font-size: 11pt; }
table { border-collapse: collapse; width: 100%; }
th, td { border: 1px solid #888; padding: 3px; font-size: 8.5pt; vertical-align: top; }
pre, code { font-family: sans-serif; font-size: 8.5pt; }
"""


def md_to_html(md: str, title: str) -> str:
    body = MarkdownIt("commonmark").enable("table").render(md)
    return f'<!doctype html><html lang="ru"><head><meta charset="utf-8"><title>{title}</title>' \
           f"<style>{CSS}</style></head><body>{body}</body></html>"


def html_to_pdf(html: str, out: Path) -> None:
    import pymupdf

    fonts_dir = Path("C:/Windows/Fonts")
    archive = pymupdf.Archive(str(fonts_dir)) if fonts_dir.exists() else None
    css = '@font-face { font-family: sans-serif; src: url(arial.ttf); }' \
          '@font-face { font-family: sans-serif; src: url(arialbd.ttf); font-weight: bold; }'
    story = pymupdf.Story(html=html, user_css=css + CSS, archive=archive)
    import io

    buf = io.BytesIO()
    writer = pymupdf.DocumentWriter(buf)
    mediabox = pymupdf.paper_rect("a4")
    where = mediabox + (50, 50, -50, -50)
    more = True
    while more:
        dev = writer.begin_page(mediabox)
        more, _ = story.place(where)
        story.draw(dev)
        writer.end_page()
    writer.close()
    # встраиваем только использованные глифы шрифта — файл в разы меньше
    doc = pymupdf.open(stream=buf.getvalue(), filetype="pdf")
    doc.subset_fonts()
    doc.save(str(out), garbage=4, deflate=True)
    doc.close()


def md_to_docx(md: str, out: Path) -> None:
    from docx import Document

    doc = Document()
    lines = md.splitlines()
    i = 0
    in_code = False
    while i < len(lines):
        line = lines[i]
        if line.strip().startswith("```"):
            in_code = not in_code
            i += 1
            continue
        if in_code:
            doc.add_paragraph(line)
            i += 1
            continue
        if line.strip().startswith("|"):
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                if not re.match(r"^\s*\|?\s*:?-{2,}", lines[i]):
                    rows.append([c.strip().replace("**", "").replace("`", "")
                                 for c in lines[i].strip().strip("|").split("|")])
                i += 1
            width = max(len(r) for r in rows)
            table = doc.add_table(rows=len(rows), cols=width)
            table.style = "Table Grid"
            for r, row in enumerate(rows):
                for c, val in enumerate(row):
                    table.cell(r, c).text = val
            continue
        m = re.match(r"^(#{1,6})\s+(.*)", line)
        clean = line.replace("**", "").replace("`", "")
        if m:
            doc.add_heading(m.group(2).replace("**", ""), level=min(len(m.group(1)), 9))
        elif re.match(r"^\s*[*-]\s+", line):
            doc.add_paragraph(re.sub(r"^\s*[*-]\s+", "", clean), style="List Bullet")
        elif re.match(r"^\s*\d+\.\s+", line):
            doc.add_paragraph(re.sub(r"^\s*\d+\.\s+", "", clean), style="List Number")
        elif line.strip() and line.strip() != "---":
            doc.add_paragraph(clean.strip())
        i += 1
    doc.save(str(out))


def main(src: str, out_dir: str) -> None:
    src_p = Path(src)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    md = src_p.read_text(encoding="utf-8")
    html = md_to_html(md, src_p.stem)
    (out / f"{src_p.stem}.html").write_text(html, encoding="utf-8")
    html_to_pdf(html, out / f"{src_p.stem}.pdf")
    md_to_docx(md, out / f"{src_p.stem}.docx")
    print(f"Готово: {out / src_p.stem}.{{pdf,docx,html}}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
