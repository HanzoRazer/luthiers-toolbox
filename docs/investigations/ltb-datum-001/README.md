# LTB-DATUM-001 review package

Date of this inventory: 2026-12-05.

Baseline: `a09278ca524ff3f2bf2d0dd7269d38aa07685ec5` (`origin/main` at the time this branch was cut). That SHA matches the last baseline named in the consolidation handoff.

This package records what current Toolbox main actually contains. It does not recover the missing datum implementation, and it does not start LTB-FLATTOP-LAYOUT-001.

## Evidence status

| Stage | Status on this head |
|---|---|
| Software | Inventory only. The reported local commit was not present, so its 87 synthetic passes were not rerun. |
| Drawing | Provisional. Callouts below are values found in repository files. The source drawings are not in the checkout, and the owner has not verified them. |
| Coupon | Not measured. The record names one candidate operation and leaves every measured field empty. |

A reference field in a spec file is not agreement with a drawing. Where two files disagree, this package records the first observed discrepancy and leaves the earlier, unchecked stage as an unverified interval. It does not name a fix.

## The reported commit is not in this repository

The handoff names local commit `3910e405` on `feat/ltb-datum-001`, said to live under `C:/tmp/ltb-datum`, with 40 transform tests, 24 J-45 tests, and 23 headstock tests. Those counts are notes from that terminal. They are not results of this checkout.

Looked here:

- `git cat-file -t 3910e405` in this clone: not a valid object.
- `git log --all` and `git ls-remote origin` for branch names containing datum, flattop, layout, j-45, or j45: no such ref.
- GitHub commit API for `3910e405` on `HanzoRazer/luthiers-toolbox`: no commit for that SHA.
- The same API on `HanzoRazer/luthiers-toolbox-consolidation-lab`: no commit for that SHA.
- Code search for `LTB-DATUM` in both repositories: no hits.
- Paths on this machine (`/opt`, `/cursor`, `/home`, `/tmp`, `/agent`): no `ltb-datum` tree and no object named `3910e405`.
- `C:/tmp/ltb-datum` is not a path on this machine.

No open pull request is a successor of that commit. The custodian of `3910e405` still needs to provide the commit or a git bundle before the reported tests can be reproduced. Until then, drawing acceptance and coupon acceptance stay open.

## What current main actually does

J-45 perimeter. `get_body_outline("j45", detailed=True)` returns `J45_BODY_OUTLINE`, thirty `(x, y)` points. The arc bulges live only in `J45_BODY_OUTLINE_WITH_BULGE`, which that function does not return. The acoustic body generator calls `get_body_outline(..., detailed=True)`. A finished-contour check against the bulged profile is therefore not what this export path emits. There is no named public route that posts a datum-validated J-45 soundhole or perimeter and refuses a provisional one. That refusal behavior was described for the missing commit. It is not implemented here.

J-45 soundhole. `gibson_j45.json` records diameter 101.6 mm and does not record a center. `soundhole_presets.py` uses a 98 mm circle and places it at `0.330 * 502` mm from the neck on a body length that does not match the spec. Those are two software sources. Neither has been compared with a verified drawing.

Benedetto headstock. `HeadstockStyle.BENEDETTO` is handled only inside `neck_headstock_geometry.py`. The preset `benedetto_archtop` has no caller. Tuner positions there are six relative inch offsets, mirrored, with no hole diameter and no asymmetric fiducial. No router emits a Benedetto headstock DXF from that builder. `headstock_transition_gcode` is `BLOCKED` in `generator_readiness.py`. That block is the headstock-transition safety order. It is not a datum-validated Benedetto export.

## Not in this change

Mesh pipeline code, PEM, and PR #498 were not modified. The 12-, 13-, and 14-fret layout order stays with LTB-FLATTOP-LAYOUT-001 and was not implemented. The 600 mm fret table in that order is a synthetic software expectation. It is not a J-45 drawing measurement, and it does not locate a bridge.

Merge and manufacturing readiness are separate decisions. This draft does not request either.

## Follow-up after the baseline merged

The inventory above is the historical snapshot from the merged baseline. The shared frame contract and the scoped J-45 adapter are a later software change. They accept synthetic fixtures and still reject the stored outline, because that outline has no calibration and is only a source candidate.

Drawing acceptance and coupon acceptance stay open. Commit `3910e405` is still not in this repository. The public body, soundhole, and binding routes still refuse. A scoped preview that has no resolved fixture stays marked provisional and keeps the bounding-box soundhole. The 101.6 mm spec and the 98 mm preset are still both on record and are not reconciled here.

The scoped resolver also refuses a perimeter that crosses or touches itself and a soundhole that is not wholly inside the perimeter. Both checks use the true arcs. Closure is by construction, because the last segment ends on the first vertex, so it is no longer reported as a check. If the readiness gate on the acoustic G-code routes is lifted, a J-45 datum refusal returns 422.

## Benedetto validation export

`export_benedetto_validation_dxf` is an internal callable. It resolves a synthetic headstock-face record and returns R2010 DXF bytes in millimetres. The sample name is `benedetto-headstock-validation-synthetic.dxf`. Layers are `HS_VAL_OUTLINE`, `HS_VAL_TUNERS`, `HS_VAL_NUT`, `HS_VAL_REFERENCE`, and `HS_VAL_ANNOTATION`. Feature ids ride on `LTB_FEATURE` xdata. The lifecycle context is `R_AND_D_EXCLUDED`, `script_only`, `preview_only`.

The canvas download, preview, and cost paths are unchanged. `headstock_transition_gcode` stays blocked. No route calls the new writer. The parametric Benedetto outline and `benedetto_17.json` remain source candidates: they still do not supply signed hole centers, diameters, or an asymmetric point. Drawing acceptance and coupon acceptance stay open, and commit `3910e405` is still absent.
