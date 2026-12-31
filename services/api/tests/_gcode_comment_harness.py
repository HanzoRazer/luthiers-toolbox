"""Default-input harnesses for WO-GCODE-COMMENT-2's T4 (byte identity).

Each h_<name>() calls a real G-code entry point with default or minimal valid
inputs and returns the program text. normalise() drops timestamp lines only.
Pinned hashes live in test_wo_gcode_comment_2.py (WO-GCODE-COMMENT-2). Lines no harness reaches on
e81c8683 (a gate refuses first, the route needs the run store, or the code is
dead) are listed in that file's docstring.
"""

from __future__ import annotations

import asyncio
import importlib
import re
from pathlib import Path
from types import SimpleNamespace


def _join(out) -> str:
    if isinstance(out, (list, tuple)):
        return "\n".join(str(x) for x in out)
    return str(out)


def _stream_body(resp) -> str:
    async def read():
        return b"".join([c if isinstance(c, bytes) else c.encode() async for c in resp.body_iterator])

    return asyncio.run(read()).decode("utf-8")


# --- timestamp normalisation ---------------------------------------------------
# A line is dropped when it contains any of these; nothing else is changed.
TIMESTAMP_PATTERNS = [
    re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}"),  # '%Y-%m-%d %H:%M[:%S]' strftime / isoformat()
    re.compile(r"DATE="),                                    # _metadata_comment DATE=<isoformat>Z
]


def normalise(text: str) -> str:
    return "\n".join(
        l for l in text.split("\n") if not any(p.search(l) for p in TIMESTAMP_PATTERNS)
    )


def h_cantilever_armrest():
    from app.calculators.cantilever_armrest_calc import ArmRestSpec, GcodeConfig, generate_gcode
    return generate_gcode(ArmRestSpec(), GcodeConfig(), n_span=5)


def h_fret_slots_cam():
    from app.calculators.fret_slots_cam import FretSlotToolpath, generate_gcode

    def tp(n, angle):
        return FretSlotToolpath(fret_number=n, position_mm=36.4 * n, width_mm=52.0,
                                bass_point=(36.4 * n, -26.0), treble_point=(36.4 * n, 26.0),
                                slot_depth_mm=3.0, slot_width_mm=0.6, feed_rate_mmpm=400.0,
                                plunge_rate_mmpm=100.0, angle_rad=angle)
    return (generate_gcode([tp(1, 0.0), tp(2, 0.05)], mode="fan") + "\n"
            + generate_gcode([tp(1, 0.0)], mode="standard"))


def h_fret_slots_export():
    from app.schemas.cam_fret_slots import FretSlotExportRequest
    from app.calculators.fret_slots_export import export_fret_slots
    return export_fret_slots(FretSlotExportRequest(
        scale_length_mm=648.0, fret_count=22, nut_width_mm=42.0, heel_width_mm=56.0,
        slot_depth_mm=2.0, slot_width_mm=0.6)).gcode


_RECT = [(0.0, 0.0), (100.0, 0.0), (100.0, 50.0), (0.0, 50.0)]


def h_om_purf_08_probe():
    from app.cam._om_purf_08_additions import generate_channel_depth_probe_gcode
    return generate_channel_depth_probe_gcode([(10.0, 50.0), (100.0, 50.0), (200.0, 50.0)], 2.0)


def h_binding_corner_miter():
    from app.calculators.binding_materials import BindingMaterial
    from app.cam.binding.binding_corner_miter import CornerMiterConfig, analyze_corner_miters
    cfg = CornerMiterConfig(material=list(BindingMaterial)[0])
    return analyze_corner_miters(_RECT + [(0.0, 0.0)], cfg).gcode


def h_binding_channel():
    from app.cam.binding.channel_toolpath import BindingChannel
    return BindingChannel(_RECT).generate_gcode()


def h_om_purf_03_second_pass():
    from app.cam.binding.om_purf_03_additions import generate_second_pass_gcode
    return generate_second_pass_gcode(_RECT)


def h_om_purf_03_neck():
    from app.cam.binding.om_purf_03_additions import generate_neck_purfling_path
    return generate_neck_purfling_path().gcode


