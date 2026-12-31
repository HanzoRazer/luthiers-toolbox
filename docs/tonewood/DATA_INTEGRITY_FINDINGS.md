# Tonewood Library — Data Integrity Findings

> **Status:** Findings record. No code or data file is changed by this document.
> **Raised:** 2026-08-15, during review of the library-consolidation change
> **Currency:** later verified corrections to the library live in [VERIFICATION_LOG.md](VERIFICATION_LOG.md). Where this 2026-08-15 record and that log disagree on a corrected figure, the verification log is the current record.
> **Scope note:** §1–§2 are defects in `wood_species.json`, not in these documents.
> Promoting them to `docs/remediation/REPOSITORY_DEFECT_REGISTER.md` or the
> execution queue is an owner decision and is deliberately **not** done here.

---

## 1. Janka hardness matches the density formula for 422 of 473 species — CONFIRMED

**File:** `services/api/app/data_registry/system/materials/wood_species.json` v4.0.0
**Dataset revision:** blob `2c1f8856580ab4ba3f7072cee02ed8b045b129a2` (file last changed in `9dedda4a11878e80028f68d3d5b447f4eab09938`)
**Field:** `physical.janka_hardness_lbf`
**Formula source:** `janka_from_density` in `scripts/bulk_import_wood_species.py`:

```
return round(0.00355 * (density_kgm3 ** 1.85))
```

