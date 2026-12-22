# Instrument Mold Studio

Standalone Python/Tk review tool, migrated from Dreadnought Mold Studio Site
source commit `5e5fddeb760065908a57b2821ddd54552eeed85f`. This is a **beta
migration**, not a production CAM route or verified replacement. Keep the Site
available until complete numerical and interactive parity is accepted.

From the repository root with Python 3.11+ and the API environment activated:

```sh
python -m scripts.instrument_mold_studio
python -m unittest scripts.instrument_mold_studio.test_studio scripts.instrument_mold_studio.test_identity scripts.instrument_mold_studio.test_om_source -v
```

Requires Tk (standard Windows Python installer option), numpy and ezdxf (already
API dependencies). On headless Linux the geometry, export and motion tests run
without Tk display. No network, browser or machine connection is needed.

## Instrument identity and mold-profile taxonomy

One read-only instrument / mold-profile dropdown replaces the old separate
Martin header button. Names and classifications are resolved from existing
Toolbox authorities, not a parallel instrument registry:

| Existing repository reference | Local Studio profile ID | Geometry and capability |
|---|---|---|
| `instrument_model_registry:dreadnought` | `dreadnought_study_305` | Generic 305 mm upper-bout dimensional study; adjustable outline and review halves |
| `instrument_model_registry:j_45` | `j_45_brunel_2009_v5` | Gibson J-45 source mold; native geometry, pins, fit, cutter centers and offline CAM review |
| `instrument_model_registry:dreadnought` | `dreadnought_study_d_profile` | Generic D-profile dimensional study; adjustable outline and review halves |
| `body_catalog:martin_d28` | `martin_d28_1937_65260_arnold` | 1937 Martin D-28, serial #65260; 217-edge plan outline, no inferred hardware |
| `instrument_model_registry:om_000` | `om_000_grellier_2007_modified_mold` | Martin OM-28 style Grellier source mold, local DXF review only |

All five profiles are classified as `acoustic_guitar`. The body catalog's
`acoustic` category is explicitly mapped to that classification; its
`martin_d28` key is **not** a runtime InstrumentModelId. The two generic
dreadnought studies share the repository's existing generic STUB identity
and do not fill in that record's missing authoritative geometry. The existing
J-45 finished-perimeter spec matches all 30 embedded cavity vertices and
bulges (inch-to-mm); the mold hardware came from the designated mold DXF.
The measured D-28 spec and catalog confirm the specimen, source hash prefix
and year; the embedded body vertices are still the extracted Site data.

`mold_profiles.json` stores local profiles and their explicit references,
not instrument records. Profile IDs are scoped under
`instrument_mold_studio:<profile_id>`; registry keys and profile IDs are
not interchangeable. The former Site-local shorthand `d305`, `j45`, `d`
and `martin` is not accepted as a Python identity or alias. Profile labels
are built from the repository display name and a local profile description.
Settings and simulation signatures are keyed by local profile ID; default
export filenames and DXF/SVG/review NC metadata identify the scope and ref.

At startup the Studio reads the checked-out existing instrument-model
registry, body catalog, InstrumentModelId values, GEN-5-A comparison-only
alias census and relevant source specs. It refuses missing authority,
unknown or ambiguous references, duplicate IDs/labels, collisions with
registry/variant/catalog/alias identities, and inconsistent source bindings.
The census aliases are reserved spellings only, never an alias resolver.

For another instrument, first identify its existing repository namespace
and exact key. If no appropriate record exists, use the repository's
governance process before adding a profile; do not create a Studio-local
instrument identity. Register the profile with an instrument-scoped local
ID, explicit source binding and geometry capability; add tests for that
binding and review its geometry before enabling new operations. Unsupported
bindings fail closed. A catalog entry becoming a registered model requires
an explicit reviewed migration, not an automatic alias or promotion.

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

## OM source review (local drawing required)

The attached folder named "Gibson OM _Project" is the misnamed Grellier 2007
Martin OM-28-style asset folder already identified in `specs/martin_om28.json`.
Its canonical identity is `om_000` (`acoustic_guitar`), present in the runtime
enum, model registry and body catalog. Never register Gibson OM or a new
Martin OM identity. The profile is a mold revision, not a second instrument.