def h_purfling_ledge():
    from app.calculators.binding_materials import BindingMaterial
    from app.cam.binding.purfling_ledge import PurflingConfig, PurflingLedge
    return PurflingLedge(_RECT, PurflingConfig(material=list(BindingMaterial)[0])).generate_gcode()


def _carving_parts():
    from app.cam.carving import GraduationMap, create_benedetto_17_config
    c = create_benedetto_17_config()
    return c, GraduationMap.create_parametric(c.graduation_map)


def h_surface_carving_roughing():
    from app.cam.carving import SurfaceCarvingGenerator
    c, g = _carving_parts()
    return SurfaceCarvingGenerator(c, g).generate_roughing().gcode_lines


def h_carving_pipeline_finishing():
    from app.cam.carving import CarvingPipeline
    c, g = _carving_parts()
    c.finishing.spring_passes = 1
    return CarvingPipeline(c, g).generate_finishing_only().get_gcode()


def _peck(canned: bool) -> str:
    from app.cam.drilling.peck_cycle import DrillConfig, DrillHole, PeckDrill
    holes = [DrillHole(x=0.0, y=0.0, label="string_1"), DrillHole(x=10.0, y=0.0, label="string_2")]
    return PeckDrill(holes, DrillConfig(use_canned_cycle=canned)).generate_gcode()


def h_peck_canned():
    return _peck(True)


def h_peck_expanded():
    return _peck(False)


def h_modal_cycles():
    from app.cam.modal_cycles import generate_drilling_gcode
    return generate_drilling_gcode("G81", [{"x": 0.0, "y": 0.0}, {"x": 10.0, "y": 0.0}],
                                   -5.0, 2.0, 100.0, 10.0)[0]


def h_pocket_program():
    from app.cam.pocket_program import build_program
    moves = [{"code": "G0", "z": 5.0}, {"code": "G0", "x": 10.0, "y": 10.0},
             {"code": "G1", "z": -1.0, "f": 300.0}, {"code": "G1", "x": 20.0, "y": 10.0, "f": 1200.0},
             {"code": "G0", "z": 5.0}]
    return build_program(moves, "GRBL", spindle_rpm=12000)


def h_post_processor():
    from app.cam.post_processor import PostProcessor
    pp = PostProcessor()
    return pp.program_header(program_name="Test Program (v2)") + pp.comment("Test (x)")


def h_post_processor_tool_change():
    from app.cam.post_processor import PostProcessor, ToolSpec
    pp = PostProcessor()
    return (pp.tool_change(tool=ToolSpec(tool_number=3, name="1/4in end mill"))
            + pp.tool_change(tool=ToolSpec(tool_number=4)))


def h_probe_patterns():
    from app.cam import probe_patterns as p
    out = [p.generate_corner_probe(), p.generate_boss_probe(), p.generate_surface_z_probe()]
    out += [p.generate_pocket_probe(origin_corner=c)
            for c in ("center", "lower_left", "lower_right", "upper_left", "upper_right")]
    return out


def h_profile_toolpath():
    from app.cam.profiling.profile_toolpath import ProfileToolpath
    return ProfileToolpath([(0.0, 0.0), (200.0, 0.0), (200.0, 120.0), (0.0, 120.0)]).generate_gcode()


def h_rosette_cnc_exporter():
    from app.cam.rosette.cnc.cnc_gcode_exporter import GCodePostConfig, MachineProfile, generate_gcode_from_toolpaths
    from app.cam.rosette.cnc.cnc_toolpath import ToolpathPlan, ToolpathSegment
    plan = ToolpathPlan(ring_id=1, segments=[ToolpathSegment(0.0, 0.0, -1.0, 10.0, 0.0, -1.0, 300.0)])
    return [generate_gcode_from_toolpaths(plan, GCodePostConfig(profile=MachineProfile.FANUC, program_number=1)),
            generate_gcode_from_toolpaths(plan, GCodePostConfig(profile=MachineProfile.GRBL))]


