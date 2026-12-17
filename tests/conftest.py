import json
import shutil
from pathlib import Path

import pytest

from sedimo.cli import EXAMPLE, init
from sedimo.config import Memory


@pytest.fixture()
def mem(tmp_path) -> Memory:
    """A fresh copy of the fictional example memory, in git, indexed."""
    return init(tmp_path / "memory", example=True)


@pytest.fixture()
def empty(tmp_path) -> Memory:
    m = init(tmp_path / "empty")
    for g in ("home", "work"):
        (m.root / "topics" / g).mkdir()
    (m.root / "people" / "friends").mkdir()
    (m.root / "recipes" / "home").mkdir()
    return m


class FakeModel:
    """Answers from a list of callables or strings; records every call."""

    def __init__(self, *answers, default=None):
        self.answers = list(answers)
        self.default = default
        self.calls = []

    def complete(self, system, prompt):
        self.calls.append((system, prompt))
        a = self.answers.pop(0) if self.answers else self.default
        return a(system, prompt) if callable(a) else a


def as_json(x) -> str:
    return json.dumps(x, ensure_ascii=False)


def same_head(system, prompt):
    """A model that changes nothing (sorting rewrite or nightly housekeeping)."""
    if "--- HEAD ---" in prompt:
        return as_json({"head": prompt.split("--- HEAD ---\n")[1].split("--- END HEAD ---")[0], "log": []})
    if system.startswith("You sort"):
        return "[]"
    return as_json({"head": prompt.split("\n\n", 1)[1], "changes": []})
