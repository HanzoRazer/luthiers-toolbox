# WO-PROVENANCE-1 — number provenance census

Read-only census of the numbers in this repository that stand for a physical, process, material,
acoustic, machine or cost value: where each one came from, and what reads it. **Nothing is fixed
here.** Findings become ledger rows in `services/api/tests/pocket_open_items.json`.

- **Baseline:** `aac4718fdc6886b9d3e4ca1e093d3becbf91b940` (main, 2026-12-19). Every value and line
  number is as of that commit. The script refuses to run if a scanned path differs from it.
- **Generator:** `scripts/audits/number_provenance_census.py` (stdlib only, imports nothing from `app`).
- **Regenerate:** `python scripts/audits/number_provenance_census.py --slice T1-S1 --baseline aac4718fd`
  (same bytes from Git Bash and PowerShell; checked with SHA-256).

## Slices

The owner's order (WO answers Q9). A value has one row, in the slice where it is defined; readers in
other slices are listed on it. Each PR states its row count. A slice too large to review is split again;
the tracing is not thinned.

| Slice | Content | Status |
|---|---|---|
| T1-S1 | machine profiles, feeds/speeds, post-processors, tool libraries (by subject, wherever the file lives) | **this PR** |
| T1-S2 | `cam/`, `cam_core/` (the rest) | next |
| T1-S3 | `saw_lab/`, `cam_core/saw_lab/` | |
| T1-S4 | `rmos/` (the rest) | |
| T1-S5 | `generators/`, `toolpath/` | |
| T1-S6 | T1 by reach outside those trees: routers, schemas, calculators, client fields that pre-fill cut forms or are sent as cut parameters, `scripts/` that write production G-code or DXF | proposed: the WO's T1 is by reach, and these have no slice in Q9's list |
| T2 | calculators, instrument_geometry, schema defaults, routers returning computed results | after T1 |
| T3 | display, seed, art_studio, business, client: one row per file (appendix) | after T2 |

T1-S1 membership is the explicit list in `SLICES["T1-S1"]["members"]` (65 files). Machine, post and
feed modules that sit under `cam/` and `rmos/posts/` are here because the slice is defined by subject;
T1-S2 and T1-S4 will not repeat them.

## Files per slice

