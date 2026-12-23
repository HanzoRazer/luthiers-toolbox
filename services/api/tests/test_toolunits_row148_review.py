"""WO-TOOLUNITS-1 review regressions; all writes are to temporary fixtures."""
from __future__ import annotations

import csv
import io
import json
import os
import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.responses import PlainTextResponse

import app.post_injection_dropin as post
import app.routers.machines_consolidated_router as machines_router
import app.util.tool_table as tool_table
from app.util.tool_units import ToolUnitsError, import_tool_rows

pytestmark = pytest.mark.allow_missing_request_id  # These small apps have no request-ID middleware.
REPO = Path(__file__).resolve().parents[3]
MID = "non-idc-test-machine"
IDC = "IDC_WOODCRAFT"
STAMP = "fixture.csv sha256:0123456789abcdef"
BASE_TOOL = {"t": 1, "name": "fixture", "type": "EM", "dia_mm": 3.175, "len_mm": 20.0}
CSV_HEADER = "t,name,type,dia_mm,len_mm,feed_mm_min,spindle_rpm,units\n"
VALID_CSV = (CSV_HEADER + "1,fixture,EM,3.175,20,100,12000,mm\n").encode()
NC = "G0 X123.456 Y0"


def _file(tmp_path, monkeypatch, *, mid=MID, tool=None):
    path = tmp_path / "machines.json"
    path.write_text(json.dumps({"machines": [{"id": mid, "tools": [tool or BASE_TOOL]}]}), encoding="utf-8")
    monkeypatch.setattr(machines_router, "_MACHINES_PATH", str(path))
    monkeypatch.setattr(tool_table, "MACHINES_PATH", str(path))
    return path


@pytest.fixture
def router_client():
    app = FastAPI()
    app.include_router(machines_router.router)
    return TestClient(app)


@pytest.mark.parametrize(
    ("field", "bad", "units"),
    [("dia_mm", "NaN", "mm"), ("len_mm", "Infinity", "inch"),
     ("offset_len_mm", "-Infinity", "mm"), ("feed_mm_min", "NaN", "inch"),
     ("plunge_mm_min", "Infinity", "mm"), ("spindle_rpm", "-Infinity", "mm"),
     ("dia_mm", "1e308", "inch")],  # finite before conversion, infinite afterward
)
def test_csv_parser_rejects_nonfinite_numeric_fields(field, bad, units):
    row = {**BASE_TOOL, "units": units, field: bad}
    with pytest.raises(ToolUnitsError, match=field):
        import_tool_rows([row], explicit_units=None, source_name="test.csv", source_bytes=b"fixture")


@pytest.mark.parametrize("invalid_row", [
    b"2,bad,EM,NaN,20,100,12000,mm\n",
    b"2,bad,EM,3.175,20,100,-Infinity,mm\n",
    b"2,bad,EM,1e308,20,100,12000,inch\n",
    b"2,\xff,EM,3.175,20,100,12000,mm\n",
])
def test_both_importers_refuse_whole_bad_file(tmp_path, monkeypatch, router_client, invalid_row):
    path = _file(tmp_path, monkeypatch)
    original = path.read_bytes()
    contents = VALID_CSV + invalid_row
    candidate = tmp_path / "candidate.csv"
    candidate.write_bytes(contents)
    monkeypatch.syspath_prepend(str(REPO / "scripts"))
    import import_tools_direct

    assert import_tools_direct.import_tools(str(path), str(candidate), machine_id=MID) == 1
    assert path.read_bytes() == original
    response = router_client.post(f"/{MID}/tools/import_csv", files={"file": ("candidate.csv", contents)})
    assert response.status_code == 422
    assert path.read_bytes() == original


def test_put_rejects_stamped_replacement_atomically(tmp_path, monkeypatch, router_client):
    path = _file(tmp_path, monkeypatch, tool={**BASE_TOOL, "units_source": STAMP})
    original = path.read_bytes()
    response = router_client.put(f"/{MID}/tools", json=[
        {**BASE_TOOL, "t": 2},  # An earlier update in the same batch must not persist.
        {**BASE_TOOL, "dia_mm": 6.35, "units_source": STAMP},
    ])
    assert response.status_code == 422
    assert "has units provenance" in response.text
    assert path.read_bytes() == original


def test_put_rejects_nonfinite_numeric_text(tmp_path, monkeypatch, router_client):
    path = _file(tmp_path, monkeypatch)
    original = path.read_bytes()
    response = router_client.put(f"/{MID}/tools", json=[{**BASE_TOOL, "dia_mm": "NaN"}])
    assert response.status_code == 422
    assert path.read_bytes() == original


