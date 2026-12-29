# SMN1 and HEXA carrier-screening truth for golden test 3 — December 2026

**Implementation target:** the two remaining targets of §8's third golden test, after CFTR (#498) and
β-thalassaemia (#521), recorded on [#47](https://github.com/genomeOS/genomeOS/issues/47).

**Scientific objective:** reproduce screening-derived carrier frequencies for spinal muscular atrophy
(SMN1) and Tay-Sachs disease (HEXA) from healthy-reference panel data, the test that exercises the
§7.1 ascertainment correction. **Measurable output:** two frozen truth tables — 20 SMN1 rows from 14
screening programmes, 7 HEXA rows from 6 — with design, counts, frequency, citation and reading level.
**Engineering boundary:** two reference modules and two CSVs, no inference, no surface, no serving
change. **Assumptions and consumers:** rows enter the literature-evidence contract as
`automated_proposal` / `pending`; `verified_by` is independent of the extractor.

**Revised 2026-12-21 after the 2026-12-19 review** (bschilder, CHANGES_REQUESTED). Changes are listed
under "What the review changed".

## Source and reading record

Europe PMC and PubMed were searched for carrier-screening programmes that report a denominator and a
carrier count. Every row was checked against the paper, either its readable full text or its abstract;
`reading_level` says which per row.

| target | rows | sources | full text | abstract |
|---|---:|---:|---:|---:|
| SMN1 | 20 | 14 | 15 | 5 |
| HEXA | 7 | 6 | 5 | 2 |

## SMN1: what the rows carry, and the one distinction that changes scoring

**A carrier is a person with one copy of SMN1** on a copy-number assay (qPCR, MLPA or DHPLC). That assay
detects the common deletion; it misses the 2+0 genotype and intragenic variants.

**Sugarman 2012 prints two different numbers**, and they must not be confused:

- the **observed 1-copy genotype frequency** — 1,162 of 68,471 pan-ethnic, 1.70% (Table 1);
- the **detection-adjusted a priori carrier frequency** — 1 in 54 pan-ethnic, at a 91.2% detection rate
  (Table 3).

`carrier_frequency` is the observed proportion. `a_priori_carrier_frequency` and `detection_rate` are
the two columns that turn it into the true carrier frequency; they are filled for the seven Sugarman
rows (the only source that prints them) and blank elsewhere. Do not compare a model's carrier-frequency
estimate to the observed 1.70% without the detection correction, and do not read 1/54 as the count.

**The 36 are false positives outside the 1,162.** Sugarman's 1-copy counts do not include them: the
paper gives PPV = 1,162/(1,162+36) = 97%. They came from Hispanic (20), Ashkenazi Jewish/Caucasian (9)
and not-provided (7) samples only. The note says so on the four applicable rows; the Asian, Asian
Indian and African American rows must not mention them.

**The Sugarman rows overlap.** The pan-ethnic total includes the six ethnic groups plus 2,798
mixed/other and 17,235 “not provided”. Six groups sum to 48,438; the pan-ethnic row alone is 68,471.
`part_of` is `us-pan-ethnic` for the six group rows, and `parity_rows()` applies it: it drops the six
group rows and returns the 14 non-overlapping rows (the pan-ethnic total plus the 13 programmes
outside Sugarman; two of the 14 are convenience samples, flagged by `design_class`).

**Thirteen programmes outside Sugarman**, all in defined regions: Taiwan 107,611; Gansu (Lanzhou)
39,647; Dongguan 35,145; Shenzhen 22,913; Chongqing 17,926; Ningde (Fujian) 6,035; Victoria (Australia)
11,988; Bangkok 181; Nanjing 13,069; Shanghai 4,719; Liuzhou 4931; Saudi Arabia 4,198; Seoul 1,581.

**Two rows are convenience samples, not screening programmes:** Saudi Arabia (university and
military-college volunteers, aged 18-25) and Seoul (anonymous donated cord-blood samples). They carry
`design_class = convenience` so a scorer can filter them out. The Saudi paper says only “university and
military college students” in Saudi Arabia — the earlier “Riyadh” place came from the authors'
affiliation and is corrected.

**Three source inconsistencies are recorded in the row notes, not smoothed over:**
- Gansu 2024: its yearly pre-pregnancy counts sum to 7,224, not the printed 7,231; its printed CI
  (0.86–2.8%) is implausibly wide and is not used. Its tables run to April 2023 while the methods say
  31 March 2023.
- Ningde 2025: its own Table 5 “this study” row prints 6,032 / 99 / 1.67, while the primary tables and
  text say 6,035 / 100 / 1.66. The primary numbers are used. Dates: abstract says Feb 2022, methods and
  Table 1 say Jan 2022.
- Archibald 2018: the abstract says 12,000 individuals screened; its Table 2 sums to 11,988 tested for
  SMA (1 copy 241, 2 copies 10,907, 3 copies 833, 4 copies 7). `n_tested` is 11,988. The table prints
  2.00% for the 1-copy row while the text prints 2.01%. Read from the author's accepted manuscript PDF
  (Table 2).

## HEXA: what the rows carry

A Tay-Sachs carrier has a HEXA allele that abolishes hexosaminidase A activity. Screening defines it by
enzyme activity, DNA, or both, and the count depends on that definition: enzyme testing also flags
**pseudodeficiency alleles** (p.R247W, p.R249W).

**`assay` says how the carrier was defined:**

| assay | rows | programmes |
|---|---:|---|
| `dna_confirmed` | 2 | New York 100% AJ; New York all screenees |
| `enzyme_defined` | 4 | Madison; New England; US multi-site; Montreal |
| `unknown` | 1 | Australia (the paper does not say) |

**Golden test 3 scores against the DNA-confirmed rows, de-overlapped by `part_of`** — `parity_rows()`
returns one row: New York all screenees (69/2,198). Two rows are DNA-confirmed; the 100% Ashkenazi
Jewish row is `part_of` the all-screenees row, which is in the same frame, so it is dropped. Only a
DNA-based carrier count measures the same thing as a variant-based estimate; the enzyme-defined rows
are kept and labelled, not pooled with it.

- **New York 2010** excludes p.R247W and p.R249W from its combined frequency: 37/1,015 (100% Ashkenazi
  Jewish) and 69/2,198 (all screenees) — a subset pair; `part_of` marks the smaller as inside the
  larger.
- **New England 2007**: full text: 43 enzyme-defined carriers = 1:65; “If c.587A>G p.N196S is included
  as a benign sequence variant, the number of enzyme-defined carriers is reduced to 38”, giving the
  maximal deleterious frequency 1:73. Recorded: 38 carriers / 2,783.
- **Australia 2012** is the largest single programme: 7,756 Sydney (1995–2011) and Melbourne
  (1998–2011) high-school students, 253 carriers, 1 in 31 (3.26%; 95% CI 2.89–3.68). Assay unknown.
- **Madison 2000**: full text, Results: “The MCTSSP tested 1599 individuals between 1978 and 1999, and
  detected 65 TSD carriers (Table 1).”
- **US multi-site 2009** (1,036; 35, platelet assay; enzyme-defined) is abstract-level.
- **Montreal 1996** (14,844; 521; 1 in 28; enzyme-defined; no publisher DOI) — PMID 8808593, PMC1914789.

## What the review changed

Must fix, all applied:

1. **HEXA assay added.** Four rows were enzyme-defined carriers. `assay` now labels all seven:
   dna_confirmed 2, enzyme_defined 4, unknown 1, and the note and module say golden test 3 scores
   against the DNA-confirmed rows (`parity_rows()`).
2. **New England's 38 is printed in the full text** — quoted above; `reading_level` full_text. The PR
   text had wrongly called p.N196S a pseudodeficiency allele; the note now says the paper calls it a
   benign variant. (The pseudodeficiency alleles are p.R247W and p.R249W.)
3. **Sugarman note corrected**: the 36 are false positives outside the 1,162 (PPV 1,162/(1,162+36) =
   97%), from Hispanic (20), AJ/Caucasian (9) and not-provided (7) samples; sentence removed from the
   three rows it does not apply to.
4. **Madison's numbers are from the full text** (quote above): reading_level full_text and the quote in
   the note.

Should fix: Victoria is full_text from the author's accepted manuscript PDF; Saudi place fixed; `part_of`
column added to both tables; loaders allow a zero-carrier row.

Minor: Ningde dates, Australia spans, Gansu dates, Lew assay = unknown.

## Second review (2026-12-28)

bschilder verified the four fixes and asked for one more: `parity_rows()` returned both New York
rows, and the 100% Ashkenazi Jewish row is `part_of` the all-screenees row, so golden test 3 would
count 1,015 screenees and 37 carriers twice. `parity_rows()` now applies `part_of`: it drops a row
whose target is also in the frame and returns one row, New York all screenees (69/2,198). The test
asserts the returned set is non-overlapping. SMN1 got the equivalent helper: `parity_rows()` drops
the six Sugarman group rows and returns the 14 non-overlapping rows.

## What is not in these tables

- **Incidence-derived frequencies.** The Quebec French-Canadian 2020 paper (PMID 32302469) derives
  1 in 234 from seven cases with Hardy-Weinberg; there is no tested denominator and no counted carrier
  numerator, so it is refused. The same applies to newborn-screening incidence generally.
- Carrier frequencies predicted from allele frequencies (e.g. the 2019 pan-ethnic clinical-lab paper,
  PMID 31293106) rather than counted from screening.
- Enzyme-positive rates in which most positives were not confirmed (New York minority population,
  PMID 27362553).
- A 2023 Zhaoqing study (5,200; 75) whose methods are near-identical to Ningde 2025 (same mean age and
  wording); held until its provenance is clear.
- Reviews, guidelines and narrative chapters.

## Reproduce

`python -m pytest tests/test_smn1_hexa_screening_reference.py -q` — 25 tests: row counts, closed
vocabularies, arithmetic, confidence intervals, the Sugarman adjusted-vs-observed distinction, the
assay classes and parity subset, `part_of`, the corrected notes, the missing DOI, zero-carrier
tolerance and two refusal cases.

Built from `pilot/genomeos/build_smn1_hexa_truth_pr.py` and revised by
`revise_smn1_hexa_truth_pr.py` in the ledger repo; the row-level quotes and search record are there.