| File | Content |
|---|---|
| `<slice>.csv` | one row per value |
| `<slice>_LOADERS.csv` | modules that load each data file. The loader list is the same for every row of a file, so rows reference it instead of repeating it (this keeps the CSV under the repo's 1000 KB `check-added-large-files` hook; nothing is dropped) |
| `<slice>_EXCLUDED.csv` | every literal left out, with the reason |

## Columns (`<slice>.csv`)

| Column | Meaning |
|---|---|
| `slice`, `tier` | census slice; T1/T2/T3 |
| `tier_basis` | why the tier: `WO-T1-LIST` = a category the WO lists under T1 (machine profiles, feeds/speeds, posts, tool libraries) |
| `file`, `line` | where the value is defined at the baseline |
| `symbol` | the Python name or JSON path that holds it |
| `subject` | what the value describes (machine, tool, post, preset, or `<Class> default`). Replaces the WO's `instrument` column, which only fits T2 instrument values |
| `quantity`, `value`, `unit` | the quantity name; the value as written (a literal-only expression is evaluated); the unit **the name states** (`(feed; unit not stated)` when it does not) |
| `provenance` | see below |
| `evidence` | the quoted text that set the provenance, with its scope |
| `markers` | marker words near the value (default, typical, estimated, rough, approximate, nominal, ...): leads only, they change nothing |
| `readers` | static trace: `module:function (how)` |
| `reader_kinds` | CAM, calculator, display, seed, script, other (by reader path) |
| `untraced` | `untraced: <reason>` when no reader was found |
| `conflicts` | other values for the same subject and quantity in other files |
| `flags` | review notes: 0/1 in a value position, possible unit factor, a number inside a G-code string, a silent `.get()` or `x or <number>` fallback, a name that contradicts the value, ... |
| `ledger` | ledger rows this value is an instance of |

## Provenance classes (WO answers Q5, Q6)

| Class | Rule |
|---|---|
| `SOURCED` | checked against its named source **in this WO**. T1-S1 has none |
| `SOURCED_CLAIMED` | the file names a source at some scope (line comment, comment block, docstring, JSON note, `_meta`). A reference to an internal doc, ADR or governance file is not a source for a number |
| `MEASURED` | a measurement made or recorded with its object (drawing + sha256_16, instrument). None in T1-S1 |
| `DERIVED` | an arithmetic expression of literals, one row |
| `PLACEHOLDER` | the file calls the value a placeholder, stub, TODO, example, or says to replace it |
| `UNKNOWN` | anything else. A round value is not evidence either way |

## What is excluded (WO answers Q4)

Pure software values (ports, timeouts, retries, page/cache sizes, UI pixels, HTTP status codes, string
length limits, logging); 0 and 1 in index, loop and boolean positions only (a `Z0` or a zero offset is a
row); sign and emptiness guards (`x <= 0`, `Field(gt=0)`); counters; tool-slot identifiers; exact unit
factors (25.4; 60 next to time names; 1000 next to metre/second names; full pi). An approximate factor
(25 or 25.0 next to inch arithmetic, 3.14) is a row, flagged. The number in `<expr> or <number>` is not a
boolean position: it is a fallback value and a row, flagged, because `or` also replaces a legitimate 0.
Only an epsilon (0 < abs value < 1e-6, e.g. `or 1e-9`) stays excluded, as a zero-division guard. Every exclusion is in `_EXCLUDED.csv`.

## Reader trace (WO answers Q5)

Static, over `services/api` (tests excluded), `services/blueprint-import`, `services/photo-vectorizer`
and `scripts/`:

- module constant: every name use in its module, in modules that import it, and `mod.NAME` uses;
- class field / dataclass / pydantic default: `.field` reads in modules that name the class, and every
  construction of the class that omits the field (those receive the default);
- function parameter default: the function, and every call that omits the argument;
- JSON value: the modules that name the file or glob its directory (`_LOADERS.csv`), then the reads of
  the key by name in those modules and their importers;
- a literal inside a function: the function.

Dynamic access (`getattr`, `**kwargs`, registry dispatch) is not resolved; such rows say
`untraced: <reason>` and keep the higher tier.

## T1-S1 result (baseline `aac4718f`)

65 files: **1931 rows**, 429 literals excluded (reasons in `T1_S1_EXCLUDED.csv`), **42 untraced**.

| Provenance | Rows |
|---|---|
| UNKNOWN | 1767 |
| PLACEHOLDER | 87 |
| SOURCED_CLAIMED | 77 |
| SOURCED / MEASURED / DERIVED | 0 |

Findings by class:

- **Row 148 (new): a unit label contradicts the stored value.** `app/data/machines.json` stores inch
  figures under `dia_mm`: 9 tools confirmed by their own names (T17 "1/4 in" = 0.25, T129 "1/2 in" = 0.5,
  ...), 53 more exact n/64-inch values as leads, and three tools stored twice with a 1/4 in shank figure
  in inches in one copy and in mm in the other. `util/tool_table.tool_context` maps `dia_mm` to `TOOL_DIA`
  ("Tool diameter in mm") for post templates.
- **Row 149 (new): a cut value is stored where no code reads it.** `data_registry/edition/pro/posts/processors.json`
  is named by no module: its retracts (`G0 Z25`, `G0 Z50`), `safe_z_mm`, tool-change position and
  precisions are never read. Also unreferenced: `cam_core/feeds_speeds` `DEFAULT_MATERIALS` and
  `DEFAULT_FEED_PRESETS`, and `rmos/posts/types.py` `DialectConfig.coord_decimals`.
- **Row 134's class (one quantity stored several ways):** `compression_6mm` helix angle 30 deg in the pro
  `router_bits.json`, 35 deg in the system copy. Possible (alias by name, unconfirmed): `cam/machines.py`
  `bcam_2030a` travel 600 x 900 x 120 mm, Z feed 3000, against `profiles.json` `bcamcnc_2030ca`
  2000 x 3000 x 200 mm, Z feed 5000.
- **Row 146's class (placeholder values):** the system `router_bits.json` says "UPDATE WITH YOUR ACTUAL
  INVENTORY": its 87 values are PLACEHOLDER.
- **Not assigned to a class:** 1 silent `x or <number>` fallback: `cam/post_processor.py` L236 `rpm=rpm or 18000`
  puts a spindle speed into a post when none is given, and also when `rpm` is 0 (the class of row 123, which closed for the acoustic routes only). And 54 silent `.get(key, value)` fallbacks (e.g. `cam/feedtime_l3.py` accel 800,
  jerk 2000, rapid 3000, feed 1200 when a machine dict lacks the key). Whether each one reaches emitted
  G-code is a reader-by-reader question; slice 2 traces their callers.
- `SOURCED_CLAIMED` rows come from module-level references in `rmos/posts/` (GRBL v1.1 wiki, LinuxCNC
  G-code docs, FANUC Series 0i operator's manual). The references name a dialect; none is checked
  against a value here.
