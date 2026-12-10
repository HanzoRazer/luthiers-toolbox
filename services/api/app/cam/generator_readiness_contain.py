"""Generator readiness records for eighteen ungoverned G-code routes (CONTAIN-19).

Data only. ``generator_readiness.py`` merges these records into
``GENERATOR_READINESS`` through :func:`build_contain_records`, which takes the
record and state classes as arguments so this module never imports that one at
load time (``generator_readiness.py`` is at the 500-line limit).

Owner order 2026-12-09: contain, by the RSRA-001-LTB audit's tiers, the
manufacturing-output inventory's sixteen ``LIVE_UNGOVERNED`` routes (WO-0) and
the three G-code routes no inventory finds (Tier D), with the same readiness
gate as POCKET-GCODE-CONTAINMENT-001 (#514) and POCKET-R5a (#524). Drilling is
included (owner ruling 1; it supersedes RMOS-DRILLING-CONTRACT-001 for
containment).

Two of the nineteen stay open, each guarded by a test that fails if it ever
returns a program (``tests/test_contain_19_routes.py``): ``/api/cam/fret_slots/preview``
(owner order) and ``/api/saw/compare/toolpaths`` (audit Tier C, "do not
disable", ruling 5; handoff amendment A1). Neither returns program text.
``/api/cam/rosette/post-gcode`` is added (handoff amendment A2, open item 74): it
wraps any caller moves into a complete M3 ... M30 program, the same pass-through
class as ``/api/geometry/export_gcode``.

Readiness state (owner ruling on #544, superseding handoff amendment A3); both
stop emission, they record different things. ``BLOCKED``: a defect was witnessed
in the route's output or response, per the evidence below (15 routes).
``REVIEW_REQUIRED``: no defect witnessed, but the evidence that it is safe is
absent (both binding routes; probe surface, whose judge verdict is
INCONCLUSIVE). Nothing here qualifies a route.
``/api/cam/bridge/floyd-rose`` is gated only when it is asked for G-code; its
design specification stays open.

Judge result on each route's output before this gate
(``tests/_gcode_judge.read_program``; the output sweep's request bodies are each
route's own OpenAPI example; open items in ``tests/pocket_open_items.json``):

- ``post/post_v155``: cuts with the spindle off (M5, no M3); no M2/M30.
- ``drilling/gcode``: no M3, no unit code, no M2/M30; G81 written for GRBL,
  which does not support it; ``units`` ignored (audit F054).
- ``retract/apply``: cuts with the spindle off; no unit code; no M2/M30.
- ``retract/lead_in``: a four-line fragment that rapids to Z-38 before a Z-40
  cut and moves in XY before any Z.
- ``bridge/floyd-rose``: nested parentheses in a comment (GRBL ends the comment
  at the first ``)``).
- ``v1/dxf/cam/gcode``: a placeholder program (no cut; "safe retract" to Z0).
- ``v1/machines/probe/surface`` and ``/corner``: G38.2 is not modelled by the
  judge (INCONCLUSIVE).
- ``geometry/export_gcode`` and the ``.nc`` files of both bundle routes: the
  post's M5/M30 written after the submitted program's own M30.
- ``rmos/toolpaths``: HTTP 500 (``RosetteParamSpec`` has no ``ring_count``).
- ``saw/batch/toolpaths/from-decision``: HTTP 500 for a missing artifact.
- ``acoustics/radius-dish/generate-gcode``: 0 faults on 34,157 lines
  (radius 25 ft); its schema default answers 500 (open item 63).
- ``rosette/post-gcode``: first move ``G0 X Y Z5`` from a Z nobody set
  (open item 68); live on main through RMOS feasibility GREEN.
- ``vcarve/production/gcode``: nested parentheses in a comment;
  ``binding/channel/gcode`` and ``binding/purfling/gcode``: no structural
  fault on a 100 x 60 mm outline. None of the three names a controller.
"""

from __future__ import annotations

from typing import Any, Dict, Tuple

__all__ = [
    "BLOCKED_KEYS",
    "CONTAIN_ORDER",
    "CONTAIN_ROUTE_KEYS",
    "_readiness_gate",
    "build_contain_records",
    "contain_refusal_detail",
]

CONTAIN_ORDER = "CONTAIN-19"

