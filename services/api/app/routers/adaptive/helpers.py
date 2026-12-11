"""
Adaptive Pocketing Helpers
==========================

Shared helper functions for adaptive pocketing routers.

Functions:
- _load_post_profiles: Load post processor configurations
- _merge_adaptive_override: Merge user override with post profile
- _apply_adaptive_feed: Apply adaptive feed translation to moves
- _safe_stem: Sanitize job name for filesystem safety
"""

import re
import time
from typing import Optional

# POCKET-R8a: moved to app/cam/post_profiles.py; re-exported for existing imports.
from ...cam.post_profiles import (  # noqa: F401
    _apply_adaptive_feed,
    _load_post_profiles,
    _merge_adaptive_override,
)


def _safe_stem(s: Optional[str]) -> str:
    """
    Sanitize job name to safe filename stem.

    Removes unsafe characters and ensures valid filename for cross-platform
    compatibility. Falls back to timestamp-based name if sanitization
    results in empty string.

    Args:
        s: User-provided job name (can be None or empty string)

    Returns:
        Safe filename stem containing only:
        - Letters: A-Z, a-z
        - Numbers: 0-9
        - Dash: -
        - Underscore: _
        Fallback: "pocket_<unix_timestamp>" if input invalid

    Notes:
        - Spaces replaced with underscores before sanitization
        - Leading/trailing whitespace stripped
        - Empty string after sanitization triggers timestamp fallback
    """
    if not s:
        return f"pocket_{int(time.time())}"

    # Strip whitespace, replace spaces with underscores
    s = s.strip().replace(" ", "_")

    # Keep only safe characters: letters, numbers, dash, underscore
    s = re.sub(r"[^A-Za-z0-9_\-]+", "", s)

    # Fallback to timestamp if sanitization resulted in empty string
    return s or f"pocket_{int(time.time())}"


# Allowed adaptive feed modes (validated in batch export)
ALLOWED_MODES = ("comment", "inline_f", "mcode")

# POCKET-R9a (D25, open item 116): a request may choose a feed mode, but it may
# not write G/M text into the program. M-codes come from the post profile only.
OVERRIDE_TEXT_FIELDS = ("mcode_start", "mcode_end")


def refuse_feed_override_text(override) -> None:
    """422 INVALID_MODE when adaptive_feed_override carries M-code text."""
    from fastapi import HTTPException

    given = [k for k in OVERRIDE_TEXT_FIELDS if override is not None and getattr(override, k, None) is not None]
    if given:
        raise HTTPException(422, {
            "error": "INVALID_MODE",
            "message": f"adaptive_feed_override may not supply {', '.join(given)}: M-codes come from the post profile only",
            "actual": given,
        })
