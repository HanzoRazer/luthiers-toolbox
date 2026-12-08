"""Generator readiness records for pocket-clearing G-code (POCKET-GCODE-CONTAINMENT-001).

Data only. ``generator_readiness.py`` merges these records into
``GENERATOR_READINESS`` through :func:`build_pocket_records`, which takes the
record and state classes as arguments so this module never imports that one.
The records live here because ``generator_readiness.py`` is at the 500-line limit.

Every record is ``BLOCKED``. Nothing here qualifies a route. A route reopens only
when the pocket repair lands and that route's own tests show correct depth, pass
count, feeds and pocket coverage, followed by a readiness decision on evidence.

Witness, on main ``551d10f2``: a 100 x 60 mm rectangle, 6 mm tool, stepover 0.4.

P-01  ``plan()`` clears 10.8 % of the pocket. The L.1 offset rings alone cover
      98.9 %; ``adaptive_spiralizer_utils.adaptive_respace`` emits about one point
      per input vertex, so a path of roughly 2 m becomes about 177 mm.
P-02  ``adaptive_core_l1.to_toolpath`` cuts at one depth. Asked for 6 mm at 2 mm
      per pass, ``/adaptive/gcode`` plunged once to Z-6 (20 mm asked: Z-20).
P-03  ``to_toolpath`` plunges at the XY feed; no route uses a plunge feed.
P-04  ``dxf-to-grbl`` passes ``z_final``/``feed``/``plunge``, which ``PlanIn``
      ignores: asked Z-6 at F500/F100, it cut Z-1.5 at F1200/F720. It reads
      ``"cmd"`` where the planner writes ``"code"``, so rapids are emitted as G1,
      and it reports ``risk_level`` GREEN unconditionally.
P-05  Island subtraction is not implemented (``CCEX-GAP-ISLAND-01``, warned in
      ``build_offset_stacks_robust``). Owner report 2026-12-07: pocketing can cut
      outside the pocket on U-shapes and through islands. Not witnessed here.

POCKET-R5a (2026-12-08), on main ``d1e974ae``, same rectangle and tool, measured
on the program text. Two polygon-offset routes missed by the first containment:

PO-01 ``/api/cam/polygon_offset.nc`` insets its first ring by stepover x diameter,
      not the tool radius, and never closes a ring: 141.6 mm2 cut outside and
      88.7 % of reachable cleared (stepover 0.4, linear). With the default arc
      links, 12 arcs end up to 93.2 mm off their circle: 9,183.7 mm2 outside if a
      controller runs them; GRBL rejects them.
PO-02 ``/api/cam/polygon_offset_n17.nc`` insets its first ring by ``stepover`` in mm
      with a 3 mm tool radius: 249.9 mm2 outside at the default 2.0, 696.7 mm2 at
      0.4 (linear); arc links 291.9 mm2 at the default.
"""

from __future__ import annotations

from typing import Any, Dict, Tuple

__all__ = [
    "POCKET_CONTAINMENT_ORDER",
    "POCKET_ROUTE_KEYS",
    "_readiness_gate",
    "build_pocket_records",
    "pocket_refusal_detail",
]

POCKET_CONTAINMENT_ORDER = "POCKET-GCODE-CONTAINMENT-001"

_WITNESS = "POCKET-GCODE-CONTAINMENT-001 witness, main 551d10f2, 100x60 mm, 6 mm tool"
_P01 = "P-01 plan() clears 10.8% of the pocket (adaptive_respace; rings alone 98.9%)"
_P02 = "P-02 one cutting depth; stepdown ignored (6 mm at 2 mm/pass -> one plunge to Z-6)"
_P03 = "P-03 plunge at the XY feed; no plunge feed"
_P04 = (
    "P-04 dxf-to-grbl: z_final/feed/plunge ignored by PlanIn (asked Z-6 F500/F100, "
    "cut Z-1.5 F1200/F720); 'cmd' read for 'code' so rapids become G1; GREEN hard-coded"
)
_P05 = (
    "P-05 island subtraction not implemented (CCEX-GAP-ISLAND-01); owner report "
    "2026-12-07: cuts outside the pocket on U-shapes and through islands"
)

_EXIT = (
    "The pocket repair is merged and this route's own tests show, on the reference "
    "pocket and on a U-shape and an island case: cut depth equal to the request; "
    "pass count ceil(depth / stepdown); plunges at the plunge feed and XY moves at "
    "the XY feed; at least 95% of the pocket cleared; no cut outside the boundary "
    "or inside an island. Then a readiness decision recorded on evidence."
)

