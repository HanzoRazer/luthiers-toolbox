"""POCKET-R5b: fence baselines are compared by count, not by line.

Each fence keyed a known violation by its line number, so an edit that only
moved code (#517, step 5) looked like a new violation. The three gates now
drop the line and count per fence, file, symbol or pattern, and reason.

For each gate, through its real entry point, against the committed baseline:
shift a file's violations by 10 lines -> pass; one more real violation in a
file that already has some -> fail; one fewer -> pass.
"""
from __future__ import annotations

import dataclasses
import importlib.util
import sys
from pathlib import Path

import pytest

from app.ci.fence_counts import count_delta, unlined

API = Path(__file__).resolve().parents[1]
REPO = API.parents[1]
PLAN_ROUTER = "app/routers/adaptive/plan_router.py"
SDK_FILE = "packages/client/src/api/rmosRuns.ts"


# ----------------------------------------------------------------- count_delta

def test_unlined_drops_only_the_line_field():
    assert unlined("f|a.py|12|mod|why: a|b") == "f|a.py|mod|why: a|b"
    with pytest.raises(ValueError):
        unlined("f|a.py|mod")


def test_shifted_lines_are_not_new():
    d = count_delta(["f|a.py|20|X|r", "f|a.py|30|X|r"], ["f|a.py|10|X|r", "f|a.py|11|X|r"])
    assert not d.has_new and d.resolved == 0


def test_one_more_in_a_listed_file_is_new():
    d = count_delta(["f|a.py|10|X|r", "f|a.py|11|X|r", "f|a.py|90|X|r"], ["f|a.py|10|X|r", "f|a.py|11|X|r"])
    assert d.new == {"f|a.py|X|r": 1}
    assert d.over_keys == ["f|a.py|10|X|r", "f|a.py|11|X|r", "f|a.py|90|X|r"]


def test_one_fewer_is_resolved_not_new():
    d = count_delta(["f|a.py|10|X|r"], ["f|a.py|10|X|r", "f|a.py|11|X|r"])
    assert not d.has_new and d.resolved == 1


# ----------------------------------------------------------------- real gates

def _shift(items, match, how):
    hits = [v for v in items if match(v)]
    assert hits, "no baselined violation in the target file: the test would be vacuous"
    if how == "shift":
        return [dataclasses.replace(v, line=v.line + 10) if match(v) else v for v in items]
    if how == "add":
        return items + [dataclasses.replace(hits[0], line=max(v.line for v in hits) + 50)]
    return [v for v in items if v is not hits[0]]


EXPECT = {"shift": 0, "add": 2, "remove": 0}


@pytest.fixture
def in_api(monkeypatch):
    monkeypatch.chdir(API)


@pytest.mark.parametrize("how", sorted(EXPECT))
def test_boundary_imports_gate(in_api, monkeypatch, how):
    import app.ci.boundary_imports.cli as cli

    real = cli.check_boundaries

    def edited():
        imports, symbols = real()
        return imports, _shift(symbols, lambda v: Path(v.file).as_posix().endswith(PLAN_ROUTER), how)

    monkeypatch.setattr(cli, "check_boundaries", edited)
    monkeypatch.setattr(sys, "argv", ["boundary_imports", "--baseline", "app/ci/fence_baseline.json"])
    assert cli.main() == EXPECT[how]


@pytest.mark.parametrize("how", sorted(EXPECT))
def test_runartifact_gate(in_api, monkeypatch, how):
    import app.ci.boundary_imports.fences as fences

    spec = importlib.util.spec_from_file_location("_runartifact_gate", REPO / "ci/rmos/check_no_direct_runartifact.py")
    gate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gate)
    real = fences.check_artifact_authority
    state = {"done": False}

    def edited(py_file, symbols, root):
        found = real(py_file, symbols, root)
        if not Path(py_file).as_posix().endswith(PLAN_ROUTER):
            return found
        state["done"] = True
        return _shift(found, lambda v: True, how)

    monkeypatch.setattr(fences, "check_artifact_authority", edited)
    assert gate.main() == EXPECT[how]
    assert state["done"], "plan_router was not scanned"


@pytest.mark.parametrize("how", sorted(EXPECT))
def test_boundary_patterns_gate(in_api, monkeypatch, how):
    import app.ci.check_boundary_patterns as patterns

    real = patterns.scan_frontend_sdk_boundary

    def edited(repo_root):
        return _shift(real(repo_root), lambda v: Path(v.file).as_posix().endswith(SDK_FILE), how)

    monkeypatch.setattr(patterns, "scan_frontend_sdk_boundary", edited)
    monkeypatch.setattr(sys, "argv", ["check_boundary_patterns", "--baseline", "app/ci/fence_patterns_baseline.json"])
    assert patterns.main() == EXPECT[how]
