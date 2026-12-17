"""Command line.

  sedimo init <dir> [--example]            create the folders (and a fictional example memory)
  sedimo write <kind> "<text>" --source S [--target T] [--author A]
  sedimo search "<question>" [--n 8] [--kind topic,person] [--mode hybrid|words|meaning] [--public] [--json]
  sedimo note <path>                       a note's head (topics: without the log), or the list of a folder
  sedimo tidy [--model ...]                sorting pass (Buffer -> notes), one commit
  sedimo nightly [--since YYYY-MM-DD] [--model ...]
  sedimo reindex | status

The memory folder is --memory, else $SEDIMO_DIR, else ./memory.
--model: "none" (default), "anthropic:<model id>", or "cmd:<command line>" (prompt on stdin, see model.py).
"""
from __future__ import annotations

import argparse
import os
import shlex
import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

from . import buffer, notes
from .config import FOLDERS, Memory
from .search import Index, to_json

PLAN = """# Memory plan

| Folder | Content | Who writes |
|---|---|---|
| `buffer/` | `YYYY-MM-DD.md`: short entries waiting to be sorted | agents (`sedimo write`) |
| `topics/<group>/` | one note per topic: state on top, append-only log at the bottom | the sorting pass |
| `people/<group>/` | one note per person or third party: identifiers, role, rights | the sorting pass |
| `recipes/<group>/` | one short procedure per action, no cases, no dates | the sorting pass |
| `journal/` | `YYYY-MM.md`, one line per decision, never loaded whole | code |
| `.index/` | search index, rebuildable, not in git | code |

Rules: one piece of information, one place. A fact that no longer holds gets an end date, it is not erased.
Every dated fact carries its source `[src: ...]`. Search first, then load a note by its path.
Groups are the sub-folders: create one with `mkdir topics/<group>`.
"""

EXAMPLE = Path(__file__).resolve().parent / "example"


def init(root: Path, example: bool = False, git: bool = True) -> Memory:
    root = Path(root)
    if example:
        if root.exists() and any(root.iterdir()):
            raise SystemExit(f"{root} is not empty")
        shutil.copytree(EXAMPLE, root, dirs_exist_ok=True)
    root.mkdir(parents=True, exist_ok=True)
    for d in ("buffer", "journal", *FOLDERS):
        (root / d).mkdir(exist_ok=True)
    if not (root / "PLAN.md").exists():
        (root / "PLAN.md").write_text(PLAN, encoding="utf-8")
    gi = root / ".gitignore"
    if ".index/" not in (gi.read_text() if gi.exists() else ""):
        with open(gi, "a") as f:
            f.write(".index/\n")
    if git and shutil.which("git") and not (root / ".git").exists():
        subprocess.run(["git", "init", "-q", str(root)], check=True)
        subprocess.run(["git", "-C", str(root), "add", "-A"], check=True)
        subprocess.run(["git", "-C", str(root), "-c", "user.name=sedimo", "-c", "user.email=sedimo@localhost",
                        "commit", "-q", "-m", "sedimo: new memory"], check=True)
    mem = Memory(root)
    Index(mem).index_all()
    return mem


def read_note(mem: Memory, rel: str, max_chars: int = 12000) -> str:
    """What an agent's `note` tool returns: a topic's head (the log is searched, not loaded), a whole person note or
    recipe, or the list of a folder. Anything outside topics/, people/, recipes/ is refused."""
    rel = rel.strip().strip("/").removeprefix("./")
    parts = rel.split("/")
    if not rel or ".." in parts or parts[0] not in FOLDERS:
        return "note: only topics/, people/ and recipes/ are loaded here; search for the rest."
    p = mem.root / rel
    if p.is_dir() and len(parts) <= 2:
        rows = []
        for f in sorted(p.rglob("*.md")):
            t = f.read_text(encoding="utf-8")
            rows.append(f"{mem.rel(f)} : {notes.first_line(t).lstrip('# ')}")
        return "\n".join(rows) or f"{rel}: empty"
    if not p.is_file():
        return f"note: not found ({rel}). Search for the right path first."
    text = p.read_text(encoding="utf-8")
    if parts[0] == "topics":
        head, log = notes.split(text)
        text = head + ("\n(## Log not loaded: search for a dated event.)\n" if log else "")
    return text[:max_chars]


