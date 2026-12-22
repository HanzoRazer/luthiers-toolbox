"""Read-only references to existing Toolbox identities; never register instruments.

Profile IDs belong only to this Studio. An explicit namespace + exact key
identifies the existing instrument record; catalog-only references are not
runtime InstrumentModelIds. No fuzzy matching, alias promotion, or CAM grants.
"""
from __future__ import annotations

import ast
from dataclasses import dataclass
import json
import math
from pathlib import Path
import re

NAMESPACE = "instrument_mold_studio"
SCHEMA = NAMESPACE + ".mold_profiles.v1"
REPO_ROOT = Path(__file__).resolve().parents[2]
REGISTRY = "instrument_model_registry"
CATALOG = "body_catalog"
SLUG = re.compile(r"[a-z0-9]+(?:_[a-z0-9]+)*\Z")


class ProfileIdentityError(ValueError):
    """A local profile or explicit repository reference is invalid."""


def read_json(path: Path) -> dict:
    # JSON's default duplicate-key behavior silently overwrites identities.
    def reject_duplicates(pairs):
        record = {}
        for key, value in pairs:
            if key in record:
                raise ProfileIdentityError(f"Duplicate JSON key: {key}")
            record[key] = value
        return record

    try:
        result = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=reject_duplicates)
    except (OSError, json.JSONDecodeError) as exc:
        raise ProfileIdentityError(f"Cannot read required authority: {path}") from exc
    if not isinstance(result, dict):
        raise ProfileIdentityError(f"Expected JSON object: {path}")
    return result


def source_tree(path: Path) -> ast.Module:
    try:
        return ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError) as exc:
        raise ProfileIdentityError(f"Cannot read required authority: {path}") from exc


def enum_ids(path: Path) -> set[str]:
    for node in source_tree(path).body:
        if isinstance(node, ast.ClassDef) and node.name == "InstrumentModelId":
            ids = set()
            for item in node.body:
                if isinstance(item, ast.Assign) and isinstance(item.value, ast.Constant):
                    if isinstance(item.value.value, str):
                        ids.add(item.value.value)
            if ids:
                return ids
    raise ProfileIdentityError("Cannot find InstrumentModelId values")


def comparison_aliases(path: Path) -> set[str]:
    # GEN-5-A aliases are comparison hygiene only, NOT an identity resolver.
    # Reserve their spellings to prevent local collisions; never map a ref.
    for node in source_tree(path).body:
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "ALIAS_GROUPS" for t in node.targets
        ):
            try:
                groups = ast.literal_eval(node.value)
                if not isinstance(groups, list) or any(
                    not isinstance(group, list) or not all(isinstance(x, str) for x in group)
                    for group in groups
                ):
                    raise ValueError("invalid alias group")
                return {alias for group in groups for alias in group}
            except (TypeError, ValueError) as exc:
                raise ProfileIdentityError("Invalid GEN-5-A comparison aliases") from exc
    raise ProfileIdentityError("Cannot find GEN-5-A comparison aliases")


@dataclass(frozen=True)
class InstrumentReference:
    namespace: str
    key: str
    display_name: str
    category: str

    @property
    def instrument_model_id(self) -> str | None:
        return self.key if self.namespace == REGISTRY else None

    @property
    def body_catalog_id(self) -> str | None:
        return self.key if self.namespace == CATALOG else None

    @property
    def qualified(self) -> str:
        return f"{self.namespace}:{self.key}"


@dataclass(frozen=True)
class MoldProfile:
    profile_id: str
    instrument: InstrumentReference
    detail: str
    kind: str
    source: str
    defaults: dict
    geometry_data: dict
    landmarks: tuple

    @property
    def label(self) -> str:
        return f"{self.instrument.display_name} — {self.detail}"

    @property
    def qualified_id(self) -> str:
        return f"{NAMESPACE}:{self.profile_id}"

    @property
    def artifact_stem(self) -> str:
        return f"{NAMESPACE}_{self.profile_id}"


def variant_ids(models: dict) -> set[str]:
    result = set()
    for model in models.values():
        variants = model.get("variants", {})
        if not isinstance(variants, dict):
            raise ProfileIdentityError("Unexpected model variant structure")
        result.update(variants)
    return result


