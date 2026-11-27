"""Каталог критериев качества требований."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import BaseModel

_CATALOG_PATH = Path(__file__).with_name("catalog.yaml")


class Criterion(BaseModel):
    key: str
    scope: str  # item | set
    name: str
    refs: list[str]
    definition: str
    checks: list[str]

    @property
    def ref_label(self) -> str:
        return "; ".join(self.refs)


class Catalog(BaseModel):
    severity_guidance: dict[str, str]
    criteria: list[Criterion]

    def get(self, key: str) -> Criterion:
        for c in self.criteria:
            if c.key == key:
                return c
        raise KeyError(key)

    def has(self, key: str) -> bool:
        return any(c.key == key for c in self.criteria)

    @property
    def item(self) -> list[Criterion]:
        return [c for c in self.criteria if c.scope == "item"]

    @property
    def set(self) -> list[Criterion]:
        return [c for c in self.criteria if c.scope == "set"]

    def name(self, key: str) -> str:
        return self.get(key).name if self.has(key) else key


@lru_cache(maxsize=1)
def load_catalog() -> Catalog:
    data = yaml.safe_load(_CATALOG_PATH.read_text(encoding="utf-8"))
    return Catalog.model_validate(data)
