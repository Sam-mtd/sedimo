"""The language model is pluggable: anything with `complete(system, prompt) -> str`.

- `AnthropicModel`: Claude through the official SDK (`pip install sedimo[anthropic]`, key in ANTHROPIC_API_KEY).
- `CommandModel`: any command line that reads the prompt on stdin and prints the answer (a local model, `claude -p`,
  `llm`, `ollama run ...`). `{system}` in the command is replaced by the system prompt.
- No model at all: the sorting pass still files entries that name their target, mechanically.

Only two calls exist: *classify* a batch of entries (cheap model is fine) and *rewrite* one note with its entries.
"""
from __future__ import annotations

import json
import re
import subprocess
from typing import Protocol


class Model(Protocol):
    def complete(self, system: str, prompt: str) -> str: ...


class AnthropicModel:
    def __init__(self, model: str = "claude-haiku-5-5", max_tokens: int = 4000):
        import anthropic  # optional dependency

        self.client = anthropic.Anthropic()
        self.model, self.max_tokens = model, max_tokens

    def complete(self, system: str, prompt: str) -> str:
        r = self.client.messages.create(model=self.model, max_tokens=self.max_tokens, system=system,
                                        messages=[{"role": "user", "content": prompt}])
        return "".join(b.text for b in r.content if getattr(b, "type", "") == "text")


class CommandModel:
    def __init__(self, command: list[str], timeout: int = 600):
        self.command, self.timeout = command, timeout

    def complete(self, system: str, prompt: str) -> str:
        cmd = [c.replace("{system}", system) for c in self.command]
        stdin = prompt if any("{system}" in c for c in self.command) else f"{system}\n\n{prompt}"
        r = subprocess.run(cmd, input=stdin, capture_output=True, text=True, timeout=self.timeout)
        if r.returncode != 0:
            raise RuntimeError(f"model command failed ({r.returncode}): {r.stderr[:300]}")
        return r.stdout


def parse_json(text: str):
    """The first JSON object or array in a model answer (code fences tolerated). Raises ValueError."""
    t = re.sub(r"^```(?:json)?\s*|\s*```\s*$", "", (text or "").strip())
    pairs = sorted((("{", "}"), ("[", "]")), key=lambda oc: t.find(oc[0]) if t.find(oc[0]) >= 0 else len(t))
    for opener, closer in pairs:                 # the outermost bracket first: an array of objects stays an array
        i, j = t.find(opener), t.rfind(closer)
        if i >= 0 and j > i:
            try:
                return json.loads(t[i:j + 1])
            except json.JSONDecodeError:
                continue
    raise ValueError("no JSON in the model answer")
