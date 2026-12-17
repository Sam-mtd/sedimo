"""Nightly housekeeping. It moves and closes; it never summarises.

1. A sorting pass on what is left in the Buffer.
2. Only the notes changed since `since` (from git, or file times without git) are read again:
   - mechanically: a dated line repeated word for word in the same section is removed (the first one stays);
   - with a model: a wrong note is corrected (old line closed "→ end ... (corrected)", right line below), a near
     duplicate is closed, a superseded fact is closed, a line in the wrong section is moved. Nothing is rewritten
     in prose except State.
3. The same model-free check as the sorting pass guards every note. Then one commit.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from zoneinfo import ZoneInfo

from . import notes
from .config import Memory
from .model import parse_json
from .search import Index
from .tidy import Report, Tidier, commit, git

HOUSEKEEPING = """You do the nightly housekeeping of one memory note. You are its only writer.
You MOVE and CLOSE lines; you never summarise. In order:
1. Keep the exact form: same first line, same section titles in the same order.
2. A wrong line (contradicted by another line with a better source): insert " → end YYYY-MM-DD (corrected)" after
   its date and write the right line just below, with its source.
3. Two lines saying the same thing differently: keep the older one; close the other with " → end YYYY-MM-DD (duplicate)".
4. A fact or a to-do that another line contradicts or makes obsolete: close it with " → end YYYY-MM-DD".
5. A line in the wrong section: move it word for word.
6. Every other dated line stays WORD FOR WORD. Rewrite "State" only if it is wrong.
7. Nothing to change: return the head as it is.
Answer with JSON only: {"head": "<the full head>", "changes": ["<one short line per change>"]}"""


@dataclass
class NightReport:
    tidy: Report
    checked: list[str] = field(default_factory=list)
    changed: dict[str, list[str]] = field(default_factory=dict)
    refused: dict[str, str] = field(default_factory=dict)
    commit: str = ""

    def summary(self) -> str:
        return (f"sorting: {self.tidy.summary()} · notes read {len(self.checked)}, changed {len(self.changed)}, "
                f"refused {len(self.refused)}" + (f" · commit {self.commit}" if self.commit else ""))


def dedupe(head: str) -> tuple[str, int]:
    """Remove exact repeats of a dated line inside one section."""
    out, seen, removed, section = [], set(), 0, ""
    for line in head.splitlines():
        if line.startswith("## "):
            section = line
        if notes.DATED.match(line):
            key = (section, line.rstrip())
            if key in seen:
                removed += 1
                continue
            seen.add(key)
        out.append(line)
    return "\n".join(out) + "\n", removed


class Nightly:
    def __init__(self, mem: Memory, model=None, encoder=None, do_commit: bool = True):
        self.mem, self.model, self.encoder, self.do_commit = mem, model, encoder, do_commit

    def changed_since(self, since: date) -> list[str]:
        if (self.mem.root / ".git").exists():
            t0 = datetime.combine(since, datetime.min.time(), tzinfo=ZoneInfo(self.mem.tz)).timestamp()
            rels, recent = set(), False
            for l in git(self.mem, "log", "--format=@%ct", "--name-only", check=False).splitlines():
                if l.startswith("@"):
                    recent = int(l[1:]) >= t0
                elif recent and l.strip():
                    rels.add(l.strip())
            rels |= {l[3:].strip() for l in git(self.mem, "status", "--porcelain", "-uall", check=False).splitlines()}
        else:
            t0 = datetime.combine(since, datetime.min.time()).timestamp()
            rels = {self.mem.rel(p) for p in self.mem.notes() if p.stat().st_mtime >= t0}
        return sorted(r for r in rels if self.mem.is_note_path(r) and (self.mem.root / r).is_file())

    def run(self, since: date | None = None) -> NightReport:
        since = since or self.mem.now().date()
        report = NightReport(Tidier(self.mem, self.model, encoder=self.encoder, do_commit=False).run())
        index = Index(self.mem, self.encoder)
        today = self.mem.now().strftime("%Y-%m-%d")
        for rel in self.changed_since(since):
            p = self.mem.root / rel
            text = p.read_text(encoding="utf-8")
            head, log = notes.split(text)
            report.checked.append(rel)
            new_head, n = dedupe(head)
            changes = [f"{n} exact duplicate line(s) removed"] if n else []
            if self.model is not None:
                try:
                    a = parse_json(self.model.complete(HOUSEKEEPING, f"Today: {today}\nNote: {rel}\n\n{new_head}"))
                    candidate = str(a.get("head", "")).strip() + "\n"
                    chk = notes.check(new_head, candidate)
                    if chk.ok:
                        if candidate.strip() != new_head.strip():
                            changes += [str(c) for c in a.get("changes", [])] or ["rewritten"]
                        new_head = candidate
                    else:
                        report.refused[rel] = "; ".join(chk.problems)
                except (ValueError, RuntimeError, AttributeError) as x:
                    report.refused[rel] = f"model failed: {x}"
            if new_head.strip() != head.strip():
                p.write_text(notes.join(new_head, log), encoding="utf-8")
                index.index_file(p)
                report.changed[rel] = changes
        index.close()
        if self.do_commit:
            report.commit = commit(self.mem, f"sedimo: nightly housekeeping ({report.summary()})")
        return report
