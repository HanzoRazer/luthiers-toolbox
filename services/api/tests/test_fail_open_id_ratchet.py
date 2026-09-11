"""ORDER-P1-R4A scope item 9: the fail-open id-substitution ratchet detects a new site."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "governance" / "check_fail_open_id_substitution.py"


@pytest.fixture(scope="module")
def ratchet():
    spec = importlib.util.spec_from_file_location("check_fail_open_id_substitution", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _tree(tmp_path: Path, source: str) -> Path:
    root = tmp_path / "ratchet_root"
    target = root / "app" / "instrument_geometry" / "body" / "demo_resolver.py"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(source, encoding="utf-8")
    return root


def test_new_id_lookup_default_is_flagged(ratchet, tmp_path):
    root = _tree(tmp_path, (
        "BODY_STYLES = {'dreadnought': 1, 'om_000': 2}\n"
        "def resolve(style):\n"
        "    return BODY_STYLES.get(style, BODY_STYLES['dreadnought'])\n"
    ))
    sites = ratchet.id_substitution_sites(root)
    new, _ = ratchet.compare(sites, ratchet.load_baseline())
    assert any("demo_resolver.py::resolve::P1_id_lookup_default" in k for k in new), sites


def test_fail_closed_resolver_is_not_flagged(ratchet, tmp_path):
    root = _tree(tmp_path, (
        "BODY_STYLES = {'dreadnought': 1, 'om_000': 2}\n"
        "def resolve(style):\n"
        "    if style not in BODY_STYLES:\n"
        "        raise ValueError(f\"Unknown body_style: '{style}'. Available: {list(BODY_STYLES)}\")\n"
        "    return BODY_STYLES[style]\n"
    ))
    assert sum(ratchet.id_substitution_sites(root).values()) == 0


def test_head_has_no_new_site(ratchet):
    new, _ = ratchet.compare(ratchet.id_substitution_sites(), ratchet.load_baseline())
    assert new == {}
