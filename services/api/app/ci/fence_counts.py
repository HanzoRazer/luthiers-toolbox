"""Compare fence violations to a baseline by count, not by line (POCKET-R5b).

Every fence baseline key has the form ``fence|file|line|...``. Comparing keys
as sets made the line number part of a violation's identity, so an ordinary
edit that shifted a known violation down a few lines looked like one new
violation and one resolved one, and failed the ratchet.

Here the line is dropped from both sides and the violations are counted per
``fence|file|...`` group. A group fails only when it now has more violations
than the baseline allows. Counts, not sets: a second violation of the same
kind in a file that already has one is still new.

The baseline files keep their line-keyed format and are not rewritten; the
line is read out when they are compared.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Dict, Iterable, List

__all__ = ["CountDelta", "count_delta", "unlined"]

LINE_FIELD = 2


def unlined(key: str) -> str:
    """``fence|file|line|rest`` -> ``fence|file|rest`` (the rest may contain ``|``)."""
    parts = key.split("|", LINE_FIELD + 1)
    if len(parts) <= LINE_FIELD + 1 or not parts[LINE_FIELD].isdigit():
        raise ValueError(f"fence key has no line field: {key!r}")
    return "|".join(parts[:LINE_FIELD] + parts[LINE_FIELD + 1:])


def _counts(keys: Iterable[str]) -> Counter:
    # Distinct line-keyed entries, as the baseline stores them: two hits on one
    # line count once on both sides.
    return Counter(unlined(k) for k in set(keys))


@dataclass(frozen=True)
class CountDelta:
    """Groups over and under their baseline count."""

    new: Dict[str, int]
    resolved: int
    over_keys: List[str]

    @property
    def has_new(self) -> bool:
        return bool(self.new)


def count_delta(current: Iterable[str], baseline: Iterable[str]) -> CountDelta:
    """Compare line-keyed ``current`` violations with a line-keyed ``baseline``.

    ``new`` maps each group with more violations than the baseline to the excess;
    ``over_keys`` lists that group's current line-keyed entries, for the report;
    ``resolved`` is how many baselined violations are gone.
    """
    current = set(current)
    c, b = _counts(current), _counts(baseline)
    new = {g: c[g] - b[g] for g in c if c[g] > b[g]}
    resolved = sum(b[g] - c[g] for g in b if b[g] > c[g])
    over_keys = sorted(k for k in current if unlined(k) in new)
    return CountDelta(new=new, resolved=resolved, over_keys=over_keys)
