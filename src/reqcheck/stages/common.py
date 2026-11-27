"""Общие помощники этапов проверки."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from typing import TypeVar

from reqcheck.models import Finding, Location, Requirement

T = TypeVar("T")
R = TypeVar("R")

_tmp_counter = 0


def temp_fid(prefix: str = "T") -> str:
    """Временный ID замечания; окончательные F-001… присваивает этап finalize."""
    global _tmp_counter
    _tmp_counter += 1
    return f"{prefix}{_tmp_counter:05d}"


def parallel_map(fn: Callable[[T], R], items: Iterable[T], workers: int) -> list[R]:
    items = list(items)
    if workers <= 1 or len(items) <= 1:
        return [fn(x) for x in items]
    with ThreadPoolExecutor(max_workers=workers) as ex:
        return list(ex.map(fn, items))


def req_brief(r: Requirement) -> dict:
    lines = f"{r.location.line_start}" if r.location.line_start == r.location.line_end \
        else f"{r.location.line_start}–{r.location.line_end}"
    return {
        "rid": r.rid,
        "source_id": r.source_id,
        "type": r.type.value,
        "lines": lines,
        "summary": r.summary,
        "quote": r.quote,
        "section": " › ".join(r.location.section_path) or "—",
    }


def anchor_quote(ctx, quote: str, line: int | None, fallback: Requirement | None) -> tuple[str, Location | None, bool]:
    """Находит цитату замечания в документе. Если не нашлась — берёт цитату требования."""
    quote = (quote or "").strip()
    if quote:
        m, loc = ctx.locator.locate(quote, hint_line=line or None)
        if m.found and loc is not None:
            return quote, loc, True
    if fallback is not None:
        return fallback.quote, fallback.location, fallback.quote_verified
    return quote, None, False


def valid_rids(ctx, ids: Iterable[str]) -> list[str]:
    known = {r.rid for r in ctx.report.requirements}
    out = []
    for i in ids:
        i = (i or "").strip()
        if i in known and i not in out:
            out.append(i)
    return out


def add_finding(ctx, f: Finding) -> Finding:
    ctx.report.findings.append(f)
    return f
