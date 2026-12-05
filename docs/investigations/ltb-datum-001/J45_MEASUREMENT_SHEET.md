# J-45 measurement sheet

Drawing status: provisional. The spec names `Guitar Plans/Gibson J 45_ Project/J45 DIMS.dxf` as its source. That file is not in this checkout. No owner has verified these callouts against that drawing. A value written here is a repository field, not a verified drawing value.

Do not compare a digitized contour with these numbers and call the result drawing acceptance. Drawing acceptance starts when the owner supplies the drawing revision and the digitized geometry is compared with values read from that revision.

## Identity

| Field | Recorded value | Status |
|---|---|---|
| Repository file | `services/api/app/instrument_geometry/specs/gibson_j45.json` | Software source |
| Drawing revision | Unresolved. The file names J45 DIMS.dxf and says values were converted from inches by 25.4. The drawing is not here. | Unverified interval |
| Neck-end point on the centerline | Unresolved. The outline's high-Y point is `(199.23, 504.82)` in `j45_bulge.py`. No file states that this point is the neck-end datum. | Provisional |
| Axis directions | Unresolved. Outline Y increases from 0 toward 504.82. The sheet does not assign neck or tail to either end. | Provisional |
| Positive height | Unresolved. | Unmeasured |

## Finished contour and inset

| Field | Recorded value | Status |
|---|---|---|
| Finished outer contour | `J45_BODY_OUTLINE_WITH_BULGE`: 30 points, each `(x_mm, y_mm, start_width, end_width, bulge)`. | Present in code. Not verified against a drawing. |
| What export uses | `get_body_outline("j45", detailed=True)` returns the same points with the bulge dropped. | First observed software discrepancy: the stored arcs are not the exported contour. |
| Inset reference | Unresolved. No inset contour is identified in the spec. | Unmeasured |
| Arc preservation | Not shown. The consumer listed above does not receive bulge. | Open |

## Stations

Signed positions at the neck end, upper bout, waist, lower bout, and tail are unresolved. The spec and the bulge file do not name those stations on a shared datum.

Width numbers already disagree, so none of them is the station check:

| Source | Lower / width (mm) | Upper (mm) | Waist (mm) | Length (mm) |
|---|---:|---:|---:|---:|
| `gibson_j45.json` `dimensions` | body width 398.5, lower bout 412.0 | 292.0 | 267.0 | 504.8 |
| `j45_bulge.py` `J45_DIMENSIONS` | 398.5 | 287.0, marked approximate | 270.0, marked approximate | 504.8 |
| `soundhole_presets.py` `BODY_DIMENSION_PRESETS["gibson_j45"]` | 406.4 | 304.8 | 266.7 | 501.7 |

The first observed discrepancy is `gibson_j45.json` lower bout 412.0 mm against `J45_DIMENSIONS` width 398.5 mm. The preset is a third source. The interval before a drawing check is unverified.

## Soundhole

| Field | `gibson_j45.json` | `soundhole_presets.py` `gibson_j45` | Status |
|---|---|---|---|
| Diameter | 101.6 mm | 98 mm circle | Disagreement. Neither is a verified drawing value. |
| Center | Absent | `0.330 * 502` mm from the neck, computed at analysis time | Not a drawing center. Presence of the fraction does not show agreement. |
| Rosette and channel | Not in the spec | Ring width 8 mm on the acoustic preset | Unresolved whether they share a center. |

## Scale and frets

`gibson_j45.json` records scale 628.65 mm and 20 frets, and says the 12th fret is 314.33 mm from the nut. Those figures are provisional drawing extracts. This sheet does not place the nut, the joint fret, or a saddle in the body frame. That placement is LTB-FLATTOP-LAYOUT-001 and was not done here.

## Tolerance and measurement

No drawing callout in the checkout states a tolerance. No functional fit is documented. Process capability is not judged. No measuring instrument, resolution, or near-limit rule is recorded. Those fields stay empty until the owner sets them from the drawing or from a documented fit.
