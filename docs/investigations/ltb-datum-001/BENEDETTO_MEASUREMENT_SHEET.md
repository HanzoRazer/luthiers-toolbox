# Benedetto measurement sheet

Drawing status: provisional. `benedetto_17.json` says its numbers were read from `Benedetto Front.jpg` and `Benedetto Back.jpg` by an AI vision pass on 2026-01-30. Those images are not in this checkout. The audit note in `docs/audit/spec_data_verification_2026-04-27.md` already marks this file suspect because several dimensions are exact inch values. This sheet does not treat them as verified drawing values.

## Identity

| Field | Recorded value | Status |
|---|---|---|
| Repository file | `services/api/app/instrument_geometry/models/benedetto_17.json` | Software source |
| Drawing revision | Unresolved. Named images are absent. | Unverified interval |
| Nut-center frame | Unresolved. The headstock builder does not document a nut-center origin. | Unmeasured |
| Headstock profile | `HeadstockStyle.BENEDETTO` in `neck_headstock_geometry.py` is a parametric inch polyline. It is not parsed from a drawing DXF. | Provisional software geometry |
| Nut width | Taken from `NeckDimensions.nut_width_in` when a caller supplies the Benedetto preset. No router does. | Unresolved on a drawing |

## Tuners

`generate_tuner_positions` for `HeadstockStyle.BENEDETTO` returns six `(x, y)` offsets in inches, three per side, mirrored. The file does not record a hole diameter. There is no asymmetric fiducial.

Absolute centers in a nut-center frame are unresolved. A mirrored pair cannot catch a mirror or a shift by itself. That check waits for one independently known asymmetric point from the drawing.

## Body numbers present in the JSON

These are repository fields, not accepted drawing callouts:

| Field | JSON value |
|---|---|
| Body length | 19.0 in / 482.6 mm |
| Lower bout | 17.0 in / 431.8 mm |
| Upper bout | 11.0 in / 279.4 mm |
| Waist | 9.0 in / 228.6 mm |
| Scale | 25.5 in, 22 frets, joint fret 14 |
| Neck angle | 3.5 degrees |

`soundhole_presets.py` `BODY_DIMENSION_PRESETS["benedetto_17"]` records a different body length, 520.7 mm, and a different upper bout, 330.2 mm. That is the first observed discrepancy between the model JSON and the preset. The drawing check that would decide between them has not been done.

## Export path

No production router passes `HeadstockStyle.BENEDETTO`. The normal neck-model router draws Stratocaster, Telecaster, and PRS outlines. The Benedetto builder is library-only. Whether a future export should call it is still an open wiring decision.

`POST` of headstock-transition G-code is refused. Readiness key `headstock_transition_gcode` is `BLOCKED`. That refusal is the existing safety containment. It is not evidence that a Benedetto DXF was checked.

## Patch B validation export

The internal callable `export_benedetto_validation_dxf` accepts a synthetic face record and writes a geometry-validation DXF. It does not read `benedetto_17.json` or `generate_headstock_outline`. Those remain candidates. The JSON still has body length, bouts, waist, scale, and neck angle, and still has no tuner centers, diameters, or asymmetric locator. `guitar_models_router.py` still draws Stratocaster, Telecaster, and PRS only.

| Field | Status |
|---|---|
| Software | Synthetic fixture only. Readback tolerance is 1e-6 mm. The nut-span note uses three decimal places. |
| Drawing | Pending. Needs an owner-approved revision, verified face view and units, nut midpoint and endpoints, both banks' absolute centers and diameters, one asymmetric locator, and an approved profile. |
| Coupon | Not measured. A shop trial still needs the artifact digest, fixture registration, work-zero mapping, and an independent inspection. |

The validation frame is the headstock face in millimetres, origin at the nut midpoint, +X toward treble, +Y toward the tip. That frame is not the machining fixture frame. The DXF legend says the evidence is synthetic.
