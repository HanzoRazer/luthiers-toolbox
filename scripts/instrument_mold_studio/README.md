# Instrument Mold Studio

Standalone Python/Tk review tool, migrated from Dreadnought Mold Studio Site
source commit `5e5fddeb760065908a57b2821ddd54552eeed85f`. This is a **beta
migration**, not a production CAM route or verified replacement. Keep the Site
available until complete numerical and interactive parity is accepted.

From the repository root with Python 3.11+ and the API environment activated:

```sh
python -m scripts.instrument_mold_studio
python -m unittest scripts.instrument_mold_studio.test_studio scripts.instrument_mold_studio.test_identity -v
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

All four profiles are classified as `acoustic_guitar`. The body catalog's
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
