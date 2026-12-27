"""WO-TABTOP-1: a holding tab that holds nothing is refused.

Every perimeter emitter measures Z0 at the stock top and puts the tab top at
``-total_depth + tab_height``. When ``tab_height >= total_depth`` that top is at
or above Z0: the raised spans run in air, the part is cut free, and the header
still reports its tabs. A tab height of zero or less fails the same way from the
other side: the tab has no height, and the header still lists it. None of these
emitters has a no-tabs mode, so a tab is accepted only when both values are
finite and ``0 < tab_height < total_depth``. Equality, zero, negatives, NaN and
infinities are refused, and so is a bool or a non-number: uncheckable is not a
pass. Each emitter passes its own refusal type and units, and calls this before
it writes a line or does arithmetic with these values.
"""

from __future__ import annotations

import math
import numbers


def refuse_tab_top_at_stock_top(
    tab_height: float,
    total_depth: float,
    *,
    units: str,
    error: type[Exception],
) -> None:
    """Raise ``error`` unless both are finite and ``0 < tab_height < total_depth``.

    A bool or any non-real value (a string, None) is refused with ``error`` too,
    before any arithmetic: ``True`` would otherwise pass as 1.
    """
    for name, value in (("tab height", tab_height), ("total cut depth", total_depth)):
        if isinstance(value, bool) or not isinstance(value, numbers.Real):
            raise error(f"{name} must be a real number, not {type(value).__name__} {value!r}")
    checkable = math.isfinite(tab_height) and math.isfinite(total_depth)
    if not (checkable and 0.0 < tab_height < total_depth):
        raise error(
            f"tab height {tab_height:g} {units} must be less than the total cut depth "
            f"{total_depth:g} {units}, both finite and the tab height above 0: a tab "
            "with no height, or a tab top at or above Z0 (the stock top), holds nothing"
        )