| Archive file | Evidence role |
|---|---|
| OMmod_mould.dxf | Selected outside mold source; R12 unitless, 215 DEFPOINTS polylines, four 2301-vertex closed mold halves |
| OM MDF mod.dxf | Alternate MDF tooling layout, 83 DEFPOINTS polylines; modified features, not interchangeable with the selected source |
| OM_acoustic_guitar (2).dxf | Full mm construction drawing, not an isolated mold contour |
| OM_acoustic_guitar_en (1).pdf | Grellier 2007 plan, 03/2008 version, 492 x 381 mm body dimensions |
| OM_Graduation_* and OM_CNC_Checklists_with_Blanks.* | Supporting graduation/checklist documents; not perimeter authority |

Select **Martin OM-28 — Grellier 2007 modified mold (local DXF review)**.
Extract the original archive locally and use **Load original OM mold DXF**.
The loader requires the exact reviewed source SHA-256 (see `om_source.py`),
then validates handles 137 and 139 as the two opposed 2301-vertex closed
polylines; cavity chain indices 1211–2217 inclusive. Other nested contours,
lettering, diamonds and alternate block shapes are not inferred as holes,
hardware or cut paths. The two native half profiles are reoriented into a
common +Y-tail, X-lateral frame with the neck cavity endpoint as datum, using
translation and orthogonal rotation only. All original half edge lengths
are preserved; the halves match under reflection to within 1e-8 mm.
The assembled closed cavity has 2012 points, length 491.957431 mm and width
380.676656 mm. The unitless source is interpreted 1 drawing unit = 1 mm based
on the plan dimensions. No arbitrary scale factor is applied. The original
source's very small off-seam excursions (about 0.003442 mm per half) are kept
rather than snapped/healed; seam fit remains an inspection item.

The registry's nominal 495 x 384 mm model dimensions, the catalog's
499.6 x 397.6 mm extraction, the construction plan's 492 x 381 mm and the
mold contour dimensions are distinct evidence, not interchangeable.
No authority or plan dimensions have been overwritten. The cavity is not
claimed to be the finished body perimeter. The primary mold drawing also
contains open nested profiles measuring about 485.958 and 480.358 mm along
the longitudinal axis; they are not used as cavity authority.

The OM entry supports assembled, cavity and separated-half DXF/SVG review
exports, fixed original cavity clearance and adjustable separation gap.
Clearance adjustment, cutter compensation, hardware, pin fit and review NC
are explicitly unavailable until those geometries and source clearance are
determined. The original source is not copied into the repository: the
existing specification identifies the source plan as CC BY-NC-SA. Authorship,
file hash and review-only warning travel with the review export. This change
does not establish commercial permission or manufacturing approval. Source
is session-local; reopening the Studio requires loading the DXF again.

For the asset-backed test, set the environment variable
`LTB_OM_MOULD_DXF` to the original local DXF path before running the unittest
command. Without this private input, the exact-source test explicitly skips;
the missing/wrong-source and identity tests still run.

## Limitations and parity

The port is an offline review utility, not an authorization to machine:
no production readiness gate, RMOS integration, fixture collision model,
machine limits, material feed approval, tool length, stock removal simulation or
controller-specific post validation. G-code is generic precompensated review text
only. The repository's governed CAM pipeline must be used for manufacturing.
No existing API routes or canonical generators are changed.

The original Site's nine JavaScript test files passed before migration. New
headless Python tests cover namespace and exact references, negative collision
and source-binding cases, native geometry and holes,
fit, DXF units/closure/layers/audit, cutter refusal, simulation depth/tabs/rapids
and acknowledgement. Full JS↔Python feature parity is **not established**:
desktop GUI playback could not be visually tested in the headless environment;
browser persistent preferences, cross-model overlays and full prior
independent cutter audit have not been replicated. The source Site is retained.
Generated DXF coordinates conform to Toolbox's 0.001 mm precision rule,
not a byte-identical native reference download. Numeric profile preferences are
session-local; only source data is persisted.
