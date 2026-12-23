"""WO-TOOLUNITS-1: fail-closed tool units and importer conversion.

The pre-fix reproduction (T17 TOOL_DIA 0.25 / FEED 100 reaching a post)
passed on main c0c55cec. After the guard, that same call is refused.
"""
from __future__ import annotations

import csv
import io
import json
import sys
from pathlib import Path

import pytest

from app.util.tool_units import (
    ToolSourceQuarantinedError,
    ToolUnitsError,
    ToolUnitsUnverifiedError,
    convert_length,
    import_tool_rows,
    units_source_for,
)

REPO = Path(__file__).resolve().parents[3]
MACHINES = Path(__file__).resolve().parents[1] / "app" / "data" / "machines.json"
VERIFIED_SOURCE = "fixture.csv sha256:0123456789abcdef"
TEST_MACHINE = "verified-non-idc"

INCH_CSV = (
    "t,name,type,dia_mm,len_mm,feed_mm_min,plunge_mm_min,units\n"
    "1,quarter endmill,EM,0.25,1.0,50,15,inch\n"
)
METRIC_CSV = (
    "t,name,type,dia_mm,len_mm,feed_mm_min,plunge_mm_min,units\n"
    "1,quarter endmill,EM,6.35,25.4,1270,381,mm\n"
)
NO_UNITS_CSV = (
    "t,name,type,dia_mm,len_mm,feed_mm_min,plunge_mm_min\n"
    "1,quarter endmill,EM,0.25,1.0,50,15\n"
)

def _posts_file(tmp_path: Path) -> Path:
    posts = tmp_path / "posts.json"
    posts.write_text(
        json.dumps(
            [
                {
                    "id": "toolunits",
                    "header": [
                        "(TOOL_DIA {TOOL_DIA})",
                        "(FEED {FEED})",
                        "(RPM {RPM})",
                        "(PLUNGE {PLUNGE})",
                    ],
                    "footer": ["M30"],
                }
            ]
        ),
        encoding="utf-8",
    )
    return posts

def _bind_paths(monkeypatch, machines: Path, posts: Path):
    monkeypatch.setenv("TB_MACHINES_PATH", str(machines))
    monkeypatch.setenv("TB_POSTS_PATH", str(posts))
    import app.post_injection_dropin as dropin
    import app.util.tool_table as tool_table

    monkeypatch.setattr(tool_table, "MACHINES_PATH", str(machines))
    monkeypatch.setattr(dropin, "TB_POSTS_PATH", str(posts))
    return dropin, tool_table

@pytest.fixture
def live_post(tmp_path, monkeypatch):
    posts = _posts_file(tmp_path)
    dropin, tool_table = _bind_paths(monkeypatch, MACHINES, posts)
    return dropin, tool_table

def _inject_t17(dropin):
    return dropin.inject_header_footer(
        "G0 X0 Y0",
        "toolunits",
        tokens={"machine_id": "IDC_WOODCRAFT", "TOOL": 17},
    )

def _idc_tools():
    data = json.loads(MACHINES.read_text(encoding="utf-8"))
    machine = next(m for m in data["machines"] if m["id"] == "IDC_WOODCRAFT")
    return machine["tools"]

def test_t17_unverified_record_is_refused(live_post):
    """Inverted reproduction: T17 must not emit TOOL_DIA 0.25 / FEED 100."""
    dropin, _ = live_post
    with pytest.raises(ToolSourceQuarantinedError, match="IDC_WOODCRAFT is offline"):
        _inject_t17(dropin)

def test_every_idc_woodcraft_record_is_refused(live_post):
    _, tool_table = live_post
    tools = _idc_tools()
    assert len(tools) == 184
    for tool in tools:
        with pytest.raises(ToolSourceQuarantinedError):
            tool_table.tool_context("IDC_WOODCRAFT", tool["t"])

def _fixture_tool(**overrides):
    return {
        "t": 17, "name": "synthetic control", "dia_mm": 6.35,
        "len_mm": 25.4, "spindle_rpm": 17000, "feed_mm_min": 2540,
        "plunge_mm_min": 1397, "units_source": VERIFIED_SOURCE, **overrides,
    }

