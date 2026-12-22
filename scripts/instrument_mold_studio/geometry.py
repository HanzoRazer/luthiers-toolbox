"""Review-only mold geometry. All internal coordinates are mm, +Y toward tail."""
from __future__ import annotations

from dataclasses import dataclass
import math
import numpy as np

from .identity import MoldProfile, resolve_profile

WARNING = "DESIGN REVIEW ONLY - NOT FOR MACHINING"
Point = tuple[float, float]
Vertex = tuple[float, float, float]


def check(value, low, high, label):
    if not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f"{label} must be {low}–{high}.")
    return value


def bounds(points):
    a = np.asarray(points)[:, :2]
    return *a.min(axis=0), *a.max(axis=0)


def area(points):
    a = np.asarray(points)[:, :2]
    b = np.roll(a, -1, axis=0)
    return float(np.sum(a[:, 0]*b[:, 1]-a[:, 1]*b[:, 0])/2)


def simple(points):
    """Reject degenerate, touching or crossing nonadjacent segments."""
    a = np.asarray(points, dtype=float)[:, :2]
    b = np.roll(a, -1, axis=0)
    if len(a) < 3 or not np.isfinite(a).all() or np.any(np.linalg.norm(b-a, axis=1)<1e-8):
        return False
    lo, hi = np.minimum(a, b), np.maximum(a, b)
    for i in range(len(a)-2):
        idx = np.arange(i+2, len(a)-(i == 0))
        idx = idx[np.all((hi[idx]>=lo[i]) & (lo[idx]<=hi[i]), axis=1)]
        if not len(idx):
            continue
        c, d = a[idx], b[idx]
        u, v = b[i]-a[i], d-c
        cross = lambda x, y: x[..., 0]*y[..., 1]-x[..., 1]*y[..., 0]
        if np.any((cross(u,c-a[i])*cross(u,d-a[i])<=0) &
                  (cross(v,a[i]-c)*cross(v,b[i]-c)<=0)):
            return False
    return abs(area(a)) > 1e-8


def bulges(points):
    return [tuple(p) if len(p)==3 else (*p, 0.) for p in points]


def arc_info(a, b):
    x,y,k = a
    if not k:
        return None
    dx,dy = b[0]-x,b[1]-y
    chord = math.hypot(dx,dy)
    if chord < 1e-8:
        raise ValueError("Degenerate arc")
    d = chord*(1-k*k)/(4*k)
    cx,cy = (x+b[0])/2-d*dy/chord,(y+b[1])/2+d*dx/chord
    return cx,cy,chord*(1+k*k)/(4*abs(k)), math.atan2(y-cy,x-cx),4*math.atan(k)


def sample(vertices, tol=.002):
    result = []
    for i,a in enumerate(vertices):
        result.append(tuple(a[:2]))
        arc = arc_info(a, vertices[(i+1)%len(vertices)])
        if arc:
            cx,cy,r,start,sweep = arc
            n = max(1,math.ceil(abs(sweep)/(2*math.acos(max(-1,1-tol/r)))))
            ts = [j/n for j in range(1,n)]
            ts += [(j*math.pi/2-start)/sweep for j in range(-4,5)
                   if 1e-8 < (j*math.pi/2-start)/sweep < 1-1e-8]
            prev = 0.
            for t in sorted(ts):
                if t-prev < 1e-8:
                    continue
                angle = start+t*sweep
                result.append((cx+r*math.cos(angle),cy+r*math.sin(angle)))
                prev = t
    return result


def offset(points, distance):
    """Mitered outward offset; same construction as original Studio."""
    if not simple(points):
        raise ValueError("Invalid source contour")
    if not distance:
        return list(points)
    a = np.asarray(points)
    delta = np.roll(a,-1,axis=0)-a
    normals = np.column_stack((delta[:,1],-delta[:,0]))/np.linalg.norm(delta,axis=1)[:,None]
    normals *= math.copysign(1, area(points))
    prev = np.roll(normals,1,axis=0)
    den = 1+np.sum(prev*normals,axis=1)
    if np.any(den<.1):
        raise ValueError("Offset corner is too sharp")
    out = [tuple(p) for p in a+distance*(prev+normals)/den[:,None]]
    if not simple(out):
        raise ValueError("Offset intersects itself")
    return out


def outline(p):
    L,U,W,B,u,w,b,neck,s = (float(p[k]) for k in ("L","U","W","B","u","w","b","neck","shoulder"))
    check(L,250,800,"Length")
    check(s,.05,.95,"Shoulder fullness")
    if not 20<=neck<W<min(U,B) or not U<=B<=650:
        raise ValueError("Invalid neck, waist or bout widths")
    if not (u>=40 and w-u>=25 and b-w>=25 and L-b>=40):
        raise ValueError("Invalid longitudinal stations")
    a,t=(neck/2,0),(0,L)
    upper,waist,lower=(U/2,u),(W/2,w),(B/2,b)
    segs=[
        (a,(a[0]+(upper[0]-a[0])*s,0),(upper[0],u*.57),upper),
        (upper,(upper[0],u+(w-u)*.4),(waist[0],w-(w-u)*.4),waist),
        (waist,(waist[0],w+(b-w)*.4),(lower[0],b-(b-w)*.38),lower),
        (lower,(lower[0],b+(L-b)*.68),(lower[0]*.62,L),t)]
    half=[a]
    for q in segs:
        for j in range(1,101):
            x=j/100
            half.append(tuple(sum(c[i]*k for c,k in zip(q,((1-x)**3,3*(1-x)**2*x,3*(1-x)*x*x,x**3)))
                              for i in (0,1)))
    return half+[(-x,y) for x,y in reversed(half[:-1])]


