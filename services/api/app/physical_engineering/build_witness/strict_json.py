"""One JSON reading for every package document.

``json.loads`` keeps the last of two equal keys, so ``{"a": "PRODUCTION_READY",
"a": "x"}`` reads as ``{"a": "x"}`` while another reader may keep the first.
A sealed document must read one way only. ``loads`` refuses a repeated key.
``loads_all_pairs`` keeps every pair so the authority scan can still see a
claim hidden behind a later duplicate; it is used only to report on a
document that ``loads`` refused.
"""

from __future__ import annotations

import json


class DuplicateKeyError(ValueError):
    """A JSON object repeats a key. The document is ambiguous."""

    def __init__(self, key: str) -> None:
        super().__init__(f"duplicate key {key!r}")
        self.key = key


class Pairs(list):
    """A JSON object read with every (key, value) pair, duplicates included."""


def _unique(pairs: list[tuple[str, object]]) -> dict:
    result: dict = {}
    for key, value in pairs:
        if key in result:
            raise DuplicateKeyError(key)
        result[key] = value
    return result


def loads(text: str) -> object:
    """Parse JSON, refusing a repeated key in any object."""
    return json.loads(text, object_pairs_hook=_unique)


def loads_all_pairs(text: str) -> object:
    """Parse JSON keeping every pair: each object becomes ``Pairs``."""
    return json.loads(text, object_pairs_hook=Pairs)
