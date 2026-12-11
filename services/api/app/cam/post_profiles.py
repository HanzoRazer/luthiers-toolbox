"""Post-processor profiles and adaptive-feed translation for pocket programs.

Moved from ``app/routers/adaptive/helpers.py`` (POCKET-R8a) so that
``app/cam/pocket_program.py`` can build programs without importing a router
module; ``helpers`` re-exports these names unchanged.
"""

import json
import os
from typing import Any, Dict, List, Literal, Optional

from .planner_input_error import PlannerInputError


def _load_post_profiles() -> Dict[str, Dict[str, Any]]:
    """
    Load post processor profiles from JSON configuration file.

    Returns:
        Dictionary mapping profile IDs to profile configurations
        Empty dict if file not found or invalid JSON

    Example:
        >>> profiles = _load_post_profiles()
        >>> 'GRBL' in profiles
        True

    Notes:
        - Profiles located in ../assets/post_profiles.json
        - Fails gracefully by returning empty dict
        - Used for adaptive feed mode configuration
    """
    profile_path = os.path.join(
        os.path.dirname(__file__), "..", "assets", "post_profiles.json"
    )
    try:
        with open(profile_path, "r") as f:
            profiles = json.load(f)
            return {p["id"]: p for p in profiles}
    except (FileNotFoundError, json.JSONDecodeError, KeyError):
        return {}


def _merge_adaptive_override(
    post: Dict[str, Any],
    override: Optional[Dict[str, Any]]
) -> Dict[str, Any]:
    """
    Merge user adaptive feed override with post processor profile.

    Allows runtime override of adaptive feed settings without modifying
    post-processor JSON configuration files. Honors "inherit" mode to
    preserve profile defaults.

    Args:
        post: Post processor profile dictionary
        override: User override dictionary with keys:
            - mode: "comment" | "inline_f" | "mcode" | "inherit"
            - slowdown_threshold: float (0-1)
            - inline_min_f: float (min feed rate in mm/min)
            - mcode_start: str (M-code for zone start)
            - mcode_end: str (M-code for zone end)

    Returns:
        Modified post profile with override applied

    Notes:
        - If override.mode is "inherit" or None, returns post unchanged
        - Only overrides keys present in override dict (partial updates)
        - Original post dict is not modified (creates copy)
    """
    if not override or override.get("mode") in (None, "inherit"):
        return post

    post = post.copy()
    adaptive_feed = (post.get("adaptive_feed") or {}).copy()

    # Explicit mode wins
    adaptive_feed["mode"] = override.get("mode", adaptive_feed.get("mode", "comment"))

    # Merge other keys if present
    for key in ("slowdown_threshold", "inline_min_f", "mcode_start", "mcode_end"):
        if override.get(key) is not None:
            adaptive_feed[key] = override[key]

    post["adaptive_feed"] = adaptive_feed
    return post


def _apply_adaptive_feed(
    moves: List[Dict[str, Any]],
    post: Optional[Dict[str, Any]],
    base_units: Literal["mm", "inch"]
) -> List[str]:
    """
    Apply adaptive feed translation based on post processor profile.

    Transforms move dictionaries with slowdown metadata into G-code lines
    with post-processor-specific feed control. Supports three modes:
    - comment: Emit (FEED_HINT START/END) comments around slowed segments
    - inline_f: the planner's slowed F values, with no annotation
    - mcode: Emit M-codes at zone boundaries (e.g., LinuxCNC M52 P...)

    POCKET-R9a (D23, D24, D25): the planner's move feed is the one slowdown
    authority. Every F is written as the move gives it: no post-side floor
    (asked F100 used to come out F120, open item 31) and no second scaling of
    an already-slowed feed in inline_f mode (F500 at 60% used to come out
    F180, open item 52). mcode mode needs the post's own mcode_start and
    mcode_end; there is no M200/M201 fallback (open items 32, 58).

    Args:
        moves: List of move dictionaries with meta.slowdown from L.2/L.3
               Each move has keys: code, x, y, z, i, j, f, meta
        post: Post processor profile dictionary with adaptive_feed config
              If None, defaults to comment mode
        base_units: "mm" or "inch" (used for unit consistency checks)

    Returns:
        List of G-code lines with adaptive feed applied

    Notes:
        - slowdown_threshold (default 0.95): values below trigger slowdown zone
        - inline_min_f is no longer applied here (D24: the planner floors slowed
          feeds, never above the request)
        - M-codes from mcode_start/mcode_end (e.g., LinuxCNC M52); required for mcode
        - Zone boundaries automatically closed if file ends inside zone
    """
    prof = (post or {}).get("adaptive_feed") or {
        "mode": "comment",
        "slowdown_threshold": 0.95
    }
    mode = prof.get("mode", "comment")
    thr = float(prof.get("slowdown_threshold", 0.95))
    m_start = prof.get("mcode_start")
    m_end = prof.get("mcode_end")
    if mode == "mcode" and not (m_start and m_end):
        raise PlannerInputError("feed mode 'mcode' needs the post's mcode_start and mcode_end")

    out_lines = []
    in_zone = False

    def line_from_move(m: Dict[str, Any]) -> str:
        """Convert move dictionary to G-code line."""
        code = m["code"]
        parts = [code]
        if "x" in m:
            parts.append(f"X{m['x']:.4f}")
        if "y" in m:
            parts.append(f"Y{m['y']:.4f}")
        if "z" in m:
            parts.append(f"Z{m['z']:.4f}")
        if "i" in m:
            parts.append(f"I{m['i']:.4f}")
        if "j" in m:
            parts.append(f"J{m['j']:.4f}")

        fval = m.get("f", None)
        if fval is not None:
            parts.append(f"F{fval:.1f}")

        return " ".join(parts)

    for m in moves:
        slow = float(m.get("meta", {}).get("slowdown", 1.0))
        is_slow = slow < thr and m["code"] in ("G1", "G2", "G3")

        # Zone enter
        if is_slow and not in_zone:
            if mode == "comment":
                out_lines.append(f"(FEED_HINT START scale={slow:.3f})")
            elif mode == "mcode":
                out_lines.append(m_start)
            in_zone = True

        # Zone exit (if not slow now, but was slow)
        if (not is_slow) and in_zone:
            if mode == "comment":
                out_lines.append("(FEED_HINT END)")
            elif mode == "mcode":
                out_lines.append(m_end)
            in_zone = False

        # Generate move line: the planner's feed, never rescaled here (D23)
        out_lines.append(line_from_move(m))

    # If file ends while inside a slow zone, close it
    if in_zone:
        if mode == "comment":
            out_lines.append("(FEED_HINT END)")
        elif mode == "mcode":
            out_lines.append(m_end)

    return out_lines
