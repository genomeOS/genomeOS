"""SMN1 (spinal muscular atrophy) carrier-screening truth rows — a golden test 3 target (design §8, #47).

    Sugarman EA, Nagan N, Zhu H, et al. Pan-ethnic carrier screening and prenatal diagnosis for spinal
    muscular atrophy: clinical laboratory analysis of >72,400 specimens. Eur J Hum Genet 2012;20:27-32.
    doi:10.1038/ejhg.2011.134
    Su YN, Hung CC, Lin SY, et al. Carrier screening for spinal muscular atrophy (SMA) in 107,611
    pregnant women during the period 2005-2009: a prospective population-based cohort study.
    PLoS One 2011;6:e17067. doi:10.1371/journal.pone.0017067
    ...and twelve further sources; the citation for every row is in the table.

20 rows from 14 screening programmes, one per screened population. Committed because §8's third golden
test needs a target cited at a fixed version, the same way `piel2013.py` fixes golden test 1's and
`carrier_screening.py` (#498) and `thalassaemia_screening.py` (#521) fix the other two targets.

**What a carrier is here.** Every screening programme counts a carrier as a person with **one copy of
SMN1** (copy-number assay: qPCR, MLPA or DHPLC). That test finds carriers with the common deletion and
misses 2+0 and intragenic variants, so the observed proportion is the detected carrier rate, not the
true carrier frequency.

**Two numbers from Sugarman 2012, and why only one of them is `carrier_frequency`.** Its Table 1 gives
the observed 1-copy genotype proportion (Pan-ethnic 1,162/68,471 = 1.70%); its Table 3 gives a
**detection-adjusted a priori carrier frequency** (1 in 54 pan-ethnic, with a 91.2% detection rate).
Those differ by the detection rate. Both are kept: `carrier_frequency` is the observed proportion
(what the screening count measures), and `a_priori_carrier_frequency` and `detection_rate` are the two
columns that turn it back into a true carrier frequency. They are filled for the Sugarman rows (the
only source that prints them) and blank elsewhere.

**Rows overlap in one place.** The Sugarman pan-ethnic total includes the six ethnic groups and 2,798
mixed/other and 17,235 "not provided" people. Do not pool the pan-ethnic row with the group rows.
`part_of` names the broader row a group row is contained in (`us-pan-ethnic` for the six groups), and
`parity_rows()` applies it: it drops the six group rows and returns the 14 that do not overlap (the
pan-ethnic total plus the 13 programmes outside Sugarman; two of the 14 are convenience samples, flagged
by `design_class`).

**Assay and geography.** 18 rows are carrier screening offered to pregnant women or other
reproductive-age individuals in a defined place (Taiwan, Gansu, Dongguan, Shenzhen, Chongqing, Ningde,
Victoria, Bangkok, Nanjing, Shanghai, Liuzhou, and the US groups); 2 are convenience samples (Riyadh
students; Seoul cord blood) and say so in `design_class`.

**Reading level.** 15 rows were read in full text or page images; 5 from the abstract only
(`reading_level = abstract`: Dongguan 2023, Chongqing 2025, Nanjing 2020, Shanghai 2013, Liuzhou 2018).
Where the abstract gives the count and the percentage only, the row says so.

Rows enter the literature-evidence contract as `automated_proposal` / `pending`; `verified_by` is
somebody other than the extractor and is not recorded here.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import pandas as pd

CITATION = "Sugarman 2012 doi:10.1038/ejhg.2011.134; Su 2011 doi:10.1371/journal.pone.0017067; ...14 sources"

REFERENCE_DIR = Path(__file__).resolve().parents[2] / "reference"
DATA_PATH = REFERENCE_DIR / "smn1_screening_truth.csv"

REQUIRED_COLUMNS: tuple[str, ...] = (
    "place_id",
    "place",
    "iso3",
    "part_of",
    "design_class",
    "design_detail",
    "n_tested",
    "carriers",
    "carrier_frequency",
    "frequency_source",
    "ci_lower",
    "ci_upper",
    "a_priori_carrier_frequency",
    "detection_rate",
    "source_pmid",
    "source_doi",
    "reading_level",
    "note",
)

#: The closed design vocabulary of `docs/literature-evidence-curation.md`. Two are used here.
DESIGN_CLASSES: frozenset[str] = frozenset(
    {
        "population_random",
        "healthy_reference",
        "clinical_case",
        "clinical_control",
        "newborn_screening",
        "carrier_screening",
        "convenience",
    }
)

READING_LEVELS: frozenset[str] = frozenset({"full_text", "abstract"})

#: `computed` throughout: carrier_frequency is carriers / n_tested. The printed percentage is in `note`.
FREQUENCY_SOURCES: frozenset[str] = frozenset({"published", "computed"})


def read_truth_rows(path: Path = DATA_PATH) -> pd.DataFrame:
    """Load and validate the truth table at `path`."""
    if not path.exists():
        raise FileNotFoundError(f"{path} is missing")
    frame = pd.read_csv(path, keep_default_na=True)
    missing = [column for column in REQUIRED_COLUMNS if column not in frame.columns]
    if missing:
        raise ValueError(f"{path} is missing required columns: {', '.join(missing)}")
    if frame.empty:
        raise ValueError(f"{path} is empty")

    unknown_designs = sorted(set(frame["design_class"]) - DESIGN_CLASSES)
    if unknown_designs:
        raise ValueError(f"unknown design_class values: {', '.join(unknown_designs)}")
    unknown_levels = sorted(set(frame["reading_level"]) - READING_LEVELS)
    if unknown_levels:
        raise ValueError(f"unknown reading_level values: {', '.join(unknown_levels)}")
    unknown_sources = sorted(set(frame["frequency_source"]) - FREQUENCY_SOURCES)
    if unknown_sources:
        raise ValueError(f"unknown frequency_source values: {', '.join(unknown_sources)}")

    if frame["place_id"].duplicated().any():
        duplicated = sorted(frame.loc[frame["place_id"].duplicated(), "place_id"])
        raise ValueError(f"duplicate place_id values: {', '.join(duplicated)}")
    if (frame["carriers"] > frame["n_tested"]).any():
        raise ValueError("carriers exceeds n_tested in at least one row")
    if (frame["carriers"] < 0).any() or (frame["n_tested"] <= 0).any():
        raise ValueError("counts out of range")
    if not ((frame["carrier_frequency"] >= 0) & (frame["carrier_frequency"] < 1)).all():
        raise ValueError("carrier_frequency must be a proportion in [0, 1)")

    expected = frame["carriers"] / frame["n_tested"]
    if (frame["carrier_frequency"] - expected).abs().max() > 1e-5:
        raise ValueError("carrier_frequency does not equal carriers / n_tested")
    for column in ("ci_lower", "ci_upper"):
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    inside = frame.dropna(subset=["ci_lower", "ci_upper"])
    if not ((inside["ci_lower"] < inside["carrier_frequency"]) & (
            inside["carrier_frequency"] < inside["ci_upper"])).all():
        raise ValueError("carrier_frequency outside its own confidence interval")
    if frame["source_pmid"].isna().any() or frame["source_doi"].isna().any():
        raise ValueError("every row must carry a PMID and a DOI")
    return frame


@lru_cache(maxsize=1)
def truth_rows() -> pd.DataFrame:
    """One row per screened population: counts, observed frequency, design, citation."""
    return read_truth_rows(DATA_PATH)


def parity_rows(frame: pd.DataFrame | None = None) -> pd.DataFrame:
    """The rows golden test 3 scores against: the 14 rows with no `part_of` parent also in the frame.

    The six Sugarman group rows are inside the pan-ethnic total, so they are dropped and the
    pan-ethnic row is kept. The 14 that remain are that row plus the 13 programmes outside Sugarman;
    two of them are convenience samples (`design_class == "convenience"`), which a scorer can filter.
    """
    frame = truth_rows() if frame is None else frame
    present = set(frame["place_id"])
    keep = frame["part_of"].isna() | ~frame["part_of"].isin(present)
    return frame.loc[keep].reset_index(drop=True)
