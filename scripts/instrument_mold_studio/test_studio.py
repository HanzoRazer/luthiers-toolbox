"""Headless migration checks; source Site remains active pending full parity."""
import math
from pathlib import Path
import tempfile
import unittest
import ezdxf

from .geometry import MODELS, DATA, REFERENCE, build, separate, sample, area, bounds, arc_info
from .cam import DEFAULTS, compensate, simulate, review_program
from .export import dxf_export,svg_export


class MoldTests(unittest.TestCase):
    def test_model_registry_and_measurements(self):
        self.assertEqual([m.id for m in MODELS],["d305","j45","d","martin"])
        for model in MODELS:
            d=build(model,model.defaults)
            self.assertEqual(len(d.halves),2)
            self.assertEqual(len(d.circles),26 if model.id=="j45" else 0)
        d=build(MODELS[3],MODELS[3].defaults)
        self.assertEqual(len(d.body),217)
        self.assertAlmostEqual(bounds(d.body)[3],513.3448446983222,places=8)
        self.assertEqual(DATA["martin"]["mmPerUnit"],25.4)

    def test_j45_source_and_clearance(self):
        for clearance in (0,1,5,10):
            d=build(MODELS[1],{"clearance":clearance,"margin":50})
            self.assertEqual(d.circles,REFERENCE["circles"])
            self.assertEqual(d.guides,REFERENCE["lines"])
            for i,h in enumerate(REFERENCE["halves"]):
                if clearance==0:
                    self.assertEqual(d.halves[i],[tuple(v) for v in h["points"]])
                outer=h["points"][len(h["cavity"]):]
                self.assertEqual(d.halves[i][-len(outer):],[tuple(v) for v in outer])
        self.assertEqual(sum(v[2]!=0 for h in REFERENCE["halves"] for v in h["points"]),28)

    def test_pin_centers_and_fitted_notches(self):
        d=build(MODELS[1],MODELS[1].defaults)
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
        d=build(MODELS[1],MODELS[1].defaults)
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"mold.dxf"
            dxf_export(p,d,"assembled")
            doc=ezdxf.readfile(p)
            self.assertEqual(doc.header["$INSUNITS"],4)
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

    def test_cam_review_and_refusals(self):
        d=build(MODELS[1],MODELS[1].defaults)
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
            review_program(moves,settings,False)
        self.assertIn("G40",review_program(moves,settings,True))
        with self.assertRaises(ValueError):
            simulate(c,3.175,dict(settings,depth=100))
        with self.assertRaises(ValueError):
            separate(build(MODELS[3],MODELS[3].defaults),30,True)
        with self.assertRaises(ValueError):
            build(MODELS[3],dict(MODELS[3].defaults,clearance=math.nan))


if __name__=="__main__":
    unittest.main()
