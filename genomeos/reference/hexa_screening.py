"""HEXA (Tay-Sachs disease) carrier-screening truth rows — a golden test 3 target (design §8, #47).

    Lew RM, Proos AL, Burnett L, Delatycki M, Bankier A, Fietz MJ. Tay Sachs disease in Australia:
    reduced disease incidence despite stable carrier frequency in Australian Jews. Med J Aust
    2012;197:652-4. doi:10.5694/mja12.11010
    Scott SA, Edelmann L, Liu L, Luo M, Desnick RJ, Kornreich R. Experience with carrier screening and
    prenatal diagnosis for 16 Ashkenazi Jewish genetic diseases. Hum Mutat 2010;31:1240-50.
    doi:10.1002/humu.21327
    ...and four further sources; the citation for every row is in the table.

7 rows from 6 screening programmes, one per screened population. Committed because §8's third golden
test names HEXA as one of its four targets and the tracker had no candidate for it.

**What a carrier is here.** A Tay-Sachs carrier has a HEXA allele that abolishes hexosaminidase A
activity. Screening programmes define it by enzyme activity (serum or platelet HexA), by DNA, or by
both, and the counts depend on that definition: enzyme testing also flags pseudodeficiency alleles
(p.R247W, p.R249W, p.N196S). Where a paper says how it handled them, the row records the paper's own
final number and the note gives the raw figure:
- New York 2010 excludes p.R247W and p.R249W from its combined carrier frequency (37/1,015; 69/2,198).
- New England 2007 records 38 carriers after c.587A>G p.N196S is counted as benign (43 enzyme-defined).
- Massachusetts 1997 (not in this table) is the same group as New England.

**Overlaps.** The New York 100% Ashkenazi Jewish row (1,015) is a subset of the New York all-screenees
row (2,198): do not pool. The Australia row covers Sydney and Melbourne together.

**One row has no DOI.** The Montreal 1996 programme (14,844 students, 521 carriers) has a PMID and a
PMC id (PMC1914789) but the publisher assigned no DOI; `source_doi` is blank for that row only.

**Reading level.** 3 rows were read in full text (Australia; both New York rows) and 4 from the abstract
(Madison, New England, US multi-site, Montreal).

Rows enter the literature-evidence contract as `automated_proposal` / `pending`; `verified_by` is
somebody other than the extractor and is not recorded here.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import pandas as pd

CITATION = "Lew 2012 doi:10.5694/mja12.11010; Scott 2010 doi:10.1002/humu.21327; ...6 sources"

REFERENCE_DIR = Path(__file__).resolve().parents[2] / "reference"
DATA_PATH = REFERENCE_DIR / "hexa_screening_truth.csv"

REQUIRED_COLUMNS: tuple[str, ...] = (
    "place_id",
    "place",
    "iso3",
    "design_class",
    "design_detail",
    "n_tested",
    "carriers",
    "carrier_frequency",
    "frequency_source",
    "ci_lower",
    "ci_upper",
    "source_pmid",
    "source_doi",
    "reading_level",
    "note",
)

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
    if (frame["carriers"] <= 0).any() or (frame["n_tested"] <= 0).any():
        raise ValueError("counts out of range")
    if not ((frame["carrier_frequency"] > 0) & (frame["carrier_frequency"] < 1)).all():
        raise ValueError("carrier_frequency must be a proportion in (0, 1)")

    expected = frame["carriers"] / frame["n_tested"]
    if (frame["carrier_frequency"] - expected).abs().max() > 1e-5:
        raise ValueError("carrier_frequency does not equal carriers / n_tested")
    for column in ("ci_lower", "ci_upper"):
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    inside = frame.dropna(subset=["ci_lower", "ci_upper"])
    if not ((inside["ci_lower"] < inside["carrier_frequency"]) & (
            inside["carrier_frequency"] < inside["ci_upper"])).all():
        raise ValueError("carrier_frequency outside its own confidence interval")
    if frame["source_pmid"].isna().any():
        raise ValueError("every row must carry a PMID")
    return frame


@lru_cache(maxsize=1)
def truth_rows() -> pd.DataFrame:
    """One row per screened population: counts, observed frequency, design, citation."""
    return read_truth_rows(DATA_PATH)