def load_model(spec: str):
    if not spec or spec == "none":
        return None
    kind, _, arg = spec.partition(":")
    if kind == "anthropic":
        from .model import AnthropicModel
        return AnthropicModel(arg or "claude-haiku-5-5")
    if kind == "cmd":
        from .model import CommandModel
        return CommandModel(shlex.split(arg))
    raise SystemExit(f"unknown model {spec!r}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="sedimo", description="A Buffer-first memory for AI agents.")
    ap.add_argument("--memory", default=os.environ.get("SEDIMO_DIR", "memory"))
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("init")
    a.add_argument("dir", nargs="?")
    a.add_argument("--example", action="store_true")
    a = sub.add_parser("write")
    a.add_argument("kind", choices=buffer.KINDS)
    a.add_argument("text")
    a.add_argument("--source", required=True)
    a.add_argument("--target", default="?")
    a.add_argument("--author", default="agent")
    a = sub.add_parser("search")
    a.add_argument("question")
    a.add_argument("--n", type=int, default=8)
    a.add_argument("--kind", default="")
    a.add_argument("--mode", default="hybrid", choices=("hybrid", "words", "meaning"))
    a.add_argument("--public", action="store_true", help="only what is shared (caller isn't the owner)")
    a.add_argument("--json", action="store_true")
    a = sub.add_parser("note")
    a.add_argument("path")
    for name in ("tidy", "nightly"):
        a = sub.add_parser(name)
        a.add_argument("--model", default=os.environ.get("SEDIMO_MODEL", "none"))
    sub.choices["tidy"].add_argument("--limit", type=int)
    sub.choices["nightly"].add_argument("--since")
    sub.add_parser("reindex")
    sub.add_parser("status")
    o = ap.parse_args(argv)

    if o.cmd == "init":
        mem = init(Path(o.dir or o.memory), o.example)
        print(f"memory ready: {mem.root}")
        return 0
    mem = Memory(Path(o.memory))
    if not mem.root.is_dir():
        print(f"no memory at {mem.root} (run: sedimo init {mem.root})", file=sys.stderr)
        return 1
    if o.cmd == "write":
        try:
            e = buffer.write(mem, o.kind, o.text, o.source, o.target, o.author)
        except buffer.Refused as x:
            print(f"refused: {x}", file=sys.stderr)
            return 2
        print(f"in the Buffer: {mem.rel(e.file)} (entry {e.id})")
    elif o.cmd == "search":
        idx = Index(mem)
        kinds = [k for k in o.kind.split(",") if k] or None
        hits = idx.search(o.question, n=o.n, kinds=kinds, mode=o.mode, visible={"public"} if o.public else None)
        print(to_json(hits) if o.json else ("\n".join(h.line() for h in hits) or "nothing found"))
    elif o.cmd == "note":
        print(read_note(mem, o.path))
    elif o.cmd == "tidy":
        from .tidy import Tidier
        r = Tidier(mem, load_model(o.model)).run(o.limit)
        print(r.summary())
        for i, why in r.stayed.items():
            print(f"  stayed {i}: {why}")
    elif o.cmd == "nightly":
        from .nightly import Nightly
        since = date.fromisoformat(o.since) if o.since else None
        r = Nightly(mem, load_model(o.model)).run(since)
        print(r.summary())
    elif o.cmd == "reindex":
        print(f"{Index(mem).index_all()} pieces indexed")
    elif o.cmd == "status":
        print(f"memory: {mem.root}\ngroups: {', '.join(mem.groups()) or '-'}\nnotes: {len(mem.notes())}\n"
              f"buffer entries: {len(buffer.entries(mem))}\nindex: {Index(mem).stats()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
