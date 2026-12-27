# J45-PLATES-001 source register

Phase 1. Design review only. This register does not close top or back design, and it does not admit machining.

Pinned base: `main` `8ae3f049f4f7acaacc5baf25fbfbf396958533cb`. J45-HUB-001 is not a dependency.

Frame: neck-end centre is the origin, +Y tailward, +X bass, −X treble. Units millimetres after one inch-to-millimetre hop from the v5 inch record.

## Source names pinned in this checkout

| Source | Location | SHA-256 | Role |
|---|---|---|---|
| Brunel v5 record | `services/api/app/instrument_geometry/specs/gibson_j45_brunel_v5.json` | `702828f1f26d93312936662b45a84819f46fa24907d968430f28da30c9570f66` | Finished perimeter, soundhole, brace roster labels, registration notes |
| Resolver | `services/api/app/instrument_geometry/body/j45_v5.py` `resolve_brunel_v5()` | consumed read-only | Arc-aware millimetre perimeter |
| Legacy J-45 spec | `services/api/app/instrument_geometry/specs/gibson_j45.json` | `775be3af90ffee0369efc8bc0f30eb21d8196cf00a65962d00b2ad41aa957ac7` | Unverified leads only |
| Plate thickness reference | `services/api/app/instrument_geometry/specs/flat_top_plate_thickness.json` | `96b645322145688b45bf6266fbb3b868d0ec8b3a49ea33186ac39654020d91f9` | Different dreadnought build; not a J-45 plate value |
| Mould DXF | Library `J45_mould_layer (5).dxf` | `31af5be395e95b21c9edd2b06933adc7059f3c8e437dd2fcffa07dc30b69ce41` | Fixture evidence only |
| `J45_DIMS.dxf` | cited by v5; not in this checkout | not pinned | Raw master sheet still missing |
| `I45_B_SIZE_DXF.dxf` / `B SIZE DWG.dwg` | cited by v5; not in this checkout | not pinned | Brace geometry still untraced |
| `Guitar_Assembly.pdf` | cited by v5; not in this checkout | not pinned | NTS; callouts only if the file is later pinned |
| Pieces sheet | cited by v5; not in this checkout | not pinned | Fit-to-page PDF; lengths need calibration |

The extractor `scripts/extract_j45_bracing.py` uses approximate spatial regions. Those buckets are not evidence.

## Datum and outline rows

| ID | Plate | Value | Tag | Locator | Note |
|---|---|---|---|---|---|
| P-01 | both | finished perimeter, 30 vertices, 28 arcs | verified drawing callout via v5 | v5 `finished_perimeter` | About 405.314 × 511.175 mm. Not the mould exterior and not the 0.125 in inset. |
| P-02 | both | neck-end origin, +Y tail, +X bass | verified drawing callout via v5 | v5 `datum` | Shared frame. |
| P-03 | top | soundhole Ø101.6 mm at `(0, 152.4)` mm | verified drawing callout via v5 | v5 `features.soundhole` | Top aperture only. |
| P-04 | top | B_SIZE inside view, pickguard on treble | verified drawing callout via v5 | v5 `registration.handedness` | Top registration. Do not use the soundhole to register the back. |
| P-05 | back | back-view registration | unresolved | back plan not located | Neck, tail, centreline, and an asymmetric handedness feature still need the back sheet. |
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

Bridge-plate footprint, grain, scallop profiles, and brace-to-rim ends are unset.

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

Top still open: TB-1…TB-8 footprints and sections, bridge plate, thickness, graduation, material, grain, dome, blank allowance, binding route.

Back reviewable now: finished perimeter as the shared design boundary, design-review overlay with no top cutouts.

Back still open: back-view registration, perimeter comparison, BB-1…BB-4, seam reinforcement, thickness, graduation, material, grain, dome, blank allowance, binding route.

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
