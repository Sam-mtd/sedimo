"""Where a memory lives and how it is laid out.

    <root>/
      PLAN.md                     what goes where (written by `sedimo init`)
      buffer/YYYY-MM-DD.md        the Buffer: short entries waiting to be sorted (the only place agents write)
      topics/<group>/<slug>.md    one note per topic, state at the top, append-only log at the bottom
      people/<group>/<slug>.md    one note per person or third party: identifiers, role, rights
      recipes/<group>/<slug>.md   one short procedure per action: no cases, no dates, no names
      journal/YYYY-MM.md          one line per decision, append-only, never loaded whole
      .index/search.db            search index (SQLite), rebuildable, kept out of git
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

FOLDERS = ("topics", "people", "recipes")
SLUG = re.compile(r"^[a-z0-9][a-z0-9_-]*$")


@dataclass
class Memory:
    """A memory folder. `tz` is used for every date written (entries, journal, facts)."""

    root: Path
    tz: str = field(default_factory=lambda: os.environ.get("SEDIMO_TZ", "UTC"))

    def __post_init__(self):
        self.root = Path(self.root).expanduser().resolve()

    # folders -------------------------------------------------------------------------------------------------------
    @property
    def buffer_dir(self) -> Path:
        return self.root / "buffer"

    @property
    def journal_dir(self) -> Path:
        return self.root / "journal"

    @property
    def index_path(self) -> Path:
        return self.root / ".index" / "search.db"

    def now(self) -> datetime:
        return datetime.now(ZoneInfo(self.tz))

    def groups(self) -> list[str]:
        """Groups are simply the sub-folders of topics/, people/ and recipes/."""
        found = set()
        for f in FOLDERS:
            d = self.root / f
            if d.is_dir():
                found |= {p.name for p in d.iterdir() if p.is_dir() and SLUG.match(p.name)}
        return sorted(found)

    def notes(self, folders=FOLDERS) -> list[Path]:
        out = []
        for f in folders:
            d = self.root / f
            if d.is_dir():
                out += [p for p in sorted(d.glob("*/*.md")) if not p.name.startswith("_")]
        return out

    def rel(self, p: Path) -> str:
        return Path(p).resolve().relative_to(self.root).as_posix()

    def is_note_path(self, rel: str) -> bool:
        """topics|people|recipes/<group>/<slug>.md, nothing else (no '..', no deeper folders)."""
        parts = rel.split("/")
        return (len(parts) == 3 and parts[0] in FOLDERS and SLUG.match(parts[1]) is not None
                and parts[2].endswith(".md") and SLUG.match(parts[2][:-3]) is not None)