**Comparison rule** (reproduced 2026-12-31 for PR #608): a stored value matches
the implementation when it equals that rounded result. That is the same 422/473
count as the documented C-02 rule in [VERIFICATION_LOG.md](VERIFICATION_LOG.md)
of equality to within 3 lbf. No species was missing density or Janka.

**Result:** **422 of 473** stored Janka values match the implementation. A
formula match is not verified provenance.

The remaining **51** stored values do not match. Four of those 51 records carry
`_hardness_source: wood_database_meier` (`mahogany_honduran`,
`rosewood_east_indian`, `douglas_fir`, `khaya`). The other 47 have no hardness
source field. This record does not treat the 51 as measured.

The alternate form

```
janka_lbf ≈ 1260 × (density_kg_m3 / 1000) ^ 1.85
```

is **approximate**: `0.00355 × 1000^1.85 = 1259.587…`, which rounds to 1260.
The implementation above is the comparison used here.

**Witness** (formula column is `janka_from_density`):

```
species                         rho   janka   formula   match
waddywood                      1430    2441      2441   yes
african_blackwood              1270    1960      1960   yes
lignum_vitae                   1260    1932      1932   yes
gidgee                         1150    1631      1631   yes
australian_buloke              1085    1465      1465   yes
--- does not match the implementation ---
ebony_macassar                 1120    3220      1553   no
ipe                            1100    3510      1502   no
cocobolo                       1095    2960      1490   no
```

**Impact.** Matching and non-matching values share one field and print in one
column, so:

- Hardness rankings across the database are invalid.
- African Blackwood — the benchmark species anchoring four documents in this
  library — is recorded at 1,960 lbf against a published figure near 3,670.
- Australian Buloke, in reality among the hardest woods in commerce, records
  1,465 and is simultaneously described as "hardest Australian".
- Fretboard and bridge recommendation tables ranked on this column mix the 422
  formula-matching values with the 51 non-matching values.
- `services/api/app/materials/recommendation/scorer.py` uses `hardness` as a
  scoring target per instrument role, so the effect is not confined to
  documentation.

**Required handling:** tag a formula-matching Janka value `[DB-E]` unless a
published hardness source is recorded for that field. Do not rank across
formula-matching and independently sourced values. See
[EVIDENCE_STANDARD.md](EVIDENCE_STANDARD.md) §3. Later table marking is in
[VERIFICATION_LOG.md](VERIFICATION_LOG.md) C-02. PR #608 documents this finding;
it does not retag the library documents.

**Not handled:** the data file itself. Correcting it requires sourcing measured
Janka values per the CLAUDE.md attribution policy, or renaming the field to mark
it as derived.

---

## 2. Related shape — prior BR-series defects in the same data path

This is the fourth defect found in the tonewood/materials numeric path:

| ID | Defect | State |
|----|--------|-------|
| BR-043 | Radiation-ratio unit scale | Fixed, merged (#245) |
| BR-044 | Frontend radiation-ratio rating collapse | Confirmed defect |
| BR-045 | `specific_moe` published unit (`c²/10⁶`) | Fixed, merged (#247) |
| **This** | `janka_hardness_lbf` matches the density formula for 422 of 473 records | **Raised, unqueued** |

The recurring pattern is a derived value stored in a field that reads as
measured. Worth considering a general remedy — an explicit `_source` marker per
numeric field, which the CLAUDE.md wood-species policy already mandates for
shrinkage and density but not for hardness.

**Note on the acoustic convention:** the radiation ratios computed in this
library (`R = c/ρ`) were checked against `scorer.py` and agree with the
post-BR-043 runtime convention. No further drift found there.

---

## 3. Documentation defects recorded during the 2026-08-15 consolidation

These corrections were made during the 2026-08-15 library-consolidation change.
This findings record, added by PR #608, documents that earlier review. PR #608
does not re-apply those edits.

| # | Document | Defect | Correction |
|---|----------|--------|-----------|
| 1 | mahogany_alternatives | Recommends *Khaya* as a mahogany substitute with no regulatory note, while the cited source records it CITES App II since 2023-02-23 | CITES status added; substitution matrices annotated |
| 2 | cites_alternatives | "Bocoa prouacensis — **denser than African Blackwood**", the document's #1 key finding, is false on its own numbers (D12 1.20 vs 1.27) and on the catalog's (1.31 vs 1.33) | Claim withdrawn and corrected |
| 3 | cites_alternatives | D12 values disagree with `tonewood_catalog_cirad_high_density.md` for the same species (Bocoa 1.20/N=26 vs 1.31/N=11; *S. panacoco* 1.11/N=27 vs 1.29/N=10) | Aggregation mismatch flagged; catalog marked authoritative |
| 4 | cites_alternatives | *Pterocarpus erinaceus* labelled "African Padauk"; the database records African Padauk as *P. soyauxii*, `not_listed` | Corrected to African Rosewood / Kosso |
| 5 | cites_alternatives | Blanket "as of 2019 finished musical instruments are exempt from CITES" stated above a table of Appendix I species | Scoped to Appendix II; Appendix I exclusion stated |
| 6 | blackwoods_african_vs_malaysian | "Malaysian Blackwood" presented as *Acacia melanoxylon* with values that are exactly the `tasmanian_blackwood` record; no `malaysian_blackwood` entry exists in the database | Species identified as Tasmanian Blackwood; nomenclature correction added |
| 7 | blackwoods_african_vs_malaysian | "botanically unrelated species" contradicted by the document's own table (both Fabaceae) | Corrected to different genera, same family |
| 8 | blackwoods / acacia / glassy | Data source cited as `docs/audit-sources/tap_tone_pi/...`, an external repo with no coupling to this one | Repointed at the in-repo canonical path |
| 9 | acacia_family | "Tasmanian, Malaysian and Australian Blackwood are all *A. melanoxylon*" contradicted by two distinct database records with 2.1× different Janka | Corrected |
| 10 | acacia_family | Cross-references to `docs/tonewood_*.md` broken by this change's own move | Repointed |
| 11 | american_hardwoods | "White oak is lighter than red oak" — white oak 770, red oak 700 | Corrected |
| 12 | american_hardwoods | "Pignut and Shagbark hickory are denser than Pau Ferro (880)" — they are 835 and 800 | Corrected |
| 13 | american_hardwoods | Honey Mesquite described as invasive in TX/NM/AZ, which is its native range | Corrected to encroaching native |
| 14 | american_hardwoods | "Persimmon is the only American *Diospyros*" — *D. texana* is also native | Corrected |
| 15 | american_hardwoods | "Chinaberry is the only Meliaceae growing wild in North America" — *Swietenia mahagoni* is native to south Florida | Corrected |
| 16 | american_hardwoods | "Sweet Chestnut" (*Castanea sativa*, European) listed under "American Chestnut"; *C. dentata* exists in the database and was omitted | Both corrected |
| 17 | american_hardwoods | "Texas Ebony has the highest MOE of any American hardwood (16.54)" — Black Ironwood, Florida-native, is 20.46 in this same library | Scoped |
| 18 | american_hardwoods | Tier 5 "Ebony Range (1,000+ kg/m³)" lists species at 965 and 950 | Corrected |
| 19 | american_hardwoods | Chinaberry, Red Mulberry absent from the cited database yet given values; Catalpa given 420 against a database value of 460 | Sources labelled, values reconciled |
| 20 | mahogany_alternatives | Okoume "380–430 kg/m³" and "CIRAD D12 0.49–0.50" (= 490–500) in the same subsection | Reconciled |
| 21 | mahogany_alternatives | Okoume, Ayous, Abachi given as trade names for one species; Ayous/Abachi are *Triplochiton scleroxylon*, a different family | Corrected |
| 22 | mahogany_alternatives | "Jacaranda ... completely unexplored for guitars" without noting Jacaranda is the Brazilian trade name for *Dalbergia nigra* | False-friend note added |
| 23 | cypress_brief + american_hardwoods | Bald Cypress called "the traditional flamenco wood" while the cypress brief's own table assigns that to Mediterranean cypress | Corrected; database `tone_character` conflict recorded in §5 |
| 24 | cypress_brief | Sound speed given as "3384–4413" with no derivation; 4413 is the only value the inputs support | Unsupported figure removed |
| 25 | extreme_density (both) | Hardness rankings and "hardest"/"stiffest" superlatives built on the mixed measured/synthetic Janka column | Rankings scoped or withdrawn |
| 26 | README | Species counts disagreed with the documents indexed (129 vs "300+ unique taxa") | Reconciled |
| 27 | all | Lignum Vitae (*Guaiacum*) listed as an alternative with no note that the genus is CITES Appendix II | Noted |

---

## 4. Deliberately not done

- **August 15 consolidation left seven moved documents unedited.** That record
  said they were pure renames (R100) in the consolidation change, marked
  *unreviewed* in the README, and not standard-conformant. The current README
  index does not carry that *unreviewed* mark. PR #608 does not edit those seven
  documents and does not retrofit the README to restore the historical mark.
  Bringing documents to [EVIDENCE_STANDARD.md](EVIDENCE_STANDARD.md) remains
  follow-up work.
- **`wood_species.json` is unchanged.** §1 is a data defect; PR #608 is a
  documentation change.
- **No queue or register entry was created.** §1 and §2 are written up here so the
  finding is not lost; deciding whether they become BR-series items belongs to
  the owner.
- **The `cypress_bald` database `tone_character` field** — recorded as
  "quintessential flamenco tonewood" — appears to be the origin of finding 23 and
  is likely wrong: the flamenco tradition is Mediterranean cypress
  (*Cupressus sempervirens*). Left unchanged; noted for the same reason.
