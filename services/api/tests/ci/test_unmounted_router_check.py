"""F052: a router module that serves no live route is reported, unless it is a listed exception."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest
from fastapi import APIRouter, FastAPI

REPO_ROOT = Path(__file__).resolve().parents[4]
API_ROOT = REPO_ROOT / "services" / "api"


def _load(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, REPO_ROOT / rel)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


chk = _load("check_unmounted_routers", "scripts/ci/check_unmounted_routers.py")

ROUTER_SOURCE = '''from fastapi import APIRouter

router = APIRouter()


@router.get("/ping")
def ping():
    return {}
'''
PLANTED = "app.routers.zz_planted_router"
PLANTED_UNDER_CAM = "app.cam.routers.zz_planted_cam_router"
MOUNTED = "app.routers.zz_mounted_control"


def _entry(module: str, cls: str = "disconnected_feature", **extra) -> dict:
    return {"module": module, "class": cls, "reason": "test", "owner": "test", "revisit_trigger": "test", **extra}


@pytest.fixture
def planted_tree(tmp_path, monkeypatch):
    """A small app tree read by the real router-file walk: two unmounted routers and one mounted."""
    app_root = tmp_path / "app"
    for module in (PLANTED, PLANTED_UNDER_CAM, MOUNTED):
        path = app_root.joinpath(*module.split(".")[1:]).with_suffix(".py")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(ROUTER_SOURCE)
    (app_root / "routers" / "not_a_router.py").write_text("VALUE = 1\n")

    chk._ensure_paths()
    import check_manifest_discipline as discipline

    monkeypatch.setattr(discipline, "APP_ROOT", app_root)
    switch_source = tmp_path / "main.py"
    switch_source.write_text('ON = os.getenv("ZZ_SWITCH", "")\n')
    monkeypatch.setattr(chk, "SWITCH_SOURCE", switch_source)
    return app_root


def _app_serving(module: str) -> FastAPI:
    """A mounted app with one endpoint, two routers deep, owned by ``module``."""
    inner = APIRouter(prefix="/inner")

    def ping():
        return {}

    ping.__module__ = module
    inner.add_api_route("/ping", ping, methods=["GET"])
    outer = APIRouter(prefix="/outer")
    outer.include_router(inner)
    app = FastAPI()
    app.include_router(outer, prefix="/api")
    return app


def _write(tmp_path: Path, entries: list[dict]) -> Path:
    path = tmp_path / "exceptions.json"
    path.write_text(json.dumps({"exceptions": entries}))
    return path


def test_planted_unmounted_router_is_reported_and_mounted_control_is_not(planted_tree, tmp_path):
    out = chk.check(_app_serving(MOUNTED), _write(tmp_path, []))
    assert chk.router_modules() == {PLANTED, PLANTED_UNDER_CAM, MOUNTED}
    assert out.unexpected == [PLANTED_UNDER_CAM, PLANTED]
    assert MOUNTED not in out.unexpected and not out.passed
    assert any(PLANTED in line and "NOT LISTED" in line for line in chk.describe(out))


def test_a_router_is_not_mounted_just_because_of_its_package(planted_tree, tmp_path):
    """The manifest ratchet treats everything under app.cam.routers as covered; this check does not."""
    import check_manifest_discipline as discipline

    assert discipline.aggregator_covered("cam/routers/zz_planted_cam_router")
    out = chk.check(_app_serving(MOUNTED), _write(tmp_path, [_entry(PLANTED)]))
    assert out.unexpected == [PLANTED_UNDER_CAM]


def test_listed_exception_passes_and_is_counted_by_class(planted_tree, tmp_path):
    entries = [_entry(PLANTED), _entry(PLANTED_UNDER_CAM, "superseded_duplicate")]
    out = chk.check(_app_serving(MOUNTED), _write(tmp_path, entries))
    assert out.passed
    assert out.accepted == [PLANTED_UNDER_CAM, PLANTED]
    assert out.by_class == {"disconnected_feature": 1, "superseded_duplicate": 1}


def test_exception_for_a_module_that_is_now_live_is_stale(planted_tree, tmp_path):
    entries = [_entry(PLANTED), _entry(PLANTED_UNDER_CAM), _entry(MOUNTED)]
    out = chk.check(_app_serving(MOUNTED), _write(tmp_path, entries))
    assert not out.passed and out.unexpected == []
    assert out.stale == [f"{MOUNTED}: listed, but it now serves live routes"]


def test_exception_for_a_module_that_no_longer_exists_is_stale(planted_tree, tmp_path):
    entries = [_entry(PLANTED), _entry(PLANTED_UNDER_CAM), _entry("app.routers.deleted_long_ago")]
    out = chk.check(_app_serving(MOUNTED), _write(tmp_path, entries))
    assert out.stale == ["app.routers.deleted_long_ago: listed, but no such router module exists now"]


def test_env_gated_exception_is_not_stale_while_its_switch_is_on(planted_tree, tmp_path, monkeypatch):
    entries = [_entry(PLANTED), _entry(PLANTED_UNDER_CAM), _entry(MOUNTED, "intentional", mounted_when_env="ZZ_SWITCH")]
    path = _write(tmp_path, entries)
    monkeypatch.setenv("ZZ_SWITCH", "1")
    on = chk.check(_app_serving(MOUNTED), path)
    assert on.passed and on.env_mounted == [MOUNTED]
    # every entry is counted somewhere: 2 unmounted + 1 mounted by its switch = 3 in the file
    assert len(on.accepted) + len(on.env_mounted) == len(entries)
    assert "2 unmounted and listed" in chk.summary(on)
    assert "1 listed and mounted by its env switch" in chk.summary(on)
    monkeypatch.delenv("ZZ_SWITCH")
    off = chk.check(_app_serving(MOUNTED), path)
    assert not off.passed and off.env_mounted == []


def test_env_switch_the_app_never_reads_is_refused(planted_tree, tmp_path, monkeypatch):
    """A made-up switch name that happens to be set must not keep a live module's entry alive."""
    entries = [_entry(PLANTED), _entry(PLANTED_UNDER_CAM), _entry(MOUNTED, "intentional", mounted_when_env="ZZ_NOT_READ")]
    monkeypatch.setenv("ZZ_NOT_READ", "1")
    out = chk.check(_app_serving(MOUNTED), _write(tmp_path, entries))
    assert not out.passed
    assert any("ZZ_NOT_READ" in line and "not read" in line for line in out.stale)


