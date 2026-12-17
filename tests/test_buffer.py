import pytest

from sedimo import buffer
from sedimo.search import Index


def test_write_appends_a_block_with_source(empty):
    e = buffer.write(empty, "fact", "The boiler was serviced.", source="chat:7", target="topics/home/flat.md")
    text = e.file.read_text()
    assert text.startswith(f"## {e.date} {e.time} · fact · topics/home/flat.md\nThe boiler was serviced.\n")
    assert "source: chat:7 · author: agent" in text
    assert [x.text for x in buffer.entries(empty)] == ["The boiler was serviced."]


def test_entry_is_searchable_at_once(empty):
    buffer.write(empty, "fact", "The plumber comes on Thursday.", source="chat:8")
    hits = Index(empty).search("plumber", mode="words")
    assert hits and hits[0].kind == "buffer"


def test_decision_goes_to_the_journal_immediately(empty):
    e = buffer.write(empty, "decision", "Keep the old sofa.", source="chat:9", target="topics/home/flat.md")
    j = (empty.journal_dir / f"{e.date[:7]}.md").read_text()
    assert "| home | decision | Keep the old sofa. | chat:9" in j


@pytest.mark.parametrize("kind,text,source,target,why", [
    ("rumour", "x", "s", "?", "unknown kind"),
    ("fact", "", "s", "?", "empty"),
    ("fact", "\n".join(["line"] * 6), "s", "?", "too long"),
    ("fact", "a" * 601, "s", "?", "too long"),
    ("fact", "ok", "", "?", "source"),
    ("fact", "ok", "s", "notes/x.md", "invalid target"),
    ("fact", "ok", "s", "topics/nogroup/x.md", "unknown group"),
    ("fact", "The wifi password is Tr0ub4dor&3", "s", "?", "secret"),
    ("fact", "api key: sk-ant-abcdefghijklmnopqrstuv", "s", "?", "secret"),
])
def test_refusals(empty, kind, text, source, target, why):
    with pytest.raises(buffer.Refused, match=why):
        buffer.write(empty, kind, text, source=source, target=target)
    assert buffer.entries(empty) == []


def test_method_entries_may_be_longer(empty):
    text = "\n".join(f"step {i}" for i in range(9))
    assert buffer.write(empty, "method", text, source="run:1").kind == "method"


def test_remove_deletes_an_emptied_day_file(empty):
    a = buffer.write(empty, "fact", "one", source="s")
    b = buffer.write(empty, "fact", "two", source="s")
    buffer.remove(empty, [a])
    assert [e.text for e in buffer.entries(empty)] == ["two"]
    buffer.remove(empty, [b])
    assert not a.file.exists()
