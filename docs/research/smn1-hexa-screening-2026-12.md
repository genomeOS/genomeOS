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

## Source and reading record

Europe PMC and PubMed were searched for carrier-screening programmes that report a denominator and a
carrier count: `TITLE:"spinal muscular atrophy" AND TITLE:carrier`, `TITLE:"Tay-Sachs" AND TITLE:carrier`,
and their abstract-level counterparts. Every row was checked against the paper, either its readable
full text or its abstract; `reading_level` says which per row.

| target | rows | sources | full text | abstract |
|---|---:|---:|---:|---:|
| SMN1 | 20 | 14 | 15 | 5 |
| HEXA | 7 | 6 | 3 | 4 |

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

**The Sugarman rows overlap.** The pan-ethnic total includes the six ethnic groups plus 2,798
mixed/other and 17,235 “not provided”. Six groups sum to 48,438; the pan-ethnic row alone is 68,471.
Do not pool.

**Thirteen programmes outside Sugarman**, all in defined regions: Taiwan 107,611; Gansu (Lanzhou)
39,647; Dongguan 35,145; Shenzhen 22,913; Chongqing 17,926; Ningde (Fujian) 6,035; Victoria (Australia)
11,988; Bangkok 181; Nanjing 13,069; Shanghai 4,719; Liuzhou 4931; Riyadh 4,198; Seoul 1,581.

**Two rows are convenience samples, not screening programmes:** Riyadh (university and military-college
volunteers, aged 18-25) and Seoul (anonymous donated cord-blood samples). They carry
`design_class = convenience` so a scorer can filter them out.

**Three source inconsistencies are recorded in the row notes, not smoothed over:**
- Gansu 2024: its yearly pre-pregnancy counts sum to 7,224, not the printed 7,231; its printed CI
  (0.86–2.8%) is implausibly wide and is not used.
- Ningde 2025: its own Table 5 “this study” row prints 6,032 / 99 / 1.67, while the primary tables and
  text say 6,035 / 100 / 1.66. The primary numbers are used.
- Archibald 2018: the abstract says 12,000 individuals screened; its Table 2 sums to 11,988 tested for
  SMA (1 copy 241, 2 copies 10,907, 3 copies 833, 4 copies 7). `n_tested` is 11,988. The table prints
  2.00% for the 1-copy row while the text prints 2.01%.

## HEXA: what the rows carry

A Tay-Sachs carrier has a HEXA allele that abolishes hexosaminidase A activity. Screening defines it by
enzyme activity, DNA, or both, and the count depends on that definition: enzyme testing also flags
**pseudodeficiency alleles** (p.R247W, p.R249W, p.N196S).

- **New York 2010** excludes p.R247W and p.R249W from its combined frequency: 37/1,015 (100% Ashkenazi
  Jewish) and 69/2,198 (all screenees) — the two rows are a subset pair and must not be pooled.
- **New England 2007** counts 38 carriers after c.587A>G p.N196S is treated as benign (43
  enzyme-defined; maximal deleterious frequency 1 in 73 vs raw 1 in 65).
- **Australia 2012** is the largest single programme: 7,756 Sydney and Melbourne high-school students,
  253 carriers, 1 in 31 (3.26%; 95% CI 2.89–3.68).
- **Madison 2000** (1,599; 65) and **US multi-site 2009** (1,036; 35, platelet assay) are abstract-level.
- **Montreal 1996** (14,844; 521; 1 in 28) has no publisher DOI — `source_doi` is blank for that row
  only; the PMID is 8808593 and the PMC id is PMC1914789.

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

`python -m pytest tests/test_smn1_hexa_screening_reference.py -q` — 18 tests: row counts, closed
vocabularies, arithmetic, confidence intervals, the Sugarman adjusted-vs-observed distinction, the
subset pair, the missing DOI, and two refusal cases.

Built from `pilot/genomeos/build_smn1_hexa_truth_pr.py` in the ledger repo; the row-level quotes and
the search record are there.