_PO01 = (
    "PO-01 polygon_offset.nc: first ring inset by stepover x diameter, not the tool "
    "radius; rings not closed: 141.6 mm2 outside, 88.7% of reachable cleared "
    "(stepover 0.4, linear); arc links end up to 93.2 mm off their circle "
    "(9,183.7 mm2 outside if run)"
)
_PO02 = (
    "PO-02 polygon_offset_n17.nc: first ring inset by stepover in mm, not the tool "
    "radius: 249.9 mm2 outside at the default 2.0, 696.7 mm2 at 0.4 (linear)"
)
_PO_WITNESS = "POCKET-R5a witness, main d1e974ae, 100x60 mm, 6 mm tool, measured on the program text"
_PO_EXIT = (
    "Ross decides between repair and retirement (open item 3). A repair reopens the "
    "route only when its own program, read as text, cuts nothing outside the pocket "
    "and clears at least 99.9% of reachable; then a readiness decision on evidence."
)

#: (route key, route, reason, findings)
_ROUTES: Tuple[Tuple[str, str, str, Tuple[str, ...]], ...] = (
    (
        "rmos_mvp_dxf_to_grbl",
        "POST /api/rmos/wrap/mvp/dxf-to-grbl",
        "Cuts a fixed 1.5 mm whatever depth is asked, ignores both feeds, emits "
        "rapids as cutting moves, clears about a tenth of the pocket and reports "
        "GREEN regardless.",
        (_P01, _P02, _P03, _P04),
    ),
    (
        "adaptive_pocket_gcode",
        "POST /api/cam/pocket/adaptive/gcode",
        "Clears about a tenth of the pocket and plunges to full depth in one pass "
        "at the XY feed, while labelled governed.",
        (_P01, _P02, _P03),
    ),
    (
        "adaptive_pocket_batch_export",
        "POST /api/cam/pocket/adaptive/batch_export",
        "Packages the same plan() output as /adaptive/gcode in several post formats.",
        (_P01, _P02, _P03),
    ),
    (
        "vision_photo_to_gcode",
        "POST /api/vision/photo-to-gcode",
        "Turns plan() output into G-code; inherits its coverage and depth defects.",
        (_P01, _P02, _P03),
    ),
    (
        "pocketing_intent_gcode",
        "POST /api/cam/pocketing/intent-gcode",
        "Owner ruling 2026-12-07: blocked. Can cut outside the pocket on U-shapes "
        "and through islands; plunges at the XY feed.",
        (_P03, _P05),
    ),
    (
        "inlay_pocket_gcode",
        "POST /api/art-studio/inlay/export-gcode",
        "Owner ruling 2026-12-07: blocked. Uses the same L.1 pocket planner with no "
        "island subtraction; plunges at the XY feed.",
        (_P03, _P05),
    ),
    (
        "polygon_offset_nc",
        "POST /api/cam/polygon_offset.nc",
        "POCKET-R5a: cuts outside the pocket; its arc links are invalid. The "
        "Polygon Offset screen downloads from this route.",
        (_PO_WITNESS, _PO01),
    ),
    (
        "polygon_offset_n17_nc",
        "POST /api/cam/polygon_offset_n17.nc",
        "POCKET-R5a: cuts outside the pocket; the first ring is not inset by the "
        "tool radius.",
        (_PO_WITNESS, _PO02),
    ),
)

_EXITS = {"polygon_offset_nc": _PO_EXIT, "polygon_offset_n17_nc": _PO_EXIT}

POCKET_ROUTE_KEYS = frozenset(key for key, _, _, _ in _ROUTES)


def build_pocket_records(record_cls: Any, readiness_cls: Any) -> Dict[str, Any]:
    """Return ``{route_key: record}``, every record ``BLOCKED``."""
    return {
        key: record_cls(
            route=key,
            readiness=readiness_cls.BLOCKED,
            reason=f"{route}: {reason}",
            exit_condition=_EXITS.get(key, _EXIT),
            evidence=findings if key in _EXITS else (_WITNESS, *findings),
        )
        for key, route, reason, findings in _ROUTES
    }


def pocket_refusal_detail(exc: Any) -> Dict[str, Any]:
    """409 body: no program, no program hash, no attachment."""
    return {
        "ok": False,
        "error": "SAFETY_BLOCKED",
        "reason": "POCKET_GCODE_NOT_MANUFACTURING_QUALIFIED",
        "order_id": POCKET_CONTAINMENT_ORDER,
        "message": (
            "Pocket-clearing G-code is not manufacturing-qualified. Generation is "
            "refused before any toolpath or program is built."
        ),
        "readiness": exc.as_detail(),
    }


def _readiness_gate(route_key: str) -> None:
    """Refuse a pocket route with 409 unless generator readiness permits it.

    One call per handler keeps each handler's complexity unchanged. The name is
    load-bearing: ``app/ci/manufacturing_output_ast.py`` recognises readiness
    authority only through ``_readiness_gate`` / ``require_generator_readiness``.
    Not the 422 helper of the same name in ``routers/_project_gcode_common.py``.
    """
    from fastapi import HTTPException

    # Imported here: generator_readiness imports this module at load time.
    from .generator_readiness import GeneratorReadinessBlocked, require_generator_readiness

    try:
        require_generator_readiness(route_key)
    except GeneratorReadinessBlocked as exc:
        raise HTTPException(status_code=409, detail=pocket_refusal_detail(exc))
