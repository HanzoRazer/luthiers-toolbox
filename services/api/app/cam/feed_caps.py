"""Feed floors that cannot exceed the request (POCKET-R9a, decision D24).

A floor exists so a heavily slowed feed does not drop below a usable value.
It may raise a slowed feed; it may never raise a feed above what was asked
(open item 31: asked F100, got F120 from the post's floor).
"""
from __future__ import annotations

from .planner_input_error import PlannerInputError

# Live Learn's clamp, defined where the factor is computed:
# packages/client/src/components/adaptive/composables/useLiveLearning.ts L11-12
# (LL_MIN = 0.8, LL_MAX = 1.25). The server enforces the same range (POCKET-R9a);
# it used to ignore, silently, any factor outside 0.5-1.5. Whether a learned
# factor may raise a feed above the request without an opt-in: open item 118.
SESSION_FACTOR_MIN = 0.8
SESSION_FACTOR_MAX = 1.25


def capped_feed(requested: float, scaled: float, floor: float) -> float:
    """D24: a floor may raise a slowed feed, never above what was asked."""
    if requested <= 0:
        raise ValueError(f"requested feed must be > 0, got {requested}")
    return min(requested, max(floor, scaled))


def session_factor(value: float) -> float:
    """The Live Learn session factor, refused (422 via plan()) outside Live Learn's own clamp."""
    f = float(value)
    if not SESSION_FACTOR_MIN <= f <= SESSION_FACTOR_MAX:
        raise PlannerInputError(
            f"session_override_factor must be in [{SESSION_FACTOR_MIN}, {SESSION_FACTOR_MAX}] "
            f"(the Live Learn clamp), got: {f}")
    return f
