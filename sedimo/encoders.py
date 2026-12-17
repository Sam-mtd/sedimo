"""Encoders for the "meaning" half of the search. An encoder turns texts into unit vectors.

- `HashingEncoder` (default, no dependency): character trigrams hashed into a small vector. It catches spelling
  variants, plurals, missing accents and typos, but it does NOT understand meaning ("flat" won't find "apartment").
- `SentenceTransformerEncoder`: a real embedding model, run locally (`pip install sedimo[meaning]`). A multilingual
  model such as `BAAI/bge-m3` or `intfloat/multilingual-e5-small` finds "apartment" from "flat", in French or English.

Any object with `name`, `dim` and `encode(texts, query=False) -> list[list[float]]` works.
"""
from __future__ import annotations

import hashlib
import math
import unicodedata


def _plain(t: str) -> str:
    t = unicodedata.normalize("NFKD", t.lower())
    return "".join(c for c in t if not unicodedata.combining(c))


class HashingEncoder:
    def __init__(self, dim: int = 256):
        self.dim = dim
        self.name = f"hashing-trigrams-{dim}"

    def _vec(self, text: str) -> list[float]:
        v = [0.0] * self.dim
        for word in _plain(text).split():
            w = f" {word} "
            for i in range(len(w) - 2):
                h = int.from_bytes(hashlib.blake2b(w[i:i + 3].encode(), digest_size=4).digest(), "little")
                v[h % self.dim] += 1.0 if h & 1 << 31 else -1.0
        n = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / n for x in v]

    def encode(self, texts, query: bool = False):
        return [self._vec(t) for t in texts]


class SentenceTransformerEncoder:
    def __init__(self, model: str = "intfloat/multilingual-e5-small", query_prefix: str | None = None,
                 text_prefix: str | None = None):
        from sentence_transformers import SentenceTransformer  # optional dependency

        self.m = SentenceTransformer(model)
        self.name = model
        self.dim = self.m.get_sentence_embedding_dimension()
        e5 = "e5" in model
        self.qp = query_prefix if query_prefix is not None else ("query: " if e5 else "")
        self.tp = text_prefix if text_prefix is not None else ("passage: " if e5 else "")

    def encode(self, texts, query: bool = False):
        pre = self.qp if query else self.tp
        return self.m.encode([pre + t for t in texts], normalize_embeddings=True).tolist()
