"""POCKET-R8a2: every G-code route's finished output, judged, against a ledger.

One test per confirmed G-code route in the manufacturing-output inventory.
How cases, gates, programs and the ledger work: tests/_output_sweep.py.

Red when: an issue is not in tests/output_sweep_ledger.json; a listed issue's
open-items row is CLOSED but the issue is still there; a listed issue (open
row) is gone, until its row is closed. INCONCLUSIVE counts as an issue: it is
never a silent pass.
"""
from __future__ import annotations

import pytest

import _output_sweep as S

pytestmark = pytest.mark.allow_missing_request_id  # routes that answer 500 are judged, not raised

ROWS = S.gcode_rows()


@pytest.fixture(scope="module")
def spec():
    from app.main import app

    return app.openapi()


@pytest.fixture(scope="module")
def client():
    from fastapi.testclient import TestClient

    from app.main import app

    return TestClient(app, raise_server_exceptions=False)


def _sweep(client, spec, monkeypatch, path, post=None, mode=None):
    row = next(r for r in ROWS if r["path"] == path)
    S.open_gate(monkeypatch, row)
    cases = [c for c in S.cases_for(spec, path) if (post is None or c.post == post) and (mode is None or c.mode == mode)]
    assert cases, (path, post, mode)
    return [i for c in cases for i in S.run_case(client, c)]


@pytest.mark.parametrize("row", ROWS, ids=[r["path"] for r in ROWS])
def test_route_output_matches_the_ledger(row, client, spec, monkeypatch):
    S.open_gate(monkeypatch, row)
    issues = S.sweep_route(client, spec, row)
    red = S.compare(row["path"], issues, S.ledger(), S.open_item_status())
    assert red == [], "\n".join(red)


def test_the_sweep_is_not_empty():
    """The inventory gives routes and the posts file gives posts; neither may be empty."""
    paths = {r["path"] for r in ROWS}
    assert len(ROWS) >= 50
    assert {"/api/cam/pocket/adaptive/gcode", "/api/cam/pocket/adaptive/batch_export",
            "/api/rmos/wrap/mvp/dxf-to-grbl"} <= paths
    assert len(S.post_ids()) >= 5


def test_every_ledger_entry_names_a_swept_route_and_an_open_items_row():
    paths, status = {r["path"] for r in ROWS}, S.open_item_status()
    bad = [(e.route, e.row) for e in S.ledger() if e.route not in paths or e.row not in status]
    assert bad == []


def test_posts_and_modes_come_from_the_code(spec):
    """/gcode: every post in post_profiles.json x every adaptive_feed_override.mode enum value."""
    cases = S.cases_for(spec, "/api/cam/pocket/adaptive/gcode")
    assert {c.post for c in cases} == set(S.post_ids())
    assert {c.mode for c in cases} == {"comment", "inline_f", "mcode", "inherit"}
    assert len(cases) == len(S.post_ids()) * 4


# --- compare(): the four outcomes, on synthetic issues ------------------------------

def _issue(text, kind="FAULT", path="/r"):
    return S.Issue("case", path, "GRBL", "-", "body", kind, text)


def test_compare_outcomes():
    e = S.Entry(route="/r", kind="FAULT", match="^known$", row=1)
    assert S.compare("/r", [_issue("known")], [e], {1: "CONFIRMED"}) == []
    assert any("UNLISTED FAULT" in r for r in S.compare("/r", [_issue("new")], [e], {1: "CONFIRMED"}))
    assert any("UNLISTED INCONCLUSIVE" in r for r in S.compare("/r", [_issue("x", "INCONCLUSIVE")], [], {}))
    assert any("IS CLOSED" in r for r in S.compare("/r", [_issue("known")], [e], {1: "CLOSED"}))
    assert any("LISTED BUT GONE" in r for r in S.compare("/r", [], [e], {1: "CONFIRMED"}))
    assert S.compare("/r", [], [e], {1: "CLOSED"}) == []


# --- proofs on real output (owner order 2026-12-09, point 6) ------------------------

GCODE = "/api/cam/pocket/adaptive/gcode"
BATCH = "/api/cam/pocket/adaptive/batch_export"


def _reds(path, issues, entries=None):
    return S.compare(path, issues, S.ledger() if entries is None else entries, S.open_item_status())


def test_code_after_program_end_turns_the_sweep_red(client, spec, monkeypatch):
    import app.cam.pocket_program as pp

    clean = _sweep(client, spec, monkeypatch, GCODE, post="GRBL", mode="inherit")
    assert not any("after program end" in r for r in _reds(GCODE, clean))
    footer = pp._footer
    monkeypatch.setattr(pp, "_footer", lambda post, post_id: footer(post, post_id) + ["G0 X0 Y0"])
    broken = _sweep(client, spec, monkeypatch, GCODE, post="GRBL", mode="inherit")
    assert any("UNLISTED FAULT" in r and "code after program end" in r for r in _reds(GCODE, broken))


def _grbl_with_m200(monkeypatch):
    """Put back main's GRBL profile before POCKET-R9a (it named M200/M201), inside this test only."""
    import copy

    import app.cam.pocket_program as pp

    real = pp._load_post_profiles

    def load():
        profiles = copy.deepcopy(real())
        profiles["GRBL"]["adaptive_feed"].update(mcode_start="M200", mcode_end="M201")
        return profiles

    monkeypatch.setattr(pp, "_load_post_profiles", load)


def test_the_m200_file_is_caught_and_cannot_go_unlisted(client, spec, monkeypatch):
    """The detector still works: with the old GRBL profile the M200 file is back, and unlisted."""
    _grbl_with_m200(monkeypatch)
    issues = _sweep(client, spec, monkeypatch, BATCH, post="GRBL", mode="inherit")
    assert any(i.text == "M200 not supported by GRBL" for i in issues), "the sweep no longer sees the M200 file"
    assert any("UNLISTED FAULT" in r and "M200" in r for r in _reds(BATCH, issues))


def test_grbl_batch_writes_no_m200_file(client, spec, monkeypatch):
    """POCKET-R9a (D25) closed open items 32 and 58: GRBL gets no mcode file."""
    issues = _sweep(client, spec, monkeypatch, BATCH, post="GRBL", mode="inherit")
    assert not any("M20" in i.text for i in issues)
    # this sweeps one case; the whole route against the whole ledger is test_route_output_matches_the_ledger
    assert not [r for r in _reds(BATCH, issues) if "M20" in r or "row 32" in r or "row 58" in r]
