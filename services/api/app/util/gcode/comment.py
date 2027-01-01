"""One way to write a parenthesised G-code comment (WO-GCODE-COMMENT-1 and -2).

GRBL and LinuxCNC end a comment at the first ')'. A nested '(' ')' in the text,
or a ')' in a runtime value, would turn the rest of the line into code; a line
break in a value would start a new line of code. Inner '(' and ')' become '['
and ']' (the same rule as rmos/posts/fanuc.py), and every character that
str.splitlines() breaks on becomes a space, so the comment stays one comment on
one line. Text without those characters is unchanged.
"""

from __future__ import annotations

_LINE_BREAKS = "\n\r\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029"
_TABLE = {ord("("): "[", ord(")"): "]", **dict.fromkeys(map(ord, _LINE_BREAKS), " ")}


def gcode_comment(inner: str) -> str:
    """``(`` + inner, brackets for parentheses and spaces for line breaks, + ``)``."""
    return "(" + str(inner).translate(_TABLE) + ")"
