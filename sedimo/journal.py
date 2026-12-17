"""The journal: one line per decision, append-only, one file per month. It is searched, never loaded whole.

    - 2026-03-01 09:40 | home | decision | Keep the flat until the end of March. | chat:42
"""
from __future__ import annotations

from datetime import datetime

from .config import Memory


def line(when: datetime, group: str, kind: str, text: str, source: str) -> str:
    flat = " ".join(str(text).split()).replace("|", "/")
    return f"- {when:%Y-%m-%d %H:%M} | {group or '?'} | {kind} | {flat} | {source or '-'}\n"


def add(mem: Memory, group: str, kind: str, text: str, source: str, when: datetime | None = None) -> str:
    when = when or mem.now()
    mem.journal_dir.mkdir(parents=True, exist_ok=True)
    out = line(when, group, kind, text, source)
    with open(mem.journal_dir / f"{when:%Y-%m}.md", "a", encoding="utf-8") as f:
        f.write(out)
    return out
