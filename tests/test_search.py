from sedimo.encoders import HashingEncoder
from sedimo.search import Index


def test_words_find_a_fact_and_point_to_its_note(mem):
    hits = Index(mem).search("check-out old flat", mode="words", n=3)
    assert "topics/home/moving-to-lyon.md" in [h.path for h in hits]        # with the journal line of the decision
    assert Index(mem).search("Croix-Rousse rent", mode="words")[0].path == "topics/home/moving-to-lyon.md"


def test_accents_and_case_do_not_matter(mem):
    assert Index(mem).search("CROIX ROUSSE", mode="words")[0].path == "topics/home/moving-to-lyon.md"


def test_meaning_side_tolerates_typos(mem):
    hits = Index(mem).search("half marathn registred", mode="meaning", n=3)
    assert any(h.path == "topics/sport/half-marathon-2027.md" for h in hits)


def test_hybrid_merges_both_lists(mem):
    hits = Index(mem).search("van for moving day", n=5)
    assert {h.path for h in hits} & {"topics/home/moving-to-lyon.md", "buffer/2027-02-09.md"}


def test_kind_filter(mem):
    hits = Index(mem).search("train ticket", kinds=["recipe"])
    assert hits and all(h.kind == "recipe" for h in hits)


def test_public_caller_sees_recipes_only(mem):
    idx = Index(mem)
    assert idx.search("Tobias", mode="words")                      # owner sees the people note
    hits = idx.search("Tobias", mode="words", visible={"public"})
    assert all(h.kind == "recipe" for h in hits)


def test_share_marker_makes_a_note_public(mem):
    p = mem.root / "topics/sport/half-marathon-2027.md"
    lines = p.read_text().splitlines()
    lines[1] += " · share: public"
    p.write_text("\n".join(lines) + "\n")
    idx = Index(mem)
    idx.index_file(p)
    assert idx.search("bib collection", mode="words", visible={"public"})[0].path == p.relative_to(mem.root).as_posix()


def test_reindex_after_an_encoder_change(mem):
    class Small(HashingEncoder):
        def __init__(self):
            super().__init__(dim=32)
            self.name = "small"
    idx = Index(mem, Small())
    assert idx.fill_vectors() > 0                                   # every piece re-encoded for the new encoder
    assert idx.fill_vectors() == 0
