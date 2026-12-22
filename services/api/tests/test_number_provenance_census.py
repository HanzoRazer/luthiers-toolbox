"""The number-provenance census classifier, on small fixtures (WO-PROVENANCE-1).

The census decides, for every numeric literal, whether it is a row or an
exclusion. A wrong exclusion drops a value from the audit without a trace in
the rows file, so each rule below is pinned by the smallest source that
exercises it.

The script is read-only and lives outside the app package; it is loaded by
path from scripts/audits/.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
SCRIPT = REPO / "scripts" / "audits" / "number_provenance_census.py"
SLICE = "T1-S1"


@pytest.fixture(scope="module")
def census():
    spec = importlib.util.spec_from_file_location("number_provenance_census", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses resolve annotations through sys.modules
    try:
        spec.loader.exec_module(module)
        yield module
    finally:
        sys.modules.pop(spec.name, None)


def scan_py(census, source: str):
    """(rows, excluded) for one Python snippet."""
    ex = census.PyExtractor(census.PyFile("fixture.py", source), "fixture", SLICE, census.SLICES[SLICE])
    ex.run()
    return ex.rows, ex.excluded


def scan_json(census, text: str):
    rows, excluded, _ = census.json_rows("fixture.json", text, SLICE, census.SLICES[SLICE])
    return rows, excluded


def only(items, value: str):
    """The single row or exclusion carrying this value."""
    found = [i for i in items if i.value == value]
    assert len(found) == 1, (value, [(i.value, getattr(i, "reason", "")) for i in items])
    return found[0]


def test_or_number_is_a_row_flagged_as_a_fallback(census):
    """cam/post_processor.py L236: a spindle speed nobody passed becomes 18000."""
    rows, excluded = scan_py(census, "tool = ToolSpec(name=name, rpm=rpm or 18000)\n")
    row = only(rows, "18000")
    assert "silent fallback when the left side is falsy" in row.flags
    assert "also replaces a legitimate 0" in row.flags
    assert not [e for e in excluded if e.value == "18000"]


def test_or_epsilon_stays_excluded_as_a_zero_division_guard(census):
    rows, excluded = scan_py(census, "ratio = a / (x or 1e-9)\n")
    assert [e.reason for e in excluded] == ["zero-division guard"]
    assert rows == []


def test_the_epsilon_limit_is_below_one_millionth(census):
    """1e-6 is not an epsilon: it is a row. The guard is 0 < abs(value) < 1e-6."""
    rows, excluded = scan_py(census, "tol = given or 1e-6\n")
    assert len(rows) == 1 and "silent fallback when the left side is falsy" in rows[0].flags
    assert excluded == []


def test_the_left_side_of_or_and_an_and_operand_are_still_boolean(census):
    """Only the fallback side of `or` changed; other boolean positions stay excluded."""
    rows, excluded = scan_py(census, "a = 1 or x\nb = flag and 1\n")
    assert [e.reason for e in excluded] == ["boolean", "boolean"]
    assert rows == []


def test_zero_in_a_value_position_is_a_row(census):
    rows, excluded = scan_py(census, "z = 0\n")
    row = only(rows, "0")
    assert "0/1 in a value position" in row.flags
    assert excluded == []


def test_get_default_is_a_row_flagged_as_a_fallback(census):
    rows, excluded = scan_py(census, 'feed = machine.get("feed", 1200)\n')
    row = only(rows, "1200")
    assert "silent fallback when the key is missing" in row.flags
    assert "left side is falsy" not in row.flags
    assert excluded == []


def test_atc_position_is_excluded_as_an_identifier(census):
    rows, excluded = scan_json(census, '{"tools": [{"id": "T3", "atc_position": 3, "dia_mm": 6.35}]}\n')
    assert only(excluded, "3").reason == "identifier: tool slot / position"
    assert [r.value for r in rows] == ["6.35"]


def test_range_bound_is_excluded_as_a_loop_bound(census):
    rows, excluded = scan_py(census, "for i in range(1, n):\n    pass\n")
    assert [e.reason for e in excluded] == ["loop bound (range)"]
    assert rows == []
