"""One program builder for pocket G-code (POCKET-R8a, handoff section 7.3).

Header, body and footer come from ``post_profiles.json`` through the existing
``_load_post_profiles`` and ``_apply_adaptive_feed``. Rules:

* exactly one unit code (G21: the planner refuses anything but mm, POCKET-R7b);
* a move to safe Z (above Z0) before any XY move;
* the spindle on before the first move below Z0;
* exactly one program end (M2 or M30), as the last line;
* an unknown ``post_id`` raises.

``spindle_rpm`` replaces the S word of the post's spindle-on line. ``0`` is the
DXF dry run: the spindle line is dropped, and a program with any move below Z0
is refused, never emitted.

Before this, ``/gcode`` built a program and then ``export_gcode`` wrapped it in
a second header and footer (two unit codes, two program ends), and the hash
was taken of the text before that second wrap.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from .planner_input_error import PlannerInputError
from .post_profiles import _apply_adaptive_feed, _load_post_profiles, _merge_adaptive_override

_END = re.compile(r"^\s*M0*(2|30)\b", re.I)
_UNITS = re.compile(r"^\s*G2[01]\b", re.I)
_SPINDLE_ON = re.compile(r"^\s*M0*[34]\b", re.I)
_S_WORD = re.compile(r"\bS\s*[-+]?\d*\.?\d+", re.I)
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
    refusal = mcode_refusal(post_id, feed_override)
    if refusal:
        raise PlannerInputError(refusal)
    return _merge_adaptive_override(profiles[post_id], feed_override)


def _dwell(hdr: List[str], seconds: float) -> List[str]:
    """POCKET-R8b: the spindle ramp-up dwell, placed after spindle-on; 0 removes it."""
    if seconds < 0:
        raise PlannerInputError(f"spindle dwell must be 0 or positive, got: {seconds} s")
    out = [l for l in hdr if not _DWELL.match(l)]
    if seconds == 0:
        return out
    at = max((i + 1 for i, l in enumerate(out) if _SPINDLE_ON.match(l)), default=len(out))
    return out[:at] + [f"G4 P{seconds:g}"] + out[at:]


def _header(post: Dict[str, Any], spindle_rpm: Optional[float], dwell_s: Optional[float]) -> List[str]:
    hdr = [l for l in post.get("header") or [] if not _UNITS.match(l)]
    if dwell_s is not None:
        hdr = _dwell(hdr, dwell_s)
    if spindle_rpm is not None:
        if spindle_rpm < 0:
            raise PlannerInputError(f"spindle_rpm must be 0 (dry run) or positive, got: {spindle_rpm}")
        hdr = [l for l in hdr if not _SPINDLE_ON.match(l)] if spindle_rpm == 0 else [
            _S_WORD.sub(f"S{spindle_rpm:g}", l) if _SPINDLE_ON.match(l) else l for l in hdr]
        if spindle_rpm > 0 and not any(_SPINDLE_ON.match(l) for l in hdr):
            hdr.append(f"M3 S{spindle_rpm:g}")
    return ["G21"] + hdr


def _footer(post: Dict[str, Any], post_id: str) -> List[str]:
    """The post's footer with its program end moved last: nothing may follow it."""
    ftr = list(post.get("footer") or [])
    ends = [l for l in ftr if _END.match(l)]
    if len(ends) != 1:
        raise ValueError(f"post {post_id!r} footer must hold exactly one M2/M30, has {ends}")
    return [l for l in ftr if not _END.match(l)] + ends


def _check_moves(moves: List[Dict[str, Any]], spindle_on: bool) -> None:
    safe = False  # has any move reached a Z above Z0 yet?
    for i, m in enumerate(moves):
        if ("x" in m or "y" in m) and not safe:
            raise ValueError(f"move {i} goes to XY before any move to safe Z: {m}")
        if "z" in m:
            z = float(m["z"])
            safe = safe or z > 0
            if z < 0 and not spindle_on:
                raise PlannerInputError("spindle_rpm=0 is a dry run: it cannot hold a move below Z0")


def build_program(
    moves: List[Dict[str, Any]],
    post_id: str,
    spindle_rpm: Optional[float] = None,
    *,
    feed_override: Optional[Dict[str, Any]] = None,
    spindle_dwell_s: Optional[float] = None,
) -> str:
    """The complete program text for ``moves`` on ``post_id``.

    ``feed_override`` is the adaptive-feed override merged into the post
    (``_merge_adaptive_override``); batch export uses it to pick the mode.
    ``spindle_dwell_s`` replaces the post's spindle ramp-up dwell (0 removes
    it); the DXF route takes it as input (POCKET-R8b).
    """
    post = _post(post_id, feed_override)
    hdr = _header(post, spindle_rpm, spindle_dwell_s)
    _check_moves(moves, spindle_on=any(_SPINDLE_ON.match(l) for l in hdr))
    mode = (post.get("adaptive_feed") or {}).get("mode", "comment")
    meta = f"(POST={post_id};UNITS=mm;FEED_MODE={mode})"
    body = _apply_adaptive_feed(moves=moves, post=post, base_units="mm")
    return "\n".join(hdr + [meta] + body + _footer(post, post_id)) + "\n"
