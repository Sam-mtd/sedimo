from sedimo import notes

HEAD = """# Flat
group: home · project: none · status: active

## State
All good.

## Facts
- 2027-01-01 : rent 900 € [src: a]
- 2027-01-02 → end 2027-01-10 : heating broken [src: b]

## Decisions
"""


def test_closing_a_fact_and_adding_one_passes():
    after = HEAD.replace("- 2027-01-01 : rent", "- 2027-01-01 → end 2027-02-01 : rent").replace(
        "## Decisions", "- 2027-02-01 : rent 950 € [src: c]\n\n## Decisions").replace("All good.", "Rent went up.")
    assert notes.check(HEAD, after).ok


def test_a_lost_fact_fails():
    after = HEAD.replace("- 2027-01-01 : rent 900 € [src: a]\n", "")
    c = notes.check(HEAD, after)
    assert not c.ok and "lost or changed" in c.problems[0]


def test_a_changed_fact_fails():
    assert not notes.check(HEAD, HEAD.replace("900", "990")).ok


def test_reopening_a_closed_fact_fails():
    c = notes.check(HEAD, HEAD.replace(" → end 2027-01-10", ""))
    assert not c.ok and "reopened" in c.problems[0]


def test_title_and_sections_are_fixed():
    assert not notes.check(HEAD, HEAD.replace("# Flat", "# Apartment")).ok
    assert not notes.check(HEAD, HEAD.replace("## Decisions\n", "")).ok


def test_state_is_free():
    assert notes.check(HEAD, HEAD.replace("All good.", "Everything changed, really.")).ok


def test_secret_added_fails():
    assert not notes.check(HEAD, HEAD.replace("All good.", "The door code is: 4821B")).ok


def test_split_and_join_keep_the_log():
    text = HEAD + "\n## Log\n- 2027-01-01 10:00 : signed [src: a]\n"
    head, log = notes.split(text)
    assert "## Log" not in head and log.startswith("## Log")
    assert notes.split(notes.join(head, log)) == (head, log)


def test_head_summary_reads_title_status_and_state():
    s = notes.head_summary(HEAD)
    assert s.startswith("# Flat group: home") and "All good." in s and "rent" not in s