def _bind_fixture_tool(tmp_path, monkeypatch, mid, tool):
    machines = tmp_path / "machines.json"
    machines.write_text(json.dumps({"machines": [{"id": mid, "tools": [tool]}]}), encoding="utf-8")
    return _bind_paths(monkeypatch, machines, _posts_file(tmp_path))[0]

def _post_tool(dropin, mid, tool, post="toolunits"):
    return dropin.inject_header_footer(
        "G0 X0 Y0", post, tokens={"machine_id": mid, "TOOL": tool["t"]}
    )

def test_stamped_little_b_unresolved_geometry_cannot_reach_post(tmp_path, monkeypatch):
    # Crosswalk: the body DC and tip radius are distinct; legacy diameter role is unresolved.
    tool = _fixture_tool(t=53, name="Little B", vendor="Cadence Manufacturing and Design",
                         product_id="8675309-LB", dia_mm=6.35, tip_radius_mm=1.5875)
    dropin = _bind_fixture_tool(tmp_path, monkeypatch, "IDC_WOODCRAFT", tool)
    with pytest.raises(ToolSourceQuarantinedError, match="does not approve geometry or presets"):
        _post_tool(dropin, "IDC_WOODCRAFT", tool)

def test_stamped_qd18_geometry_does_not_release_quarantined_presets(tmp_path, monkeypatch):
    # Crosswalk verifies 3.175 mm cutter / 6.35 mm shank, not the synthetic preset inputs.
    tool = _fixture_tool(t=8, name="QD-18", vendor="IDC Woodcraft", product_id="QD-18",
                         dia_mm=3.175, shank_mm=6.35)
    dropin = _bind_fixture_tool(tmp_path, monkeypatch, "IDC_WOODCRAFT", tool)
    with pytest.raises(ToolSourceQuarantinedError, match="does not approve geometry or presets"):
        _post_tool(dropin, "IDC_WOODCRAFT", tool)

def test_missing_post_and_tool_file_do_not_release_idc(tmp_path, monkeypatch):
    dropin, _ = _bind_paths(monkeypatch, tmp_path / "missing.json", _posts_file(tmp_path))
    with pytest.raises(ToolSourceQuarantinedError, match="IDC_WOODCRAFT is offline"):
        _post_tool(dropin, "IDC_WOODCRAFT", _fixture_tool(), post="missing")

def test_verified_non_idc_tool_still_expands(tmp_path, monkeypatch):
    tool = _fixture_tool()
    dropin = _bind_fixture_tool(tmp_path, monkeypatch, TEST_MACHINE, tool)
    out = _post_tool(dropin, TEST_MACHINE, tool)
    assert "(TOOL_DIA 6.35)" in out
    assert "(FEED 2540)" in out
    assert "(RPM 17000)" in out
    assert "(PLUNGE 1397)" in out
    assert "G0 X0 Y0" in out

def test_non_idc_still_requires_a_units_stamp(tmp_path, monkeypatch):
    import app.util.tool_table as tool_table

    tool = _fixture_tool(units_source=None)
    dropin = _bind_fixture_tool(tmp_path, monkeypatch, TEST_MACHINE, tool)
    with pytest.raises(ToolUnitsUnverifiedError):
        _post_tool(dropin, TEST_MACHINE, tool)

    monkeypatch.setattr(tool_table, "require_verified_units", lambda *a, **k: None)
    assert "(TOOL_DIA 6.35)" in _post_tool(dropin, TEST_MACHINE, tool)


@pytest.mark.parametrize("mode", ["auto", "off"])
@pytest.mark.allow_missing_request_id
def test_idc_middleware_refuses_without_returning_nc(mode):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from starlette.responses import PlainTextResponse

    from app.post_injection_dropin import install_post_middleware, set_post_headers

    api = FastAPI()
    install_post_middleware(api)

    @api.get("/api/cam/fixture")
    def emit_fixture():
        response = PlainTextResponse("G0 X0 Y0")
        set_post_headers(response, {"machine_id": "IDC_WOODCRAFT", "TOOL": 8, "post_mode": mode})
        return response

    response = TestClient(api).get("/api/cam/fixture")
    assert response.status_code == 422
    assert "IDC_WOODCRAFT is offline" in response.json()["detail"]
    assert "G0 X0 Y0" not in response.text


