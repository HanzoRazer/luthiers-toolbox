"""CAD review exports using the Toolbox's protected DXF compatibility layer."""
from pathlib import Path
import math
import sys
from xml.sax.saxutils import escape
from .geometry import WARNING,bounds,bulges,sample,simple,arc_info


def entities(design,mode,parts,selection,notched):
    if selection not in ("both","left","right"):
        raise ValueError("Unknown half selection")
    if design.profile.kind == "local_mold_review" and (mode not in ("assembled","cavity","separated") or notched):
        raise ValueError("OM source review supports only cavity and original mold halves")
    loops=[]
    circles=[]
    lines=[]
    arcs=[]
    if mode in ("body","cavity","frame"):
        if mode=="body":
            loops=[("SOURCE_REFERENCE",design.source_vertices)]
        elif mode=="cavity":
            v=design.source_vertices if design.clearance==0 else bulges(design.cavity)
            loops=[("CAVITY_REVIEW",v)]
        else:
            loops=[("SOURCE_REFERENCE",design.source_vertices),("CAVITY_REVIEW",bulges(design.cavity)),
                   ("FRAME_REVIEW",bulges(design.frame))]
    elif mode=="assembled":
        loops=[("MOLD_HALF_OUTLINE",v) for side,v in zip(("right","left"),design.halves)
               if selection in ("both",side)]
        if design.circles and selection!="both":
            raise ValueError("Source mold single-half export requires separated setup")
        circles=design.circles
        lines=design.guides
    elif mode in ("separated","cutter"):
        chosen=[p for p in parts if selection in ("both",p.side)]
        if not chosen:
            raise ValueError("No matching half")
        for p in chosen:
            loops.append(("CUTTER_CENTER_REVIEW" if mode=="cutter" else "MOLD_HALF_OUTLINE",p.vertices))
            circles.extend(dict(h,layer="CUTTER_CENTER_REGISTRATION_REVIEW") if mode=="cutter" else h
                           for h in p.registration)
            lines.extend(p.guides)
            if not notched and mode!="cutter":
                arcs.extend(p.pins)
    else:
        raise ValueError("Unknown export mode")
    return loops,circles,lines,arcs


def dxf_export(path,design,mode,parts=(),selection="both",notched=False):
    # Existing repo API is the canonical DXF document and polyline creator.
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"services"/"api"))
    from app.util.dxf_compat import create_document,add_polyline
    loops,circles,lines,arcs=entities(design,mode,parts,selection,notched)
    doc=create_document("R2000")
    msp=doc.modelspace()
    tail=1 if (design.profile.kind=="local_mold_review" or (design.profile.kind=="source_mold" and mode in ("assembled","separated","cutter"))) else -1
    def layer(name):
        if name not in doc.layers:
            doc.layers.new(name)
        return {"layer":name}
    def xy(x,y):
        return round(x,3),round(y*tail,3)
    for name,vertices in loops:
        layer(name)
        out=[]
        for x,y,k in vertices:
            point=(*xy(x,y),k*tail)
            if out and out[-1][:2]==point[:2]:
                if out[-1][2] or point[2]:
                    raise ValueError("DXF coordinate rounding collapses native arc")
                continue
            out.append(point)
        if out[-1][:2]==out[0][:2] and not out[-1][2]:
            out.pop()
        if not simple(sample(out)):
            raise ValueError("DXF rounding creates invalid contour")
        add_polyline(msp,[p[:2] for p in out],layer=name,closed=True,version="R2000")
        # Compatibility helper does not expose bulges; assign them to the
        # entity it created rather than creating a separate DXF implementation.
        if any(v[2] for v in out):
            msp[-1].set_points(out,format="xyb")
    for h in circles:
        msp.add_circle(xy(h["x"],h["y"]),round(h["r"],3),dxfattribs=layer(h["layer"]))
    for g in lines:
        msp.add_line(xy(*g["a"]),xy(*g["b"]),dxfattribs=layer(g["layer"]))
    for h in arcs:
        start,end=h["start"],h["end"]
        if tail<0:
            start,end=-end,-start
        msp.add_arc(xy(h["x"],h["y"]),round(h["r"],3),start,end,
                    dxfattribs=layer("JOINT_PIN_SEAM_GUIDE"))
    xmin,ymin,_,ymax=bounds([p for _,v in loops for p in v])
    y=(ymax+15 if tail==1 else ymin-15)
    for i,line in enumerate((WARNING,design.profile.label.encode("ascii","replace").decode(),
                             f"PROFILE {design.profile.qualified_id} | REF {design.profile.instrument.qualified}",
                             f"MM | TAIL {'+Y' if tail==1 else '-Y'} | OFFSET {design.clearance} MM",
                             "ALREADY COMPENSATED - DO NOT COMPENSATE AGAIN" if mode=="cutter" else "REFERENCE AND GUIDE LAYERS ARE NOT TOOLPATHS")):
        msp.add_text(line,dxfattribs={**layer("REVIEW_ONLY"),"height":5,
                                     "insert":(round(xmin,3),round(tail*y+8*i,3))})
    if design.profile.kind == "local_mold_review":
        from .om_source import OM_ATTRIBUTION, OM_SHA256
        for i,line in enumerate((OM_ATTRIBUTION, "SOURCE SHA256 "+OM_SHA256), start=5):
            msp.add_text(line,dxfattribs={**layer("REVIEW_ONLY"),"height":5,
                                         "insert":(round(xmin,3),round(tail*y+8*i,3))})
    doc.saveas(path)