def test_the_real_env_switch_is_read_by_the_app():
    assert chk.unknown_switches(chk.load_exceptions()) == []


def test_endpoint_behind_partial_or_decorator_counts_for_its_own_module():
    import functools

    def handler():
        return {}

    handler.__module__ = "app.routers.zz_partial_owner"

    @functools.wraps(handler)
    def decorated():
        return handler()

    decorated.__module__ = "app.somewhere.decorators"
    app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)
    app.add_api_route("/partial", functools.partial(handler), methods=["GET"])
    app.add_api_route("/decorated", functools.partial(decorated), methods=["GET"])
    assert chk.live_endpoint_modules(app) == {"app.routers.zz_partial_owner"}


def test_standalone_run_reports_a_startup_failure_instead_of_a_traceback(monkeypatch, capsys):
    monkeypatch.setitem(sys.modules, "app.main", None)  # makes ``from app.main import app`` raise ImportError
    monkeypatch.chdir(API_ROOT)
    assert chk.main() == 2
    printed = capsys.readouterr().out
    assert "could not run" in printed and "ModuleNotFoundError" in printed and "OK" not in printed.split()


def test_an_app_with_no_endpoints_is_an_error_not_a_list_of_every_router(planted_tree, tmp_path):
    with pytest.raises(RuntimeError, match="0 endpoints"):
        chk.check(FastAPI(openapi_url=None, docs_url=None, redoc_url=None), _write(tmp_path, []))


@pytest.mark.parametrize("bad, message", [
    ({"module": "app.x", "class": "disconnected_feature", "reason": "", "owner": "o", "revisit_trigger": "t"}, "lacks"),
    ({"module": "app.x", "class": "dead_code", "reason": "r", "owner": "o", "revisit_trigger": "t"}, "unknown class"),
])
def test_exception_entries_must_be_complete(tmp_path, bad, message):
    with pytest.raises(ValueError, match=message):
        chk.load_exceptions(_write(tmp_path, [bad]))


def test_duplicate_exception_entries_are_refused(tmp_path):
    with pytest.raises(ValueError, match="listed twice"):
        chk.load_exceptions(_write(tmp_path, [_entry("app.x"), _entry("app.x")]))


# ---- the real tree ---------------------------------------------------------

@pytest.fixture(scope="module")
def real_outcome():
    from app.main import app

    return chk.check(app)


def test_main_passes_with_the_seeded_exceptions(real_outcome):
    assert real_outcome.passed, chk.describe(real_outcome)
    assert real_outcome.router_files > 200 and real_outcome.live_modules > 200


def test_every_seeded_exception_is_a_real_unmounted_router(real_outcome):
    seeded = {entry["module"] for entry in chk.load_exceptions()}
    assert set(real_outcome.accepted) == seeded
    for module in seeded:
        path = API_ROOT.joinpath(*module.split(".")).with_suffix(".py")
        assert path.is_file(), f"{module}: the check lists it, so it must still exist (nothing is deleted here)"


def test_the_dead_simulation_copy_is_classified_and_still_present(real_outcome):
    module = "app.cam.routers.simulation.simulation_consolidated_router"
    entry = {e["module"]: e for e in chk.load_exceptions()}[module]
    assert entry["class"] == "superseded_duplicate"
    assert module in real_outcome.accepted
    assert "app.routers.simulation_consolidated_router" not in real_outcome.accepted, "the live copy must count as mounted"


def test_removing_a_seeded_entry_makes_main_fail(tmp_path):
    """Each exception is doing work: without its entry the real module is reported."""
    from app.main import app

    entries = chk.load_exceptions()
    dropped, kept = entries[0], entries[1:]
    out = chk.check(app, _write(tmp_path, kept))
    assert out.unexpected == [dropped["module"]]


def test_wiring_gate_runs_the_check():
    wiring = _load("_f052_verify_api_wiring", "scripts/ci/verify_api_wiring.py")
    from app.main import app

    result = wiring.check_unmounted_router_modules(app)
    assert result.name == "Unmounted Router Modules" and result.passed, result.message
    assert "unmounted and listed" in result.message
    assert wiring.check_unmounted_router_modules(None).passed is False
