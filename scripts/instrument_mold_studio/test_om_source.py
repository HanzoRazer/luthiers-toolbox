"""OM source tests; supplied plan is not redistributed in the repository."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import ezdxf
import numpy as np

from .cam import review_program
from .export import dxf_export, svg_export, entities
from .geometry import build, bounds, separate
from .identity import resolve_profile
from .om_source import OM_SHA256, OM_HANDLES

PROFILE = resolve_profile("om_000_grellier_2007_modified_mold")
SOURCE_PATH = os.environ.get("LTB_OM_MOULD_DXF")


class OmSourceTests(unittest.TestCase):
    def test_profile_is_registered_but_source_required(self):
        self.assertEqual(PROFILE.instrument.instrument_model_id, "om_000")
        self.assertEqual(PROFILE.instrument.display_name, "Martin OM-28")
        self.assertEqual(PROFILE.kind, "local_mold_review")
        self.assertEqual(PROFILE.geometry_data, {})
        with self.assertRaisesRegex(ValueError, "Load the original"):
            build(PROFILE.profile_id, PROFILE.defaults)
        with self.assertRaisesRegex(ValueError, "fixed clearance"):
            build(PROFILE.profile_id, dict(PROFILE.defaults, clearance=1))
        with self.assertRaisesRegex(ValueError, "No source mold CAM review"):
            review_program([], {}, True, profile_id=PROFILE.profile_id)

    def test_wrong_source_refused(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "OMmod_mould.dxf"
            path.write_text("wrong drawing")
            with self.assertRaisesRegex(ValueError, "hash does not match"):
                build(PROFILE.profile_id, PROFILE.defaults, source_path=path)
            with self.assertRaisesRegex(ValueError, "Cannot read"):
                build(PROFILE.profile_id, PROFILE.defaults, source_path=path.with_suffix(".missing"))

    @unittest.skipUnless(SOURCE_PATH, "Set LTB_OM_MOULD_DXF to the original local source DXF")
    def test_exact_local_source_geometry_and_export(self):
        d = build(PROFILE.profile_id, PROFILE.defaults, source_path=SOURCE_PATH)
        self.assertEqual([len(h) for h in d.halves], [2301,2301])
        self.assertEqual(len(d.cavity), 2012)
        a,b,c,e = bounds(d.cavity)
        self.assertAlmostEqual(c-a, 380.6766564207338, places=7)
        self.assertAlmostEqual(e-b, 491.957431072862, places=7)
        self.assertFalse(d.circles)
        self.assertFalse(d.guides)

        doc = ezdxf.readfile(SOURCE_PATH)
        for handle, half in zip(OM_HANDLES, d.halves):
            raw = np.array([tuple(v.dxf.location)[:2] for v in doc.entitydb[handle].vertices])
            new = np.array(half)[:,:2]
            # Every original edge length, including closure, survives the rigid transform.
            np.testing.assert_allclose(np.linalg.norm(np.roll(raw,-1,axis=0)-raw,axis=1),
                                       np.linalg.norm(np.roll(new,-1,axis=0)-new,axis=1),
                                       rtol=0,atol=1e-9)
        np.testing.assert_allclose(np.array(d.halves[0]),np.array(d.halves[1])*[-1,1,1],rtol=0,atol=1e-8)
        with self.assertRaises(ValueError):
            separate(d,30,True)
        with self.assertRaises(ValueError):
            entities(d,"cutter",[],"both",False)
        with self.assertRaises(ValueError):
            entities(d,"body",[],"both",False)
        parts = separate(d,30)
        for i,part in enumerate(parts):
            self.assertEqual(len(part.vertices),2301)
            self.assertAlmostEqual(part.dx,15 if i==0 else -15)
            self.assertFalse(part.pins)
        with TemporaryDirectory() as temp:
            dx = Path(temp) / "mold.dxf"
            svg = Path(temp) / "mold.svg"
            for mode,count,selected in (("assembled",2,"both"),("cavity",1,"both"),
                                        ("separated",2,"both"),("separated",1,"left")):
                dxf_export(dx,d,mode,parts,selected)
                read = ezdxf.readfile(dx)
                self.assertEqual(read.header["$INSUNITS"],4)
                loops = read.modelspace().query("LWPOLYLINE")
                self.assertEqual(len(loops),count)
                self.assertTrue(all(p.closed for p in loops))
                self.assertFalse(read.audit().errors)
                self.assertFalse(read.modelspace().query("CIRCLE"))
                self.assertTrue(any(OM_SHA256 in e.dxf.text for e in read.modelspace().query("TEXT")))
                svg_export(svg,d,mode,parts,selected)
                self.assertIn(PROFILE.qualified_id,svg.read_text())
                self.assertIn(OM_SHA256,svg.read_text())


if __name__ == "__main__":
    unittest.main()
