"""POCKET-R9b: the spindle line (D26) and machine limits (D27).

``spindle_line`` is the only place a pocket program's spindle speed is written:
no default, rounded up. ``check_machine_limits`` is the handoff's utility
(HANDOFF_POCKET_STEPS_9a-13 section 6): a profile that is given is checked for
feed, travel and spindle speed; no profile, no check.

Both raise or report ``PlannerInputError`` text, which the adaptive routes turn
into 422 (POCKET-R7e).
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .planner_input_error import PlannerInputError


def spindle_rpm_word(rpm: Optional[float]) -> int:
    """The S value written for ``rpm``: rounded up. Limits are checked with this value."""
    if rpm is None or rpm <= 0:
        raise PlannerInputError("spindle_rpm is required and must be > 0 (there is no default spindle speed)")
    return int(math.ceil(rpm))


def spindle_line(rpm: Optional[float]) -> str:
    """D26: the only place a spindle speed is written. Rounded up; no default."""
    return f"M3 S{spindle_rpm_word(rpm)}"


def check_machine_limits(profile: Optional[Dict[str, Any]], *, max_feed: float,
                         extents_mm: Sequence[float], spindle_rpm: float) -> List[str]:
    """D27. [] = within limits. No profile -> []. A profile missing a limit -> violation."""
    if profile is None:
        return []
    try:
        feed_xy = float(profile["limits"]["feed_xy"])
        travel = [float(t) for t in profile["axes"]["travel_mm"]]
        max_rpm = float(profile["spindle"]["max_rpm"])
    except (KeyError, TypeError, ValueError) as exc:
        return [f"profile {profile.get('id')!r} lacks a limit: {exc}"]
    out = []
    if max_feed > feed_xy:
        out.append(f"feed {max_feed:g} > limits.feed_xy {feed_xy:g}")
    for axis, ext, trav in zip("XYZ", extents_mm, travel):
        if ext > trav:
            out.append(f"{axis} extent {ext:g} mm > travel {trav:g} mm")
    if spindle_rpm > max_rpm:
        out.append(f"spindle {spindle_rpm:g} rpm > spindle.max_rpm {max_rpm:g}")
    return out


def moves_envelope(moves: Sequence[Dict[str, Any]]) -> Tuple[float, List[float]]:
    """(highest feed, [X, Y, Z] extents in mm) over every move, rapids included."""
    feeds = [float(m["f"]) for m in moves if m.get("f") is not None]
    ext = []
    for axis in "xyz":
        vals = [float(m[axis]) for m in moves if axis in m]
        ext.append(round(max(vals) - min(vals), 3) if vals else 0.0)
    return (max(feeds) if feeds else 0.0), ext


def enforce_machine_limits(profile: Optional[Dict[str, Any]], moves: Sequence[Dict[str, Any]],
                           spindle_rpm: Optional[float]) -> None:
    """D27: refuse, naming every limit exceeded. ``spindle_rpm`` None (a plan
    that writes no program) skips the spindle check only."""
    if profile is None:
        return
    max_feed, ext = moves_envelope(moves)
    rpm = spindle_rpm_word(spindle_rpm) if spindle_rpm is not None else 0
    out = check_machine_limits(profile, max_feed=max_feed, extents_mm=ext, spindle_rpm=rpm)
    if out:
        raise PlannerInputError(f"machine profile {profile.get('id')!r} limits exceeded: " + "; ".join(out))