def svg_export(path,design,mode,parts=(),selection="both",notched=False):
    loops,circles,lines,arcs=entities(design,mode,parts,selection,notched)
    xmin,ymin,xmax,ymax=bounds([p for _,v in loops for p in sample(v)])
    x,y=xmin-20,ymin-35
    w,h=xmax-xmin+40,ymax-ymin+85
    content=[f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}mm" height="{h}mm" viewBox="{x} {y} {w} {h}">',
             f'<title>{escape(design.profile.label)} - {WARNING}</title>',
             f'<desc>PROFILE {escape(design.profile.qualified_id)} | REF {escape(design.profile.instrument.qualified)}</desc>',
             f'<text x="{x+5}" y="{y+12}" font-size="7">{WARNING}</text>']
    if design.profile.kind == "local_mold_review":
        from .om_source import OM_ATTRIBUTION, OM_SHA256
        content.append(f'<metadata>{escape(OM_ATTRIBUTION)} | SOURCE SHA256 {OM_SHA256}</metadata>')
    for name,vertices in loops:
        d=f"M{vertices[0][0]} {vertices[0][1]}"
        for a,b in zip(vertices,vertices[1:]+vertices[:1]):
            arc=arc_info(a,b)
            if arc:
                _,_,r,_,sweep=arc
                d+=f" A{r} {r} 0 {int(abs(sweep)>math.pi)} {int(sweep>0)} {b[0]} {b[1]}"
            else:
                d+=f" L{b[0]} {b[1]}"
        d+=" Z"
        content.append(f'<path id="{name}-{len(content)}" d="{d}" fill="none" stroke="#264653" stroke-width=".7"/>')
    for c in circles:
        content.append(f'<circle cx="{c["x"]}" cy="{c["y"]}" r="{c["r"]}" fill="none" stroke="#247b79" stroke-width=".7"/>')
    for g in lines:
        a,b=g["a"],g["b"]
        content.append(f'<line x1="{a[0]}" y1="{a[1]}" x2="{b[0]}" y2="{b[1]}" stroke="#777" stroke-dasharray="3 2"/>')
    for c in arcs:
        start=1 if c["start"]==90 else -1
        content.append(f'<path d="M{c["x"]} {c["y"]+start*c["r"]} A{c["r"]} {c["r"]} 0 0 1 {c["x"]} {c["y"]-start*c["r"]}" fill="none" stroke="#bb7920"/>')
    content.append(f'<path d="M{x+5} {ymax+22} h100" stroke="black"/><text x="{x+5}" y="{ymax+33}" font-size="7">100 mm scale check</text></svg>')
    Path(path).write_text("\n".join(content),encoding="utf-8")
