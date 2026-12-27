"""WO-TABTOP-1: a holding tab whose top reaches the stock top holds nothing.

Every perimeter emitter measures Z0 at the stock top and puts the tab top at
``-total_depth + tab_height``. When ``tab_height >= total_depth`` that top is at
or above Z0: the raised spans run in air, the part is cut free, and the header
still reports its tabs. Equality is refused (a tab top exactly at Z0 holds
nothing either), and so is NaN in either value: uncheckable is not a pass.
Each emitter passes its own refusal type and units, and calls
this before it writes a line.
"""

from __future__ import annotations


def refuse_tab_top_at_stock_top(
    tab_height: float,
    total_depth: float,
    *,
    units: str,
    error: type[Exception],
) -> None:
    """Raise ``error`` unless the tab top is provably below Z0 (NaN is refused)."""
    if not (tab_height < total_depth):
        raise error(
            f"tab height {tab_height:g} {units} must be less than the total cut depth "
            f"{total_depth:g} {units}: a tab top at or above Z0 (the stock top) "
            "holds nothing"
        )
