"""One program builder for pocket G-code (POCKET-R8a, handoff section 7.3).

Header, body and footer come from ``post_profiles.json`` through the existing
``_load_post_profiles`` and ``_apply_adaptive_feed``. Rules:

* exactly one unit code (G21: the planner refuses anything but mm, POCKET-R7b);
* a move to safe Z (above Z0) before any XY move;
* exactly one spindle line, ``spindle_line(spindle_rpm)``, after the first
  move to safe Z and before the first cut (POCKET-R9b, D26); the post headers
  carry none. ``spindle_rpm`` is required and > 0: there is no default speed and
  no dry run (``0`` used to drop the spindle line, and was refused for any
  program that cuts);
* at least one move below Z0: a program that cuts nothing is refused;
* exactly one program end (M2 or M30), as the last line;
* an unknown ``post_id`` raises.

Before this, ``/gcode`` built a program and then ``export_gcode`` wrapped it in
a second header and footer (two unit codes, two program ends), and the hash
was taken of the text before that second wrap.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from .machine_limits import spindle_line
from .planner_input_error import PlannerInputError
from .post_profiles import _apply_adaptive_feed, _load_post_profiles, _merge_adaptive_override
from app.util.gcode.comment import gcode_comment

_END = re.compile(r"^\s*M0*(2|30)\b", re.I)
_UNITS = re.compile(r"^\s*G2[01]\b", re.I)
_SPINDLE_ON = re.compile(r"^\s*M0*[34]\b", re.I)
_DWELL = re.compile(r"^\s*G0*4\b", re.I)


def mcode_refusal(post_id: str, feed_override: Optional[Dict[str, Any]] = None) -> Optional[str]:
    """POCKET-R9a (D25): why ``mode=mcode`` cannot be written for this post, or None.

    Only a post whose own profile names mcode_start and mcode_end (codes its
    controller accepts) may use mcode mode. Codes sent in a request override do
    not count: GRBL has no M200/M201 (open items 32, 58).
    """
    profile = _load_post_profiles().get(post_id) or {}
    own = profile.get("adaptive_feed") or {}
    asked = (feed_override or {}).get("mode")
    mode = own.get("mode", "comment") if asked in (None, "inherit") else asked
    if mode != "mcode" or (own.get("mcode_start") and own.get("mcode_end")):
        return None
    return (f"feed mode 'mcode' needs M-codes the controller accepts; post {post_id!r} names none "
            f"(use 'comment' or 'inline_f')")


def _post(post_id: str, feed_override: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    profiles = _load_post_profiles()
    if post_id not in profiles:
        raise PlannerInputError(f"Unknown post_id {post_id!r}. Available: {', '.join(sorted(profiles))}")
    if any((feed_override or {}).get(k) is not None for k in ("mcode_start", "mcode_end")):
        raise PlannerInputError("a feed override may not supply M-code text; M-codes come from the post profile (open item 116)")
    if (feed_override or {}).get("inline_min_f") is not None:
        raise PlannerInputError("inline_min_f is no longer accepted: the planner's feed is written as given (open item 117)")
    refusal = mcode_refusal(post_id, feed_override)
    if refusal:
        raise PlannerInputError(refusal)
    return _merge_adaptive_override(profiles[post_id], feed_override)


def _header(post: Dict[str, Any]) -> List[str]:
    """One G21, then the post's header without unit, spindle or dwell lines (D26)."""
    return ["G21"] + [l for l in post.get("header") or []
                      if not (_UNITS.match(l) or _SPINDLE_ON.match(l) or _DWELL.match(l))]


def _spindle_block(post: Dict[str, Any], spindle_rpm: float, dwell_s: Optional[float]) -> List[str]:
    """``spindle_line`` then the ramp-up dwell: the post's own G4 line, or
    ``dwell_s`` seconds when given (0 removes it; POCKET-R8b)."""
    if dwell_s is None:
        return [spindle_line(spindle_rpm)] + [l for l in post.get("header") or [] if _DWELL.match(l)]
    if dwell_s < 0:
        raise PlannerInputError(f"spindle dwell must be 0 or positive, got: {dwell_s} s")
    return [spindle_line(spindle_rpm)] + ([f"G4 P{dwell_s:g}"] if dwell_s > 0 else [])


def _footer(post: Dict[str, Any], post_id: str) -> List[str]:
    """The post's footer with its program end moved last: nothing may follow it."""
    ftr = list(post.get("footer") or [])
    ends = [l for l in ftr if _END.match(l)]
    if len(ends) != 1:
        raise ValueError(f"post {post_id!r} footer must hold exactly one M2/M30, has {ends}")
    return [l for l in ftr if not _END.match(l)] + ends


def _check_moves(moves: List[Dict[str, Any]]) -> int:
    """Index just after the first move to safe Z (above Z0): the spindle goes on there.

    XY before safe Z, or a move below Z0 before safe Z, is a defect (ValueError,
    500). No move below Z0 at all is refused (422): the spindle would run with
    nothing to cut (open item 113's symptom, on every program this writes).
    """
    at: Optional[int] = None
    cuts = False
    for i, m in enumerate(moves):
        if ("x" in m or "y" in m) and at is None:
            raise ValueError(f"move {i} goes to XY before any move to safe Z: {m}")
        if "z" in m:
            z = float(m["z"])
            if z < 0 and at is None:
                raise ValueError(f"move {i} goes below Z0 before any move to safe Z: {m}")
            at = i + 1 if at is None and z > 0 else at
            cuts = cuts or z < 0
    if not cuts:
        raise PlannerInputError("the program holds no move below Z0: nothing to cut (open item 113)")
    return at


def build_program(
    moves: List[Dict[str, Any]],
    post_id: str,
    spindle_rpm: float,
    *,
    feed_override: Optional[Dict[str, Any]] = None,
    spindle_dwell_s: Optional[float] = None,
) -> str:
    """The complete program text for ``moves`` on ``post_id``.

    ``feed_override`` is the adaptive-feed override merged into the post
    (``_merge_adaptive_override``); batch export uses it to pick the mode.
    ``spindle_rpm`` is required (D26). ``spindle_dwell_s`` replaces the post's
    spindle ramp-up dwell (0 removes it); the DXF route takes it as input
    (POCKET-R8b).
    """
    post = _post(post_id, feed_override)
    spindle = _spindle_block(post, spindle_rpm, spindle_dwell_s)
    at = _check_moves(moves)
    mode = (post.get("adaptive_feed") or {}).get("mode", "comment")
    meta = gcode_comment(f"POST={post_id};UNITS=mm;FEED_MODE={mode}")
    body = (_apply_adaptive_feed(moves=moves[:at], post=post, base_units="mm") + spindle
            + _apply_adaptive_feed(moves=moves[at:], post=post, base_units="mm"))
    return "\n".join(_header(post) + [meta] + body + _footer(post, post_id)) + "\n"
