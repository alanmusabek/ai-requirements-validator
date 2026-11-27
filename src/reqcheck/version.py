"""Версия агента для паспорта прогона: версия пакета + git-тег/коммит."""

from __future__ import annotations

import subprocess
from pathlib import Path

from reqcheck import __version__

_REPO_ROOT = Path(__file__).resolve().parents[2]


def _git(*args: str) -> str | None:
    try:
        out = subprocess.run(
            ["git", "-C", str(_REPO_ROOT), *args],
            capture_output=True, text=True, timeout=5, check=True,
        )
        return out.stdout.strip() or None
    except Exception:
        return None


def agent_version() -> str:
    """Например: «0.1.0 · v0.1.0-3-g6388cf2» или «0.1.0 · 6388cf2-dirty»."""
    describe = _git("describe", "--tags", "--always", "--dirty")
    return f"{__version__} · {describe}" if describe else __version__
