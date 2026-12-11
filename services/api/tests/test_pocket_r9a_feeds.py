"""POCKET-R9a: feeds as asked, on every post (open items 31, 32, 52, 58).

Reproduced on main eda18bc4 (gates opened inside the run only):
- 31: _apply_adaptive_feed floored every F at the post's inline_min_f, so a
  plunge asked at F100 came out F120 on GRBL and MASSO; the planner's own
  floor, max(100, f x factor), lifted a feed asked at F80 to F100.
- 52: in inline_f mode (Mach4, PathPilot) the post scaled a feed the planner
  had already slowed: F500 at the planner's 60% came out F180, not F300.
- 32, 58: the GRBL profile named M200/M201 (and mcode mode fell back to them),
  so batch_export wrote an mcode file GRBL rejects and /gcode accepted
  mode=mcode for GRBL.

Now (D23-D25): the planner's move feed is the one slowdown; a post writes it
as given. A floor may raise a slowed feed, never above the request. mcode mode
only for a post whose own profile names codes its controller accepts.
"""
from __future__ import annotations

import io
import re

import pytest

from _pocket_cut_metrics import RECT_100x60

MVP = "/api/rmos/wrap/mvp/dxf-to-grbl"
GCODE = "/api/cam/pocket/adaptive/gcode"
F = re.compile(r"F(\d+\.?\d*)")


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    from app.main import app

    return TestClient(app)


@pytest.fixture
def open_gate(monkeypatch):
    import app.cam.generator_readiness as readiness
    from app.cam.generator_readiness import GeneratorReadiness, GeneratorReadinessRecord

    def _open(key):
        permitting = dict(readiness.GENERATOR_READINESS)
        permitting[key] = GeneratorReadinessRecord(
            route=key, readiness=GeneratorReadiness.GOVERNED_BY_ASSET_AUTHORITY, reason="test only", exit_condition="test only")
        monkeypatch.setattr(readiness, "GENERATOR_READINESS", permitting)

    return _open


def _rect_dxf() -> bytes:
    import ezdxf

    doc = ezdxf.new("R2000")
    doc.header["$INSUNITS"] = 4
    doc.modelspace().add_lwpolyline(RECT_100x60, close=True)
    s = io.StringIO()
    doc.write(s)
    return s.getvalue().encode()


def _mvp(client, open_gate, **form):
    open_gate("rmos_mvp_dxf_to_grbl")
    ask = dict(tool_d=6, z_rough=-6, stepdown=2, feed_xy=500, feed_z=100, safe_z=10, margin=0)
    r = client.post(MVP, data={k: str(v) for k, v in dict(ask, **form).items()},
                    files={"file": ("p.dxf", io.BytesIO(_rect_dxf()), "application/dxf")})
    assert r.status_code == 200, r.text
    return r.json()["gcode"]["text"]


def _feeds(text, plunge):
    """F words on G1 plunges (Z only) or on G1 cuts (XY)."""
    out = set()
    for line in text.splitlines():
        if not line.startswith("G1"):
            continue
        is_plunge = "Z" in line and "X" not in line and "Y" not in line
        if is_plunge == plunge:
            out |= {float(f) for f in F.findall(line)}
    return out


# --- 31: asked is what is written ------------------------------------------------

@pytest.mark.parametrize("post", ["GRBL", "MASSO"])
def test_a_plunge_asked_at_f100_is_f100(client, open_gate, post):
    assert _feeds(_mvp(client, open_gate, post_id=post), plunge=True) == {100.0}


def test_a_cut_asked_at_f80_is_never_lifted_above_f80(client, open_gate):
    cuts = _feeds(_mvp(client, open_gate, post_id="LinuxCNC", feed_xy=80, feed_z=50), plunge=False)
    assert cuts and max(cuts) <= 80.0, sorted(cuts)


# --- 52: one slowdown, the planner's ------------------------------------------------

@pytest.mark.parametrize("post", ["Mach4", "PathPilot"])
def test_inline_f_posts_slow_a_corner_once(client, open_gate, post):
    """F500 asked, planner slows tight corners to at most 60%: F300, not F180."""
    inline = _feeds(_mvp(client, open_gate, post_id=post), plunge=False)
    comment = _feeds(_mvp(client, open_gate, post_id="LinuxCNC"), plunge=False)
    assert inline == comment, (sorted(inline), sorted(comment))
    assert min(inline) >= 300.0 - 1e-9 and max(inline) <= 500.0