def _rows(text: str):
    return list(csv.DictReader(io.StringIO(text)))


def test_inch_row_imports_as_mm():
    raw = INCH_CSV.encode("utf-8")
    tools = import_tool_rows(
        _rows(INCH_CSV),
        explicit_units=None,
        source_name="inch.csv",
        source_bytes=raw,
    )
    tool = tools[0]
    assert tool["dia_mm"] == pytest.approx(6.35)
    assert tool["len_mm"] == pytest.approx(25.4)
    assert tool["feed_mm_min"] == pytest.approx(1270.0)
    assert tool["plunge_mm_min"] == pytest.approx(381.0)
    assert tool["units_source"] == units_source_for("inch.csv", raw)


def test_metric_row_is_unchanged():
    raw = METRIC_CSV.encode("utf-8")
    tools = import_tool_rows(
        _rows(METRIC_CSV),
        explicit_units=None,
        source_name="metric.csv",
        source_bytes=raw,
    )
    tool = tools[0]
    assert tool["dia_mm"] == pytest.approx(6.35)
    assert tool["len_mm"] == pytest.approx(25.4)
    assert tool["feed_mm_min"] == pytest.approx(1270.0)
    assert tool["plunge_mm_min"] == pytest.approx(381.0)


def test_file_with_no_units_is_refused():
    with pytest.raises(ToolUnitsError, match="units not declared"):
        import_tool_rows(
            _rows(NO_UNITS_CSV),
            explicit_units=None,
            source_name="bare.csv",
            source_bytes=NO_UNITS_CSV.encode("utf-8"),
        )


def test_t111_wrong_way_conversion_cannot_be_produced():
    """T111 stored 50 ipm as 1.27 by multiplying by 0.0254. Importers must not."""
    assert convert_length(50.0, "inch") == pytest.approx(1270.0)
    assert convert_length(50.0, "mm") == pytest.approx(50.0)
    assert convert_length(50.0, "inch") != pytest.approx(1.27)
    assert convert_length(50.0, "mm") != pytest.approx(1.27)
    raw = (
        "t,name,type,dia_mm,len_mm,feed_mm_min,plunge_mm_min,units\n"
        "111,End Mill,EM,0.25,1.0,50,15,inch\n"
    )
    tools = import_tool_rows(
        _rows(raw),
        explicit_units=None,
        source_name="t111.csv",
        source_bytes=raw.encode("utf-8"),
    )
    assert tools[0]["feed_mm_min"] == pytest.approx(1270.0)
    assert tools[0]["plunge_mm_min"] == pytest.approx(381.0)
    assert tools[0]["feed_mm_min"] != pytest.approx(1.27)


def test_witness_wrong_way_factor_fails_t111_check(monkeypatch):
    """If convert_length multiplied by 0.0254, the T111 check would fail."""
    import app.util.tool_units as tool_units

    monkeypatch.setattr(
        tool_units, "convert_length", lambda value, units: float(value) * 0.0254
    )
    assert tool_units.convert_length(50.0, "inch") == pytest.approx(1.27)
    failed = False
    try:
        assert tool_units.convert_length(50.0, "inch") == pytest.approx(1270.0)
    except AssertionError:
        failed = True
    assert failed is True


def test_explicit_units_argument_covers_a_file_without_a_column():
    raw = NO_UNITS_CSV.encode("utf-8")
    tools = import_tool_rows(
        _rows(NO_UNITS_CSV),
        explicit_units="inch",
        source_name="bare.csv",
        source_bytes=raw,
    )
    assert tools[0]["dia_mm"] == pytest.approx(6.35)
    assert tools[0]["feed_mm_min"] == pytest.approx(1270.0)


