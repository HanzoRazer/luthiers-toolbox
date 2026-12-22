"""Offline simulation only. No controller, machine I/O or production authorization."""
from __future__ import annotations
from dataclasses import dataclass
import math
import numpy as np
from .geometry import Part, area, bounds, check, sample, simple

TOL=.0005
DEFAULTS=dict(stock=18.,depth=18.2,step=2.,feed=600.,plunge=150.,safe_z=10.,
              rpm=16000.,tab_count=4.,tab_width=10.,tab_height=3.,margin=15.)


def round_offset(points,r):
    a=np.asarray(points,dtype=float)
    delta=np.roll(a,-1,axis=0)-a
    lengths=np.linalg.norm(delta,axis=1)
    if np.min(lengths)<1e-8:
        raise ValueError("Degenerate cutter target")
    winding=math.copysign(1,area(a))
    normals=np.column_stack((delta[:,1],-delta[:,0]))/lengths[:,None]*winding
    out=[]
    def push(p):
        p=tuple(p)
        if not out or math.dist(p,out[-1])>1e-8:
            out.append(p)
    for i,b in enumerate(a):
        u,v=normals[i-1],normals[i]
        dot=float(u@v)
        turn=math.atan2(u[0]*v[1]-u[1]*v[0],dot)
        if turn*winding>1e-9:
            n=max(1,math.ceil(abs(turn)/(2*math.acos(1-TOL/r))))
            start=math.atan2(u[1],u[0])
            for j in range(n+1):
                t=start+turn*j/n
                push(b+r*np.array([math.cos(t),math.sin(t)]))
        else:
            if 1+dot<1e-8:
                raise ValueError("Cutter offset collapses")
            push(b+r*(u+v)/(1+dot))
    if math.dist(out[0],out[-1])<1e-8:
        out.pop()
    if not simple(out) or area(out)*winding<=0:
        raise ValueError("Cutter offset self-intersects")
    return out


def verify_offset(target,center,r):
    """Segment-to-segment distance, including both endpoint directions."""
    a=np.asarray(target); b=np.roll(a,-1,axis=0); d=b-a
    dd=np.sum(d*d,axis=1)
    lo,hi=np.minimum(a,b),np.maximum(a,b)
    tol=.003
    cross=lambda v,w:v[...,0]*w[...,1]-v[...,1]*w[...,0]
    for p,q in zip(center,center[1:]+center[:1]):
        p,q=np.asarray(p),np.asarray(q)
        v=q-p
        vv=v@v
        if vv<1e-16:
            raise ValueError("Collapsed cutter segment")
        ix=np.all((hi>=np.minimum(p,q)-r-tol)&(lo<=np.maximum(p,q)+r+tol),axis=1)
        if not np.any(ix):
            raise ValueError("Cutter path lost contact")
        aa,bb,delta,den=a[ix],b[ix],d[ix],dd[ix]
        dist=[]
        for z in (p,q):
            t=np.clip(np.sum((z-aa)*delta,axis=1)/den,0,1)
            dist.append(np.linalg.norm(z-aa-t[:,None]*delta,axis=1))
        for z in (aa,bb):
            t=np.clip((z-p)@v/vv,0,1)
            dist.append(np.linalg.norm(z-p-t[:,None]*v,axis=1))
        if np.any((cross(v,aa-p)*cross(v,bb-p)<0)&(cross(delta,p-aa)*cross(delta,q-aa)<0)):
            raise ValueError("Cutter path crosses target")
        minimum=float(np.min(dist))
        if not r-tol<=minimum<=r+tol:
            raise ValueError("Cutter path violates geometric tolerance")


