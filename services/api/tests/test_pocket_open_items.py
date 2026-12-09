"""Pocket open items cannot be forgotten (handoff rev2, section 10).

1. The gate: while any item due by *reopen* or earlier is open, every pocket
   readiness record must stay BLOCKED. No route can reopen past a forgotten item.
2. A closed item names who closed it and when, and how:
   - a fault: a merged PR and a test that exists;
   - a cleanup with no behaviour change: before/after proof ("how"), per the
     amendment of 2026-12-08;
   - an operator item: Ross's name and date;
   - won't fix: Ross's reason and date.
3. Finding something and leaving it alone means a row in that same PR. That
   part is review discipline; this file checks the rows that exist.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

import app.cam.generator_readiness as readiness
from app.cam.generator_readiness import GeneratorReadiness, GeneratorReadinessRecord
from app.cam.generator_readiness_pocket import POCKET_ROUTE_KEYS

TESTS = Path(__file__).resolve().parent
ITEMS_PATH = TESTS / "pocket_open_items.json"
REPO = TESTS.parents[2]
OWNER = "Ross Echols"
#: Due-by values that must be closed before any pocket route reopens.
BEFORE_REOPEN = re.compile(r"^(now|step \d+[a-z]?|reopen)$")
#: ST-n, stage n, PR-n and "needs Ross" are the maintenance-sprint slots of
#: STRUCTURAL_RISK_AUDIT_2026-12-09 section 4; none of them blocks a pocket reopen.
DUE_BY = re.compile(r"^(now|step \d+[a-z]?|reopen|sprint close|ST-\d|stage \d|PR-\d+|needs Ross)$")
REQUIRED = {"id", "item", "status", "due_by", "closes_in", "added_in", "closed"}


def _items():
    return json.loads(ITEMS_PATH.read_text(encoding="utf-8"))["items"]


def gate_violations(records, items):
    """Pocket records that permit emission while an item due by reopen is open."""
    blocking = [i["id"] for i in items if i["closed"] is None and BEFORE_REOPEN.match(i["due_by"])]
    if not blocking:
        return []
    return [
        f"{key} is {records[key].readiness.name} while open items {blocking} are due by reopen"
        for key in sorted(POCKET_ROUTE_KEYS)
        if records[key].readiness is not GeneratorReadiness.BLOCKED
    ]


def test_rows_are_well_formed():
    items = _items()
    ids = [i["id"] for i in items]
    assert ids == sorted(set(ids)), "ids must be unique and in order"
    for i in items:
        assert REQUIRED <= set(i), (i["id"], REQUIRED - set(i))
        assert DUE_BY.match(i["due_by"]), (i["id"], i["due_by"])
        assert (i["status"] == "CLOSED") == (i["closed"] is not None), i["id"]


@pytest.mark.parametrize("item", [i for i in _items() if i["closed"]], ids=lambda i: f"item-{i['id']}")
def test_a_closed_item_says_how_it_closed(item):
    closed = item["closed"]
    assert closed.get("by") and re.match(r"^\d{4}-\d{2}-\d{2}$", closed.get("date", "")), closed
    if "PR #" in closed["by"]:
        if "test" in closed:
            assert (REPO / closed["test"]).is_file(), f"closing test does not exist: {closed['test']}"
        else:
            assert closed.get("how"), "a PR closure needs a test, or before/after proof for a cleanup"
    else:
        assert closed["by"] == OWNER, "only Ross closes an item without a PR"
        assert closed.get("how") or closed.get("reason"), "say what was checked, or why it won't be fixed"


def test_no_pocket_route_reopens_past_an_open_item():
    assert gate_violations(readiness.GENERATOR_READINESS, _items()) == []


def test_the_gate_fails_when_a_record_permits(monkeypatch):
    """Non-vacuity: a permitting pocket record, in this test only, trips the gate."""
    items = _items()
    assert any(i["closed"] is None and BEFORE_REOPEN.match(i["due_by"]) for i in items), (
        "no open item is due by reopen; this check would prove nothing"
    )
    key = sorted(POCKET_ROUTE_KEYS)[0]
    permitting = dict(readiness.GENERATOR_READINESS)
    permitting[key] = GeneratorReadinessRecord(
        route=key, readiness=GeneratorReadiness.GOVERNED_BY_ASSET_AUTHORITY,
        reason="test only", exit_condition="test only",
    )
    monkeypatch.setattr(readiness, "GENERATOR_READINESS", permitting)
    found = gate_violations(readiness.GENERATOR_READINESS, items)
    assert found and key in found[0], found


def test_the_gate_lets_a_route_reopen_once_items_due_by_reopen_are_closed():
    """And the gate is not a permanent block: with those items closed it passes."""
    items = [dict(i, closed=i["closed"] or {"by": OWNER, "date": "2026-12-08", "how": "test only"})
             for i in _items()]
    key = sorted(POCKET_ROUTE_KEYS)[0]
    records = dict(readiness.GENERATOR_READINESS)
    records[key] = GeneratorReadinessRecord(
        route=key, readiness=GeneratorReadiness.GOVERNED_BY_ASSET_AUTHORITY,
        reason="test only", exit_condition="test only",
    )
    assert gate_violations(records, items) == []
