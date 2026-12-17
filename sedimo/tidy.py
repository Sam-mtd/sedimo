"""The sorting pass: the single writer of the memory. It empties the Buffer into notes, in batches.

1. Classify: entries without a target get one, chosen from the *beginning* of each note (title, status, state),
   never from the whole memory. Options: an existing note, a new note (limited per pass), or "stay".
2. Rewrite: one call per touched note, with its head and only its own entries. The model rewrites State in place,
   adds dated facts and decisions, closes what no longer holds with "→ end", and returns lines to append to the log.
3. Check without a model (notes.check): no dated line lost or changed, same title and sections, no secret. A note
   that fails isn't written; its entries stay in the Buffer with the reason.
4. Write, take placed entries out of the Buffer, re-index, one git commit for the whole pass.

Without a model, step 1 is skipped (entries without a target wait) and step 2 is mechanical: one dated line per
entry in the right section, plus a log line. Recipes always need a model (merging a procedure is not mechanical).
"""
from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass, field

from . import buffer, notes
from .config import Memory
from .model import parse_json
from .search import Index

NOTHING_NEW = re.compile(r"^\s*nothing new\b", re.I)

CLASSIFY = """You sort short memory entries into notes. Each entry goes to exactly one destination.
Order of choice (take the first that fits):
1. The existing note whose business it is (a topic note; a people note for a fact about the person themself).
2. For a "recipe" or "method" entry: the recipe that performs this action.
3. If the entry opens a lasting matter (project, procedure, case) with no note yet:
   "new:topics/<group>/<short-name>.md|<Title>" (lowercase, hyphens, no accents). A person without a note:
   "new:people/<group>/<key>.md|<Display name>". A new way of doing something: "new:recipes/<group>/<name>.md|<Do X>".
4. Otherwise "stay" (it waits for the next pass), with a reason.
One piece of information, one place: before any "new:", look for a note that already covers it, in every group.
Several entries about the same new matter get the same new path. Use only the groups listed.
Answer with JSON only: [{"id": "<entry id>", "target": "<path>|new:<path>|<Title>|stay", "reason": "<short>"}]"""

REWRITE = """You are the only writer of one memory note. You receive its head (everything above "## Log") and new
entries. Merge the entries into the note.
Rules:
1. Keep the exact form: same first line, same section titles in the same order.
2. Every existing dated line stays WORD FOR WORD. A line that a new entry contradicts or supersedes is closed by
   inserting " → end YYYY-MM-DD" right after its date (today's date); it is never deleted.
3. Add each new fact as "- YYYY-MM-DD : <short fact> [src: <source>]" in the right section (Facts, Decisions,
   To do, Rights...). A decision may keep a one-line quote between « ».
4. Rewrite "State" (2 to 5 lines) so it says where things stand now.
5. Never write a password, access code or token.
6. For a recipe: keep it a short procedure, no case, no date, no names, no [src:]; merge the lesson into the steps
   or "Pitfalls:". Keep "Done when:".
Answer with JSON only: {"head": "<the full new head>", "log": ["- YYYY-MM-DD HH:MM : <what happened> [src: <source>]"]}"""


@dataclass
class Report:
    placed: list[str] = field(default_factory=list)
    stayed: dict[str, str] = field(default_factory=dict)
    created: list[str] = field(default_factory=list)
    written: list[str] = field(default_factory=list)
    commit: str = ""

    def summary(self) -> str:
        s = f"placed {len(self.placed)}, stayed {len(self.stayed)}, notes written {len(self.written)}"
        s += f", created {len(self.created)}" if self.created else ""
        return s + (f", commit {self.commit}" if self.commit else "")


def git(mem: Memory, *args, check=True) -> str:
    r = subprocess.run(["git", "-C", str(mem.root), *args], capture_output=True, text=True)
    if check and r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)}: {r.stderr.strip()}")
    return r.stdout