_UNGOVERNED = (
    "manufacturing-output inventory (WO-0): LIVE_UNGOVERNED, no authority layer "
    "before generation, main caa05d40"
)
_UNDETECTED = (
    "RSRA-001-LTB Tier D: a witnessed emitter (M3 and unit codes) that no "
    "inventory lists; no authority layer"
)
_EXIT = (
    "A manufacturing authority or readiness decision for this route, recorded on "
    "evidence: its own tests read the finished program and show it runs on the "
    "named controller (code list, units, program end, spindle on before cutting, "
    "no rapid into stock), then a readiness record that permits emission."
)

#: (route key, route, reason, evidence)
_ROUTES: Tuple[Tuple[str, str, str, Tuple[str, ...]], ...] = (
    (
        "geometry_export_gcode_ungoverned",
        "POST /api/geometry/export_gcode",
        "Wraps submitted G-code in a post header and footer with no authority check; "
        "the footer lands after the program's own M30. "
        "/api/geometry/export_gcode_governed is the governed route.",
        (_UNGOVERNED, "judge: M5/M30 after program end"),
    ),
    (
        "geometry_export_bundle",
        "POST /api/geometry/export_bundle",
        "Zips a post-processed program with DXF and SVG, with no authority check.",
        (_UNGOVERNED, "judge: M5/M30 after program end in the .nc file"),
    ),
    (
        "geometry_export_bundle_multi",
        "POST /api/geometry/export_bundle_multi",
        "Zips one post-processed program per post, with no authority check.",
        (_UNGOVERNED, "judge: M5/M30 after program end in each .nc file"),
    ),
    (
        "radius_dish_generate_gcode",
        "POST /api/acoustics/radius-dish/generate-gcode",
        "Writes a radius-dish surfacing program with no authority check.",
        (_UNGOVERNED, "open item 63: HTTP 500 for its own schema default"),
    ),
    (
        "rmos_toolpaths",
        "POST /api/rmos/toolpaths",
        "Generates rosette toolpaths with no authority check.",
        (_UNGOVERNED, "HTTP 500: RosetteParamSpec has no attribute ring_count"),
    ),
    (
        "saw_batch_toolpaths_from_decision",
        "POST /api/saw/batch/toolpaths/from-decision",
        "Generates saw toolpaths from a batch decision with no authority check.",
        (_UNGOVERNED, "HTTP 500 without a stored decision artifact"),
    ),
    (
        "cam_post_v155",
        "POST /api/cam/post/post_v155",
        "Writes a contour program with lead-ins, cutter compensation and arcs, with "
        "no authority check.",
        (_UNGOVERNED, "open items 66, 67: cuts with the spindle off; no M2/M30"),
    ),
    (
        "v1_machines_probe_surface",
        "POST /api/v1/machines/probe/surface",
        "Writes a surface-probing program with no authority check.",
        (_UNGOVERNED, "open item 70: G38.2 not modelled by the judge (INCONCLUSIVE)"),
    ),
    (
        "v1_machines_probe_corner",
        "POST /api/v1/machines/probe/corner",
        "Writes a corner-finding program with no authority check.",
        (_UNGOVERNED, "open item 70: G38.2 not modelled by the judge (INCONCLUSIVE)"),
    ),
    (
        "drilling_gcode",
        "POST /api/cam/drilling/gcode",
        "Writes G81/G83 drilling cycles with no authority check. Owner ruling 1 "
        "(RSRA-001-LTB Session 3) supersedes RMOS-DRILLING-CONTRACT-001 for containment.",
        (_UNGOVERNED, "open items 66, 67, 69: no M3, no unit code, no M2/M30, "
                      "G81 written for GRBL", "audit F054: units ignored"),
    ),
    (
        "bridge_floyd_rose",
        "POST /api/cam/bridge/floyd-rose",
        "Writes a Floyd Rose routing program when generate_gcode is true, with no "
        "authority check. The design specification without G-code stays open.",
        (_UNGOVERNED, "open item 62: nested parentheses in a comment"),
    ),
    (
        "retract_apply",
        "POST /api/cam/retract/apply",
        "Applies a retract strategy and returns G-code lines with no authority check.",
        (_UNGOVERNED, "open items 66, 67: cuts with the spindle off; no unit code; "
                      "no M2/M30"),
    ),
    (
        "retract_lead_in",
        "POST /api/cam/retract/lead_in",
        "Returns lead-in G-code lines with no authority check.",
        (_UNGOVERNED, "open item 68: rapid to Z-38 before a Z-40 cut; XY move "
                      "before any Z"),
    ),
    (
        "v1_dxf_cam_gcode",
        "POST /api/v1/dxf/cam/gcode",
        "Returns a placeholder program for any plan, with ok true and no authority check.",
        (_UNGOVERNED, "open item 73: no toolpath; 'safe retract' to Z0"),
    ),
    (
        "rosette_post_gcode",
        "POST /api/cam/rosette/post-gcode",
        "Wraps any caller-supplied moves into a complete program (units, M3, M30) "
        "with no readiness check; RMOS feasibility for rosette:default is GREEN, so "
        "nothing stops it.",
        ("manufacturing-output inventory (WO-0): UNKNOWN / other; its only check is "
         "keyless RMOS feasibility, which is GREEN, main caa05d40",
         "open items 68, 74: first move G0 X Y Z5 from a Z nobody set"),
    ),
    (
        "vcarve_production_gcode",
        "POST /api/cam/vcarve/production/gcode",
        "Writes a production V-carve program with no authority check.",
        (_UNDETECTED, "judge: nested parentheses in a comment"),
    ),
    (
        "binding_channel_gcode",
        "POST /api/cam/binding/channel/gcode",
        "Writes a binding-channel routing program with no authority check.",
        (_UNDETECTED,),
    ),
    (
        "binding_purfling_gcode",
        "POST /api/cam/binding/purfling/gcode",
        "Writes a purfling-ledge routing program with no authority check.",
        (_UNDETECTED,),
    ),
)