def h_bridge_export_dxf():
    from app.cam.routers.bridge_export_router import BridgeDxfRequest, export_bridge_dxf
    body = BridgeDxfRequest(geometry={
        "units": "mm", "scaleLength": 648.0, "stringSpread": 52.0, "compTreble": 2.0,
        "compBass": 3.5, "slotWidth": 3.0, "slotLength": 75.0, "angleDeg": 1.2,
        "endpoints": {"treble": {"x": 650.0, "y": -26.0}, "bass": {"x": 651.5, "y": 26.0}},
        "slotPolygon": [{"x": 648.0, "y": -30.0}, {"x": 652.0, "y": -30.0},
                        {"x": 653.0, "y": 30.0}, {"x": 649.0, "y": 30.0}]})
    return export_bridge_dxf(body).body.decode("utf-8")


def h_helical():
    from app.cam.routers.toolpath.helical_router import HelicalReq, helical_gcode
    return helical_gcode(HelicalReq(cx=0.0, cy=0.0, radius_mm=6.0, z_target_mm=-3.0,
                                    tool_diameter_mm=6.0))["gcode"]


def h_vcarve():
    from app.cam.vcarve import VCarveConfig, VCarveToolpath
    from app.cam.vcarve.toolpath import MLPath
    return VCarveToolpath([MLPath(points=[(0, 0), (10, 0), (10, 10)])], VCarveConfig()).generate_gcode()


def h_fhole():
    from app.cam.fhole import FHoleToolpathGenerator, create_benedetto_17_fhole_config
    return FHoleToolpathGenerator(create_benedetto_17_fhole_config()).generate().get_gcode()


def h_flying_v_pickup():
    from app.cam.flying_v import generate_pickup_cavity_toolpath, load_flying_v_spec
    return generate_pickup_cavity_toolpath(load_flying_v_spec(), pickup="both")


def h_flying_v_control_cavity():
    from app.cam.flying_v import generate_control_cavity_toolpath, load_flying_v_spec
    return generate_control_cavity_toolpath(load_flying_v_spec())


def h_flying_v_neck_pocket():
    from app.cam.flying_v import generate_neck_pocket_toolpath, load_flying_v_spec
    return generate_neck_pocket_toolpath(load_flying_v_spec())


def h_neck_orchestrator():
    from app.cam.neck import NeckPipeline, NeckPipelineConfig
    return NeckPipeline(NeckPipelineConfig()).generate().get_gcode()


def h_neck_profile_carving():
    from app.cam.neck import NeckPipelineConfig, ProfileCarvingGenerator
    r = ProfileCarvingGenerator(NeckPipelineConfig()).generate_roughing().gcode_lines
    f = ProfileCarvingGenerator(NeckPipelineConfig()).generate_finishing().gcode_lines
    return list(r) + list(f)


def h_neck_truss_fret():
    from app.cam.neck import FretSlotGenerator, NeckPipelineConfig, TrussRodChannelGenerator
    return (list(TrussRodChannelGenerator(NeckPipelineConfig()).generate().gcode_lines)
            + list(FretSlotGenerator(NeckPipelineConfig()).generate().gcode_lines))


def h_rmos_materials():
    from app.core.rmos_gcode_materials import emit_rosette_gcode_with_materials, emit_segment_with_params
    plan = {"segments": [{"type": "line", "x1": 0, "y1": 0, "x2": 10, "y2": 0, "material_index": 0}]}
    family = {"materials": [{"key": "m", "type": "wood", "species": "maple"}]}
    rosette = emit_rosette_gcode_with_materials(plan, family, {"feed_rate_mm_min": 500})
    seg = emit_segment_with_params({"type": "spline"}, {"cam_profile_id": "p1", "feed_rate_mm_min": 500})
    arc = emit_segment_with_params(
        {"type": "arc", "x1": 0.0, "y1": 10.0, "x2": 10.0, "y2": 0.0, "cx": 0.0, "cy": 0.0},
        {"feed_rate_mm_min": 500, "notes": "Material: maple (wood)"})
    return [rosette] + list(seg) + list(arc)


def h_cam_adapter():
    from app.rmos.operations.cam_adapter import CamRoughingAdapter
    intent = {"job": {"name": "job1"}, "tool": {"tool_id": "em6", "number": 1}, "params": {}}
    return CamRoughingAdapter().generate_gcode(intent, {})[0]