def commit(mem: Memory, message: str) -> str:
    """One commit for the pass, if the memory is a git repository and something changed."""
    if not (mem.root / ".git").exists():
        return ""
    git(mem, "add", "-A", ".")          # .index/ is in .gitignore (written by `sedimo init`)
    if subprocess.run(["git", "-C", str(mem.root), "diff", "--cached", "--quiet"]).returncode == 0:
        return ""
    git(mem, "-c", "user.name=sedimo", "-c", "user.email=sedimo@localhost", "commit", "-q", "-m", message)
    return git(mem, "rev-parse", "--short", "HEAD").strip()


def _one_line(text: str) -> str:
    return " ".join(text.split())


class Tidier:
    def __init__(self, mem: Memory, model=None, classifier=None, max_new: int = 8, batch: int = 40,
                 encoder=None, do_commit: bool = True):
        self.mem, self.model = mem, model
        self.classifier = classifier or model
        self.max_new, self.batch, self.encoder, self.do_commit = max_new, batch, encoder, do_commit

    # step 1 --------------------------------------------------------------------------------------------------------
    def classify(self, todo: list[buffer.Entry], report: Report) -> dict[str, tuple[str, str]]:
        """entry id -> (target path, title for a new note or "")."""
        out: dict[str, tuple[str, str]] = {}
        if not todo:
            return out
        if self.classifier is None:
            for e in todo:
                report.stayed[e.id] = "no target and no model to choose one"
            return out
        existing = {self.mem.rel(p): notes.head_summary(p.read_text(encoding="utf-8")) for p in self.mem.notes()}
        listing = "\n".join(f"- {p} : {h}" for p, h in existing.items()) or "(no notes yet)"
        new_paths: set[str] = set()
        for i in range(0, len(todo), self.batch):
            part = todo[i:i + self.batch]
            prompt = (f"Groups: {', '.join(self.mem.groups()) or '(none yet)'}\n\nNotes:\n{listing}\n\nEntries:\n" +
                      "\n".join(f"- id {e.id} · {e.kind} · {_one_line(e.text)}" for e in part))
            try:
                answer = parse_json(self.classifier.complete(CLASSIFY, prompt))
            except (ValueError, RuntimeError) as x:
                for e in part:
                    report.stayed[e.id] = f"classification failed: {x}"
                continue
            by_id = {str(a.get("id")): a for a in answer if isinstance(a, dict)}
            for e in part:
                a = by_id.get(e.id, {})
                t = str(a.get("target", "stay")).strip()
                if t.startswith("new:"):
                    path, _, title = t[4:].partition("|")
                    path = path.strip()
                    ok = self.mem.is_note_path(path) and path.split("/")[1] in self.mem.groups()
                    if not ok:
                        report.stayed[e.id] = f"refused new note {path!r} (bad path or unknown group)"
                    elif (self.mem.root / path).exists():
                        out[e.id] = (path, "")
                    elif path not in new_paths and len(new_paths) >= self.max_new:
                        report.stayed[e.id] = "too many new notes in this pass"
                    else:
                        new_paths.add(path)
                        out[e.id] = (path, title.strip() or path.split("/")[-1][:-3].replace("-", " ").capitalize())
                elif t in existing:
                    out[e.id] = (t, "")
                else:
                    report.stayed[e.id] = a.get("reason") or f"no destination ({t})"
        return out

    # step 2 --------------------------------------------------------------------------------------------------------
    def _mechanical(self, rel: str, head: str, log: str, entries: list[buffer.Entry]):
        sec_names = notes.sections(head)
        for e in entries:
            fact = f"- {e.date} : {_one_line(e.text)} [src: {e.source}]"
            wanted = "Decisions" if e.kind == "decision" else "Facts"
            if wanted not in sec_names:
                wanted = "Facts" if "Facts" in sec_names else None
            if wanted is None:
                return None
            head = _append_to_section(head, wanted, fact)
            if rel.startswith("topics/"):
                log = (log or "## Log\n").rstrip() + f"\n- {e.date} {e.time} : {_one_line(e.text)} [src: {e.source}]\n"
        return head, log

    def _rewrite(self, rel: str, head: str, entries: list[buffer.Entry]):
        today = self.mem.now().strftime("%Y-%m-%d")
        prompt = (f"Today: {today}\nNote: {rel}\n\n--- HEAD ---\n{head}\n--- END HEAD ---\n\nNew entries:\n" +
                  "\n".join(f"- {e.date} {e.time} · {e.kind} · {_one_line(e.text)} [src: {e.source}]"
                            for e in entries))
        answer = parse_json(self.model.complete(REWRITE, prompt))
        new_head = str(answer.get("head", "")).strip() + "\n"
        log_lines = [str(x).strip() for x in answer.get("log", []) if str(x).strip().startswith("- ")]
        return new_head, log_lines

    # the pass ------------------------------------------------------------------------------------------------------
    def run(self, limit: int | None = None) -> Report:
        report = Report()
        all_entries = buffer.entries(self.mem)[:limit] if limit else buffer.entries(self.mem)
        done: list[buffer.Entry] = []
        for e in all_entries:
            if e.kind == "method" and NOTHING_NEW.match(e.text):
                done.append(e)
                report.placed.append(e.id)
        rest = [e for e in all_entries if e not in done]
        targets = {e.id: (e.target, "") for e in rest if e.target != "?"}
        targets.update(self.classify([e for e in rest if e.target == "?"], report))

        by_note: dict[str, list[buffer.Entry]] = {}
        titles: dict[str, str] = {}
        for e in rest:
            if e.id in targets:
                path, title = targets[e.id]
                by_note.setdefault(path, []).append(e)
                if title:
                    titles[path] = title

        index = Index(self.mem, self.encoder)
        for rel, entries in by_note.items():
            p = self.mem.root / rel
            folder, group, name = rel.split("/")
            is_new = not p.exists()
            text = p.read_text(encoding="utf-8") if not is_new else notes.new_note(
                folder, group, name[:-3], titles.get(rel) or name[:-3].replace("-", " ").capitalize())
            head, log = notes.split(text)
            reason = ""
            if self.model is None:
                if folder == "recipes" or any(e.kind in ("recipe", "method") for e in entries):
                    reason = "recipes are merged by a model"
                else:
                    res = self._mechanical(rel, head, log, entries)
                    if res is None:
                        reason = "no Facts section in the note"
                    else:
                        new_head, log = res
            else:
                try:
                    new_head, log_lines = self._rewrite(rel, head, entries)
                    if log_lines:
                        log = (log or "## Log\n").rstrip() + "\n" + "\n".join(log_lines) + "\n"
                except (ValueError, RuntimeError, AttributeError) as x:
                    reason = f"rewrite failed: {x}"
            if not reason:
                chk = notes.check(head, new_head)
                if not chk.ok:
                    reason = "check failed: " + "; ".join(chk.problems)
                elif new_head.strip() == head.strip() and log == notes.split(text)[1] and not is_new:
                    reason = "the rewrite changed nothing"
            if reason:
                for e in entries:
                    report.stayed[e.id] = reason
                continue
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(notes.join(new_head, log), encoding="utf-8")
            index.index_file(p)
            report.written.append(rel)
            if is_new:
                report.created.append(rel)
            done += entries
            report.placed += [e.id for e in entries]

        if done:
            buffer.remove(self.mem, done)
            for f in {e.file for e in done}:
                index.index_file(f)
        index.close()
        if self.do_commit and (report.placed or report.written):
            report.commit = commit(self.mem, f"sedimo: sorting pass ({report.summary()})")
        return report


def _append_to_section(head: str, section: str, line: str) -> str:
    """Insert `line` at the end of `## section` (before the blank lines that precede the next section)."""
    lines = head.rstrip("\n").split("\n")
    start = next(i for i, l in enumerate(lines) if l.strip() == f"## {section}")
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    insert = end
    while insert > start + 1 and not lines[insert - 1].strip():
        insert -= 1
    lines.insert(insert, line)
    return "\n".join(lines) + "\n"