CONTAIN_ROUTE_KEYS = frozenset(key for key, _, _, _ in _ROUTES)

#: Routes whose output or response showed a defect (owner ruling on #544); the rest are REVIEW_REQUIRED.
BLOCKED_KEYS = frozenset({
    "cam_post_v155", "drilling_gcode", "v1_machines_probe_corner", "retract_apply",
    "retract_lead_in", "v1_dxf_cam_gcode", "radius_dish_generate_gcode", "bridge_floyd_rose",
    "vcarve_production_gcode", "rosette_post_gcode", "geometry_export_gcode_ungoverned",
    "geometry_export_bundle", "geometry_export_bundle_multi", "rmos_toolpaths",
    "saw_batch_toolpaths_from_decision",
})


def build_contain_records(record_cls: Any, readiness_cls: Any) -> Dict[str, Any]:
    """Return ``{route_key: record}``: BLOCKED for witnessed defects, else REVIEW_REQUIRED."""
    return {
        key: record_cls(
            route=key,
            readiness=readiness_cls.BLOCKED if key in BLOCKED_KEYS else readiness_cls.REVIEW_REQUIRED,
            reason=f"{route}: {reason}",
            exit_condition=_EXIT,
            evidence=evidence,
        )
        for key, route, reason, evidence in _ROUTES
    }


def contain_refusal_detail(exc: Any) -> Dict[str, Any]:
    """409 body: no program, no toolpath, no attachment."""
    return {
        "ok": False,
        "error": "SAFETY_BLOCKED",
        "reason": "GCODE_ROUTE_NOT_GOVERNED",
        "order_id": CONTAIN_ORDER,
        "message": (
            "This route has no manufacturing authority and no readiness decision. "
            "Generation is refused before any toolpath or program is built."
        ),
        "readiness": exc.as_detail(),
    }


def _readiness_gate(route_key: str) -> None:
    """Refuse a contained route with 409 unless generator readiness permits it.

    The name is load-bearing: ``app/ci/manufacturing_output_ast.py`` recognises
    readiness authority only through ``_readiness_gate`` /
    ``require_generator_readiness``. Same shape as the pocket gate in
    ``generator_readiness_pocket.py``, with this order's refusal body.
    """
    from fastapi import HTTPException

    # Imported here: generator_readiness imports this module at load time.
    from .generator_readiness import GeneratorReadinessBlocked, require_generator_readiness

    try:
        require_generator_readiness(route_key)
    except GeneratorReadinessBlocked as exc:
        raise HTTPException(status_code=409, detail=contain_refusal_detail(exc))
