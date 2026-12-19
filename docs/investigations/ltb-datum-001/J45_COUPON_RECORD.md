# First J-45 coupon record

Status: not measured. Coupon acceptance is open. Nothing in this record is a shop result.

## J-D6, pre-registered 2026-12-12

Ross, final. The mould inside is the Brunel v5 plan outline, 405.314 x 511.175 mm. No clearance. No kerf or trim allowance. The cut is inside, and the cutter center is one tool radius inside that outline. `cut_direction` is required, the same rule as J2. The outer edge of the blank stays stock.

A measured cavity of 405.314 x 511.175 mm, each axis within ±[TOL] mm, admits the J-45 outline as COUPON evidence. [TOL] is not named. Construction is not set: [one piece | two halves split at ___]; plywood [__ mm] x [__ layers], the same program per layer.

No mould program is emitted from this record. The evidence gate stays empty until a measured pass exists and the tolerance is named.

J5 emits a mould-half program from the same outline. The program names the tolerance it will be measured against. `admits_evidence` stays null, and `EMITTABLE_J45_EVIDENCE` stays empty, until a cut half is measured.

The earlier candidate, still not cut, is the J-45 body perimeter. It was named so the first trial had one operation to aim at. It is not approved. The generator currently exports the chord outline, not the bulged profile, and no design-to-fixture mapping has been verified.

## Scope of a future measurement

Record only the features, setup, and conditions that were actually measured. Do not fill unmeasured stations from the spec. Machine probing, if it is used, is setup and diagnostic evidence. Final acceptance of the coupon stays an independent measurement.

## Fields

| Field | Value |
|---|---|
| Operation | J-45 body perimeter, finished outer contour. Not cut. |
| Approved feature | Unresolved. The finished contour and the exported contour are not the same object. |
| Expected value | Unresolved. No verified drawing value. |
| Tolerance | Unresolved. No drawing callout and no documented functional fit. |
| Independent measurement method | Unresolved. Instrument, resolution or uncertainty, and the near-limit rule are unrecorded. |
| Geometry revision | Repository baseline `a09278ca524ff3f2bf2d0dd7269d38aa07685ec5`. Datum commit `3910e405` was not available. |
| Transform revision | None. No design-to-export transform from LTB-DATUM-001 is in this tree. |
| Output file | None produced for this coupon. |
| Output digest | None. |
| Consumer exercised | `get_body_outline("j45", detailed=True)` via the acoustic body generator. Inventory test only. |
| Post | Unresolved. |
| Cutter | Unresolved. Compensation mode, tool radius, and offset side are unrecorded, so a CAM offset check cannot be made. |
| Fixture | Unresolved. |
| Design datum to work zero | Unresolved. Work zero may be offset or rotated from the design origin. The mapping was not recorded and was not checked against an independent physical reference. |
| Measured result | Empty. Not copied from any CAM or software number. |
| Second setup | Not done. |

## Discrepancy rule for the trial

If a measured value disagrees with the expected value, record the first stage where the disagreement appears: Software, Drawing, or Coupon. Record the expected value, the observed value, the signed error, and the tolerance that applies. If an earlier stage was not checked, record that interval as unverified instead of assigning the discrepancy to a later stage.