def compensate(parts,diameter,gap,notched):
    check(diameter,.5,12,"Cutter diameter")
    if not notched or len(parts)!=2 or any(len(p.pins)!=2 or len(p.registration)!=12 for p in parts):
        raise ValueError("Only the fitted source mold supports cutter review")
    if gap<diameter+.01:
        raise ValueError("Gap must exceed diameter by 0.01 mm")
    out=[]
    r=diameter/2
    for part in parts:
        if any(h["r"]-r<.05 for h in part.pins+part.registration):
            raise ValueError("Cutter must be at least 0.10 mm smaller than each feature")
        target=sample(part.vertices,TOL)
        center=round_offset(target,r)
        verify_offset(target,center,r)
        out.append(Part(part.side,part.dx,[(x,y,0.) for x,y in center],
                        [dict(c,r=c["r"]-r) for c in part.registration],[],[]))
    return out


@dataclass(frozen=True)
class Move:
    kind: str
    x: float
    y: float
    z: float
    feed: float
    phase: str


def tabs(part,diameter,count,width):
    poly=part.vertices
    _,ylo,_,yhi=bounds(poly)
    sign=1 if part.dx>0 else -1
    r=diameter/2
    span=width+diameter
    candidates={}
    for i,a in enumerate(poly):
        b=poly[(i+1)%len(poly)]
        L=math.dist(a[:2],b[:2])
        if L<span+2*(r+1):
            continue
        mid=((a[0]+b[0])/2,(a[1]+b[1])/2)
        x=(mid[0]-part.dx)*sign
        key=None
        if abs(a[1]-b[1])<.002 and abs(mid[1]-ylo)<.002:
            key="neck"
        elif abs(a[1]-b[1])<.002 and abs(mid[1]-yhi)<.002:
            key="tail"
        elif abs(a[0]-b[0])<.002 and abs(x-(50+r))<.002:
            key="neck_outer" if mid[1]<0 else "tail_outer" if mid[1]>511 else None
        elif x>185 and 190<mid[1]<265 and abs(a[1]-b[1])>30:
            key="bout"
        if key and (key not in candidates or L>candidates[key][0]):
            interp=lambda t:tuple(a[j]+(b[j]-a[j])*t for j in (0,1))
            candidates[key]=(L,i,interp((L-span)/(2*L)),interp((L+span)/(2*L)))
    keys=["neck","tail","bout","neck_outer","tail_outer"][:count]
    if any(k not in candidates for k in keys):
        raise ValueError("Tabs do not fit eligible exterior sections")
    return {candidates[k][1]:candidates[k][2:] for k in keys}


