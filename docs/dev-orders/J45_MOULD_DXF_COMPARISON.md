# J-45 mould DXF comparison

Design-only comparison. This record does not swap the reviewed fixture, declare shop parity, or reopen J-D6.

Filed beside `docs/dev-orders/LTB-MOULD-INTEGRATION-001.md`.

## Sources

| Item | Value |
|---|---|
| Library drawing | `J45_mould_layer (5).dxf` |
| SHA-256 | `31af5be395e95b21c9edd2b06933adc7059f3c8e437dd2fcffa07dc30b69ce41` |
| DXF version | AC1024 |
| `$INSUNITS` | 4 (millimetres) |
| `$MEASUREMENT` | 1 |
| Generated fixture | `build_half(resolve_brunel_v5(), side)` for `bass` and `treble` |
| DXF sample spacing | 0.002 mm sagitta via `ezdxf.path.make_path(...).flattening` |
| Comparison | sampled Hausdorff on closed `MOULD_HALF_OUTLINE` rings versus generated `part` rings |

The Library drawing hash matches the required SHA-256. A second on-disk copy was not present in this checkout.

## Closed rings

Both DXF outlines are closed. Sampled Hausdorff distance, DXF versus generated part:

| Side | Sampled Hausdorff (mm) | DXF → generated (mm) | Generated → DXF (mm) |
|---|---:|---:|---:|
| bass | 0.039144 | 0.039144 | 0.019161 |
| treble | 0.039103 | 0.039103 | 0.027328 |

Both rings sit within about 0.0392 mm. That figure is an approximation from sampling. It is not an acceptance tolerance.

## Registration and seam pins

Nearest-centre comparison of the 12 generated registration holes on each half against the DXF `REG_HOLES_6_35MM` circles on the same side:

| Side | Max nearest-centre difference (mm) |
|---|---:|
| bass | 0.050790 |
| treble | 0.053525 |

Centres differ by up to 0.054 mm.

Both sources place seam-pin centres at `(0, -30)` mm and `(0, 541.175)` mm. The DXF stores each shared pin once on `JOINT_PIN_HOLES_6_35MM`. Each generated half references both pins.

Four `BOLT_AXIS_HAND_DRILL` lines are drawing annotations:

- `(0, -85)` → `(50, -85)`
- `(0, -85)` → `(-50, -85)`
- `(0, 596.175)` → `(50, 596.175)`
- `(0, 596.175)` → `(-50, 596.175)`

They are not extra registration holes.

## Holds left unchanged

- Current reviewed fixture kept.
- J-D6 clearance remains 0.0 mm.
- Mould cavity remains 405.314266 × 511.175001 mm.
- MLD-005 and MLD-006 remain closed.
- No machining permission, coupon evidence, or shop-parity claim.