def repo_authorities(repo_root: Path):
    geom = repo_root / "services/api/app/instrument_geometry"
    models = read_json(geom / "instrument_model_registry.json").get("models")
    bodies = read_json(geom / "body/catalog.json").get("bodies")
    if not isinstance(models, dict) or not isinstance(bodies, dict):
        raise ProfileIdentityError("Missing registry models or body catalog")
    enum = enum_ids(geom / "models.py")
    reserved = set(models) | set(bodies) | enum
    reserved.update(variant_ids(models))
    reserved.update(comparison_aliases(repo_root / "services/api/scripts/build_instrument_library_census.py"))
    return geom, models, bodies, enum, reserved


def resolve_instrument(ref: dict, models: dict, bodies: dict, enum: set[str]) -> InstrumentReference:
    if not isinstance(ref, dict) or set(ref) != {"namespace", "key"}:
        raise ProfileIdentityError("An explicit instrument reference must declare namespace and key")
    namespace, key = ref["namespace"], ref["key"]
    if not isinstance(key, str) or SLUG.fullmatch(key) is None:
        raise ProfileIdentityError("Invalid repository identity spelling")
    if namespace == REGISTRY:
        record = models.get(key)
        if not isinstance(record, dict) or record.get("id") != key:
            raise ProfileIdentityError(f"Unregistered model ID: {key}")
        name, category = record.get("display_name"), record.get("category")
    elif namespace == CATALOG:
        if key in models or key in enum or key in variant_ids(models):
            raise ProfileIdentityError(f"Catalog identity {key} is registered; explicit migration required")
        record = bodies.get(key)
        if not isinstance(record, dict):
            raise ProfileIdentityError(f"Unknown body catalog ID: {key}")
        # Explicit category translation for current catalog, not an ID alias.
        if record.get("category") != "acoustic":
            raise ProfileIdentityError("Catalog category needs an explicit classification mapping")
        name, category = record.get("name"), "acoustic_guitar"
    else:
        raise ProfileIdentityError(f"Unsupported instrument reference namespace: {namespace}")
    if not isinstance(name, str) or not name.strip() or not isinstance(category, str) or not category.strip():
        raise ProfileIdentityError(f"Missing repository name or category: {key}")
    return InstrumentReference(namespace, key, name, category)


def verify_source(record: dict, ref: InstrumentReference, geom: Path, bodies: dict):
    """Verify the two supported source bindings, not identity by shape heuristic."""
    kind = record.get("geometry_kind")
    if kind == "parametric":
        if ref.namespace != REGISTRY or ref.key != "dreadnought":
            raise ProfileIdentityError("Only generic dreadnought studies are supported")
        if "geometry_data" in record or "evidence" in record:
            raise ProfileIdentityError("A dimensional study cannot declare source geometry authority")
        return
    if kind == "local_mold_review":
        from .om_source import OM_SOURCE, OM_SHA256, OM_HANDLES
        expected = {"spec": "specs/martin_om28.json", "source_sha256": OM_SHA256,
                    "handles": list(OM_HANDLES), "geometry_role": "outside_mold_cavity",
                    "units": "mm_interpreted", "review_only": True}
        if ((ref.namespace, ref.key, ref.category) != (REGISTRY, "om_000", "acoustic_guitar")
                or record.get("source") != OM_SOURCE or record.get("evidence") != expected
                or "geometry_data" in record):
            raise ProfileIdentityError("OM local source binding mismatch")
        spec = read_json(geom / expected["spec"])
        provenance = spec.get("construction_source", {})
        if (spec.get("model_id") != ref.key or provenance.get("author") != "C.Grellier"
                or provenance.get("year") != 2007
                or provenance.get("license") != "Creative Commons BY-NC-SA"
                or Path(spec["dxf_assets"]["mould_template"]).name != OM_SOURCE):
            raise ProfileIdentityError("OM existing instrument provenance mismatch")
        if record.get("defaults") != {"clearance": 0, "margin": 50}:
            raise ProfileIdentityError("OM local source review must use fixed geometry")
        return
    data, evidence = record.get("geometry_data"), record.get("evidence")
    if not isinstance(data, dict) or not isinstance(evidence, dict):
        raise ProfileIdentityError("Source profile requires explicit geometry data and evidence")
    if not isinstance(data.get("sha256"), str) or not re.fullmatch("[0-9a-f]{64}", data["sha256"]):
        raise ProfileIdentityError("Invalid source drawing hash")
    if kind == "source_mold" and (ref.namespace, ref.key) == (REGISTRY, "j_45"):
        expected = {"spec": "specs/gibson_j45_brunel_v5.json", "geometry_role": "finished_perimeter"}
        if evidence != expected or data.get("filename") != record.get("source"):
            raise ProfileIdentityError("J-45 source mold binding mismatch")
        spec = read_json(geom / expected["spec"])
        if spec.get("instrument") != "gibson_j45_style_brunel2009" or spec.get("version") != "v5":
            raise ProfileIdentityError("J-45 source revision mismatch")
        contours = [c for c in spec["contours"] if c.get("role") == "finished_perimeter"]
        if len(contours) != 1 or not contours[0].get("closed"):
            raise ProfileIdentityError("J-45 finished perimeter missing")
        expected_points = [(v["x"] * 25.4, v["y"] * 25.4, v["bulge"]) for v in contours[0]["points"]]
        actual = [v for h in data["halves"] for v in h["cavity"][:-1]]
        if len(actual) != len(expected_points) or any(
            len(a) != 3 or any(not math.isclose(x, y, rel_tol=0, abs_tol=1e-9) for x, y in zip(a, b))
            for a, b in zip(actual, expected_points)
        ):
            raise ProfileIdentityError("J-45 cavity differs from existing Brunel V5 perimeter")
    elif kind == "source_body" and (ref.namespace, ref.key) == (CATALOG, "martin_d28"):
        locator = bodies[ref.key].get("specs_file")
        if locator != "specs/martin_d28_1937.json" or evidence != {
            "spec": locator, "serial_reference": "65260", "year": 1937
        } or data.get("source") != record.get("source"):
            raise ProfileIdentityError("Martin D-28 source body binding mismatch")
        spec = read_json(geom / locator)
        sources = spec["dimensions"]["body_length"]
        if spec.get("model") != "Martin D-28" or spec.get("year") != 1937 or spec.get("serial_reference") != "65260":
            raise ProfileIdentityError("Martin D-28 specimen mismatch")
        if not any(v.get("starting") is True and v.get("provenance") == "MEASURED"
                   and ("sha256_16 " + data["sha256"][:16]) in v.get("source", "") for v in sources):
            raise ProfileIdentityError("Martin D-28 drawing hash does not match measured source")
    else:
        raise ProfileIdentityError("Unsupported source geometry binding; explicit review required")


