"""Smart Guitar OP20 safety stop (SPRINTS.md Sprint M9, Gate 1 / S1).

Both Smart Guitar specs once said ``op20_status: "READY - cut at 4.5deg"``
while no neck angle had been accepted. A neck pocket cut at the wrong angle
cannot be undone on a finished body, so the specs must never again carry a
standing instruction to cut at an angle.

This test pins the *instruction*, not the angle: it does not check any
``neck_angle_deg`` value, so an accepted CAD angle can replace the numbers
later. Lifting the stop (op20_status no longer BLOCKED) is an owner decision
under M9 Gate 3 and must change this test in the same PR.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Iterator

import pytest

SPEC_DIR = (
    Path(__file__).resolve().parents[1]
    / "app" / "instrument_geometry" / "body" / "specs"
)
SPECS = ["smart_guitar_v1.json", "smart_guitar_setup_spec.json"]

# "cut at 4.5deg", "Cut at 3.5 deg", "cut at 2 degrees"
CUT_AT_ANGLE = re.compile(r"\bcut\s+at\s+\d", re.IGNORECASE)


def _walk(node: Any, path: str = "") -> Iterator[tuple[str, str, Any]]:
    """Yield (path, key, value) for every key in a JSON tree."""
    if isinstance(node, dict):
        for k, v in node.items():
            p = f"{path}.{k}"
            yield p, k, v
            yield from _walk(v, p)
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from _walk(v, f"{path}[{i}]")


def find_violations(doc: Any) -> list[str]:
    """Return every place the spec says to cut, or says OP20 is ready."""
    found: list[str] = []
    op20_seen = 0
    blocker_seen = 0
    for path, key, value in _walk(doc):
        if isinstance(value, str) and CUT_AT_ANGLE.search(value):
            found.append(f"{path}: instruction to cut at an angle")
        if key == "op20_status":
            op20_seen += 1
            if not (isinstance(value, str) and value.startswith("BLOCKED")):
                found.append(f"{path}: op20_status is not BLOCKED ({value!r})")
        if key == "neck_angle_blocker":
            blocker_seen += 1
            if value is not True:
                found.append(f"{path}: neck_angle_blocker is not true")
        if key == "neck_angle_analysis" and isinstance(value, dict):
            if value.get("status") != "OPEN":
                found.append(f"{path}.status is not OPEN ({value.get('status')!r})")
    if op20_seen == 0:
        found.append("no op20_status field found")
    if blocker_seen == 0:
        found.append("no neck_angle_blocker field found")
    return found


@pytest.mark.parametrize("name", SPECS)
def test_spec_carries_no_cut_instruction(name: str) -> None:
    doc = json.loads((SPEC_DIR / name).read_text(encoding="utf-8"))
    assert find_violations(doc) == []


# --- negative controls: the scanner must catch the original defect ----------

@pytest.mark.parametrize(
    "planted, expected",
    [
        ({"op20_status": "READY - cut at 4.5deg, verify on first article",
          "neck_angle_blocker": True}, "op20_status is not BLOCKED"),
        ({"op20_status": "BLOCKED - x", "neck_angle_blocker": False},
         "neck_angle_blocker is not true"),
        ({"op20_status": "BLOCKED - x", "neck_angle_blocker": True,
          "note": "Cut at 3.5 deg and shim"}, "instruction to cut"),
        ({"op20_status": "BLOCKED - x", "neck_angle_blocker": True,
          "open_items": {"neck_angle_analysis": {"status": "RESOLVED"}}},
         "status is not OPEN"),
        ({"neck_angle_blocker": True}, "no op20_status field found"),
    ],
)
def test_scanner_catches_planted_defect(planted: dict, expected: str) -> None:
    violations = find_violations(planted)
    assert any(expected in v for v in violations), violations


def test_clean_doc_passes() -> None:
    assert find_violations(
        {"op20_status": "BLOCKED - x", "neck_angle_blocker": True,
         "neck_angle_deg": 4.5,
         "open_items": {"neck_angle_analysis": {"status": "OPEN"}}}
    ) == []