def simulate(parts,diameter,settings,selection="both",holes=True):
    p=settings
    for k,lo,hi in [("stock",1,100),("depth",.1,101),("step",.1,20),
                    ("feed",1,10000),("plunge",1,5000),("safe_z",1,100),("rpm",1,30000),
                    ("tab_count",2,5),("tab_width",2,25),("tab_height",.2,99),
                    ("margin",diameter+1,100)]:
        check(p[k],lo,hi,k)
    count=math.ceil(p["depth"]/p["step"]-1e-10)
    if (p["depth"]>p["stock"]+1 or p["step"]>p["depth"] or count>80 or
        p["tab_height"]>=p["stock"] or p["plunge"]>p["feed"] or
        int(p["tab_count"])!=p["tab_count"] or selection not in ("both","left","right")):
        raise ValueError("Invalid depth, feeds, tabs or selection")
    passes=[-round(min(i*p["step"],p["depth"]),4) for i in range(1,count+1)]
    tab_z=round(-p["stock"]+p["tab_height"],4)
    jobs=[(part,tabs(part,diameter,int(p["tab_count"]),p["tab_width"])) for part in parts
          if selection=="both" or part.side==selection]
    if not jobs:
        raise ValueError("No selected part")
    xmin,ymin,xmax,ymax=bounds([v for part in parts for v in part.vertices])
    margin=p["margin"]
    stock=(xmin-margin,ymin-margin,xmax+margin,ymax+margin)
    moves=[]
    safe=p["safe_z"]
    def move(kind,x,y,z,feed=0,phase=""):
        x,y,z=map(lambda a:round(float(a),4),(x,y,z))
        if not (math.isfinite(x+y+z) and -p["depth"]-.0001<=z<=safe+.0001):
            raise ValueError("Invalid motion coordinate")
        if not (stock[0]+diameter/2<=x<=stock[2]-diameter/2 and stock[1]+diameter/2<=y<=stock[3]-diameter/2):
            raise ValueError("Cutter outside review stock")
        if moves:
            last=moves[-1]
            if (x,y,z)==(last.x,last.y,last.z):
                return
            if kind=="rapid" and (x,y)!=(last.x,last.y) and min(z,last.z)<safe-.0001:
                raise ValueError("XY rapid below safe Z")
        moves.append(Move(kind,x,y,z,feed,phase))
        if len(moves)>220000:
            raise ValueError("Motion limit exceeded")
    def retract():
        if moves:
            move("rapid",moves[-1].x,moves[-1].y,safe,phase="Retract")
    def enter(point,z):
        retract()
        move("rapid",*point,safe,phase="Travel")
        move("feed",*point,z,p["plunge"],"Plunge")
    if holes:
        for part,_ in jobs:
            for c in part.registration:
                x,y,r=c["x"],c["y"],c["r"]
                rings=max(1,math.ceil(r/(diameter*.45)))
                for z in passes:
                    enter((x,y),z)
                    for k in range(1,rings+1):
                        rr=r*k/rings
                        steps=max(16,math.ceil(math.pi/math.acos(1-TOL/rr)))
                        move("feed",x+rr,y,z,p["feed"],"Registration radial")
                        for j in range(1,steps+1):
                            t=math.tau*j/steps
                            move("feed",x+rr*math.cos(t),y+rr*math.sin(t),z,p["feed"],"Registration circle")
                    retract()
    for part,locations in jobs:
        for z in passes:
            enter(part.vertices[0][:2],z)
            for i in range(len(part.vertices)):
                b=part.vertices[(i+1)%len(part.vertices)]
                if i in locations and z<tab_z:
                    a,end=locations[i]
                    move("feed",*a,z,p["feed"],"Profile")
                    move("feed",*a,tab_z,p["plunge"],"Tab lift")
                    move("feed",*end,tab_z,p["feed"],"Holding tab")
                    move("feed",*end,z,p["plunge"],"Tab descent")
                move("feed",*b[:2],z,p["feed"],"Profile")
            retract()
    return moves


def review_program(moves,settings,acknowledged=False,*,profile_id):
    """Non-production NC text for independent offline review; explicit acknowledgement."""
    from .identity import resolve_profile
    profile = resolve_profile(profile_id)
    if profile.kind != "source_mold":
        raise ValueError("No source mold CAM review for this profile")
    if not acknowledged or not moves or moves[0].kind!="rapid" or moves[-1].z!=round(settings["safe_z"],4):
        raise ValueError("Validated review plan and acknowledgement required")
    lines=["(INSTRUMENT MOLD STUDIO - REVIEW ONLY - NOT MACHINING AUTHORIZED)",
           f"(PROFILE {profile.qualified_id} | REF {profile.instrument.qualified})",
           "(G54 SOURCE X0 SEAM Y0 NECK Z0 STOCK TOP; +Y TAIL)",
           "(PRECOMPENSATED; VERIFY MACHINE, FIXTURE, STOCK, TOOL AND POST OFFLINE)",
           "G21 G90 G17 G94 G40 G49 G80 G54",f"G0 Z{settings['safe_z']:.4f}",
           f"M3 S{settings['rpm']:.0f}"]
    previous=None
    for m in moves:
        if previous is None:
            lines.append(f"G0 X{m.x:.4f} Y{m.y:.4f}")
        else:
            if m.kind=="rapid" and (m.x,m.y)!=(previous.x,previous.y) and min(m.z,previous.z)<settings["safe_z"]-.0001:
                raise ValueError("Unsafe XY rapid")
            code="G0" if m.kind=="rapid" else "G1"
            c=" ".join(f"{k.upper()}{getattr(m,k):.4f}" for k in ("x","y","z") if getattr(m,k)!=getattr(previous,k))
            if c:
                lines.append(f"{code} {c}"+(f" F{m.feed:.4f}" if code=="G1" else ""))
        previous=m
    return "\n".join(lines+["M5","M30",""])