def load_profiles(path: Path, repo_root: Path = REPO_ROOT) -> tuple[MoldProfile, ...]:
    data = read_json(path)
    if data.get("schema") != SCHEMA or not isinstance(data.get("profiles"), list) or not data["profiles"]:
        raise ProfileIdentityError("Invalid Studio mold profile schema")
    geom, models, bodies, enum, reserved = repo_authorities(repo_root)
    profiles = []
    ids, labels = set(), set()
    for record in data["profiles"]:
        if not isinstance(record, dict):
            raise ProfileIdentityError("Invalid mold profile record")
        pid = record.get("profile_id")
        if not isinstance(pid, str) or SLUG.fullmatch(pid) is None or pid in ids or pid in reserved:
            raise ProfileIdentityError(f"Invalid, duplicate or reserved mold profile ID: {pid}")
        ref = resolve_instrument(record.get("instrument_ref"), models, bodies, enum)
        if not pid.startswith(ref.key + "_"):
            raise ProfileIdentityError(f"Profile ID {pid} must be scoped to {ref.key}")
        for name in ("detail", "geometry_kind", "source"):
            if not isinstance(record.get(name), str) or not record[name].strip():
                raise ProfileIdentityError(f"Missing {name} for {pid}")
        if not isinstance(record.get("defaults"), dict):
            raise ProfileIdentityError(f"Missing review defaults for {pid}")
        try:
            verify_source(record, ref, geom, bodies)
        except (KeyError, TypeError, IndexError) as exc:
            raise ProfileIdentityError(f"Malformed source evidence for {pid}") from exc
        profile = MoldProfile(pid, ref, record["detail"], record["geometry_kind"], record["source"],
                              record["defaults"], record.get("geometry_data", {}), tuple(record.get("landmarks", [])))
        if profile.label.casefold() in labels:
            raise ProfileIdentityError(f"Duplicate selector label: {profile.label}")
        ids.add(pid)
        labels.add(profile.label.casefold())
        profiles.append(profile)
    return tuple(profiles)


PROFILES = load_profiles(Path(__file__).with_name("mold_profiles.json"))
_BY_ID = {profile.profile_id: profile for profile in PROFILES}


def resolve_profile(profile_id: str) -> MoldProfile:
    try:
        return _BY_ID[profile_id]
    except (KeyError, TypeError) as exc:
        raise ProfileIdentityError(f"Unknown Studio mold profile ID: {profile_id}") from exc
