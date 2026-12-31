"""WO-GCODE-COMMENT-1: one way to write a parenthesised G-code comment.

GRBL and LinuxCNC end a comment at the first ')'. A nested '(' ')' in the text,
or a ')' in a runtime value, would turn the rest of the line into code. Inner
'(' and ')' become '[' and ']' (the same rule as rmos/posts/fanuc.py), so the
text stays readable and the comment stays one comment.
"""

from __future__ import annotations

_BRACKETS = {ord("("): "[", ord(")"): "]"}


def gcode_comment(inner: str) -> str:
    """``(`` + inner with '(' ')' as '[' ']' + ``)``. Callers pass their own spacing."""
    return "(" + str(inner).translate(_BRACKETS) + ")"
