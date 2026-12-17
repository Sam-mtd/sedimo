"""Refuse what looks like a secret before it reaches the memory. A memory is read back into prompts and committed to
git: a password, a token or an access code never belongs there. Write "stored in the vault (<name>)" instead.

The check is deliberately cautious: a false alarm costs one rewrite, a leak costs much more.
"""
from __future__ import annotations

import re

_KEYWORD = (r"(?:passwords?|passwd|passphrase|mots? de passe|mdp|pin(?:\s*code)?|code pin|digicode|passcode|"
            r"(?:door|access|entry|alarm|wifi|safe|gate)\s*codes?|codes? (?:de la porte|d'acc[eè]s|wifi|alarme)|api[ _-]?key|secret[ _-]?key|access[ _-]?token|bearer|token|jeton|cl[ée] d'api|private key)")
_VALUE = r"[\"'«“`]?\s*[^\s\"'»”`,;]{4,}"

PATTERNS = [
    re.compile(_KEYWORD + r"(?:\s*(?:is|est|=|:|->|→))+\s*" + _VALUE, re.I),               # password is: hunter22
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"\b(?:sk|pk|rk)-[A-Za-z0-9_-]{16,}"),                                    # sk-..., sk-ant-...
    re.compile(r"\b(?:ghp|gho|ghu|ghs|github_pat)_[A-Za-z0-9_]{20,}"),                    # GitHub tokens
    re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"),                                       # Slack
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),                                                 # AWS access key id
    re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{5,}"),       # JWT
    re.compile(r"\b(?=[A-Za-z0-9+/_-]*\d)(?=[A-Za-z0-9+/_-]*[A-Za-z])[A-Za-z0-9+/_-]{40,}={0,2}"),  # long opaque string
]


def find_secret(text: str) -> str | None:
    """Return the kind of secret found, or None."""
    for p in PATTERNS:
        if p.search(text or ""):
            return p.pattern[:40]
    return None
