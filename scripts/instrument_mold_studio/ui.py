"""Local Python/Tk desktop review workspace; no web or controller dependency."""
import tkinter as tk
from tkinter import ttk,filedialog,messagebox
from pathlib import Path
from .identity import PROFILES
from .geometry import WARNING,build,separate,bounds,sample,station_width
from .cam import DEFAULTS,compensate,simulate,review_program
from .export import entities,dxf_export,svg_export


class Studio:
    def __init__(self,root):
        self.root=root
        root.title("Instrument Mold Studio — Luthier's Toolbox")
        root.geometry("1250x850")
        root.minsize(950,700)
        self.values={p.profile_id:dict(p.defaults) for p in PROFILES}
        self.sources={}
        self.profile=next((p for p in PROFILES if p.kind == 'source_mold'), PROFILES[0])
        self.design=None
        self.parts=[]
        self.moves=[]
        self.playing=False
        self.play_index=0
        self.profile_var=tk.StringVar(value=self.profile.label)
        self.mode=tk.StringVar(value="assembled")
        self.selection=tk.StringVar(value="both")
        self.notched=tk.BooleanVar(value=False)
        self.fit=tk.StringVar(value="0")
        self.gap=tk.StringVar(value="30")
        self.diameter=tk.StringVar(value="3.175")
        self.holes=tk.BooleanVar(value=True)
        self.ack=tk.BooleanVar(value=False)
        self.status=tk.StringVar(value=WARNING)
        self.source=tk.StringVar()
        self.cam_vars={k:tk.StringVar(value=str(v)) for k,v in DEFAULTS.items()}
        header=ttk.Frame(root,padding=12);header.pack(fill="x")
        ttk.Label(header,text="Instrument Mold Studio",font=("TkDefaultFont",20,"bold")).pack(side="left")
        ttk.Label(header,text="Instrument / mold profile").pack(side="left",padx=(28,8))
        chooser=ttk.Combobox(header,textvariable=self.profile_var,values=[p.label for p in PROFILES],
                             state="readonly",width=56)
        chooser.pack(side="left")
        chooser.bind("<<ComboboxSelected>>",self.change_profile)
        ttk.Label(root,textvariable=self.source,wraplength=1100,padding=(12,0,12,8)).pack(fill="x")
        body=ttk.Panedwindow(root,orient="horizontal");body.pack(fill="both",expand=True,padx=12,pady=6)
        controls=ttk.Frame(body,padding=8);body.add(controls,weight=1)
        tabs=ttk.Notebook(controls);tabs.pack(fill="both",expand=True)
        self.design_tab=ttk.Frame(tabs,padding=8);tabs.add(self.design_tab,text="Mold design")
        self.setup_tab=ttk.Frame(tabs,padding=8);tabs.add(self.setup_tab,text="Setup")
        self.cam_tab=ttk.Frame(tabs,padding=8);tabs.add(self.cam_tab,text="CAM review")
        self.fields=ttk.Frame(self.design_tab);self.fields.pack(fill="x")
        ttk.Button(self.design_tab,text="Reset selected profile",command=self.reset).pack(fill="x",pady=8)
        self.metrics=tk.StringVar()
        ttk.Label(self.design_tab,textvariable=self.metrics,wraplength=330,justify="left").pack(fill="x",pady=6)
        self.entry(self.setup_tab,"Separation gap (mm)",self.gap)
        self.notch_control=ttk.Checkbutton(self.setup_tab,text="Integrated source pin notches",variable=self.notched)
        self.notch_control.pack(anchor="w")
        self.entry(self.setup_tab,"Diametral pin fit (mm)",self.fit)
        self.entry(self.setup_tab,"Cutter diameter (mm)",self.diameter)
        ttk.Label(self.setup_tab,text="Source-mold profiles only: notches, pins and cutter paths. Other profiles have no inferred hardware.",
                  wraplength=320).pack(pady=8)
        for k,v in self.cam_vars.items():
            self.entry(self.cam_tab,k.replace("_"," ").capitalize(),v)
        ttk.Checkbutton(self.cam_tab,text="Registration pockets",variable=self.holes).pack(anchor="w")
        self.sim_button=ttk.Button(self.cam_tab,text="Generate review simulation",command=self.simulation);self.sim_button.pack(fill="x",pady=4)
        ttk.Checkbutton(self.cam_tab,text="I acknowledge offline review only",variable=self.ack).pack(anchor="w")
        self.nc_button=ttk.Button(self.cam_tab,text="Save review NC text",command=self.save_nc);self.nc_button.pack(fill="x")
        preview=ttk.Frame(body);body.add(preview,weight=4)
        bar=ttk.Frame(preview);bar.pack(fill="x",pady=4)
        ttk.Label(bar,text="View / export").pack(side="left")
        self.view=ttk.Combobox(bar,textvariable=self.mode,state="readonly",width=15,
                              values=("assembled","body","cavity","frame","separated","cutter"))
        self.view.pack(side="left",padx=5)
        self.view.bind("<<ComboboxSelected>>",lambda _:self.refresh())
        selector=ttk.Combobox(bar,textvariable=self.selection,state="readonly",width=8,values=("both","left","right"))
        selector.pack(side="left")
        selector.bind("<<ComboboxSelected>>",lambda _:self.refresh())
        ttk.Button(bar,text="Update preview",command=self.refresh).pack(side="left",padx=5)
        ttk.Button(bar,text="DXF",command=lambda:self.save("dxf")).pack(side="right")
        ttk.Button(bar,text="SVG",command=lambda:self.save("svg")).pack(side="right",padx=5)
        self.canvas=tk.Canvas(preview,background="#15272d",highlightthickness=0)
        self.canvas.pack(fill="both",expand=True)
        self.canvas.bind("<Configure>",lambda _:self.draw())
        player=ttk.Frame(preview);player.pack(fill="x")
        ttk.Button(player,text="Play / pause",command=self.toggle_play).pack(side="left")
        ttk.Button(player,text="Restart",command=lambda:self.seek(0)).pack(side="left")
        ttk.Button(player,text="Step",command=lambda:self.seek(self.play_index+1)).pack(side="left")
        self.progress=ttk.Scale(player,from_=0,to=1,command=lambda v:self.seek(int(float(v)),False))
        self.progress.pack(side="left",fill="x",expand=True,padx=5)
        self.readout=tk.StringVar(value="No simulation")
        ttk.Label(player,textvariable=self.readout).pack(side="right")
        ttk.Label(root,textvariable=self.status,padding=10,wraplength=1100).pack(fill="x")
        self.load_fields();self.refresh()

    def entry(self,frame,label,var):
        row=ttk.Frame(frame);row.pack(fill="x",pady=2)
        ttk.Label(row,text=label).pack(side="left")
        ttk.Entry(row,textvariable=var,width=10).pack(side="right")

    def load_fields(self):
        for w in self.fields.winfo_children():w.destroy()
        self.input={}
        labels={"L":"Body length","U":"Upper bout width","W":"Waist width","B":"Lower bout width",
                "u":"Upper station","w":"Waist station","b":"Lower station","neck":"Neck flat",
                "shoulder":"Shoulder fullness","clearance":"Additional clearance (mm)" if self.profile.kind=="source_mold" else "Clearance (mm)",
                "margin":"Frame margin (mm)"}
        keys=list(labels) if self.profile.kind=="parametric" else ["clearance","margin"]
        if self.profile.kind=="source_mold":keys=["clearance"]
        if self.profile.kind=="local_mold_review":
            keys=[]
            ttk.Button(self.fields,text="Load original OM mold DXF",command=self.choose_source).pack(fill="x",pady=4)
            ttk.Label(self.fields,text=Path(self.sources[self.profile.profile_id]).name if self.profile.profile_id in self.sources else "No source drawing loaded",wraplength=300).pack(anchor="w")
        for k in keys:
            self.input[k]=tk.StringVar(value=str(self.values[self.profile.profile_id][k]))
            self.entry(self.fields,labels[k],self.input[k])
        description={"parametric":"Illustrative dimensions; not an authoritative outline.",
                     "source_body":"Plan body perimeter, not original mold hardware. Source scale corrected 25.4×; no forced scaling.",
                     "source_mold":"Source mold cavity, original exterior and hardware; original body clearance unknown.",
                     "local_mold_review":"Local source mold (1 drawing unit = 1 mm); fixed cavity and original halves. No inferred holes, cutter paths or machining authorization."}
        self.source.set(f"{self.profile.instrument.qualified} | {self.profile.instrument.category} | {self.profile.source} | {description[self.profile.kind]} | {WARNING}")
        has_source_mold=self.profile.kind=="source_mold"
        self.notch_control.configure(state="normal" if has_source_mold else "disabled")
        self.sim_button.configure(state="normal" if has_source_mold else "disabled")
        self.nc_button.configure(state="normal" if has_source_mold else "disabled")
        self.view.configure(values=("assembled","body","cavity","frame","separated","cutter") if has_source_mold else ("assembled","body","cavity","frame","separated"))
        if self.profile.kind=="local_mold_review":
            self.view.configure(values=("assembled","cavity","separated"))

    def choose_source(self):
        if self.profile.kind!="local_mold_review":return
        path=filedialog.askopenfilename(title="Select OMmod_mould.dxf",filetypes=[("DXF drawing","*.dxf")])
        if not path:return
        self.sources[self.profile.profile_id]=path
        self.load_fields();self.refresh()

    def change_profile(self,_=None):
        self.values[self.profile.profile_id].update({k:v.get() for k,v in self.input.items()})
        self.profile=next(p for p in PROFILES if p.label==self.profile_var.get())
        self.mode.set("assembled");self.selection.set("both");self.notched.set(False);self.fit.set("0")
        self.load_fields();self.refresh()

    def reset(self):
        self.values[self.profile.profile_id]=dict(self.profile.defaults)
        self.notched.set(False);self.fit.set("0");self.gap.set("30");self.diameter.set("3.175")
        self.load_fields();self.refresh()

    def refresh(self):
        self.playing=False
        self.moves=[];self.ack.set(False);self.readout.set("No simulation")
        self.design=None;self.parts=[]
        try:
            values=dict(self.values[self.profile.profile_id],**{k:float(v.get()) for k,v in self.input.items()})
            design=build(self.profile.profile_id,values,source_path=self.sources.get(self.profile.profile_id))
            mode=self.mode.get()
            if mode in ("separated","cutter"):
                self.parts=separate(design,float(self.gap.get()),self.notched.get(),float(self.fit.get()))
                if mode=="cutter":
                    self.parts=compensate(self.parts,float(self.diameter.get()),float(self.gap.get()),self.notched.get())
            entities(design,mode,self.parts,self.selection.get(),self.notched.get())
            self.design=design
            a,b,c,d=bounds(design.body)
            e,f,g,h=bounds(design.cavity)
            summary=f"Reference: {c-a:.3f} × {d-b:.3f} mm\nCavity: {g-e:.3f} × {h-f:.3f} mm\nSource features: {len(design.circles)} circles, {len(design.guides)} guides"
            if self.profile.kind=="local_mold_review":
                summary=f"Source mold cavity: {g-e:.3f} × {h-f:.3f} mm\nOriginal half outlines: 2 × 2301 vertices\nNo hardware interpreted; seam mismatch retained. Review only."
            if self.profile.kind=="source_mold":
                for item in self.profile.landmarks:
                    width=station_width(design.cavity,item["y"]) if design.clearance else item["width"]
                    summary+=f"\n{item['name']} @ {item['y']:.2f}: {item['width']:.2f} → {width:.2f} mm"
            self.metrics.set(summary)
            self.status.set("Geometry checks passed | "+WARNING)
        except (ValueError,ArithmeticError) as exc:
            self.status.set(f"Refused: {exc}");self.metrics.set("")
        self.draw()

    def draw(self):
        self.canvas.delete("all")
        if not self.design:return
        loops,circles,lines,arcs=entities(self.design,self.mode.get(),self.parts,self.selection.get(),self.notched.get())
        sampled=[sample(v) for _,v in loops]
        xmin,ymin,xmax,ymax=bounds([p for loop in sampled for p in loop]+self.design.body)
        W,H=max(1,self.canvas.winfo_width()),max(1,self.canvas.winfo_height())
        s=max(.001,min((W-50)/(xmax-xmin),(H-50)/(ymax-ymin)))
        def xy(x,y):return W/2+(x-(xmin+xmax)/2)*s,H/2+(y-(ymin+ymax)/2)*s
        self.transform=xy
        def line(points,**kw):self.canvas.create_line(*[c for p in points for c in xy(*p)],**kw)
        for x in range(int(xmin//50)*50,int(xmax)+50,50):line([(x,ymin),(x,ymax)],fill="#30454b")
        for y in range(int(ymin//50)*50,int(ymax)+50,50):line([(xmin,y),(xmax,y)],fill="#30454b")
        for loop in sampled:line(loop+loop[:1],fill="#e7ddd0",width=2)
        if self.mode.get() in ("assembled","frame","cavity"):
            line(self.design.body+self.design.body[:1],fill="#67d5d4",dash=(5,3),width=2)
        for c in circles:
            a,b=xy(c["x"]-c["r"],c["y"]-c["r"]);d,e=xy(c["x"]+c["r"],c["y"]+c["r"])
            self.canvas.create_oval(a,b,d,e,outline="#e6bb75",width=2)
        for g in lines:line([g["a"],g["b"]],fill="#91a6ae",dash=(4,3))
        for c in arcs:
            a,b=xy(c["x"]-c["r"],c["y"]-c["r"]);d,e=xy(c["x"]+c["r"],c["y"]+c["r"])
            self.canvas.create_arc(a,b,d,e,start=-c["end"],extent=180,style="arc",outline="#e6bb75",width=2)
        if self.moves:self.seek(self.play_index,False)

    def save(self,suffix):
        self.refresh()
        if not self.design:return
        path=filedialog.asksaveasfilename(defaultextension="."+suffix,
                                         initialfile=f"{self.profile.artifact_stem}_{self.mode.get()}_REVIEW_ONLY.{suffix}")
        if not path:return
        try:
            (dxf_export if suffix=="dxf" else svg_export)(path,self.design,self.mode.get(),self.parts,
                                                           self.selection.get(),self.notched.get())
        except (ValueError,OSError) as exc:messagebox.showerror("Export refused",str(exc))

    def simulation(self):
        self.mode.set("cutter");self.notched.set(True);self.refresh()
        if not self.design or self.profile.kind!="source_mold":return
        try:
            self.settings={k:float(v.get()) for k,v in self.cam_vars.items()}
            self.moves=simulate(self.parts,float(self.diameter.get()),self.settings,self.selection.get(),self.holes.get())
            self.sim_signature=self.signature()
            self.progress.configure(to=len(self.moves)-1)
            self.seek(0)
            self.status.set(f"{len(self.moves):,} motion blocks | {WARNING}")
        except (ValueError,ArithmeticError) as exc:
            self.moves=[];self.status.set(f"Simulation refused: {exc}")

    def signature(self):
        return (self.profile.profile_id,self.mode.get(),self.selection.get(),self.notched.get(),self.fit.get(),self.gap.get(),
                self.diameter.get(),self.holes.get(),tuple(v.get() for v in self.input.values()),
                tuple(v.get() for v in self.cam_vars.values()))

    def seek(self,index,update=True):
        if not self.moves:return
        self.play_index=max(0,min(index,len(self.moves)-1))
        m=self.moves[self.play_index]
        self.canvas.delete("motion")
        x,y=self.transform(m.x,m.y)
        self.canvas.create_oval(x-5,y-5,x+5,y+5,fill="#eac479",tags="motion")
        if update:self.progress.set(self.play_index)
        self.readout.set(f"{m.phase}: X {m.x:.2f} Y {m.y:.2f} Z {m.z:.2f}")

    def toggle_play(self):
        if not self.moves:return
        self.playing=not self.playing
        if self.playing:self.tick()

    def tick(self):
        if not self.playing or not self.moves:return
        self.seek(self.play_index+50)
        if self.play_index==len(self.moves)-1:self.playing=False
        else:self.root.after(50,self.tick)

    def save_nc(self):
        if not self.moves or self.signature()!=self.sim_signature:
            messagebox.showerror("Refused","Generate a fresh simulation for the current inputs.");return
        try:program=review_program(self.moves,self.settings,self.ack.get(),profile_id=self.profile.profile_id)
        except ValueError as exc:messagebox.showerror("Refused",str(exc));return
        path=filedialog.asksaveasfilename(initialfile=f"{self.profile.artifact_stem}_REVIEW_ONLY.nc",defaultextension=".nc")
        if path:Path(path).write_text(program,encoding="ascii")


def main():
    root=tk.Tk()
    Studio(root)
    root.mainloop()
