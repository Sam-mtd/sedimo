from datetime import date

from conftest import FakeModel, as_json, same_head

from sedimo import buffer
from sedimo.cli import main, read_note
from sedimo.nightly import Nightly, dedupe


def test_dedupe_removes_exact_repeats_only():
    head = "# T\n\n## Facts\n- 2027-01-01 : a [src: x]\n- 2027-01-01 : a [src: x]\n- 2027-01-01 : a [src: y]\n"
    new, n = dedupe(head)
    assert n == 1 and new.count("- 2027-01-01 : a [src: x]") == 1 and "[src: y]" in new


def _night_model(path, change):
    """Housekeeping answer for one note (`change(head) -> head`), no change elsewhere."""
    def answer(system, prompt):
        if system.startswith("You do the nightly") and f"Note: {path}" in prompt:
            head = prompt.split("\n\n", 1)[1]
            return as_json({"head": change(head), "changes": ["closed a duplicate"]})
        return same_head(system, prompt)
    return FakeModel(default=answer)


def test_nightly_closes_a_duplicate_and_commits(mem):
    rel = "topics/sport/half-marathon-2027.md"
    p = mem.root / rel
    p.write_text(p.read_text().replace(
        "## Decisions", "- 2027-02-08 : 16 km long run done, felt fine [src: chat:141]\n\n## Decisions"))
    m = _night_model(rel, lambda h: h.replace("- 2027-02-08 : 16 km", "- 2027-02-08 → end 2027-02-09 (duplicate) : 16 km"))
    r = Nightly(mem, m).run()
    assert rel in r.checked and rel in r.changed
    assert "→ end 2027-02-09 (duplicate)" in p.read_text()
    assert r.commit


def test_nightly_only_reads_notes_changed_since(mem):
    r = Nightly(mem, FakeModel(default=same_head)).run(date(2999, 1, 1))
    assert r.checked == []
    p = mem.root / "people/friends/tobias.md"
    p.write_text(p.read_text() + "- 2027-02-09 : likes trail running [src: chat:160]\n")
    r = Nightly(mem, FakeModel(default=same_head)).run(date(2999, 1, 1))
    assert r.checked == ["people/friends/tobias.md"]                 # uncommitted change is seen


def test_nightly_refuses_a_destructive_rewrite(mem):
    rel = "topics/home/moving-to-lyon.md"
    p = mem.root / rel
    before = p.read_text()
    r = Nightly(mem, _night_model(rel, lambda h: "# Moving to Lyon\n")).run()
    assert rel in r.refused and "lost or changed" in r.refused[rel]
    assert notes_head(p.read_text()) == notes_head(before)


def notes_head(text):
    from sedimo import notes
    return notes.split(text)[0]


def test_cli_roundtrip(tmp_path, capsys):
    root = tmp_path / "m"
    assert main(["init", str(root)]) == 0
    (root / "topics" / "work").mkdir()
    assert main(["--memory", str(root), "write", "fact", "Quarterly report due on June 30.", "--source",
                 "mail:42", "--target", "topics/work/report.md"]) == 0
    assert main(["--memory", str(root), "tidy"]) == 0
    assert main(["--memory", str(root), "search", "quarterly report"]) == 0
    out = capsys.readouterr().out
    assert "topics/work/report.md" in out
    assert main(["--memory", str(root), "write", "fact", "my password is hunter2abc", "--source", "s"]) == 2


def test_note_tool_hides_the_log_and_refuses_other_folders(mem):
    t = read_note(mem, "topics/home/moving-to-lyon.md")
    assert t.startswith("# Moving to Lyon") and "## Log not loaded" in t and "lease received" not in t
    assert "Tobias Lind" in read_note(mem, "people/friends/tobias.md")
    assert "only topics/" in read_note(mem, "journal/2027-02.md")
    assert "only topics/" in read_note(mem, "../secrets.md")
    assert "recipes/travel/book-a-train.md" in read_note(mem, "recipes")


def test_example_memory_is_well_formed(mem):
    from sedimo import notes
    for p in mem.notes():
        head, _ = notes.split(p.read_text())
        assert notes.check(head, head).ok, p
    assert len(buffer.entries(mem)) == 2