def clip_chain(poly, sign):
    """Keep the cavity traversal on a half with exactly two seam crossings."""
    clipped=[]
    def add(p):
        q=(0. if abs(p[0])<1e-7 else p[0], p[1])
        if not clipped or math.dist(clipped[-1],q)>1e-7:
            clipped.append(q)
    for i,a in enumerate(poly):
        b=poly[(i+1)%len(poly)]
        ina,inb=a[0]*sign>=-1e-7,b[0]*sign>=-1e-7
        if ina:
            add(a)
        if ina!=inb:
            t=-a[0]/(b[0]-a[0])
            if -1e-7<=t<=1+1e-7:
                add((0,a[1]+t*(b[1]-a[1])))
    if math.dist(clipped[0],clipped[-1])<1e-7:
        clipped.pop()
    axis=[i for i,p in enumerate(clipped) if p[0]==0]
    if len(axis)!=2:
        raise ValueError("Expected two centerline crossings")
    start=next((i for i in axis if clipped[(i+1)%len(clipped)][0]!=0),None)
    if start is None:
        raise ValueError("Invalid split")
    chain=clipped[start:]+clipped[:start]
    if chain[-1][0]!=0 or len(chain)<3:
        raise ValueError("Incomplete split")
    return chain


def edge_distance(center, poly):
    a=np.asarray(poly)[:,:2]
    d=np.roll(a,-1,axis=0)-a
    v=np.asarray(center)-a
    t=np.clip(np.sum(v*d,axis=1)/np.sum(d*d,axis=1),0,1)
    return float(np.linalg.norm(v-t[:,None]*d,axis=1).min())


def inside(center, poly):
    x,y=center
    a=np.asarray(poly)[:,:2]
    b=np.roll(a,-1,axis=0)
    mask=(a[:,1]>y)!=(b[:,1]>y)
    a,b=a[mask],b[mask]
    return bool(np.count_nonzero(x<(b[:,0]-a[:,0])*(y-a[:,1])/(b[:,1]-a[:,1])+a[:,0])%2)


def native_cavity(profile: MoldProfile):
    return [tuple(v) for h in profile.geometry_data["halves"] for v in h["cavity"][:-1]]


@dataclass
class Design:
    profile: MoldProfile
    clearance: float
    body: list
    cavity: list
    halves: list
    frame: list
    circles: list
    guides: list
    source_vertices: list
    pin_web: float = math.inf


def build(profile_id, p, *, source_path=None):
    profile = resolve_profile(profile_id)
    clearance=check(float(p["clearance"]),0,10,"Clearance")
    margin=check(float(p["margin"]),15,150,"Margin")
    kind=profile.kind
    if kind=="local_mold_review":
        from .om_source import read_om_mold
        if clearance != 0:
            raise ValueError("OM source review uses the original fixed clearance; no offset authorized")
        halves, cavity = read_om_mold(source_path)
        xmin, ymin, xmax, ymax = bounds([v for half in halves for v in half])
        frame = [(xmin, ymin), (xmax, ymin), (xmax, ymax), (xmin, ymax)]
        # The source cavity is a mold interface, not an asserted finished body.
        return Design(profile,0.,cavity,cavity,halves,frame,[],[],bulges(cavity))
    if kind=="source_mold":
        original=native_cavity(profile)
        body=sample(original)
    elif kind=="source_body":
        body=[tuple(v) for v in profile.geometry_data["points"]]
        original=bulges(body)
    else:
        body=outline(p)
        original=bulges(body)
    cavity=offset(body,clearance)
    xmin,ymin,xmax,ymax=bounds(cavity)
    x=max(-xmin,xmax)+margin
    y0,y1=ymin-margin,ymax+margin
    frame=[(-x,y0),(x,y0),(x,y1),(-x,y1)]
    halves=[]
    circles=[]
    guides=[]
    pin_web=math.inf
    for i,sign in enumerate((1,-1)):
        chain=clip_chain(cavity,sign)
        if kind=="source_mold":
            h=profile.geometry_data["halves"][i]
            outer=bulges(h["points"][len(h["cavity"]):])
            candidate=bulges(chain)+outer
            if not simple(sample(candidate)):
                raise ValueError("Source half intersects itself")
            halves.append(bulges(h["points"]) if clearance==0 else candidate)
        else:
            if chain[0][1]>chain[-1][1]:
                chain.reverse()
            half=bulges(chain+[(0,y1),(sign*x,y1),(sign*x,y0),(0,y0)])
            if not simple(sample(half)):
                raise ValueError("Invalid mold half")
            halves.append(half)
    if kind=="source_mold":
        circles=[dict(h) for h in profile.geometry_data["circles"]]
        guides=[dict(g) for g in profile.geometry_data["lines"]]
        sampled=[sample(h) for h in halves]
        for h in circles:
            center=(h["x"],h["y"])
            web=edge_distance(center,cavity)-h["r"]
            if inside(center,cavity) or web<=.003:
                raise ValueError("Cavity intersects source hole")
            if h["layer"].startswith("REG"):
                loop=sampled[0 if h["x"]>0 else 1]
                if not inside(center,loop) or edge_distance(center,loop)-h["r"]<=.003:
                    raise ValueError("Registration hole outside mold")
            else:
                if abs(h["x"])>1e-7:
                    raise ValueError("Pin not on seam")
                pin_web=min(pin_web,web)
                for half in sampled:
                    # Distance to non-seam edges; seam itself intentionally intersects pin.
                    for a,b in zip(half,half[1:]+half[:1]):
                        if abs(a[0])<1e-7 and abs(b[0])<1e-7:
                            continue
                        dx,dy=b[0]-a[0],b[1]-a[1]
                        t=max(0,min(1,((center[0]-a[0])*dx+(center[1]-a[1])*dy)/(dx*dx+dy*dy)))
                        pin_web=min(pin_web,math.dist(center,(a[0]+t*dx,a[1]+t*dy))-h["r"])
                if pin_web<=.003:
                    raise ValueError("Pin intersects exterior")
    return Design(profile,clearance,body,cavity,halves,frame,circles,guides,original,pin_web)


