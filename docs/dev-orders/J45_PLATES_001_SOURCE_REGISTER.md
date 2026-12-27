# J45-PLATES-001 source register

Phase 2. Design review only. This register does not close top or back design, and it does not admit machining.

Pinned base: `main` `c036c2e003c1f4d1d178fcfb8359e40d4f37d4c3`, which contains the Phase 1 merge of [PR #593](https://github.com/HanzoRazer/luthiers-toolbox/pull/593). J45-HUB-001 is not a dependency. No open pull request overlapped this plate surface at branch creation.

Frame: neck-end centre is the origin, +Y tailward, +X bass, −X treble. Units millimetres after one inch-to-millimetre hop from the v5 inch record.

## Source recovery, Phase 2

Native CAD was required before any brace trace. The search below found no bracing sheet. The mould DXF was not substituted. The NTS assembly view was not scaled. Legacy `gibson_j45.json` stations and `get_j45_bracing()` were not used as traces.

| Location searched | Result |
|---|---|
| Checkout `Guitar Plans/Gibson J 45_ Project/` and `Guitar Plans/J 45 Plans/` | Absent. `Guitar Plans/` is gitignored and is not in this checkout. |
| Cited names `J45 DIMS.dxf`, `J45_DIMS.dxf`, `I45_B_SIZE_DXF.dxf`, `B SIZE DWG.dwg`, `ag_45_dxf_040409.dxf`, `Guitar Assembly.pdf`, `GUITAR PIECES.pdf` | No file of those names on this VM, in the project store uploads, or in the user store. |
| Git history and GitHub code search for those filenames | No blob. Only the v5 citation and this register mention `I45_B_SIZE`. |
| Project store uploads | `J45_mould_layer (5).dxf` only. Fixture evidence, not a bracing sheet. |
| `docs/corpus/GUITAR_PLANS_INVENTORY.md` | Lists the PDF names and folders on the owner workstation. Those files are not here. |

**Blocker.** TB-1…TB-8 and BB-1…BB-4 stay unset. Registration residuals were not measured because the views were not recovered. Supply the original Brunel 2009 plan folder, or the named DXF/DWG/PDF files, before a trace can start.

## Source names pinned in this checkout

| Source | Location | SHA-256 | Role |
|---|---|---|---|
| Brunel v5 record | `services/api/app/instrument_geometry/specs/gibson_j45_brunel_v5.json` | `702828f1f26d93312936662b45a84819f46fa24907d968430f28da30c9570f66` | Finished perimeter, soundhole, brace roster labels, registration notes |
| Resolver | `services/api/app/instrument_geometry/body/j45_v5.py` `resolve_brunel_v5()` | consumed read-only | Arc-aware millimetre perimeter |
| Legacy J-45 spec | `services/api/app/instrument_geometry/specs/gibson_j45.json` | `775be3af90ffee0369efc8bc0f30eb21d8196cf00a65962d00b2ad41aa957ac7` | Unverified leads only |
| Plate thickness reference | `services/api/app/instrument_geometry/specs/flat_top_plate_thickness.json` | `96b645322145688b45bf6266fbb3b868d0ec8b3a49ea33186ac39654020d91f9` | Different dreadnought build; not a J-45 plate value |
| Mould DXF | Library `J45_mould_layer (5).dxf` | `31af5be395e95b21c9edd2b06933adc7059f3c8e437dd2fcffa07dc30b69ce41` | Fixture evidence only |
| `J45 DIMS.dxf` / `J45_DIMS.dxf` | cited by v5 and `gibson_j45.json`; not recovered | not pinned | Raw master sheet still missing |
| `I45_B_SIZE_DXF.dxf` / `B SIZE DWG.dwg` | cited by v5 and `gibson_j45.json`; not recovered | not pinned | Top inside view and brace geometry still untraced |
| `Guitar_Assembly.pdf` / `Guitar Assembly.pdf` | cited by v5; not recovered | not pinned | NTS; callouts only if the file is later pinned |
| Pieces sheet `GUITAR PIECES.pdf` | cited by v5; not recovered | not pinned | Fit-to-page PDF; lengths need calibration |
| Back bracing view | not identified as a recovered sheet | not pinned | Back registration and BB-1…BB-4 still open |

The extractor `scripts/extract_j45_bracing.py` uses approximate spatial regions. Those buckets are not evidence.

v5 records a B_SIZE starting hypothesis: `x_frame = x_dxf - 692.6890`; `y_frame = 6.00 + (828.7279 - y_dxf)`, with the soundhole centre at DXF `(692.689, 828.7279)`. That transform was not applied. Residuals against neck end, centreline, aperture, and an asymmetric landmark were not measured.

## Datum and outline rows

| ID | Plate | Value | Tag | Locator | Note |
|---|---|---|---|---|---|
| P-01 | both | finished perimeter, 30 vertices, 28 arcs | verified drawing callout via v5 | v5 `finished_perimeter` | About 405.314 × 511.175 mm. Not the mould exterior and not the 0.125 in inset. |
| P-02 | both | neck-end origin, +Y tail, +X bass | verified drawing callout via v5 | v5 `datum` | Shared frame. |
| P-03 | top | soundhole Ø101.6 mm at `(0, 152.4)` mm | verified drawing callout via v5 | v5 `features.soundhole` | Top aperture only. |
| P-04 | top | B_SIZE inside view, pickguard on treble | verified drawing callout via v5 | v5 `registration.handedness` | Starting hypothesis only. The sheet was not recovered, so the overlay was not registered. |
| P-05 | back | back-view registration | unresolved | back plan not located | Neck, tail, centreline, and an asymmetric handedness feature still need the back sheet. The top transform and the soundhole were not reused. |
| P-06 | back | back outline versus v5 perimeter | unresolved | back plan not located | No discrepancy was measured. The v5 perimeter was not distorted. |
| P-07 | both | J-D6 mould clearance 0.0 mm | unchanged hold | `mold_cavity_reference` | Not a plate thickness or blank allowance. |

## Top members

v5 lists TB-1…TB-8 and a nominal `0.25 × 0.50` in (`6.35 × 12.70` mm) section. Individual centrelines are untraced. The nominal section is a roster label, not a verified member width.

| ID | Roster label | Footprint | Section | Tag |
|---|---|---|---|---|
| TB-1 | X-brace arm, from legacy description only | unset | unset | unresolved |
| TB-2 | X-brace arm, from legacy description only | unset | unset | unresolved |
| TB-3 | upper transverse, from legacy description only | unset | unset | unresolved |
| TB-4 | tone bar bass, from legacy description only | unset | unset | unresolved |
| TB-5 | tone bar treble, from legacy description only | unset | unset | unresolved |
| TB-6 | lower face bass, from legacy description only | unset | unset | unresolved |
| TB-7 | lower face treble, from legacy description only | unset | unset | unresolved |
| TB-8 | upper face / finger brace, from legacy description only | unset | unset | unresolved |

Legacy `get_j45_bracing()` approximates the soundhole at Y=180 mm and the bridge at Y=330 mm. Those stations are not used.

Bridge-plate footprint, grain, scallop profiles, and brace-to-rim ends are unset. Heights, scallops, grain, plate thickness, and dome were not inferred from a plan view that is not in hand.

## Back members

v5 lists BB-1…BB-4. Legacy `gibson_j45.json` records endpin-referenced leads. Origin, direction, spans, and ends are not confirmed on a back plan. The leads were not subtracted from the v5 body length.

| ID | Legacy lead | Footprint | Station used | Tag |
|---|---|---|---|---|
| BB-1 | 22.23 mm from endpin | unset | unset | unverified legacy lead |
| BB-2 | 101.60 mm from endpin | unset | unset | unverified legacy lead |
| BB-3 | 200.02 mm from endpin | unset | unset | unverified legacy lead |
| BB-4 | 298.45 mm from endpin | unset | unset | unverified legacy lead |
| — | 396.87 mm reference line | not a brace | excluded | unverified legacy lead |

Seam reinforcement and brace-to-rim termination are unset.

## Plate sections and materials

| ID | Plate | Field | Value | Tag | Note |
|---|---|---|---|---|---|
| S-01 | top | final thickness / graduation | unset | unresolved | No verified J-45 callout in this checkout. |
| S-02 | back | final thickness / graduation | unset | unresolved | No verified J-45 callout in this checkout. |
| S-03 | top | wood, blank, grain | unset | builder decision | Not inferred. |
| S-04 | back | wood, blank, grain | unset | builder decision | Not inferred. |
| S-05 | top | dome / radius or explicit flat | unset | unresolved | Not inferred from rim depths 98.425 / 123.825 mm. |
| S-06 | back | dome / radius or explicit flat | unset | unresolved | Not inferred from rim depths. |
| S-07 | both | `flat_top_plate_thickness.json` 2.4 / 2.6 mm | not used | bench measurement | Different pre-war-style dreadnought. |
| S-08 | both | legacy 3.18 mm | not used | unverified legacy lead | Labelled purfling, not plate thickness. |

## Edge and assembly interfaces

Blank allowance, binding/purfling routes, lining/block interface, and rosette channel are unset. v5 bridge shape is a drawing reference. Plan bridge placement is not a build target. No saddle angle was inferred.

## Completion lists

Top reviewable now: finished perimeter, v5 soundhole, frame, design-review overlay.

Top still open: B_SIZE recovery and registration, TB-1…TB-8 footprints and sections, bridge plate, thickness, graduation, material, grain, dome, blank allowance, binding route.

Back reviewable now: finished perimeter as the shared design boundary, design-review overlay with no top cutouts.

Back still open: back-sheet recovery, back-view registration, perimeter comparison, BB-1…BB-4, seam reinforcement, thickness, graduation, material, grain, dome, blank allowance, binding route.

A missing brace or plate field does not disable the other plate.

## Holds

- J-D6 remains 0.0 mm.
- Reviewed mould fixture unchanged.
- MLD-005 and MLD-006 remain closed.
- Row 148 remains open.
- IDC remains offline.
- Machining authorization remains closed.
- No NC, toolpath, production DXF, or cut template.

Overlays: `docs/dev-orders/j45-plates-001/top-design-review.svg` and `back-design-review.svg`. Banner: **DESIGN REVIEW ONLY — NO MACHINING**.
