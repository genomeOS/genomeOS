# Thalassaemia carrier-screening truth for golden test 3 — December 2026

**Implementation target:** the truth side of §8's third golden test for β-thalassaemia, admitted on
[#515](https://github.com/genomeOS/genomeOS/issues/515) and recorded on
[#47](https://github.com/genomeOS/genomeOS/issues/47). This note adds the target data and its checks; it
does not add the comparison, which needs an estimate to compare against.

**Scientific objective:** reproduce screening-derived β-thalassaemia carrier frequencies from
healthy-reference panel data, which is the only §8 test that exercises the §7.1 ascertainment correction.
**Measurable output:** a frozen, versioned truth table of 123 rows with a declared design, phenotype
class, radius rule and citation for every row. **Engineering boundary:** a reference module and a CSV, no
inference, no surface, no serving-path change. **Assumptions and consumers:** the rows enter the
literature-evidence contract as `automated_proposal` / `pending`; `verified_by` is blank and independent
of the extractor.

## Source and reading record

The rows are the promotable set of the historical-surveys ledger (879 rows, 20 countries, 1925–2021).
A row is promotable when the source prints a denominator, a count and a percentage that recomputes
from them — `count_basis: reported`, nothing derived, nothing rounded back, nothing reconstructed.
For thalassaemia that is **142 rows**.

Nineteen of the 142 were refused before this table:

| refused | rows | why |
|---|---:|---|
| no coordinate | 12 | place was an aggregate or named several places (All Guangdong, area totals, a list of provinces) |
| disease ascertainment cannot be excluded | 4 | clinical case series |
| no readable sampling design | 3 | the source does not say who was sampled |

**123 rows**, from **16 sources**, in **8 countries**: India 84, China 21, Iraq 7, Cyprus 4, Greece 3,
Italy 2, Malaysia 1, Oman 1. Dates 1951–2019.

**Reading level.** 122 rows were read in full text or page images (the ledger's verification record
says which). One row, `GR-1992-GREECE-BTHAL` (Tegos 1992, PMID 1620378), was read from its PubMed
abstract only, because the full text was not opened. That row says `reading_level = abstract`.

## What the table carries

`genomeos/reference/thalassaemia_screening.py` loads `reference/thalassaemia_screening_truth.csv`:
24 columns — `source_record_id`, `variant_id`, `population_id`, `place`, `iso3`, `lat`, `lon`,
`radius_km`, `radius_rule`, `design_class`, `design_detail`, `assay`, `n_tested`, `carriers`,
`carrier_frequency`, `count_basis`, `date_lower`, `date_upper`, `source`, `source_url`, `source_pmid`,
`source_doi`, `reading_level`, `note`.

The entity key is `phenotype:thalassaemia-trait`, the key decided on #515.

## The properties that change how §8 must be scored

**1. Six assay classes, not one number.** `assay` is the phenotype class as the ledger records it
from the source:

| assay | rows |
|---|---:|
| beta-thalassaemia trait | 90 |
| thalassaemia carrier (alpha or beta combined) | 21 |
| delta-beta thalassaemia | 6 |
| thalassaemia trait | 3 |
| βδ -Thal/ HPFH | 2 |
| beta-thalassaemia carrier | 1 |

Only the β-thalassaemia trait wordings are the same measurement. A combined alpha-or-beta screen is
not comparable to a β-thalassaemia trait rate, and delta-beta and HPFH are other classes. A scorer
must pick a class rather than pool them.

**2. Every count is printed.** `count_basis` is `reported` throughout; `carrier_frequency` is the
printed percentage over 100. The largest gap between it and `carriers / n_tested` is 0.00058, which
is the source's own rounding.

**3. Geography joins the literature registry, not a gazetteer proposal.** `population_id` is a
`literature-…` P0 id carried by `reference/thalassaemia_screening_populations.tsv` — the reviewed
input to the `--literature-populations/--literature-aliases` route added in #516 — and by
`reference/thalassaemia_screening_aliases.tsv`. There are **114** such populations for the 123 rows.
No ambiguous name was snapped to a point: places that did not resolve to a single place were refused.

**4. The radius rule is stated on every row.** `radius_rule` is `half the gazetteer bounding-box
diagonal` for 114 rows; `…of the parent administrative unit that matched (not the named settlement)`
for 6 rows; and `…, floored at 10 km` for 3 rows. No radius is defaulted.

**5. The design mix is recorded per row:** `population_random` 90, `carrier_screening` 30,
`healthy_reference` 3. A screening programme and an old village survey are not the same ascertainment,
and the parity test must not pretend they are.

**6. Some denominators are small.** 19 rows tested fewer than 50 people (all community subgroups of
Madan 2010) and 12 rows report zero carriers. They are printed counts and stay in the table; a scorer
should filter on `n_tested` rather than read a zero from a one-person group as a frequency.

## What is not in this table

- The comparison itself. There is no estimate here to compare the truth rows against.
- A literature route into `CARRIER_OBSERVATIONS_SCHEMA`. #515 explicitly left that open: the carrier
  table's documented sources are adapters, and these rows enter the reference path as golden-test
  truth, not P1 observations.
- Any row derived by reconstructing a count from a printed percentage. Those stay out
  (`frequency_reconstructed` is refused on promotion).

## Reproduce

`python -m pytest tests/test_thalassaemia_screening_reference.py -q` — 16 tests: the row count, the
entity key, the closed vocabularies, the arithmetic, the P0 join, the radius rule, the citation and
reading-level record, and two refusal cases.

Built from `pilot/genomeos/` in the ledger repo (`promotable_evidence.csv`,
`promotable_populations.tsv`, `promotable_geocode.csv`); the generator is
`build_thalassaemia_truth_pr.py` there.