# --- 32, 58: no M-code the controller rejects ------------------------------------------

def _gcode(client, open_gate, post="GRBL", extra=None, **override):
    open_gate("adaptive_pocket_gcode")
    body = {"loops": [{"pts": RECT_100x60}], "tool_d": 6.0, "feed_z": 300.0, "z_rough": -3.0, "stepdown": 1.5,
            "post_id": post, "adaptive_feed_override": override or None, **(extra or {})}
    return client.post(GCODE, json=body)


def test_mode_mcode_on_grbl_is_422_invalid_mode(client, open_gate):
    r = _gcode(client, open_gate, mode="mcode")
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["error"] == "INVALID_MODE"


@pytest.mark.parametrize("post, override", [
    ("GRBL", {"mode": "mcode", "mcode_start": "M200", "mcode_end": "M201"}),
    ("LinuxCNC", {"mode": "mcode", "mcode_start": "M3 S99999"}),   # any text used to pass through
    ("LinuxCNC", {"mode": "comment", "mcode_end": "M30"}),
])
def test_a_request_may_not_supply_m_code_text(client, open_gate, post, override):
    """Open item 116: M-codes come from the post profile only, whatever the mode."""
    r = _gcode(client, open_gate, post=post, **override)
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["error"] == "INVALID_MODE" and "may not supply" in r.json()["detail"]["message"]


def test_batch_export_refuses_m_code_text_too(client, open_gate):
    open_gate("adaptive_pocket_batch_export")
    body = {"loops": [{"pts": RECT_100x60}], "tool_d": 6.0, "feed_z": 300.0, "z_rough": -3.0, "stepdown": 1.5,
            "post_id": "LinuxCNC", "adaptive_feed_override": {"mcode_start": "M52 P0.1"}}
    r = client.post("/api/cam/pocket/adaptive/batch_export", json=body)
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["error"] == "INVALID_MODE"


def test_guard_linuxcnc_keeps_its_own_mcodes(client, open_gate):
    """Guard (passes on main too): a post whose profile names codes still gets them."""
    import app.routers.adaptive.gcode_router  # noqa: F401  (route registered)

    open_gate("adaptive_pocket_gcode")
    body = {"loops": [{"pts": RECT_100x60}], "tool_d": 6.0, "feed_z": 300.0, "z_rough": -3.0, "stepdown": 1.5,
            "post_id": "LinuxCNC", "adaptive_feed_override": {"mode": "mcode"}}
    r = client.post(GCODE, json=body)
    assert r.status_code == 200, r.text
    assert "M20" not in r.text


# --- Live Learn session factor: the client's clamp, enforced on the server ------------

@pytest.mark.parametrize("factor", [0.79, 1.26, 1.5, 0.5])
def test_a_session_factor_outside_the_live_learn_clamp_is_422(client, open_gate, factor):
    """0.8-1.25 (useLiveLearning.ts L11-12); 0.5 and 1.5 used to be accepted, other values ignored."""
    r = _gcode(client, open_gate, post="LinuxCNC", extra={"session_override_factor": factor})
    assert r.status_code == 422, r.text
    assert "session_override_factor" in r.text


@pytest.mark.parametrize("factor", [0.8, 1.25])
def test_guard_a_session_factor_at_the_clamp_edges_is_accepted(client, open_gate, factor):
    """Guard (passes on main too): the clamp's own edges stay usable."""
    r =_gcode(client, open_gate, post="LinuxCNC", extra={"session_override_factor": factor})
    assert r.status_code == 200, r.text


def test_guard_a_learned_factor_can_raise_a_cut_above_the_request(client, open_gate):
    """Guard (passes on main too). Records today's behaviour for open item 118 (needs Ross): 1.25 lifts F1200 cuts to F1500."""
    base = _feeds(_gcode(client, open_gate, post="LinuxCNC").text, plunge=False)
    learned = _feeds(_gcode(client, open_gate, post="LinuxCNC", extra={"session_override_factor": 1.25}).text, plunge=False)
    assert max(learned) == pytest.approx(max(base) * 1.25)


# --- the floor rule itself -----------------------------------------------------------

def test_capped_feed():
    from app.cam.feed_caps import capped_feed

    assert capped_feed(80, 48, 100) == 80      # asked F80 -> F80 (row 31)
    assert capped_feed(500, 300, 100) == 300   # slowdown kept
    assert capped_feed(500, 60, 100) == 100    # floor raises a slow feed
    with pytest.raises(ValueError):
        capped_feed(0, 1, 1)
