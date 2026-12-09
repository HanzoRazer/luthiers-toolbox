"""The pocket planner's own input-check error (POCKET-R7e).

Raised only by the planner's explicit input checks: a value outside the range
the planner accepts, or a pocket too small for the tool. The adaptive routes
turn exactly this type into 422 with its message; any other exception, a
plain ValueError included, stays a 500 so real defects still show.

It subclasses ValueError so callers outside the adaptive routes that already
catch ValueError keep their behaviour.
"""
from __future__ import annotations


class PlannerInputError(ValueError):
    """A planner input outside the range the planner accepts."""