def h_saw_adapter():
    from app.rmos.operations.saw_adapter import SawToolAdapter
    intent = {"job": {"name": "job1"}, "tool": {"tool_id": "saw1"}, "params": {}}
    return SawToolAdapter().generate_gcode(intent, {})[0]


def _acoustic():
    from app.generators.acoustic_body_generator import AcousticBodyGenerator
    return AcousticBodyGenerator.from_style("dreadnought", spindle_rpm=12000)


def h_acoustic_perimeter():
    return _acoustic().generate_perimeter_gcode(total_depth_mm=10.0, stepdown_mm=4.0, cut_direction="climb")


def h_acoustic_soundhole():
    return _acoustic().generate_soundhole_gcode()


def h_acoustic_binding_channel():
    return _acoustic().generate_binding_channel_gcode(cut_direction="climb")


def h_j45_mould():
    from app.generators.acoustic_j45_mould import generate_mould_half_gcode
    return generate_mould_half_gcode(
        half="bass", stock_thickness_mm=19.05, tool_diameter_mm=6.35, spindle_rpm=12000,
        cut_direction="conventional", acceptance_tolerance_mm=0.25, peck_mm=5.0,
        feed_xy_mm_min=2500.0, plunge_mm_min=300.0, stepdown_mm=4.9, tab_width_mm=8.0)


def h_lespaul_perimeter():
    from app.generators.lespaul_gcode.generator import LesPaulGCodeGenerator
    sq = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0), (0.0, 0.0)]
    rd = SimpleNamespace(body_outline=SimpleNamespace(perimeter=40.0), translate_path=lambda _o: list(sq))
    return LesPaulGCodeGenerator(reader=rd, stock_thickness_in=1.75).generate_body_perimeter(
        tool_num=2, tab_count=6, tab_height_in=0.125)


def h_lespaul_pockets_drilling():
    from app.generators.lespaul_dxf_reader import ExtractedPath
    from app.generators.lespaul_gcode.generator import LesPaulGCodeGenerator
    sq = [(0.0, 0.0), (3.0, 0.0), (3.0, 2.0), (0.0, 2.0), (0.0, 0.0)]
    bounds = {"min_x": 0.0, "max_x": 3.0, "min_y": 0.0, "max_y": 2.0}
    rd = SimpleNamespace(
        paths={n: [ExtractedPath(n, sq, True, 10.0, 6.0, bounds)] for n in ("Neck Mortise", "Cover Recess")},
        origin_offset=(0.0, 0.0), translate_path=lambda p: list(p.points),
        body_outline=SimpleNamespace(perimeter=40.0), doc=None)
    g = LesPaulGCodeGenerator(reader=rd)
    g.generate_pocket("Neck Mortise", 1, 0.75, "OP20: Neck Pocket Rough")
    g.generate_cover_recess(tool_num=2, depth_in=0.125)
    return g.generate_drilling_operation([{"x": 1.0, "y": 2.0, "diameter": 0.25}], 3, 0.5,
                                         "OP63: Screw Pilot Holes (#8)")


def h_neck_headstock_full():
    from app.generators.neck_headstock_config import NeckDimensions
    from app.generators.neck_headstock_enums import HeadstockStyle
    from app.generators.neck_headstock_generator import NeckGCodeGenerator
    # GIBSON_OPEN: the default PADDLE style has no tuner positions (lines 233/237 need some)
    return NeckGCodeGenerator(NeckDimensions(), HeadstockStyle.GIBSON_OPEN).generate_full_program()


def h_floyd_rose():
    from app.instrument_geometry.bridge.floyd_rose_tremolo import floyd_rose_routing_gcode
    return floyd_rose_routing_gcode(647.7, 548.0, "standard")


def _stubbed_route(module_name: str, name: str, call):
    """Replace _readiness_gate / _get_project_or_404 / _parse_design_state_or_422, restore after."""
    mod = importlib.import_module(module_name)
    keys = ("_readiness_gate", "_get_project_or_404", "_parse_design_state_or_422")
    saved = {k: getattr(mod, k) for k in keys}
    try:
        mod._readiness_gate = lambda *_a, **_k: None
        mod._get_project_or_404 = lambda *_a, **_k: SimpleNamespace(name=name)
        mod._parse_design_state_or_422 = lambda *_a, **_k: {}
        return _stream_body(call(mod))
    finally:
        for k, v in saved.items():
            setattr(mod, k, v)


