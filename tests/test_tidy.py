import re
import subprocess

from conftest import FakeModel, as_json

from sedimo import buffer, notes
from sedimo.tidy import Tidier


def _log(mem):
    return subprocess.run(["git", "-C", str(mem.root), "log", "--format=%s"], capture_output=True,
                          text=True).stdout.splitlines()


def test_without_model_targeted_entries_are_filed_and_the_rest_waits(mem):
    r = Tidier(mem).run()
    note = (mem.root / "topics/home/moving-to-lyon.md").read_text()
    assert "- 2027-02-09 : Van booked with the rental agency for March 27-28, pick-up 8 am. [src: chat:152]" in note
    assert "- 2027-02-09 08:15 : Van booked" in notes.split(note)[1]            # log line too
    assert len(r.placed) == 1 and len(r.stayed) == 1
    assert [e.target for e in buffer.entries(mem)] == ["?"]
    assert r.commit and _log(mem)[0].startswith("sedimo: sorting pass")


def test_model_classifies_then_rewrites(mem):
    def classify(system, prompt):
        ids = re.findall(r"- id (\w+) ·", prompt)
        assert "topics/sport/half-marathon-2027.md : # Half marathon" in prompt    # beginnings only
        return as_json([{"id": ids[0], "target": "topics/sport/half-marathon-2027.md"}])

    def rewrite(system, prompt):
        head = prompt.split("--- HEAD ---\n")[1].split("--- END HEAD ---")[0]
        head = head.replace("- 2027-02-07 : buy new running shoes before March (Noor) [src: chat:140]",
                            "- 2027-02-07 → end 2027-02-09 : buy new running shoes before March (Noor) [src: chat:140]")
        head = head.replace("## Decisions", "- 2027-02-09 : new running shoes bought [src: chat:153]\n\n## Decisions")
        return as_json({"head": head, "log": ["- 2027-02-09 08:20 : shoes bought [src: chat:153]"]})

    def rewrite_home(system, prompt):
        head = prompt.split("--- HEAD ---\n")[1].split("--- END HEAD ---")[0]
        head = head.replace("- 2027-02-02 : book a 12 m³ van for March 27-28 (Noor) [src: chat:131]",
                            "- 2027-02-02 → end 2027-02-09 : book a 12 m³ van for March 27-28 (Noor) [src: chat:131]")
        return as_json({"head": head, "log": ["- 2027-02-09 08:15 : van booked [src: chat:152]"]})

    m = FakeModel(classify, rewrite_home, rewrite)
    r = Tidier(mem, m).run()
    assert sorted(r.written) == ["topics/home/moving-to-lyon.md", "topics/sport/half-marathon-2027.md"]
    assert buffer.entries(mem) == [] and not r.stayed
    sport = (mem.root / "topics/sport/half-marathon-2027.md").read_text()
    assert "→ end 2027-02-09 : buy new running shoes" in sport and "shoes bought [src: chat:153]" in sport


def test_a_rewrite_that_loses_a_fact_is_refused_and_entries_stay(mem):
    def bad(system, prompt):
        head = prompt.split("--- HEAD ---\n")[1].split("--- END HEAD ---")[0]
        return as_json({"head": head.replace("- 2027-01-12 : new flat signed", "- 2027-01-12 : flat signed"),
                        "log": []})

    m = FakeModel(as_json([]), bad)
    before = (mem.root / "topics/home/moving-to-lyon.md").read_text()
    r = Tidier(mem, m).run()
    assert (mem.root / "topics/home/moving-to-lyon.md").read_text() == before
    assert len(buffer.entries(mem)) == 2
    assert any("check failed" in why for why in r.stayed.values())


def test_new_note_is_created_from_the_template(empty):
    e = buffer.write(empty, "fact", "Started a pottery class on Tuesdays.", source="chat:1")
    cls = as_json([{"id": e.id, "target": "new:topics/home/pottery.md|Pottery class"}])

    def rewrite(system, prompt):
        head = prompt.split("--- HEAD ---\n")[1].split("--- END HEAD ---")[0]
        head = head.replace("(new)", "Pottery on Tuesdays.").replace(
            "## Decisions", "- 2027-03-01 : started on Tuesdays [src: chat:1]\n\n## Decisions")
        return as_json({"head": head, "log": []})

    r = Tidier(empty, FakeModel(cls, rewrite)).run()
    text = (empty.root / "topics/home/pottery.md").read_text()
    assert r.created == ["topics/home/pottery.md"] and text.startswith("# Pottery class\ngroup: home")
    assert "started on Tuesdays" in text


def test_new_note_in_unknown_group_or_bad_path_is_refused(empty):
    a = buffer.write(empty, "fact", "one", source="s")
    b = buffer.write(empty, "fact", "two", source="s")
    cls = as_json([{"id": a.id, "target": "new:topics/cooking/x.md|X"},
                   {"id": b.id, "target": "new:topics/home/../../etc.md|Y"}])
    r = Tidier(empty, FakeModel(cls)).run()
    assert len(r.stayed) == 2 and not r.written


def test_max_new_notes_per_pass(empty):
    es = [buffer.write(empty, "fact", f"thing {i}", source="s") for i in range(3)]
    cls = as_json([{"id": e.id, "target": f"new:topics/home/t{i}.md|T{i}"} for i, e in enumerate(es)])
    ok = lambda s, p: as_json({"head": p.split("--- HEAD ---\n")[1].split("--- END HEAD ---")[0].replace(
        "(new)", "x"), "log": []})
    r = Tidier(empty, FakeModel(cls, ok, ok), max_new=2).run()
    assert len(r.created) == 2 and list(r.stayed.values()) == ["too many new notes in this pass"]


def test_nothing_new_method_leaves_without_writing(empty):
    buffer.write(empty, "method", "nothing new, recipe home/pay-the-rent followed", source="run:3")
    r = Tidier(empty).run()
    assert r.placed and not r.written and buffer.entries(empty) == []


def test_recipe_entries_wait_for_a_model(mem):
    buffer.write(mem, "recipe", "Check the train fare can be exchanged.", source="run:4",
                 target="recipes/travel/book-a-train.md")
    r = Tidier(mem).run()
    assert "recipes are merged by a model" in r.stayed.values()
