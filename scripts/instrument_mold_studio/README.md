# Instrument Mold Studio

Standalone Python/Tk review tool, migrated from Dreadnought Mold Studio Site
source commit `5e5fddeb760065908a57b2821ddd54552eeed85f`. This is a **beta
migration**, not a production CAM route or verified replacement. Keep the Site
available until complete numerical and interactive parity is accepted.

From the repository root with Python 3.11+ and the API environment activated:

```sh
python -m scripts.instrument_mold_studio
python -m unittest scripts.instrument_mold_studio.test_studio -v
```

Requires Tk (standard Windows Python installer option), numpy and ezdxf (already
API dependencies). On headless Linux the geometry, export and motion tests run
without Tk display. No network, browser or machine connection is needed.

## Model taxonomy

One read-only instrument/model dropdown replaces the old separate Martin
header button. Four entries are available; add future models to the registry
with explicit geometry kind and provenance rather than renaming the Studio.

| Model | Geometry authority | Available operations |
|---|---|---|
| Dreadnought 305 | OCR dimensional study, illustrative cubic profile | Editable dimensions, clearance, frame, review halves |
| Gibson J-45 | User-designated source mold, existing native cavity and exterior | Locked source proportions, additional clearance, complete mold, separate halves, original hardware, fitted notches, cutter centers, offline simulation |
| D model | OCR dimensional study, not a Martin plan | Editable dimensions, clearance, frame, review halves |
| Martin main plan | 217-edge user-plan body outline | Locked plan proportions, clearance, frame, review halves; no inferred hardware |

The user-provided source DXF stays on the existing Site; this port includes the
same full-precision extracted vertices, bulges, circles and guide coordinates,
and both original source hashes, not the original raw drawing. The Martin source
has a misleading mm header; coordinates were normalized from inch magnitudes
using the Site's documented 25.4 factor and neck datum. The measured length is
513.344845 mm, not forced to the printed 513.8 mm. J-45 clearance is additional
to the existing mold cavity; its bare-body clearance remains unknown.

All internal geometry uses millimeters, +Y toward tail. Complete J-45 and
separated/compensated DXFs retain the native +Y convention; body/cavity/frame
and non-J-45 DXFs use -Y tail as in the Site. R2000 DXF output uses the repository
DXF compatibility layer, explicit mm, closed polylines, preserved bulges and
3-decimal XY export precision; the reference dataset is not rounded. Guide
layers are never toolpaths. SVG uses native arc commands and a 100 mm scale.
Individual separated files retain shared layout coordinates. The UI allows
review NC text only with a fresh simulation and explicit acknowledgement.

## Limitations and parity

The port is an offline review utility, not an authorization to machine:
no production readiness gate, RMOS integration, fixture collision model,
machine limits, material feed approval, tool length, stock removal simulation or
controller-specific post validation. G-code is generic precompensated review text
only. The repository's governed CAM pipeline must be used for manufacturing.
No existing API routes or canonical generators are changed.

The original Site's nine JavaScript test files passed before migration. New
headless Python tests cover the model registry, native geometry and holes,
fit, DXF units/closure/layers/audit, cutter refusal, simulation depth/tabs/rapids
and acknowledgement. Full JS↔Python feature parity is **not established**:
desktop GUI playback could not be visually tested in the headless environment;
browser persistent preferences, cross-model overlays and full prior
independent cutter audit have not been replicated. The source Site is retained.
Generated DXF coordinates conform to Toolbox's 0.001 mm precision rule,
not a byte-identical native reference download. Numeric model preferences are
session-local; only source data is persisted.