def test_witness_units_declaration_guard_removed_accepts_bare_file(monkeypatch):
    import app.util.tool_units as tool_units

    monkeypatch.setattr(
        tool_units, "resolve_declared_units", lambda row, explicit: "mm"
    )
    tools = tool_units.import_tool_rows(
        _rows(NO_UNITS_CSV),
        explicit_units=None,
        source_name="bare.csv",
        source_bytes=NO_UNITS_CSV.encode("utf-8"),
    )
    assert tools[0]["dia_mm"] == pytest.approx(0.25)
    # The refusal test would fail with the declaration guard removed:
    refused = False
    try:
        tool_units.import_tool_rows(
            _rows(NO_UNITS_CSV),
            explicit_units=None,
            source_name="bare.csv",
            source_bytes=NO_UNITS_CSV.encode("utf-8"),
        )
    except ToolUnitsError:
        refused = True
    assert refused is False


def _write_machine_fixture(path: Path, mid=TEST_MACHINE) -> None:
    path.write_text(
        json.dumps({"machines": [{"id": mid, "tools": []}]}),
        encoding="utf-8",
    )


def test_direct_importer_refuses_csv_without_units(tmp_path):
    sys.path.insert(0, str(REPO / "scripts"))
    machines = tmp_path / "machines.json"
    csv_path = tmp_path / "tools.csv"
    _write_machine_fixture(machines)
    csv_path.write_text(NO_UNITS_CSV, encoding="utf-8")
    before = machines.read_text(encoding="utf-8")

    import import_tools_direct as importer

    rc = importer.import_tools(
        machines_file=str(machines),
        tools_csv=str(csv_path),
        machine_id=TEST_MACHINE,
        units=None,
    )
    assert rc == 1
    assert machines.read_text(encoding="utf-8") == before


def test_direct_importer_converts_inch_row(tmp_path):
    machines = tmp_path / "machines.json"
    csv_path = tmp_path / "tools.csv"
    _write_machine_fixture(machines)
    csv_path.write_text(INCH_CSV, encoding="utf-8")

    import import_tools_direct as importer

    rc = importer.import_tools(
        machines_file=str(machines),
        tools_csv=str(csv_path),
        machine_id=TEST_MACHINE,
        units=None,
    )
    assert rc == 0
    data = json.loads(machines.read_text(encoding="utf-8"))
    tool = data["machines"][0]["tools"][0]
    assert tool["dia_mm"] == pytest.approx(6.35)
    assert tool["feed_mm_min"] == pytest.approx(1270.0)
    assert tool["units_source"].startswith("tools.csv sha256:")