@dataclass
class Part:
    side: str
    dx: float
    vertices: list
    registration: list
    pins: list
    guides: list


def notch(poly,pins,sign):
    out=[]
    found=set()
    for i,a in enumerate(poly):
        b=poly[(i+1)%len(poly)]
        out.append(a)
        if abs(a[0])>1e-7 or abs(b[0])>1e-7 or a[2]:
            continue
        direction=1 if b[1]>a[1] else -1
        lo,hi=sorted((a[1],b[1]))
        for pin in sorted(pins,key=lambda h:direction*h["y"]):
            y,r=pin["y"],pin["r"]
            if lo+1e-7<y-r and y+r<hi-1e-7:
                if y in found:
                    raise ValueError("Ambiguous pin notch")
                found.add(y)
                out.extend([(0,y-direction*r,sign*direction),(0,y+direction*r,0)])
    if len(found)!=len(pins) or not simple(sample(out)):
        raise ValueError("Invalid pin notch geometry")
    return out


def separate(design,gap=30,notched=False,fit=0):
    check(gap,1,300,"Separation gap")
    check(fit,-.5,.5,"Diametral fit")
    if (notched or fit) and design.profile.kind!="source_mold":
        raise ValueError("No source pins for this mold profile")
    if fit and not notched:
        raise ValueError("Enable notches before applying fit")
    if design.pin_web-fit/2<=.003:
        raise ValueError("Fitted pin intersects mold edge")
    out=[]
    for i,sign in enumerate((1,-1)):
        dx=sign*gap/2
        pins=[dict(h,r=h["r"]+fit/2) for h in design.circles if h["layer"].startswith("JOINT")]
        regs=[dict(h,x=h["x"]+dx) for h in design.circles if h["layer"].startswith("REG") and h["x"]*sign>0]
        v=notch(design.halves[i],pins,sign) if notched else design.halves[i]
        for h in pins:
            if any(math.dist((h["x"]+dx,h["y"]),(r["x"],r["y"]))<=h["r"]+r["r"]+.003 for r in regs):
                raise ValueError("Pin intersects registration hole")
        pin_guides=[dict(h,x=h["x"]+dx,start=270 if sign>0 else 90,end=90 if sign>0 else 270)
                    for h in pins]
        guides=[dict(g,a=[g["a"][0]+dx,g["a"][1]],b=[g["b"][0]+dx,g["b"][1]])
                for g in design.guides if g["layer"]=="CENTERLINE_JOINT" or (g["a"][0]+g["b"][0])*sign>0]
        out.append(Part("right" if sign>0 else "left",dx,[(x+dx,y,k) for x,y,k in v],regs,pin_guides,guides))
    return out


def station_width(poly, y):
    xs=[]
    for a,b in zip(poly,poly[1:]+poly[:1]):
        if min(a[1],b[1])<=y<=max(a[1],b[1]):
            if a[1]==b[1]:
                xs.extend((a[0],b[0]))
            else:
                xs.append(a[0]+(b[0]-a[0])*(y-a[1])/(b[1]-a[1]))
    if not xs:
        raise ValueError("Station outside contour")
    return max(xs)-min(xs)
