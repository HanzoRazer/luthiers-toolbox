"""Headless migration checks; source Site remains active pending full parity."""
import math
from pathlib import Path
import tempfile
import unittest
import ezdxf

from .geometry import build, separate, bounds, arc_info
from .identity import PROFILES, resolve_profile, ProfileIdentityError
from .cam import DEFAULTS, compensate, simulate, review_program
from .export import dxf_export,svg_export


J45 = resolve_profile("j_45_brunel_2009_v5")
D28 = resolve_profile("martin_d28_1937_65260_arnold")
REFERENCE = J45.geometry_data


class MoldTests(unittest.TestCase):
    def test_model_registry_and_measurements(self):
        self.assertEqual(len(PROFILES),5)
        for profile in PROFILES:
            if profile.kind == "local_mold_review":
                continue  # separate fixture-backed test in test_om_source
            d=build(profile.profile_id,profile.defaults)
            self.assertEqual(len(d.halves),2)
            self.assertEqual(len(d.circles),26 if profile.kind=="source_mold" else 0)
        d=build(D28.profile_id,D28.defaults)
        self.assertEqual(len(d.body),217)
        self.assertAlmostEqual(bounds(d.body)[3],513.3448446983222,places=8)
        self.assertEqual(D28.geometry_data["mmPerUnit"],25.4)

    def test_j45_source_and_clearance(self):
        for clearance in (0,1,5,10):
            d=build(J45.profile_id,{"clearance":clearance,"margin":50})
            self.assertEqual(d.circles,REFERENCE["circles"])
            self.assertEqual(d.guides,REFERENCE["lines"])
            for i,h in enumerate(REFERENCE["halves"]):
                if clearance==0:
                    self.assertEqual(d.halves[i],[tuple(v) for v in h["points"]])
                outer=h["points"][len(h["cavity"]):]
                self.assertEqual(d.halves[i][-len(outer):],[tuple(v) for v in outer])
        self.assertEqual(sum(v[2]!=0 for h in REFERENCE["halves"] for v in h["points"]),28)

    def test_pin_centers_and_fitted_notches(self):
        d=build(J45.profile_id,J45.defaults)
        for gap in (1,30,300):
            for fit in (-.5,0,.5):
                parts=separate(d,gap,True,fit)
                for part in parts:
                    self.assertEqual(len(part.registration),12)
                    self.assertEqual(len(part.pins),2)
                    arcs=[]
                    for i,a in enumerate(part.vertices):
                        if abs(a[2])==1:
                            arcs.append(arc_info(a,part.vertices[(i+1)%len(part.vertices)]))
                    self.assertEqual(len(arcs),2)
                    for c in arcs:
                        self.assertAlmostEqual(c[0],part.dx,places=7)
                        self.assertAlmostEqual(c[2],(6.35+fit)/2,places=7)
                        self.assertTrue(any(abs(c[1]-p["y"])<1e-7 for p in part.pins))

    def test_dxf_roundtrip_and_selection(self):
        d=build(J45.profile_id,J45.defaults)
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"mold.dxf"
            dxf_export(p,d,"assembled")
            doc=ezdxf.readfile(p)
            self.assertEqual(doc.header["$INSUNITS"],4)
            self.assertTrue(any(f"PROFILE {J45.qualified_id} | REF {J45.instrument.qualified}" in t.dxf.text
                                for t in doc.modelspace().query("TEXT")))
            self.assertEqual(len(doc.modelspace().query("LWPOLYLINE")),2)
            self.assertEqual(len(doc.modelspace().query("CIRCLE")),26)
            self.assertEqual(len(doc.modelspace().query("LINE")),5)
            self.assertFalse(doc.audit().errors)
            for half in doc.modelspace().query("LWPOLYLINE"):
                self.assertTrue(half.closed)
            parts=separate(d,30,True,.25)
            dxf_export(p,d,"separated",parts,"left",True)
            doc=ezdxf.readfile(p)
            self.assertEqual(len(doc.modelspace().query("LWPOLYLINE")),1)
            self.assertEqual(len(doc.modelspace().query("CIRCLE")),12)
            self.assertEqual(len(doc.modelspace().query("ARC")),0)
            self.assertFalse(doc.audit().errors)
            svg=Path(tmp)/"review.svg"
            svg_export(svg,d,"assembled")
            self.assertIn("NOT FOR MACHINING",svg.read_text())
            self.assertIn(" A",svg.read_text())
            self.assertIn(f"PROFILE {J45.qualified_id} | REF {J45.instrument.qualified}",svg.read_text())

    def test_cam_review_and_refusals(self):
        d=build(J45.profile_id,J45.defaults)
        p=separate(d,30,True,0)
        with self.assertRaises(ValueError):
            compensate(p,6.35,30,True)
        with self.assertRaises(ValueError):
            compensate(p,3.175,1,True)
        c=compensate(p,3.175,30,True)
        settings=dict(DEFAULTS,depth=18.2,step=6)
        moves=simulate(c,3.175,settings,"left",True)
        self.assertEqual(moves[-1].z,settings["safe_z"])
        self.assertEqual(min(m.z for m in moves),-18.2)
        self.assertTrue(any(m.phase=="Holding tab" and m.z==-15 for m in moves))
        self.assertLess(next(i for i,m in enumerate(moves) if "Registration" in m.phase),
                        next(i for i,m in enumerate(moves) if m.phase=="Profile"))
        for a,b in zip(moves,moves[1:]):
            if b.kind=="rapid" and (a.x,a.y)!=(b.x,b.y):
                self.assertGreaterEqual(min(a.z,b.z),settings["safe_z"])
        with self.assertRaises(ValueError):
            review_program(moves,settings,False,profile_id=J45.profile_id)
        program=review_program(moves,settings,True,profile_id=J45.profile_id)
        self.assertIn("G40",program)
        self.assertIn(f"PROFILE {J45.qualified_id} | REF {J45.instrument.qualified}",program)
        for pid in ("j45", D28.profile_id, "dreadnought_study_305"):
            with self.assertRaises(ValueError):
                review_program(moves,settings,True,profile_id=pid)
        with self.assertRaises(ValueError):
            simulate(c,3.175,dict(settings,depth=100))
        with self.assertRaises(ValueError):
            separate(build(D28.profile_id,D28.defaults),30,True)
        with self.assertRaises(ValueError):
            build(D28.profile_id,dict(D28.defaults,clearance=math.nan))


if __name__=="__main__":
    unittest.main()
