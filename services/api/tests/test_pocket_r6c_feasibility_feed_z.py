"""POCKET-R6c: adaptive feasibility reads the plan's own plunge feed.

Reproduced after POCKET-R6b: compute_adaptive_feasibility set feed_z equal to
feed_xy ("absent from plan request ... so rule F011 is inert"), though PlanIn
has carried feed_z since R6b. Rule F011 (feed_z > feed_xy, YELLOW) could never
fire on /plan: feed_z 2000 with feed_xy 500 came back GREEN, rules [].
"""
from __future__ import annotations

import importlib

import pytest

from _pocket_cut_metrics import RECT_100x60

BODY = {"loops": [{"pts": RECT_100x60}], "tool_d": 6.0, "feed_xy": 500.0}


def _safety(feed_z):
    from app.rmos.api.rmos_feasibility_router import compute_adaptive_feasibility
    from app.schemas.adaptive_schemas import PlanIn

    return compute_adaptive_feasibility(req=PlanIn(**BODY, feed_z=feed_z).model_dump())["safety"]


def test_plunge_faster_than_cut_triggers_f011():
    s = _safety(2000.0)
    assert "F011" in s["details"]["rules_triggered"], s
    assert s["risk_level"] == "YELLOW", s


def test_plunge_slower_than_cut_does_not():
    s = _safety(300.0)
    assert "F011" not in s["details"]["rules_triggered"], s


def test_feed_z_is_no_longer_reported_as_derived():
    assert "feed_z" not in _safety(300.0)["details"]["derived_inputs"]


def test_a_request_without_feed_z_is_not_evaluated_on_an_invented_value():
    from app.rmos.api.rmos_feasibility_router import compute_adaptive_feasibility
    from app.schemas.adaptive_schemas import PlanIn

    req = PlanIn(**BODY).model_dump()
    del req["feed_z"]
    out = compute_adaptive_feasibility(req=req)
    assert "adaptive plan parameters absent: feed_z" in str(out), out


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    from app.main import app

    return TestClient(app)


def test_plan_route_records_yellow_and_still_plans(client, monkeypatch):
    """YELLOW never blocks (SafetyPolicy), so /plan still plans; the run records YELLOW."""
    pr = importlib.import_module("app.routers.adaptive.plan_router")
    real, seen = pr._enforce_safety_policy, []

    def spy(d):
        out = real(d)
        seen.append(out[1])
        return out

    monkeypatch.setattr(pr, "_enforce_safety_policy", spy)
    r = client.post("/api/cam/pocket/adaptive/plan", json={**BODY, "feed_z": 2000.0})
    assert r.status_code == 200, r.text
    assert seen == ["YELLOW"], seen
