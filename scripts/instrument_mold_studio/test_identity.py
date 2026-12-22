"""Namespace governance: local profiles must refer to existing upstream identities."""
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from .geometry import build
from .identity import (
    CATALOG, REGISTRY, PROFILES, REPO_ROOT, ProfileIdentityError,
    load_profiles, read_json, repo_authorities, resolve_instrument, resolve_profile,
)


class IdentityTests(unittest.TestCase):
    def setUp(self):
        self.data = read_json(Path(__file__).with_name("mold_profiles.json"))
        _, self.models, self.bodies, self.enum, self.reserved = repo_authorities(REPO_ROOT)

    def load(self, data):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "profiles.json"
            path.write_text(json.dumps(data), encoding="utf-8")
            return load_profiles(path)

    def test_references_are_exact_and_independent(self):
        expected = {
            "dreadnought_study_305": (REGISTRY, "dreadnought"),
            "dreadnought_study_d_profile": (REGISTRY, "dreadnought"),
            "j_45_brunel_2009_v5": (REGISTRY, "j_45"),
            "martin_d28_1937_65260_arnold": (CATALOG, "martin_d28"),
            "om_000_grellier_2007_modified_mold": (REGISTRY, "om_000"),
        }
        self.assertEqual({p.profile_id: (p.instrument.namespace, p.instrument.key) for p in PROFILES}, expected)
        for p in PROFILES:
            with self.subTest(profile=p.profile_id):
                self.assertEqual(p.instrument.category, "acoustic_guitar")
                self.assertTrue(p.qualified_id.startswith("instrument_mold_studio:"))
                self.assertTrue(p.artifact_stem.startswith("instrument_mold_studio_"))
                self.assertNotIn(p.profile_id, self.reserved)
                if p.instrument.namespace == REGISTRY:
                    self.assertEqual(p.instrument.display_name, self.models[p.instrument.key]["display_name"])
                    self.assertEqual(p.instrument.instrument_model_id, p.instrument.key)
                    self.assertIsNone(p.instrument.body_catalog_id)
                else:
                    self.assertEqual(p.instrument.display_name, self.bodies[p.instrument.key]["name"])
                    self.assertIsNone(p.instrument.instrument_model_id)
                    self.assertEqual(p.instrument.body_catalog_id, "martin_d28")
        a = resolve_profile("dreadnought_study_305")
        b = resolve_profile("dreadnought_study_d_profile")
        self.assertEqual(a.instrument, b.instrument)
        self.assertIsNot(a.defaults, b.defaults)
        self.assertNotEqual(a.label, b.label)

    def test_old_ids_and_bare_repository_ids_fail_closed(self):
        for key in ("d305", "j45", "gibson_j45", "d", "martin", "j_45", "dreadnought", "martin_d28", "om_000", "gibson_om"):
            with self.subTest(key=key):
                with self.assertRaises(ProfileIdentityError):
                    resolve_profile(key)
                with self.assertRaises(ProfileIdentityError):
                    build(key, PROFILES[0].defaults)
        for key in ("d305", "j45", "gibson_j45", "d", "martin", "martin_d28", "J_45", "missing", "gibson_om", "om"):
            with self.subTest(key=key), self.assertRaises(ProfileIdentityError):
                resolve_instrument({"namespace": REGISTRY, "key": key}, self.models, self.bodies, self.enum)

    def test_reserved_and_wrongly_scoped_profiles(self):
        for key in ("j_45", "j45", "martin_d28", "dreadnought", "benedetto_17", "other_study", "D305"):
            with self.subTest(key=key):
                data = deepcopy(self.data)
                data["profiles"][0]["profile_id"] = key
                with self.assertRaises(ProfileIdentityError):
                    self.load(data)

    def test_duplicate_profiles_and_selector_labels(self):
        record = deepcopy(self.data["profiles"][0])
        self.data["profiles"].append(record)
        with self.assertRaisesRegex(ProfileIdentityError, "duplicate"):
            self.load(self.data)
        record["profile_id"] = "dreadnought_another_study"
        record["detail"] = record["detail"].upper()
        with self.assertRaisesRegex(ProfileIdentityError, "Duplicate selector label"):
            self.load(self.data)

    def test_explicit_reference_required(self):
        for ref in ("j_45", {"key": "dreadnought"}, {"namespace": "models", "key": "dreadnought"},
                    {"namespace": CATALOG, "key": "dreadnought"}, {"namespace": CATALOG, "key": "missing"}):
            with self.subTest(ref=ref):
                data = deepcopy(self.data)
                data["profiles"][0]["instrument_ref"] = ref
                with self.assertRaises(ProfileIdentityError):
                    self.load(data)

    def test_catalog_cannot_silently_become_runtime_model(self):
        ref = {"namespace": CATALOG, "key": "martin_d28"}
        with self.assertRaisesRegex(ProfileIdentityError, "explicit migration"):
            resolve_instrument(ref, self.models, self.bodies, self.enum | {"martin_d28"})
        models = deepcopy(self.models)
        models["dreadnought"].setdefault("variants", {})["martin_d28"] = {}
        with self.assertRaisesRegex(ProfileIdentityError, "explicit migration"):
            resolve_instrument(ref, models, self.bodies, self.enum)

    def test_source_must_match_authority(self):
        for key, mutation in (
            ("j_45_brunel_2009_v5", lambda r: r["geometry_data"]["halves"][0]["cavity"][0].__setitem__(0, 12345)),
            ("martin_d28_1937_65260_arnold", lambda r: r["geometry_data"].__setitem__("sha256", "0"*64)),
            ("dreadnought_study_305", lambda r: r.__setitem__("geometry_data", {})),
            ("om_000_grellier_2007_modified_mold", lambda r: r["evidence"].__setitem__("handles", ["79","7A"])),
            ("om_000_grellier_2007_modified_mold", lambda r: r.__setitem__("geometry_data", {})),
        ):
            with self.subTest(key=key):
                data = deepcopy(self.data)
                mutation(next(r for r in data["profiles"] if r["profile_id"] == key))
                with self.assertRaises(ProfileIdentityError):
                    self.load(data)

    def test_duplicate_json_keys_and_missing_authority(self):
        with TemporaryDirectory() as tmp:
            p = Path(tmp) / "profiles.json"
            p.write_text('{"schema":"x","schema":"y"}', encoding="utf-8")
            with self.assertRaisesRegex(ProfileIdentityError, "Duplicate JSON key"):
                read_json(p)
            p.write_text(json.dumps(self.data), encoding="utf-8")
            with self.assertRaisesRegex(ProfileIdentityError, "Cannot read required authority"):
                load_profiles(p, Path(tmp))


if __name__ == "__main__":
    unittest.main()
