# LTB-MOULD-INTEGRATION-001 — Instrument mold as a governed operation

## Disposition

Owner direction (2026-12-22): integrate into the main generator system; no
standalone generator. This supersedes the proposed Python/Tk utility in
PR #584. Work is a staged migration, not production release. The previous
draft's complete review prototype and five profile inputs are recoverable
at commit 901c500a11c6d04c273afa4473cdf23191d1014e (not an implementation
to merge). Retain the original hosted Site as evidence/legacy UX until
feature parity under FEATURE_PARITY_MIGRATION_POLICY.md is accepted.

Baseline main: c0c55cecaa9e23988e3d78e423ce4c854dbdbc3b.

## Verified architectural owners

| Responsibility | Existing owner |
|---|---|
| Instrument identity and category | instrument_geometry/instrument_model_registry.json; InstrumentModelId; body/catalog.json for catalog references only |
| Project selection and persistence | projects/model_seeding.py; projects/router.py; schemas/instrument_project.py |
| Unified body dispatch | generators/body_generator.py (BodyGenerator) |
| Acoustic body generation and project drawing read-back | generators/acoustic_body_generator.py; generators/acoustic_j45_adapter.py |
| J-45 authoritative cavity | instrument_geometry/body/j45_v5.py (mold_cavity_reference, J-D6) |
| J-45 half/holes geometry | instrument_geometry/body/j45_mould.py (build_half) |
| J-45 half CNC reference implementation | generators/acoustic_j45_mould.py (generate_mould_half_gcode) |
| Project-scoped acoustic preview | routers/cam/guitar/acoustic_cam_router.py, POST /api/cam/guitar/acoustic/preview |
| Project workspace | packages/client/src/instrument-workspace/hub/InstrumentHubShell.vue and ProjectBodyPreview.vue |
| Manufacturing approval and posting | cam/generator_readiness.py; rmos/manufacturing_output_authority.py and existing export/post/fixture boundaries |

Do not merge a parallel geometry, cutter compensation, hole, tab, simulator,
DXF or NC generator. The current J-45 mold half generator uses its own
reviewed fixture, including the 60 mm band, ears and 14 holes per half;
the Site's original mold drawing and shared seam pin guides are separate
evidence, not silently interchangeable. J-D6 specifies the cavity is the
finished plan perimeter exactly, clearance/kerf/trim zero. Adjustable J-45
clearance or a replacement hardware layout needs a new owner ruling.

## Integrated checkpoint in this PR

The existing project-scoped acoustic preview gains an opt-in
`include_mould_review` flag, default false. No new endpoint or writer.
Owner lookup, scale=1, valid stored geometry and style match are unchanged.
`acoustic_j45_adapter.mould_review_for_project` calls the existing
`resolve_brunel_v5` and `build_half` only when the saved geometry is the
unchanged drawing and its cavity/revision matches. An edited project
receives a blocked fixture review, not the reference fixture applied to
its edits. Unscoped requests are refused. The response provides the actual
two half outlines, cavity chains and holes; no toolpath, G-code, export,
admission or manufacturing permission. Output follows the established datum
(+X bass, +Y tail, neck-end centerline), millimeters.

The existing ProjectBodyPreview panel in the Instrument Hub's Body stage
requests the flag and renders the returned fixture, including blocked
reasons. No separate navigation, project store, model dropdown or
desktop runtime. It inherits the existing stale-request protection. This
is an integrated J-45 **review** checkpoint only, not full mold feature
parity or full model coverage.

## Source/profile disposition and remaining integration

The source profiles below are distinguishable geometry inputs, not
instrument identities. Do not promote or alias them into the main registry.

| Existing instrument reference | Previous draft profile | Required integration/evidence |
|---|---|---|
| instrument_model_registry:dreadnought | dreadnought_study_305 | Dimensional study from OCR; not authoritative. Bind to project evidence only after source/data validation. |
| instrument_model_registry:dreadnought | dreadnought_study_d_profile | Different dimensional study; not a new model or a Martin plan. |
| instrument_model_registry:j_45 | j_45_brunel_2009_v5 | Canonical unchanged V5 drawing fixture preview now integrated. Compare original mold DXF exterior and pins with canonical fixture before claiming parity. |
| body_catalog:martin_d28 | martin_d28_1937_65260_arnold | Catalog-only, not a runtime InstrumentModelId; measured specimen #65260, 1937 Arnold drawing, preserve source hash. No project generator fallback. |
| instrument_model_registry:om_000 | om_000_grellier_2007_modified_mold | Local OMmod_mould.dxf reference, reviewed SHA-256 c890505c1fdb59c36ec1c28f6636acdfddc9f48d00a46d1f5afe63cd8da103c4. Source unitless, interpreted mm; cavity 491.957431 x 380.676656 mm; two original 2301-point halves. Source drawing not redistributed; existing spec describes CC BY-NC-SA. No inferred hardware or clearance. |

