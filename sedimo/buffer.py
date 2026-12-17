"""The Buffer: the only place an agent writes. One short entry at a time, with its source.

    ## 2026-03-01 09:40 · fact · topics/home/moving.md
    The landlord agreed to a check-out on March 28.
    source: chat:42 · author: assistant

Agents never edit notes directly. They drop entries here, which costs a few tokens and can't break anything; a
single writer (the sorting pass) moves them into notes later, in batches. Each entry is searchable as soon as it is
written, so nothing waits for the sort to be findable.
"""
from __future__ import annotations

import fcntl
import hashlib
import re
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from . import journal
from .config import Memory
from .secrets import find_secret

KINDS = ("fact", "decision", "person", "recipe", "correction", "method")
SIZE = {"method": (10, 1200)}          # lines, characters
SIZE_DEFAULT = (5, 600)
HEADER = re.compile(r"^## (\d{4}-\d{2}-\d{2}) (\d{2}:\d{2}) · (\w+) · (.+?)\s*$")
TARGET = re.compile(r"^(\?|(topics|people|recipes)/[a-z0-9_-]+/[a-z0-9_-]+\.md)$")


class Refused(ValueError):
    """The entry was not written (reason in the message)."""


@dataclass
class Entry:
    date: str
    time: str
    kind: str
    target: str
    text: str
    source: str
    author: str
    file: Path
    block: str

    @property
    def id(self) -> str:
        return hashlib.sha1(self.block.encode()).hexdigest()[:8]


@contextmanager
def locked(mem: Memory):
    mem.root.joinpath(".index").mkdir(parents=True, exist_ok=True)
    with open(mem.root / ".index" / "buffer.lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def block(date, time, kind, target, text, source, author) -> str:
    return f"## {date} {time} · {kind} · {target}\n{text}\nsource: {source} · author: {author}\n"


def write(mem: Memory, kind: str, text: str, source: str, target: str = "?", author: str = "agent",
          index: bool = True) -> Entry:
    """Validate and append one entry. Raises Refused. A decision also gets its line in the journal right away."""
    text = "\n".join(l.rstrip() for l in str(text or "").strip().splitlines() if l.strip())
    target = (target or "?").strip()
    if kind not in KINDS:
        raise Refused(f"unknown kind {kind!r} (expected one of {', '.join(KINDS)})")
    max_lines, max_chars = SIZE.get(kind, SIZE_DEFAULT)
    if not text or len(text) > max_chars or text.count("\n") >= max_lines:
        raise Refused(f"text empty or too long (1 to {max_lines} lines, {max_chars} characters at most)")
    if not (source or "").strip():
        raise Refused("a source is required (where does this come from?)")
    if not TARGET.match(target):
        raise Refused(f"invalid target {target!r}: '?' or topics|people|recipes/<group>/<name>.md")
    if target != "?" and not (mem.root / target).parent.is_dir():
        raise Refused(f"unknown group in {target!r}")
    if find_secret(text):
        raise Refused("this looks like a secret: never in memory. Store it elsewhere and write where it is.")
    now = mem.now()
    d, t = now.strftime("%Y-%m-%d"), now.strftime("%H:%M")
    b = block(d, t, kind, target, text, " ".join(source.split()), " ".join(author.split()))
    with locked(mem):
        mem.buffer_dir.mkdir(parents=True, exist_ok=True)
        f = mem.buffer_dir / f"{d}.md"
        with open(f, "a", encoding="utf-8") as h:
            h.write(("\n" if f.stat().st_size else "") + b)
    if kind == "decision":
        group = target.split("/")[1] if target != "?" else "?"
        journal.add(mem, group, "decision", text, source, when=now)
    entry = Entry(d, t, kind, target, text, source, author, f, b)
    if index:
        from .search import Index
        Index(mem).index_file(f)
    return entry


def parse(text: str, file: Path) -> list[Entry]:
    out, lines, i = [], text.splitlines(), 0
    while i < len(lines):
        m = HEADER.match(lines[i])
        if not m:
            i += 1
            continue
        j = i + 1
        while j < len(lines) and not HEADER.match(lines[j]):
            j += 1
        body = [l for l in lines[i + 1:j] if l.strip()]
        src = body[-1] if body and body[-1].startswith("source:") else ""
        text_lines = body[:-1] if src else body
        sm = re.match(r"^source: (.*?) · author: (.*)$", src)
        source, author = (sm.group(1), sm.group(2)) if sm else (src[7:].strip(), "")
        blk = "\n".join([lines[i]] + body) + "\n"
        out.append(Entry(m.group(1), m.group(2), m.group(3), m.group(4), "\n".join(text_lines), source, author,
                         file, blk))
        i = j
    return out


def entries(mem: Memory) -> list[Entry]:
    out = []
    if mem.buffer_dir.is_dir():
        for f in sorted(mem.buffer_dir.glob("*.md")):
            out += parse(f.read_text(encoding="utf-8"), f)
    return out


def remove(mem: Memory, done: list[Entry]) -> None:
    """Take sorted entries out of the Buffer. An emptied day file is deleted."""
    by_file: dict[Path, set[str]] = {}
    for e in done:
        by_file.setdefault(e.file, set()).add(e.block)
    with locked(mem):
        for f, blocks in by_file.items():
            if not f.exists():
                continue
            keep = [e.block for e in parse(f.read_text(encoding="utf-8"), f) if e.block not in blocks]
            if keep:
                f.write_text("\n".join(keep), encoding="utf-8")
            else:
                f.unlink()
