# Thalassaemia carrier-screening truth for golden test 3 — December 2026

**Implementation target:** the truth side of §8's third golden test for β-thalassaemia, admitted on
[#515](https://github.com/genomeOS/genomeOS/issues/515) and recorded on
[#47](https://github.com/genomeOS/genomeOS/issues/47). This note adds the target data and its checks; it
does not add the comparison, which needs an estimate to compare against.

**Scientific objective:** reproduce screening-derived β-thalassaemia carrier frequencies from
healthy-reference panel data, which is the only §8 test that exercises the §7.1 ascertainment correction.
**Measurable output:** a frozen, versioned truth table of 116 rows with a declared design, phenotype
class, radius rule and citation for every row. **Engineering boundary:** a reference module and a CSV, no
inference, no surface, no serving-path change. **Assumptions and consumers:** the rows enter the
literature-evidence contract as `automated_proposal` / `pending`; `verified_by` is blank and independent
of the extractor.

**Revised 2026-12-21 after the 2026-12-19 review** (bschilder, CHANGES_REQUESTED). The changes are
listed under "What the review changed" below.

## Source and reading record

The rows are the promotable set of the historical-surveys ledger (879 rows, 20 countries, 1925–2021).
A row is promotable when the source prints a denominator, a count and a percentage that recomputes
from them. For thalassaemia that is **142 rows**.

Nineteen of the 142 were refused before this table:

| refused | rows | why |
|---|---:|---|
| no coordinate | 12 | place was an aggregate or named several places (All Guangdong, area totals, a list of provinces) |
| disease ascertainment cannot be excluded | 4 | clinical case series |
| no readable sampling design | 3 | the source does not say who was sampled |

The review added eight further refusals and restored one missing row: **116 rows**, from **13 sources**,
in **7 countries**: India 79, China 21, Iraq 7, Cyprus 4, Greece 2, Italy 2, Oman 1. Sampling years
1951–2012.

**Reading level.** All 116 rows were read in full text, page images or the PMC article page (the ledger's
verification record says which per row).

### The 13 sources

| source | rows | PMID | DOI |
|---|---:|---|---|
| Madan 2010, Indian J Hum Genet | 66 | 20838487 | 10.4103/0971-6866.64941 |
| Guangdong 2014, BMC Public Health | 21 | 25183384 | 10.1186/1471-2458-14-905 |
| Mohanty 2013, J Community Genet | 10 | 23086467 | 10.1007/s12687-012-0114-0 |
| Al-Allawi 2010, East Mediterr Health J (Dohuk) | 6 | 20795420 | 10.26719/2010.16.4.381 |
| Balgir 2010, J Community Genet (Kharia) | 3 | 22460244 | 10.1007/s12687-010-0016-y |
| Cao 1978, J Med Genet (Sardinia) | 2 | 745215 | 10.1136/jmg.15.6.443 |
| Banton 1951, Am J Hum Genet (Cyprus) | 2 | 13171373 | — |
| Ashiotis 1973, Br Med J (Cyprus) | 1 | 4695698 | 10.1136/bmj.2.5857.38 |
| Cin 1984, Acta Haematol (North Cyprus) | 1 | 6419531 | 10.1159/000206518 |
| Stamatoyannopoulos & Fessas 1964, Br Med J | 1 | 14102772 | 10.1136/bmj.1.5387.875 |
| Aksoy 1985, J Med Genet (Turkey) | 1 | 4045955 | 10.1136/jmg.22.4.288 |
| Yahya 1996, East Mediterr Health J (Baghdad) | 1 | — | — |
| Al-Riyami 2001, East Mediterr Health J (Oman) | 1 | 15332742 | — |

## What the table carries

`genomeos/reference/thalassaemia_screening.py` loads `reference/thalassaemia_screening_truth.csv`:
24 columns — `source_record_id`, `variant_id`, `population_id`, `place`, `iso3`, `lat`, `lon`,
`radius_km`, `radius_rule`, `design_class`, `design_detail`, `assay`, `n_tested`, `carriers`,
`carrier_frequency`, `count_basis`, `sampling_year_lower`, `sampling_year_upper`, `source`, `source_url`,
`source_pmid`, `source_doi`, `reading_level`, `note`.

The entity key is `phenotype:thalassaemia-trait`, the key decided on #515.

## The properties that change how §8 must be scored

**1. Five assay classes, not one number; `PARITY_ASSAY` selects the one golden test 3 scores against.**
`assay` is the phenotype class as the ledger records it from the source:

| assay | rows |
|---|---:|
| beta-thalassaemia trait | 85 |
| thalassaemia carrier (alpha or beta combined) | 21 |
| delta-beta thalassaemia | 5 |
| thalassaemia trait | 3 |
| βδ -Thal/ HPFH | 2 |

`PARITY_ASSAY = "beta-thalassaemia trait"` and `parity_rows()` returns those 85 rows: that is the
class golden test 3 scores against. A combined alpha-or-beta screen is not comparable to a
β-thalassaemia trait rate, and delta-beta and HPFH are other classes; the three old `thalassaemia
trait` rows do not name the type. The other four classes stay in the table and are not pooled with
the parity subset.

**2. Counts are printed, or the sum of printed rows.** `count_basis` is `reported` for 111 rows and
`summed` for 5: the four Delhi zones (Table 3 prints only per-school rows) and Karditsa (Table I rows
sum to 61). No count is reconstructed from a rate. `carrier_frequency` is carriers / n_tested; the
largest gap to the printed percentage is 0.00058.

**3. Geography joins the literature registry, not a gazetteer proposal.** `population_id` is a
`literature-…` P0 id carried by `reference/thalassaemia_screening_populations.tsv` — the reviewed
input to the `--literature-populations/--literature-aliases` route added in #516 — and by
`reference/thalassaemia_screening_aliases.tsv`. There are **109** such populations for the 116 rows.
No ambiguous name was snapped to a point: places that did not resolve to a single place were refused.

**4. The radius rule is stated on every row.** `radius_rule` is `half the gazetteer bounding-box
diagonal` for 107 rows; four Dohuk districts use their OSM district boundary (Akre 42.4 km, Amadiya
54.7, Simele 31.4, Zakho 34.3); Sassari province its OSM province boundary (66.7); Oman its Natural
Earth country boundary (674.6); two rows a parent administrative unit (GR-1985-WTHRACE and
Chandnimal); one is floored at 10 km (Bardarash). No radius is defaulted.

**5. The design mix is recorded per row:** `population_random` 94, `carrier_screening` 19,
`healthy_reference` 3. A screening programme and an old village survey are not the same ascertainment,
and the parity test must not pretend they are.

**6. Some denominators are small.** 19 rows tested fewer than 50 people (all community subgroups of
Madan 2010) and 12 rows report zero carriers. They are printed counts and stay in the table; a scorer
should filter on `n_tested` rather than read a zero from a one-person group as a frequency.

**7. Sampling years, not publication years.** `sampling_year_lower`/`sampling_year_upper` are calendar
years taken from the paper's own methods: Dohuk 2006 (15 Jan–15 Jul), Baghdad 1990 (1 May–31 Jul),
Oman 1995 (Oct–Dec), Karditsa 1961–62, Balgir 2000–2004. The old `date_lower`/`date_upper` names were
wrong: those names mean non-negative years before present in the literature-evidence contract.

## What the review changed

Must fix, all applied:

- **Two villages refused.** `IN-2010-LATAGAON-BETATHAL-B` and `IN-2010-RANPUR-BETATHAL-B` are Kharia
  villages in Sundargarh, Odisha, but the gazetteer had matched same-named villages in Madhya Pradesh
  and Rajasthan. No Nominatim hit inside Sundargarh or their blocks (Bargaon, Subdega) exists, so
  they are refused rather than snapped.
- **Four districts and Sassari re-geocoded.** Akre, Amadiya (Imadia), Sumel and Zakho had sat on Dohuk
  city's point (22.7 km). They now use their own OSM district boundaries; Sassari province uses the
  Città Metropolitana boundary instead of the comune.
- **Oman fixed.** Design is `population_random` (two-stage stratified probability household sample),
  sampling is 1995 (not 2001), the point is the country bounding-box centre with a 674.6 km radius
  (not a Sinaw point on a synthetic 2° box), and the PMID is 15332742.
- **Malaysia refused.** 79,535 is the number of samples sent for confirmation (28.3% of 281,125
  screened); 4.9% is a rate among screen-positives.
- **Greece 1992 refused.** Its 3,549 count was reconstructed from a printed rate; no printed count was
  read.
- **Two Mohanty rows refused.** Ludhiana β-trait (375/9,991 = 3.75% against printed 3.96%) and
  Dibrugarh δβ (5/6,816 = 0.07% against printed 0.73%).
- **Two Madan duplicates removed.** `IN-DELHI-2010` and `IN-MUMBAI-2010` duplicated the population_random
  rows; the richer detail and notes were merged into the kept rows.
- **Dates fixed.** Columns renamed to `sampling_year_lower`/`sampling_year_upper`; sampling periods
  taken from the papers for Dohuk, Baghdad, Oman, Karditsa and Balgir.

Should-fix, applied: `count_basis=summed` for the five summed rows; Balgir's actual title and 2010;
Balgir design -> `population_random`; the Guangdong note's combined α/β total is 0.63% (0.12% was one
genotype row); loader-level lat/lon range checks. Minor: truncated labels fixed (Haryana,
Maharashtra), Madan source strings unified (13 works not 16), Mumbai Bohri (3/76, 4.0%) added, Oman
PMID added.

**Left as is, with reason:** Guangdong's 21 rows stay `population_random`. The paper describes a
cross-sectional survey (one district or county randomly sampled per city, 91 hospitals selected by
delivery numbers, pregnant women and husbands at delivery), which is an explicit population survey
design. Say if `carrier_screening` is wanted for antenatal couples.

## Second review (2026-12-28)

bschilder verified the eight fixes row by row and asked for one more item: the five assay classes had
a rule in prose but no code path. Added `PARITY_ASSAY = "beta-thalassaemia trait"` and
`parity_rows()` (85 rows), and the test now asserts that the selector returns only that class and
the count it returns.

## What is not in this table

- The comparison itself. There is no estimate here to compare the truth rows against.
- A literature route into `CARRIER_OBSERVATIONS_SCHEMA`. #515 explicitly left that open: the carrier
  table's documented sources are adapters, and these rows enter the reference path as golden-test
  truth, not P1 observations.
- Any row derived by reconstructing a count from a printed percentage. Those stay out
  (`frequency_reconstructed` is refused on promotion).

## Reproduce

`python -m pytest tests/test_thalassaemia_screening_reference.py -q` — 26 tests: the row count, the
entity key, the closed vocabularies, the arithmetic, the P0 join, the radius rule, the 2026-12-21
revision pins, the citation and reading-level record, and the refusal cases.

Built from `pilot/genomeos/` in the ledger repo (`promotable_evidence.csv`,
`promotable_populations.tsv`, `promotable_geocode.csv`); the generator is
`build_thalassaemia_truth_pr.py`, and the review revision is `revise_thalassaemia_truth_pr.py` there.