### Phase 1 — project model binding (required before expanding)

The unified dispatcher is not yet a trustworthy typed project identity
boundary: BodyGenerator._extract_model_id reads spec.model_id/spec.model,
but InstrumentSpec does not declare either. ACOUSTIC_MODELS includes
legacy aliases such as j45/om but not the registered j_45/om_000.
AcousticBodyGenerator.from_project can otherwise fall back to dreadnought.
The current seeder uses body_config.acoustic_body_style_id (legacy style)
and J-45 custom starting geometry, not a durable exact registry ID.
These are observed code contracts, not a license to guess model identity.

Separate authorized remediation: select the existing canonical model ID
from InstrumentModelId/registry at project creation; decide the typed
persistence field and migration for old projects without guessing.
Keep style mapping an explicit compatibility adapter at the established
dispatcher, not a duplicate registry. Reject unknown/cross-model
references; prevent catalog-only references from becoming runtime model
IDs. Tests must cover creation/save/reload, existing project compatibility,
strict mismatches, aliases, missing identity, acoustic/electric routing,
and bypasses. Do not change existing body behavior in this checkpoint.

### Phase 2 — source geometry intake and shared mold operation

Use the established project asset/artifact intake and datum/authority
contracts to bind reviewed source geometry to the exact model and revision.
Preserve raw URI/hash, coordinate frames, units, native entities and
provenance. OM is local source review until asset use is authorized and
geometry reconciled. Maintain separate study inputs for the two generic
dreadnoughts; keep D-28 catalog-only pending governance. Prefer reusing
existing contour, offset, arc, cutter and DXF compatibility utilities.
If J-45-specific construction becomes a shared operation, extract common
logic from the canonical owner only after fixture parity tests, never
copy the prototype implementation or assume J-45 hardware is universal.
Separate geometry, visualization, toolpath and post-processing.

### Phase 3 — existing manufacturing boundary, never an independent writer

Register the mold operation only through the existing generator/readiness
and RMOS policy process. The direct J-45 G-code function has fixture tests
but no discovered public mold generation route; do not expose it through
a new unguarded route or borrow the blocked acoustic body gate. Require
operation-specific authority/readiness, approved geometry and tolerances,
stock, fixture, tools, machine limits, cut direction, postprocessor,
simulation, evidence and explicit approval. Preview is not authorization.
Reuse the existing controlled planner and postprocessing path; preserve
machine refusal semantics and require negative tests for all unsupported
models, invalid sources, unsafe inputs, missing approval and direct bypass.
No machine output in this PR.

### Phase 4 — integrated user workflow and parity

Within loaded instrument project, select mold as an operation and select
an approved source/profile revision where applicable. One canonical model
selection only. Reconcile all preceding Site workflows including original
mold hardware, separate halves, fit, clearance, native DXF, cutter review,
simulation and post export against approved authority rather than porting
them by duplication. Run the full server/client suites and visual workflow
review, and prove generated geometry, source identity and setup at the
physical inspection boundary before retiring the Site.

## Verification and constraints

This checkpoint adds server TestClient regressions for exact canonical half
delegation, edited-project refusal, unscoped requests, wrong project style,
scale and authentication. Client tests cover actual response geometry
rendering and edited refusal without controls; existing project-switch
tests remain. Run the following in a full checkout with dependencies:

- `cd services/api && python -m pytest tests/test_ltb_j45_v5.py tests/test_j45_cut_j5_mould.py tests/test_generator_readiness_routes.py -q --no-cov`
- `cd packages/client && npx vitest run src/instrument-workspace/hub/ProjectBodyPreview.spec.ts`
- CBSP21 ownership regressions, both CBSP21 gates, full CI, Vue typecheck and GUI smoke.
- Confirm no standalone runtime files exist in final PR diff, no new G-code
  route or readiness grant, and no registry/catalog changes.

The limited verification checkout cannot boot the entire API or run Vue
tests (full checkout/dependencies unavailable); the PR remains draft.