def test_idc_delete_refused_without_mutating_legacy_table(tmp_path, monkeypatch, router_client):
    path = _file(tmp_path, monkeypatch, mid=IDC, tool={**BASE_TOOL, "units_source": STAMP})
    original = path.read_bytes()
    response = router_client.delete(f"/{IDC}/tools/1")
    assert response.status_code == 422
    assert "IDC_WOODCRAFT is offline" in response.text
    assert path.read_bytes() == original


@pytest.mark.parametrize("stamped", [True, False])
def test_csv_export_round_trip_does_not_invent_units(tmp_path, monkeypatch, router_client, stamped):
    tool = {**BASE_TOOL, "units_source": STAMP} if stamped else BASE_TOOL
    path = _file(tmp_path, monkeypatch, tool=tool)
    original = path.read_bytes()
    exported = router_client.get(f"/{MID}/tools.csv")
    assert exported.status_code == 200
    (row,) = list(csv.DictReader(io.StringIO(exported.text)))
    assert row["units"] == ("mm" if stamped else "")
    response = router_client.post(f"/{MID}/tools/import_csv", files={"file": ("roundtrip.csv", exported.content)})
    assert response.status_code == (200 if stamped else 422)
    if stamped:
        (stored,) = response.json()["tools"]
        assert stored["dia_mm"] == BASE_TOOL["dia_mm"]
        assert stored["units_source"].startswith("roundtrip.csv sha256:")
    else:
        assert path.read_bytes() == original


def test_missing_post_does_not_bypass_units_check(tmp_path, monkeypatch):
    _file(tmp_path, monkeypatch)
    monkeypatch.setattr(post, "TB_POSTS_PATH", str(tmp_path / "missing-posts.json"))
    with pytest.raises(ToolUnitsError, match="no verified units_source"):
        post.inject_header_footer(NC, "missing", tokens={"machine_id": MID, "TOOL": 1})


@pytest.mark.parametrize(("mode", "post_id", "tool", "reason"), [
    ("off", None, BASE_TOOL, "no verified units_source"),
    ("auto", None, BASE_TOOL, "no verified units_source"),
    ("auto", "missing", BASE_TOOL, "no verified units_source"),
    ("auto", "present", BASE_TOOL, "no verified units_source"),
    ("off", None, {**BASE_TOOL, "t": 2}, "could not be resolved"),
    ("off", None, {**BASE_TOOL, "units_source": STAMP, "spindle_rpm": float("inf")}, "finite number"),
])
def test_middleware_refuses_without_returning_nc(tmp_path, monkeypatch, mode, post_id, tool, reason):
    _file(tmp_path, monkeypatch, tool=tool)
    posts = tmp_path / "posts.json"
    posts.write_text(json.dumps([{"id": "present", "header": ["S{RPM}"]}]), encoding="utf-8")
    monkeypatch.setattr(post, "TB_POSTS_PATH", str(posts))
    app = FastAPI()
    post.install_post_middleware(app)

    @app.get("/api/cam/review-fixture")
    def fixture():
        response = PlainTextResponse(NC)
        post.set_post_headers(response, {"machine_id": MID, "TOOL": 1, "post_mode": mode, "post": post_id})
        return response

    response = TestClient(app).get("/api/cam/review-fixture")
    assert response.status_code == 422
    assert reason in response.json()["detail"]
    assert NC not in response.text


def test_verified_non_idc_tool_preserves_unwrapped_nc(tmp_path, monkeypatch):
    _file(tmp_path, monkeypatch, tool={**BASE_TOOL, "units_source": STAMP})
    monkeypatch.setattr(post, "TB_POSTS_PATH", str(tmp_path / "missing-posts.json"))
    assert post.inject_header_footer(NC, "missing", tokens={"machine_id": MID, "TOOL": 1}) == NC + "\n"


def _tmp_json_leftovers(directory: Path, dest_name: str) -> list[Path]:
    return [
        path for path in directory.iterdir()
        if path.name != dest_name and (path.suffix == ".tmp" or dest_name in path.name)
    ]


@pytest.mark.parametrize("machine_id", [None, "", "   "])
def test_direct_injection_refuses_selected_tool_without_machine(machine_id):
    tokens = {"TOOL": 1}
    if machine_id is not None:
        tokens["machine_id"] = machine_id
    with pytest.raises(ToolUnitsError, match="machine_id"):
        post.inject_header_footer(NC, "missing", tokens=tokens)


def test_direct_injection_treats_tool_zero_as_selected():
    with pytest.raises(ToolUnitsError, match="machine_id"):
        post.inject_header_footer(NC, "missing", tokens={"TOOL": 0})


