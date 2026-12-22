"""Read the identified Grellier OM mold revision from the user's local DXF.

No third-party drawing/coordinates are stored in the repository. This is a
fixed source-review binding, not a geometry generator or CAM approval.
"""
from __future__ import annotations

import hashlib
import io
from pathlib import Path

import ezdxf
import numpy as np

OM_SOURCE = "OMmod_mould.dxf"
OM_SHA256 = "c890505c1fdb59c36ec1c28f6636acdfddc9f48d00a46d1f5afe63cd8da103c4"
OM_HANDLES = ("137", "139")  # right and left, same drawing layout pair
CAVITY_START = 1211
CAVITY_END = 2217  # inclusive
OM_ATTRIBUTION = "C. Grellier, 2007, grellier.fr (CC BY-NC-SA per source spec); modified DXF; review only"


def read_om_mold(path):
    """Return native source halves and their reference cavity in mm.

    The two seam endpoints set the local frame: X is lateral, Y increases
    neck to tail. The R12 file is unitless; 1 drawing unit = 1 mm is the
    reviewed interpretation (plan 492 x 381 mm). No scaling or healing.
    """
    from .geometry import simple

    if not path:
        raise ValueError("Load the original OMmod_mould.dxf to view this profile")
    try:
        raw = Path(path).read_bytes()
    except OSError as exc:
        raise ValueError("Cannot read local OM mold DXF") from exc
    if hashlib.sha256(raw).hexdigest() != OM_SHA256:
        raise ValueError("OM DXF hash does not match the reviewed source revision")
    try:
        doc = ezdxf.read(io.StringIO(raw.decode("ascii"), newline=None))
        if doc.dxfversion != "AC1009" or doc.units != 0 or len(doc.modelspace()) != 215:
            raise ValueError("Unexpected OM DXF structure")
        halves = []
        for handle in OM_HANDLES:
            e = doc.entitydb[handle]
            if (e.dxftype() != "POLYLINE" or not e.is_2d_polyline or not e.is_closed
                    or e.dxf.layer != "DEFPOINTS" or len(e.vertices) != 2301):
                raise ValueError(f"Unexpected source half {handle}")
            if any(v.dxf.bulge or v.dxf.location.z for v in e.vertices):
                raise ValueError("Unexpected nonplanar or curved source segment")
            points = np.array([tuple(v.dxf.location)[:2] for v in e.vertices])
            neck = points[CAVITY_START]
            tail = points[CAVITY_END]
            length = np.linalg.norm(tail-neck)
            if not np.isclose(length, 491.957431072862, atol=1e-8, rtol=0):
                raise ValueError("Unexpected OM cavity length")
            axis = (tail-neck)/length
            normal = np.array([axis[1], -axis[0]])
            # Translation and orthogonal rotation only; retain every vertex.
            local = np.column_stack(((points-neck)@normal, (points-neck)@axis))
            if not simple(local):
                raise ValueError("Invalid closed OM source half")
            halves.append(local)
        right, left = halves
        if not np.allclose(right, left*np.array([-1,1]), atol=1e-8, rtol=0):
            raise ValueError("OM source halves do not agree under reflection")
        if right[CAVITY_START:CAVITY_END+1,0].min() < -1e-8:
            raise ValueError("Unexpected right-half cavity orientation")
        # Assemble both actual source chains; use each common endpoint once.
        cavity = np.concatenate((right[CAVITY_START:CAVITY_END],
                                 left[CAVITY_END:CAVITY_START:-1]))
        if not simple(cavity) or not np.isclose(np.ptp(cavity[:,0]),380.67665642,atol=1e-8,rtol=0):
            raise ValueError("Invalid OM source cavity")
        return ([[(float(x),float(y),0.) for x,y in half] for half in halves],
                [(float(x),float(y)) for x,y in cavity])
    except (ezdxf.DXFError, KeyError, TypeError, UnicodeError) as exc:
        raise ValueError("Invalid reviewed OM source drawing") from exc
