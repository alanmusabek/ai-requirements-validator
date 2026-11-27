"""Заполняет номера строк (lines) в эталонной разметке по цитатам (quote, extra_quotes).

Использование:
    python eval/golden/fill_lines.py eval/golden/autopay.golden.yaml

Для каждой записи ищет цитаты в документе (тот же поиск, что и у агента) и записывает строки.
Падает с ошибкой, если какая-то цитата не найдена, — так эталон не может разойтись с документом.
"""

from __future__ import annotations

import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from reqcheck.ingest import load_document  # noqa: E402
from reqcheck.locate import QuoteLocator  # noqa: E402


def main(path: str) -> None:
    p = Path(path)
    data = yaml.safe_load(p.read_text(encoding="utf-8"))
    loc = QuoteLocator(load_document(ROOT / data["document"]))
    missing = []
    for section in ("defects", "non_defects", "expected_coverage"):
        for item in data.get(section, []):
            lines: set[int] = set()
            for q in [item["quote"], *item.get("extra_quotes", [])]:
                m = loc.find(q)
                if not m.found:
                    missing.append(f"{item.get('id', item.get('label'))}: «{q}»")
                    continue
                lines.update(range(m.line_start, m.line_end + 1))
            item["lines"] = sorted(lines)
    if missing:
        raise SystemExit("Цитаты не найдены в документе:\n  " + "\n  ".join(missing))
    header = "".join(line + "\n" for line in p.read_text(encoding="utf-8").splitlines() if line.startswith("#"))
    p.write_text(header + "\n" + yaml.safe_dump(data, allow_unicode=True, sort_keys=False, width=120),
                 encoding="utf-8")
    print(f"Готово: {p} — строки заполнены для всех записей.")


if __name__ == "__main__":
    main(sys.argv[1])