@pytest.mark.parametrize(("mode", "post_id"), [("off", None), ("auto", None)])
@pytest.mark.parametrize("machine_id", [None, "", " \t"])
def test_middleware_refuses_selected_tool_without_machine(mode, post_id, machine_id):
    app = FastAPI()
    post.install_post_middleware(app)
    ctx = {"TOOL": 1, "post_mode": mode, "post": post_id}
    if machine_id is not None:
        ctx["machine_id"] = machine_id

    @app.get("/api/cam/review-fixture")
    def fixture():
        response = PlainTextResponse(NC)
        post.set_post_headers(response, ctx)
        return response

    response = TestClient(app).get("/api/cam/review-fixture")
    assert response.status_code == 422
    assert "machine_id" in response.json()["detail"]
    assert NC not in response.text


def test_toolless_request_and_verified_selection_still_work(tmp_path, monkeypatch):
    monkeypatch.setattr(post, "TB_POSTS_PATH", str(tmp_path / "missing-posts.json"))
    assert post.inject_header_footer(NC, "missing", tokens={}) == NC + "\n"
    _file(tmp_path, monkeypatch, tool={**BASE_TOOL, "units_source": STAMP})
    assert post.inject_header_footer(NC, "missing", tokens={"machine_id": MID, "TOOL": 1}) == NC + "\n"


def test_stamped_idc_selection_still_refuses(tmp_path, monkeypatch):
    _file(tmp_path, monkeypatch, mid=IDC, tool={**BASE_TOOL, "units_source": STAMP})
    with pytest.raises(ToolUnitsError, match="IDC_WOODCRAFT is offline"):
        post.inject_header_footer(NC, "missing", tokens={"machine_id": IDC, "TOOL": 1})


def _inject_replace_failure(monkeypatch):
    def boom(src, dst):
        raise OSError("injected failure before replacement")

    monkeypatch.setattr(os, "replace", boom)
    try:
        import app.util.atomic_json as atomic_json
    except ImportError:
        return
    monkeypatch.setattr(atomic_json.os, "replace", boom)


def test_api_write_replace_failure_keeps_original_bytes(tmp_path, monkeypatch, router_client):
    path = _file(tmp_path, monkeypatch)
    path.chmod(0o640)
    original = path.read_bytes()
    original_mode = path.stat().st_mode
    _inject_replace_failure(monkeypatch)
    with pytest.raises(OSError, match="injected failure before replacement"):
        router_client.put(f"/{MID}/tools", json=[{**BASE_TOOL, "name": "changed"}])
    assert path.read_bytes() == original
    assert path.stat().st_mode == original_mode
    assert _tmp_json_leftovers(tmp_path, path.name) == []


def test_api_write_success_replaces_with_valid_json(tmp_path, monkeypatch, router_client):
    path = _file(tmp_path, monkeypatch)
    path.chmod(0o640)
    original_mode = path.stat().st_mode
    response = router_client.put(f"/{MID}/tools", json=[{**BASE_TOOL, "name": "changed"}])
    assert response.status_code == 200, response.text
    stored = json.loads(path.read_text(encoding="utf-8"))
    assert stored["machines"][0]["tools"][0]["name"] == "changed"
    assert path.stat().st_mode == original_mode
    assert _tmp_json_leftovers(tmp_path, path.name) == []


def test_cli_write_replace_failure_keeps_original_bytes(tmp_path, monkeypatch):
    path = tmp_path / "machines.json"
    path.write_text(json.dumps({"machines": [{"id": MID, "tools": []}]}), encoding="utf-8")
    path.chmod(0o640)
    original = path.read_bytes()
    original_mode = path.stat().st_mode
    csv_path = tmp_path / "tools.csv"
    csv_path.write_bytes(VALID_CSV)
    monkeypatch.syspath_prepend(str(REPO / "scripts"))
    import import_tools_direct

    _inject_replace_failure(monkeypatch)
    with pytest.raises(OSError, match="injected failure before replacement"):
        import_tools_direct.import_tools(str(path), str(csv_path), machine_id=MID)
    assert path.read_bytes() == original
    assert path.stat().st_mode == original_mode
    assert _tmp_json_leftovers(tmp_path, path.name) == []


def test_cli_write_success_replaces_with_valid_json(tmp_path, monkeypatch):
    path = tmp_path / "machines.json"
    path.write_text(json.dumps({"machines": [{"id": MID, "tools": []}]}), encoding="utf-8")
    path.chmod(0o640)
    original_mode = path.stat().st_mode
    csv_path = tmp_path / "tools.csv"
    csv_path.write_bytes(VALID_CSV)
    monkeypatch.syspath_prepend(str(REPO / "scripts"))
    import import_tools_direct

    assert import_tools_direct.import_tools(str(path), str(csv_path), machine_id=MID) == 0
    stored = json.loads(path.read_text(encoding="utf-8"))
    assert stored["machines"][0]["tools"][0]["dia_mm"] == BASE_TOOL["dia_mm"]
    assert path.stat().st_mode == original_mode
    assert _tmp_json_leftovers(tmp_path, path.name) == []
