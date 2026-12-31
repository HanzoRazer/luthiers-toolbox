# Tonewood Reference Library

Comparative analyses of wood species for lutherie applications.

> **Verification status (2026-11-14).** These documents are research notes, not a verified dataset. A review found estimated values presented as measured, misquoted CIRAD figures, wrong botanical identities and stale CITES statuses. Corrections made so far, the checks behind them and the open issues are in [VERIFICATION_LOG.md](VERIFICATION_LOG.md). Read it before citing any number from this folder.
>
> Evidence classes and claim discipline are in [EVIDENCE_STANDARD.md](EVIDENCE_STANDARD.md). Data defects recorded during the 2026-08-15 library review are in [DATA_INTEGRITY_FINDINGS.md](DATA_INTEGRITY_FINDINGS.md).

---

## Catalogs

| Document | Species | Focus |
|----------|:-------:|-------|
| [tonewood_catalog_cirad_high_density.md](tonewood_catalog_cirad_high_density.md) | 157 | CIRAD database — all taxa with mean D12 ≥0.95 g/cm³ (regenerated from the CSV) |
| [tonewood_cites_alternatives_rosewood_ebony_range.md](tonewood_cites_alternatives_rosewood_ebony_range.md) | ~120 | CITES-free substitutes (800–1,200 kg/m³) |
| [tonewood_mahogany_alternatives_comprehensive.md](tonewood_mahogany_alternatives_comprehensive.md) | ~53 | **Deep-dive mahogany alternatives (450–700 kg/m³)** — CIRAD + web research |
| [tonewood_american_hardwoods_comprehensive.md](tonewood_american_hardwoods_comprehensive.md) | ~70 | **Domestic species guide** — all density tiers, zero imports |
| [tonewood_viability_emerging_species.md](tonewood_viability_emerging_species.md) | — | Emerging/exploratory species assessment |

---

## Species Comparisons

### Density Classes

| Document | Focus |
|----------|-------|
| [tonewood_comparison_extreme_density_glassy_character.md](tonewood_comparison_extreme_density_glassy_character.md) | **Canonical** — 65 species ≥950 kg/m³: tiers, regional summary, acoustics, recommendations, CIRAD cross-reference |
| [tonewood_comparison_extreme_density_annotated.md](tonewood_comparison_extreme_density_annotated.md) | *Secondary* — kept for thermal and CNC-machining tables only; its rankings are superseded |
| [tonewood_comparison_blackwoods_african_vs_malaysian.md](tonewood_comparison_blackwoods_african_vs_malaysian.md) | African (1,270) vs "Malaysian" (640) — glassy vs warm; Malaysian identity unverified |

### Families

| Document | Focus |
|----------|-------|
| [tonewood_comparison_acacia_family_blackwoods_koa.md](tonewood_comparison_acacia_family_blackwoods_koa.md) | Acacia + Albizia (Koa, Blackwoods, Monkeypod, Mugavu) |
| [tonewood_comparison_mahogany_koa_family.md](tonewood_comparison_mahogany_koa_family.md) | Mahogany and Koa family |
| [tonewood_comparison_rosewoods_ebonies_mesquite.md](tonewood_comparison_rosewoods_ebonies_mesquite.md) | Rosewoods + Ebonies + Honey Mesquite |

### Applications

| Document | Focus |
|----------|-------|
| [tonewood_comparison_acoustic_top_woods.md](tonewood_comparison_acoustic_top_woods.md) | Soundboard species (spruce, cedar, etc.) |
| [tonewood_comparison_cherry_mahogany_walnut_mesquite.md](tonewood_comparison_cherry_mahogany_walnut_mesquite.md) | Body woods — warm-mid cluster |

### Regional

| Document | Focus |
|----------|-------|
| [tonewood_comparison_african_hardwoods_angolan_species.md](tonewood_comparison_african_hardwoods_angolan_species.md) | Angolan species survey |
| [tonewood_comparison_african_hardwoods_mugavu.md](tonewood_comparison_african_hardwoods_mugavu.md) | Mugavu as mahogany alternative |

---

## Briefs

| Document | Focus |
|----------|-------|
| [cypress_back_sides_brief.md](cypress_back_sides_brief.md) | Bald Cypress as a back/sides wood for cuatros, mandolins and lutes |

---

## Standards and findings

| Document | Purpose |
|----------|---------|
| [EVIDENCE_STANDARD.md](EVIDENCE_STANDARD.md) | Evidence classes, required headers, language discipline, acoustic conventions, regulatory rules |
| [DATA_INTEGRITY_FINDINGS.md](DATA_INTEGRITY_FINDINGS.md) | 2026-08-15 data-defect record for `wood_species.json` and the library review |
| [VERIFICATION_LOG.md](VERIFICATION_LOG.md) | Later verified corrections, checks, and open issues |
| [CITES_STATUS.md](CITES_STATUS.md) | CITES statuses used by the verification pass |

---

## Data Sources

- `wood_species.json` v4.0.0 (473 species; 422 stored Janka values match `janka_from_density` in `scripts/bulk_import_wood_species.py`. A formula match is not verified provenance — see [VERIFICATION_LOG.md](VERIFICATION_LOG.md) C-02 and [DATA_INTEGRITY_FINDINGS.md](DATA_INTEGRITY_FINDINGS.md) §1)
- `luthier_tonewood_reference.json` v1.0.0
- CIRAD Wood Density Database (Vieilledent et al. 2018)
- The Wood Database (Eric Meier)

## Tools

- `scripts/gen_cirad_high_density_catalog.py` — regenerates the CIRAD high-density catalog from the CSV
- `scripts/check_tonewood_fpl_values.py` — checks density, SG (G₁₂), Janka, MOE, MOR, shrinkage, sound speed, impedance, E/ρ and radiation ratio against FPL GTR-282 for the 119 document names it maps (strict; an alias that does not resolve fails the run; range cells are listed, not compared; `--fix` rewrites numbers only and then re-checks). Species FPL does not cover are not checked, and neither is prose (see `VERIFICATION_LOG.md`, C-11)
- `scripts/extract_fpl_gtr282_tables.py` — rebuilds `docs/reference/fpl-gtr282/fpl_gtr282_species_tables.csv` from the FPL PDFs
- `scripts/check_tonewood_cirad_citations.py` — checks CIRAD D12/N citations against the CSV (`--fix` rewrites mismatches). Coverage is partial: only table rows that name an italic binomial and give a single D12 value, plus "N specimens" written exactly that way. Ranges and prose counts such as "39 CIRAD specimens" are not checked, so "0 mismatches" is not a full audit (see `VERIFICATION_LOG.md`, C-05 and C-10)