def h_flying_v_body_route():
    return _stubbed_route(
        "app.routers.cam.guitar.body_gcode_router", "proj",
        lambda m: m.generate_flying_v_body_gcode(
            project_id="p", operations="all", variant="original_1958", principal=None, db=None))


def h_geometry_metadata_comment():
    from app.routers.geometry.helpers import _metadata_comment
    return [_metadata_comment("mm", "GRBL"), _metadata_comment(None, None)]


def h_polygon_offset():
    from app.routers.polygon_offset_router import OffsetReq, generate_polygon_offset_nc_program
    return generate_polygon_offset_nc_program(OffsetReq(
        polygon=[(0.0, 0.0), (60.0, 0.0), (60.0, 40.0), (0.0, 40.0)], tool_dia=6.0, stepover=0.4))


def h_radius_dish():
    from app.routers.radius_dish_router import RadiusDishRequest, generate_radius_dish_gcode
    q = RadiusDishRequest(radius_ft=25.0)
    return generate_radius_dish_gcode(
        radius_mm=q.resolved_radius_mm(), dish_width_mm=q.dish_width_mm, dish_length_mm=q.dish_length_mm,
        ball_nose_dia_mm=q.ball_nose_dia_mm, stepover_mm=q.stepover_mm, feed_mm_min=q.feed_mm_min,
        plunge_mm_min=q.plunge_mm_min, safe_z_mm=q.safe_z_mm, finish_allowance_mm=q.finish_allowance_mm,
        roughing_stepover_mm=q.roughing_stepover_mm, spindle_rpm=q.spindle_rpm, units=q.units,
        include_roughing=q.include_roughing)


def h_retract_simple():
    from app.routers.retract.retract_gcode_router import _build_simple_retract_gcode
    return [_build_simple_retract_gcode(s, -10.0, 5.0, 500.0, 2.0, 2.0)
            for s in ("direct", "ramped", "helical")]


def h_saw_generator():
    from app.cam_core.gcode.gcode_models import SawGCodeRequest, SawToolpath
    from app.cam_core.gcode.saw_gcode_generator import generate_saw_gcode
    return generate_saw_gcode(SawGCodeRequest(
        op_type="slice", toolpaths=[SawToolpath(points=[(0, 0), (100, 0)])], total_depth_mm=3.0,
        doc_per_pass_mm=1.0, feed_ipm=60, plunge_ipm=20, program_comment="SAW OPERATION")).gcode


def h_saw_lab_export():
    from app.services.saw_lab_gcode_emit_service import export_execution_gcode
    store = {
        "exec": {"kind": "saw_batch_execution", "payload": {
            "batch_label": "batch1", "children": [{"artifact_id": "op1"}], "summary": {"ok_count": 1}}},
        "op1": {"kind": "saw_batch_op_toolpaths", "status": "OK", "payload": {
            "op_id": "op1", "toolpaths": {"moves": [
                {"code": "G0", "x": 0.0, "y": 0.0, "z": 5.0},
                {"code": "G1", "x": 10.0, "y": 0.0, "z": -1.0, "f": 300.0}]}}},
    }
    return export_execution_gcode(batch_execution_artifact_id="exec", read_artifact=store.__getitem__)["gcode"]



def h_saw_lab_no_toolpaths():
    """export_op_toolpaths_gcode on an op with no moves (the two-comment literal)."""
    from app.services.saw_lab_gcode_emit_service import export_op_toolpaths_gcode
    art = {"kind": "saw_batch_op_toolpaths", "status": "BLOCKED", "payload": {"op_id": "op-7", "toolpaths": {}}}
    return export_op_toolpaths_gcode(op_toolpaths_artifact_id="op-7", read_artifact=lambda _i: art)["gcode"]


HARNESSES = {name[2:]: fn for name, fn in list(globals().items()) if name.startswith("h_") and callable(fn)}
