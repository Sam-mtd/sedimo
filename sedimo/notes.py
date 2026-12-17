"""Note formats and the model-free check that guards every rewrite.

A topic note has a *head* (title, status line, State, People, Facts, Decisions, To do) rewritten in place, and a
*log* (`## Log`) that only ever grows. A fact that no longer holds is never deleted: it gets an end date,
`- 2026-03-01 → end 2026-04-02 : ...`. The check below enforces this, so a model that rewrites a note can't lose or
silently change a dated line: if it tries, the note isn't written and the entries stay in the Buffer.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

LOG_TITLE = "## Log"
DATED = re.compile(r"^- \d{4}-\d{2}-\d{2}\b")
END = re.compile(r"\s*→ end \d{4}-\d{2}-\d{2}(?:\s*\([^)]*\))?")
SECTION = re.compile(r"^## (.+?)\s*$", re.M)

# Sections a rewrite may change freely (prose, not dated facts).
FREE_SECTIONS = {"state", "people", "identifiers", "role"}

TOPIC = """# {title}
group: {group} · project: none · status: active

## State
{state}

## People

## Facts

## Decisions

## To do

## Log
"""

PERSON = """# {title}
key: {slug} · type: person · group: {group}

## Identifiers

## Role
{state}

## Rights

## Facts
"""

RECIPE = """# {title}
when: {state}
tools:

1. (first step)
Done when: (what you can check at the end)

Pitfalls:
"""

TEMPLATES = {"topics": TOPIC, "people": PERSON, "recipes": RECIPE}


def new_note(folder: str, group: str, slug: str, title: str, state: str = "(new)") -> str:
    return TEMPLATES[folder].format(title=title.strip(), group=group, slug=slug, state=state.strip())


def split(text: str) -> tuple[str, str]:
    """(head, log). The log starts at '## Log' (topics only); other notes are all head."""
    i = text.find("\n" + LOG_TITLE)
    if i < 0:
        return text.rstrip() + "\n", ""
    return text[: i + 1].rstrip() + "\n", text[i + 1:].rstrip() + "\n"


def join(head: str, log: str) -> str:
    return head.rstrip() + "\n\n" + log.rstrip() + "\n" if log.strip() else head.rstrip() + "\n"


def sections(head: str) -> list[str]:
    return [s.strip() for s in SECTION.findall(head)]


def section_lines(head: str) -> dict[str, list[str]]:
    out, cur = {}, None
    for line in head.splitlines():
        m = SECTION.match(line)
        if m:
            cur = m.group(1).strip()
            out[cur] = []
        elif cur is not None:
            out[cur].append(line)
    return out


def dated_lines(head: str) -> list[tuple[str, str]]:
    """(section, line) for every dated line outside the free sections."""
    out = []
    for sec, lines in section_lines(head).items():
        if sec.lower() in FREE_SECTIONS:
            continue
        out += [(sec, l.rstrip()) for l in lines if DATED.match(l)]
    return out


def fact_key(line: str) -> str:
    """A dated line without its end marker: closing a fact keeps its key."""
    return re.sub(r"\s+", " ", END.sub("", line)).strip()


def first_line(text: str) -> str:
    return text.strip().splitlines()[0].strip() if text.strip() else ""


@dataclass
class Check:
    ok: bool
    problems: list[str]


def check(before: str, after: str) -> Check:
    """Model-free check of a rewritten head.

    - same title line, same sections in the same order;
    - every dated line of `before` is still there, word for word, possibly closed with '→ end YYYY-MM-DD';
    - a line already closed stays closed;
    - nothing that looks like a secret was added.
    """
    from .secrets import find_secret

    problems = []
    if first_line(before) and first_line(after) != first_line(before):
        problems.append("title changed")
    if sections(before) and sections(after) != sections(before):
        problems.append(f"sections changed: {sections(before)} -> {sections(after)}")
    after_keys = {}
    for _, l in dated_lines(after):
        after_keys.setdefault(fact_key(l), []).append(l)
    for sec, l in dated_lines(before):
        k = fact_key(l)
        if k not in after_keys:
            problems.append(f"lost or changed in {sec}: {l[:80]}")
        elif END.search(l) and not any(END.search(x) for x in after_keys[k]):
            problems.append(f"reopened: {l[:80]}")
    if find_secret(after) and not find_secret(before):
        problems.append("possible secret added")
    return Check(not problems, problems)


def head_summary(text: str, chars: int = 300) -> str:
    """The beginning of a note (title, status, state): what the sorter reads to choose a destination."""
    head, _ = split(text)
    lines = []
    for line in head.splitlines():
        if line.startswith("## ") and line[3:].strip().lower() not in ("state", "role"):
            break
        if line.strip():
            lines.append(line.strip())
    return " ".join(lines)[:chars]
