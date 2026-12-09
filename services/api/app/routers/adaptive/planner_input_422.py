"""Planner input checks answer 422 naming the limit (POCKET-R7e).

Only PlannerInputError is converted. Any other exception, a plain ValueError
included, propagates and stays a 500 so a real defect shows.
"""
from __future__ import annotations

import functools

from fastapi import HTTPException

from ...cam.planner_input_error import PlannerInputError

PLANNER_INPUT_OUT_OF_RANGE = "PLANNER_INPUT_OUT_OF_RANGE"


def _planner_input_errors_as_422(fn):
    """Wrap a planning handler: PlannerInputError becomes 422 with its message."""
    @functools.wraps(fn)
    def wrapper(body):
        try:
            return fn(body)
        except PlannerInputError as e:
            raise HTTPException(
                status_code=422,
                detail={"reason": PLANNER_INPUT_OUT_OF_RANGE, "message": str(e)},
            ) from e
    return wrapper
