"""Hybrid search over the whole memory: words (SQLite FTS5, BM25) and meaning (vectors), merged by rank (RRF).

Everything is cut into small pieces before indexing: one piece per dated line, per bullet, per State block, per
journal line, per Buffer entry; recipes in chunks. A hit points to a path, so the agent loads the right note
afterwards instead of reading the whole memory.

Visibility: notes are `private` unless their first lines carry `share: public`; recipes are `public`. Pass
`visible={"public"}` when the caller is not the memory's owner (a group chat, a third party): the filter is applied
in SQL before ranking, so a hidden piece is never read.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import unicodedata
from array import array
from dataclasses import dataclass
from pathlib import Path

from .config import Memory
from .encoders import HashingEncoder

KINDS = ("topic", "person", "recipe", "journal", "buffer")
STOPWORDS = set("""a an the of and or to in on at for with is are was were be been it this that these those what
when where who how which do does did i you we they he she my your our their me us them from by as about any some
le la les un une des de du d l et ou à au aux en dans sur pour par avec ce cet cette ces qui que quoi quand où
comment est sont était été être il elle ils elles je tu nous vous on mon ma mes ton ta tes son sa ses notre votre
leur leurs y ne pas plus""".split())
DATE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
CHUNK = 1200


@dataclass
class Hit:
    kind: str
    date: str
    path: str
    context: str
    text: str
    score: float

    def line(self) -> str:
        snippet = " ".join(self.text.split())[:160]
        return f"[{self.kind}] {self.date or '----------'} · {self.path} · {self.context} · {snippet}"


def _plain(t: str) -> str:
    t = unicodedata.normalize("NFKD", t.lower())
    return "".join(c for c in t if not unicodedata.combining(c))


def _kind_of(rel: str) -> str | None:
    top = rel.split("/")[0]
    return {"topics": "topic", "people": "person", "recipes": "recipe", "journal": "journal",
            "buffer": "buffer"}.get(top)


def _visibility(rel: str, text: str) -> str:
    if rel.startswith("recipes/"):
        return "public"
    head = "\n".join(text.splitlines()[:4])
    m = re.search(r"\bshare:\s*([a-z0-9_:-]+)", head)
    return m.group(1) if m else "private"


def pieces(rel: str, text: str) -> list[tuple[str, str, str]]:
    """(context, text, date) pieces of one file."""
    kind = _kind_of(rel)
    out = []
    if kind in ("topic", "person"):
        lines = text.splitlines()
        title = lines[0].lstrip("# ").strip() if lines else rel
        section, block = "", []

        def flush():
            if block and section.lower() in ("state", "role"):
                t = " ".join(x.strip() for x in block if x.strip())
                if t:
                    out.append((f"{title} › {section}", t, ""))

        for l in lines[1:]:
            if l.startswith("## "):
                flush()
                section, block = l[3:].strip(), []
            elif section.lower() in ("state", "role"):
                block.append(l)
            elif l.strip().startswith("- ") or (section == "" and l.strip()):
                m = DATE.search(l)
                out.append((f"{title} › {section or 'header'}", l.strip()[2:] if l.strip().startswith("- ")
                            else l.strip(), m.group(1) if m else ""))
        flush()
    elif kind == "recipe":
        title = text.splitlines()[0].lstrip("# ").strip() if text.strip() else rel
        for i in range(0, len(text), CHUNK):
            out.append((title, text[i:i + CHUNK], ""))
    elif kind == "journal":
        for l in text.splitlines():
            if l.startswith("- "):
                m = DATE.search(l)
                out.append(("journal", l[2:], m.group(1) if m else ""))
    elif kind == "buffer":
        from .buffer import parse
        for e in parse(text, Path(rel)):
            out.append((f"buffer › {e.kind} › {e.target}", e.text + f" (source: {e.source})", e.date))
    return out


class Index:
    def __init__(self, mem: Memory, encoder=None):
        self.mem = mem
        self.encoder = encoder or HashingEncoder()
        mem.index_path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(mem.index_path, timeout=30)
        self.db.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS pieces(
            id INTEGER PRIMARY KEY, path TEXT NOT NULL, kind TEXT NOT NULL, date TEXT, visibility TEXT NOT NULL,
            context TEXT, text TEXT NOT NULL, plain TEXT NOT NULL, hash TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS pieces_path ON pieces(path);
        CREATE VIRTUAL TABLE IF NOT EXISTS fts USING fts5(plain, content='pieces', content_rowid='id',
            tokenize='unicode61 remove_diacritics 2');
        CREATE TRIGGER IF NOT EXISTS pieces_ai AFTER INSERT ON pieces BEGIN
            INSERT INTO fts(rowid, plain) VALUES (new.id, new.plain); END;
        CREATE TRIGGER IF NOT EXISTS pieces_ad AFTER DELETE ON pieces BEGIN
            INSERT INTO fts(fts, rowid, plain) VALUES ('delete', old.id, old.plain); END;
        CREATE TABLE IF NOT EXISTS vectors(id INTEGER PRIMARY KEY, encoder TEXT NOT NULL, v BLOB NOT NULL);
        """)

    def close(self):
        self.db.close()

    # indexing ------------------------------------------------------------------------------------------------------
    def index_file(self, path: Path) -> int:
        path = Path(path)
        rel = self.mem.rel(path)
        kind = _kind_of(rel)
        with self.db:
            ids = [r[0] for r in self.db.execute("SELECT id FROM pieces WHERE path = ?", (rel,))]
            self.db.executemany("DELETE FROM vectors WHERE id = ?", [(i,) for i in ids])
            self.db.execute("DELETE FROM pieces WHERE path = ?", (rel,))
            if kind is None or not path.is_file() or path.name.startswith("_"):
                return 0
            text = path.read_text(encoding="utf-8")
            vis = _visibility(rel, text)
            n = 0
            for ctx, t, d in pieces(rel, text):
                h = hashlib.sha1(f"{ctx}\n{t}".encode()).hexdigest()
                self.db.execute("INSERT INTO pieces(path, kind, date, visibility, context, text, plain, hash) "
                                "VALUES (?,?,?,?,?,?,?,?)", (rel, kind, d, vis, ctx, t, _plain(f"{ctx} {t}"), h))
                n += 1
        return n

    def index_all(self) -> int:
        with self.db:
            self.db.execute("DELETE FROM vectors")
            self.db.execute("DELETE FROM pieces")
        n = 0
        for folder in ("topics", "people", "recipes", "journal", "buffer"):
            d = self.mem.root / folder
            if d.is_dir():
                for p in sorted(d.rglob("*.md")):
                    n += self.index_file(p)
        self.fill_vectors()
        return n

    def fill_vectors(self) -> int:
        rows = self.db.execute("SELECT p.id, p.context, p.text FROM pieces p LEFT JOIN vectors v ON v.id = p.id "
                               "WHERE v.id IS NULL OR v.encoder != ?", (self.encoder.name,)).fetchall()
        for i in range(0, len(rows), 64):
            part = rows[i:i + 64]
            vecs = self.encoder.encode([f"{c}: {t}" for _, c, t in part])
            with self.db:
                self.db.executemany("INSERT OR REPLACE INTO vectors(id, encoder, v) VALUES (?,?,?)",
                                    [(r[0], self.encoder.name, array("f", v).tobytes()) for r, v in zip(part, vecs)])
        return len(rows)

    # searching -----------------------------------------------------------------------------------------------------
    def _filter(self, kinds, visible):
        where, args = [], []
        if kinds:
            where.append(f"p.kind IN ({','.join('?' * len(kinds))})")
            args += list(kinds)
        if visible is not None:
            where.append(f"p.visibility IN ({','.join('?' * len(visible))})")
            args += list(visible)
        return (" AND " + " AND ".join(where)) if where else "", args

    def _words(self, query, where, args, k):
        toks = [t for t in re.findall(r"\w+", _plain(query)) if t not in STOPWORDS and len(t) > 1]
        if not toks:
            return []
        q = " OR ".join(f'"{t}"*' for t in toks)
        sql = (f"SELECT p.id FROM fts JOIN pieces p ON p.id = fts.rowid WHERE fts MATCH ?{where} "
               f"ORDER BY bm25(fts) LIMIT ?")
        return [r[0] for r in self.db.execute(sql, [q, *args, k])]

    def _meaning(self, query, where, args, k):
        self.fill_vectors()
        qv = self.encoder.encode([query], query=True)[0]
        scored = []
        for i, blob in self.db.execute(f"SELECT p.id, v.v FROM pieces p JOIN vectors v ON v.id = p.id "
                                       f"WHERE v.encoder = ?{where}", [self.encoder.name, *args]):
            v = array("f")
            v.frombytes(blob)
            scored.append((sum(a * b for a, b in zip(qv, v)), i))
        scored.sort(reverse=True)
        return [i for s, i in scored[:k] if s > 0]

    def search(self, query: str, n: int = 8, kinds=None, visible=None, mode: str = "hybrid",
               candidates: int = 40, rrf_k: int = 10) -> list[Hit]:
        where, args = self._filter(kinds, visible)
        lists = []
        if mode in ("hybrid", "words"):
            lists.append(self._words(query, where, args, candidates))
        if mode in ("hybrid", "meaning"):
            lists.append(self._meaning(query, where, args, candidates))
        score: dict[int, float] = {}
        for lst in lists:
            for rank, i in enumerate(lst):
                score[i] = score.get(i, 0.0) + 1.0 / (rrf_k + rank + 1)
        best = sorted(score.items(), key=lambda x: -x[1])[:n]
        out = []
        for i, s in best:
            r = self.db.execute("SELECT kind, date, path, context, text FROM pieces WHERE id = ?", (i,)).fetchone()
            out.append(Hit(*r, score=round(s, 4)))
        return out

    def stats(self) -> dict:
        return {k: c for k, c in self.db.execute("SELECT kind, COUNT(*) FROM pieces GROUP BY kind")}


def to_json(hits) -> str:
    return json.dumps([h.__dict__ for h in hits], ensure_ascii=False, indent=1)
