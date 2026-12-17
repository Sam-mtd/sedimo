# sedimo

**A memory for AI agents where entries settle into notes in batches. One writer, plain Markdown, nothing lost.**

> Provisional name. Status: early (0.1). Used in production by Moris, the personal assistant that also runs
> [IndexTrail](https://indextrail.pages.dev). sedimo is the generic rewrite of Moris's memory, with no personal data.

Agents are bad at editing their own memory. They overwrite facts, duplicate them across pages, keep stale ones, and
spend tokens re-reading everything. sedimo takes the pen away from them:

1. **Buffer.** An agent writes one short entry at a time (a fact, a decision, a person, a recipe lesson), always with
   its source. That's its only write access. An entry is searchable as soon as it's written.
2. **Sorting by batch.** Later, a single writer empties the Buffer. It picks a destination for each entry from the
   *beginning* of each note (never the whole memory), then rewrites each touched note once, with only its own
   entries. A cheap model is enough for the first step.
3. **Notes with the state on top.** A topic note opens with where things stand (State), then dated facts, decisions
   and to-dos, each with `[src: ...]`. A fact that stops being true is closed (`→ end 2027-02-02`), never deleted.
   The bottom of the note is an append-only log that is searched, not loaded.
4. **A check without a model.** Before any note is written, plain code checks that no dated line was lost or changed,
   that the title and sections are intact, and that no secret slipped in. If the check fails, the note isn't touched
   and the entries wait in the Buffer.
5. **Recipes.** How to do things lives apart from what happened: one short procedure per action, no dates, no names,
   with a "Done when" line. Lessons from finished tasks are merged into them.
6. **Search by words and by meaning.** SQLite FTS5 (BM25) and vectors, merged by rank (RRF). Hits point to a path; the
   agent then loads that one note.
7. **Nightly housekeeping.** Only the notes changed that day are read again: duplicates and obsolete facts are closed,
   wrong lines corrected against their source. It moves and closes; it never summarises. One git commit per pass.

## Layout

```
memory/
  PLAN.md                     what goes where
  buffer/2027-02-09.md        entries waiting to be sorted (the only place agents write)
  topics/<group>/<name>.md    one note per topic: state on top, log at the bottom
  people/<group>/<key>.md     one note per person or third party: identifiers, role, rights
  recipes/<group>/<name>.md   one short procedure per action
  journal/2027-02.md          one line per decision, append-only
  .index/                     search index (SQLite), rebuildable, not in git
```

Groups are just folders (`mkdir topics/work`). The memory is a git repository: the history is git, not `.bak` files.

A topic note:

```markdown
# Moving to Lyon
group: home · project: none · status: active

## State
Noor moves at the end of March. The new flat is signed; the old one is handed back on March 28.

## Facts
- 2027-01-15 → end 2027-02-02 : check-out of the old flat planned on March 31 [src: chat:118]
- 2027-02-02 : check-out of the old flat moved to March 28 [src: chat:131]

## Decisions
- 2027-01-20 : no professional movers « we do it ourselves, pizza for everyone » [src: chat:122]

## To do
- 2027-02-02 : book a 12 m³ van for March 27-28 (Noor) [src: chat:131]

## Log
- 2027-02-02 11:10 : landlord moved the check-out to March 28 [src: chat:131]
```

## Try it

Python 3.10 or later. No dependency for the core.

```sh
git clone https://github.com/Sam-mtd/sedimo && cd sedimo
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[test]"
python -m pytest -q                                   # 46 tests, a few seconds

sedimo init demo --example                            # a fictional memory (Noor, Tobias: they don't exist)
sedimo --memory demo search "when do we hand back the old flat"
sedimo --memory demo note topics/home/moving-to-lyon.md
sedimo --memory demo write fact "The internet line is ordered." --source chat:160 --target topics/home/moving-to-lyon.md
sedimo --memory demo tidy                             # without a model: entries with a target are filed
sedimo --memory demo tidy --model anthropic:claude-haiku-5-5   # with a model: classify and rewrite (pip install -e ".[anthropic]")
sedimo --memory demo nightly --model cmd:"claude -p --system-prompt {system}"
```

## Plug it into an agent

Give the agent three tools and nothing else:

| Tool | Python | Use |
|---|---|---|
| `write(kind, text, source, target?)` | `sedimo.buffer.write(mem, ...)` | the only way to remember something |
| `search(question)` | `sedimo.search.Index(mem).search(...)` | first, whenever a person, a project or the past comes up |
| `note(path)` | `sedimo.cli.read_note(mem, path)` | load the note a search pointed to |

Run `sedimo tidy` on a timer (every hour, or every N entries) and `sedimo nightly` once a night.

**Models.** Anything with `complete(system, prompt) -> str`: `AnthropicModel`, `CommandModel` (any command line that
reads stdin, for local models), or your own. Without a model, entries that name their target are filed
mechanically, the others wait, and recipes wait too.

**Meaning search.** The default encoder hashes character trigrams: no dependency, it handles typos, plurals and
missing accents, but it doesn't understand meaning. For real semantic search, install `.[meaning]` and pass
`SentenceTransformerEncoder("intfloat/multilingual-e5-small")` (or `BAAI/bge-m3`) to `Index`. Everything stays local.

**Privacy.** Notes are private unless they carry `share: public` near the top; recipes are public. When the caller
isn't the memory's owner (a group chat, a third party), search with `visible={"public"}`: the filter runs in SQL
before ranking. Entries that look like passwords, tokens or access codes are refused at the door.

## How it compares

Honest, short, and from reading the projects' docs, not from benchmarks we ran. sedimo has not been run on
LongMemEval or LoCoMo.

- **Letta (ex MemGPT)**: the agent edits its own memory blocks in context and pages older material in and out
  through tools, on a server with a database. It's live and flexible. sedimo does the opposite: the agent never
  edits a note, a batch writer does, behind a model-free check. Less immediate, fewer ways to corrupt memory, and
  sorting can run on a small model.
- **Mem0**: an LLM extracts facts from each message and decides to add, update or delete them in a vector store
  (with an optional graph). It's built for many users and has a hosted service. sedimo works per batch, never
  deletes (it closes with an end date), keeps the source of every fact, and stores plain Markdown you can read
  and diff in git.
- **Zep / Graphiti**: a temporal knowledge graph whose facts are invalidated by date rather than deleted. That's the
  closest idea to sedimo's "→ end". Graphiti needs a graph database and answers graph queries; sedimo keeps
  validity in text files and has no entity resolution beyond one note per person.
- **Hindsight (Vectorize)**: retain / recall / reflect, with separate kinds of memory (world facts, experiences,
  opinions) and several retrieval strategies combined; strong scores reported by its authors. It runs as a service
  with Postgres. sedimo is a library and a folder, much smaller, and unmeasured on those benchmarks.
- **Anthropic, "The components of agent memory"** (Nov 2026): raw logs, notes, a wiki page per topic, a small block
  loaded every time, and offline consolidation. Their reported finding that one writer per page keeps facts better
  than several agents writing the same page is the core bet here. sedimo is one implementation of that pattern:
  journal = raw log, Buffer = notes, topics = wiki, nightly = consolidation. Unlike Anthropic's memory tool, where
  the model reads and writes files itself, sedimo's agent only appends to the Buffer.

What sedimo is not: a hosted service, a graph, a multi-tenant store, or a context-compaction system.

## Limits

- Early. The design comes from weeks of daily use in one assistant; this generic package is new.
- Without a model, State isn't rewritten and recipes aren't merged.
- One memory, one machine: a file lock serialises writers; no server.
- The hashing encoder is not semantic (see above).

## License

[Apache-2.0](LICENSE). sedimo is a library meant to live inside other people's agents, open or closed; a
permissive license with a patent grant makes that easy.

*Version française : [README.fr.md](README.fr.md).*