def test_api_importer_refuses_csv_without_units(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from app.main import app
    import app.routers.machines_consolidated_router as router

    machines = tmp_path / "machines.json"
    _write_machine_fixture(machines)
    monkeypatch.setattr(router, "_MACHINES_PATH", str(machines))
    client = TestClient(app)
    response = client.post(
        f"/api/machines/{TEST_MACHINE}/tools/import_csv",
        files={"file": ("tools.csv", NO_UNITS_CSV, "text/csv")},
    )
    assert response.status_code == 422
    assert "units not declared" in response.text
    data = json.loads(machines.read_text(encoding="utf-8"))
    assert data["machines"][0]["tools"] == []


def test_api_importer_inch_row_and_metric_row(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from app.main import app
    import app.routers.machines_consolidated_router as router

    machines = tmp_path / "machines.json"
    _write_machine_fixture(machines)
    monkeypatch.setattr(router, "_MACHINES_PATH", str(machines))
    client = TestClient(app)

    inch = client.post(
        f"/api/machines/{TEST_MACHINE}/tools/import_csv",
        files={"file": ("inch.csv", INCH_CSV, "text/csv")},
    )
    assert inch.status_code == 200, inch.text
    tool = inch.json()["tools"][0]
    assert tool["dia_mm"] == pytest.approx(6.35)
    assert tool["feed_mm_min"] == pytest.approx(1270.0)

    metric = client.post(
        f"/api/machines/{TEST_MACHINE}/tools/import_csv",
        files={"file": ("metric.csv", METRIC_CSV, "text/csv")},
    )
    assert metric.status_code == 200, metric.text
    tool = metric.json()["tools"][0]
    assert tool["dia_mm"] == pytest.approx(6.35)
    assert tool["feed_mm_min"] == pytest.approx(1270.0)


def test_api_importer_explicit_units_query(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from app.main import app
    import app.routers.machines_consolidated_router as router

    machines = tmp_path / "machines.json"
    _write_machine_fixture(machines)
    monkeypatch.setattr(router, "_MACHINES_PATH", str(machines))
    client = TestClient(app)
    response = client.post(
        f"/api/machines/{TEST_MACHINE}/tools/import_csv",
        params={"units": "inch"},
        files={"file": ("tools.csv", NO_UNITS_CSV, "text/csv")},
    )
    assert response.status_code == 200, response.text
    tool = response.json()["tools"][0]
    assert tool["dia_mm"] == pytest.approx(6.35)
    assert tool["feed_mm_min"] == pytest.approx(1270.0)
    assert tool["feed_mm_min"] != pytest.approx(1.27)


def test_witness_api_units_guard_removed_accepts_bare_file(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from app.main import app
    import app.routers.machines_consolidated_router as router
    import app.util.tool_units as tool_units

    machines = tmp_path / "machines.json"
    _write_machine_fixture(machines)
    monkeypatch.setattr(router, "_MACHINES_PATH", str(machines))
    monkeypatch.setattr(
        tool_units, "resolve_declared_units", lambda row, explicit: "mm"
    )
    monkeypatch.setattr(
        router, "import_tool_rows", tool_units.import_tool_rows
    )
    client = TestClient(app)
    response = client.post(
        f"/api/machines/{TEST_MACHINE}/tools/import_csv",
        files={"file": ("tools.csv", NO_UNITS_CSV, "text/csv")},
    )
    assert response.status_code == 200, response.text
    assert response.json()["tools"][0]["dia_mm"] == pytest.approx(0.25)


@pytest.mark.allow_missing_request_id
def test_idc_cli_and_api_refuse_live_writes_even_with_units(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    import app.routers.machines_consolidated_router as router

    sys.path.insert(0, str(REPO / "scripts"))
    import import_tools_direct as importer

    mid = "IDC_WOODCRAFT"
    machines = tmp_path / "machines.json"
    _write_machine_fixture(machines, mid)
    before = machines.read_bytes()
    csv_path = tmp_path / "tools.csv"
    csv_path.write_text(METRIC_CSV, encoding="utf-8")
    assert importer.import_tools(str(machines), str(csv_path), machine_id=mid, units="mm") == 1

    monkeypatch.setattr(router, "_MACHINES_PATH", str(machines))
    api = FastAPI()
    api.include_router(router.router)
    client = TestClient(api)
    url = f"{router.router.prefix}/{mid}/tools"
    upload = client.post(f"{url}/import_csv", files={"file": ("tools.csv", METRIC_CSV, "text/csv")})
    upsert = client.put(url, json=[_fixture_tool(type="EM")])
    for response in (upload, upsert):
        assert response.status_code == 422
        assert "IDC_WOODCRAFT is offline" in response.json()["detail"]
    assert machines.read_bytes() == before


@pytest.mark.parametrize("machine_id", [None, "", "  "])
def test_selected_tool_without_machine_is_refused(machine_id):
    import app.post_injection_dropin as dropin
    tokens = {"TOOL": 1}
    if machine_id is not None:
        tokens["machine_id"] = machine_id
    with pytest.raises(ToolUnitsError, match="machine_id"):
        dropin.inject_header_footer("G0 X0 Y0", "missing", tokens=tokens)


def test_toolless_injection_does_not_require_machine():
    import app.post_injection_dropin as dropin
    assert dropin.inject_header_footer("G0 X0 Y0", "missing", tokens={}) == "G0 X0 Y0\n"
