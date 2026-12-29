"""Thalassaemia carrier-screening truth rows — the golden test 3 target (design §8, issue #47).

    Madan N, Sharma S, Sood SK, Colah R, Bhatia HM. Frequency of beta-thalassemia trait and other
    hemoglobinopathies in northern and western India. Indian J Hum Genet 2010;16:16-25.
    doi:10.4103/0971-6866.64941
    High prevalence of thalassemia in migrant populations in Guangdong Province, China.
    BMC Public Health 2014;14:905. doi:10.1186/1471-2458-14-905
    Mohanty D, Colah RB, Gorakshakar AC, et al. Prevalence of beta-thalassemia and other
    haemoglobinopathies in six cities in India. J Community Genet 2013. doi:10.1007/s12687-012-0114-0
    Al-Allawi NA, Al-Dousky AA. Frequency of haemoglobinopathies at premarital health screening in
    Dohuk, Iraq. East Mediterr Health J 2010;16:381-5. doi:10.26719/2010.16.4.381
    Balgir RS. Genetic diversity of hemoglobinopathies, G6PD deficiency, and ABO and Rhesus blood
    groups in two isolates of a primitive Kharia Tribe in Sundargarh District of Northwestern
    Orissa, India. J Community Genet 2010;1:117-123. doi:10.1007/s12687-010-0016-y
    ...and eight further sources; the citation for every row is in the table.

116 rows from 13 sources, one per measurement of a thalassaemia carrier phenotype in one sampled
population, taken from the screening literature already validated in the historical-surveys ledger.
Committed because §8's third golden test needs a target citable at a fixed version, the same way
`piel2013.py` fixes golden test 1's and `carrier_screening.py` (#498) fixes the CFTR part of this
test.

**Admitted under #515, keyed `phenotype:thalassaemia-trait`.** The entity key was decided on
#515 (2026-12-19): the composite phenotype is a named category for a phenotype measured as one
class by a defined assay (HbA2 and HPLC), not a standing G6PD exception. β-thalassaemia enters
golden test 3 as reference data, not as a #180 surface candidate.

**Revised after the 2026-12-19 review (bschilder, CHANGES_REQUESTED).** Eight rows were refused and
one restored: the two Sundargarh villages whose gazetteer match was in the wrong state, the
pre-screened Malaysia denominator, the Greece count reconstructed from a printed rate, the two
Mohanty rows whose printed rate does not recompute, and two duplicate Madan rows. Four Dohuk
districts and Sassari province were re-geocoded to their boundary polygons; Oman to the country's
Natural Earth bounding box; sampling years come from the papers, not the publication year
(`sampling_year_lower` / `sampling_year_upper`). The Mumbai Bohri row (3/76) was added.

**Five assay classes, not one number; `PARITY_ASSAY` selects the one golden test 3 scores against.**
The `assay` column is the phenotype class as the ledger records it from the source:
`beta-thalassaemia trait` (85 rows), `thalassaemia carrier (alpha or beta combined)` (21),
`delta-beta thalassaemia` (5), `thalassaemia trait` (3), `βδ -Thal/ HPFH` (2). `PARITY_ASSAY` is
`beta-thalassaemia trait` and `parity_rows()` returns those 85 rows: golden test 3 is the
β-thalassaemia parity test, and this is the class whose source wording names beta-thalassaemia
trait. The other four stay in the table and are never pooled with it: a combined alpha-or-beta
screen is not comparable to a β-thalassaemia trait rate, delta-beta and HPFH are other classes, and
the three old `thalassaemia trait` rows do not name the type.

**Counts: printed, or a sum of printed rows.** `count_basis` is `reported` for 111 rows: the source
prints a denominator, a count and a percentage that recomputes from them (within the ledger's
rounding tolerance, `max(0.051, pct * 0.011)`). Five rows are `summed`: the four Delhi zones and
Karditsa, where the printed table carries only the component rows and the count is their sum. No
count is reconstructed from a rate.

**Geography joins the literature registry, not a gazetteer proposal.** `population_id` is a
`literature-…` P0 id carried by `reference/thalassaemia_screening_populations.tsv` (109 populations),
the reviewed input to the `--literature-populations/--literature-aliases` route added in #516.
`radius_rule` says where each radius came from: the gazetteer bounding box (107 rows), four OSM
district boundaries, one OSM province boundary, one Natural Earth country boundary, two parent
administrative units and one 10 km floor. No ambiguous name was snapped: places that did not
resolve to one point were refused.

**Rows are proposals, not verified truth.** They enter the literature-evidence contract as
`automated_proposal` / `pending`: `verified_by` is blank, and the independent reviewer is somebody
other than the extractor. The per-row `note` keeps the caveat the source itself carries (for
example a total that must not be added to its stratum, or a sample size stated two ways).

**The sampling range is 1951-2012**, and the design mix is 94 population_random, 19
carrier_screening, 3 healthy_reference. Both are recorded per row because they change what the
parity test is: the screening programmes and the old village surveys are not the same ascertainment.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import pandas as pd

CITATION = (
    "Madan 2010 doi:10.4103/0971-6866.64941; Guangdong 2014 doi:10.1186/1471-2458-14-905; "
    "Mohanty 2013 doi:10.1007/s12687-012-0114-0; Al-Allawi & Al-Dousky 2010 "
    "doi:10.26719/2010.16.4.381; Balgir 2010 doi:10.1007/s12687-010-0016-y; ...13 sources in all"
)

#: The entity key decided on #515.
VARIANT_ID = "phenotype:thalassaemia-trait"

REFERENCE_DIR = Path(__file__).resolve().parents[2] / "reference"
DATA_PATH = REFERENCE_DIR / "thalassaemia_screening_truth.csv"
POPULATIONS_PATH = REFERENCE_DIR / "thalassaemia_screening_populations.tsv"
ALIASES_PATH = REFERENCE_DIR / "thalassaemia_screening_aliases.tsv"

REQUIRED_COLUMNS: tuple[str, ...] = (
    "source_record_id",
    "variant_id",
    "population_id",
    "place",
    "iso3",
    "lat",
    "lon",
    "radius_km",
    "radius_rule",
    "design_class",
    "design_detail",
    "assay",
    "n_tested",
    "carriers",
    "carrier_frequency",
    "count_basis",
    "sampling_year_lower",
    "sampling_year_upper",
    "source",
    "source_url",
    "source_pmid",
    "source_doi",
    "reading_level",
    "note",
)

#: The closed design vocabulary of `docs/literature-evidence-curation.md`. Only three are used here.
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

#: `reported` = the source prints the count; `summed` = the count is the sum of printed component rows.
COUNT_BASIS: frozenset[str] = frozenset({"reported", "summed"})

#: The phenotype classes as the ledger records them from the sources. Closed: a new wording is a
#: new measurement class and should arrive with a decision, not as a silent typo.
ASSAY_CLASSES: frozenset[str] = frozenset(
    {
        "beta-thalassaemia trait",
        "thalassaemia trait",
        "thalassaemia carrier (alpha or beta combined)",
        "delta-beta thalassaemia",
        "βδ -Thal/ HPFH",
    }
)

#: The assay class golden test 3 scores against. Golden test 3 is the β-thalassaemia parity test, so
#: this is the class whose source wording names beta-thalassaemia trait. The other four assay
#: classes are different phenotypes and are never pooled with it.
PARITY_ASSAY = "beta-thalassaemia trait"

READING_LEVELS: frozenset[str] = frozenset({"full_text", "abstract"})


def read_truth_rows(path: Path = DATA_PATH) -> pd.DataFrame:
    """Load and validate the truth table at `path`.

    Validation is structural rather than statistical: the shape and the vocabularies are checked
    here, so a test failure later means a number moved rather than a column being renamed.
    """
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
    unknown_assays = sorted(set(frame["assay"]) - ASSAY_CLASSES)
    if unknown_assays:
        raise ValueError(f"unknown assay values: {', '.join(unknown_assays)}")
    unknown_basis = sorted(set(frame["count_basis"]) - COUNT_BASIS)
    if unknown_basis:
        raise ValueError(f"unknown count_basis values: {', '.join(unknown_basis)}")
    unknown_levels = sorted(set(frame["reading_level"]) - READING_LEVELS)
    if unknown_levels:
        raise ValueError(f"unknown reading_level values: {', '.join(unknown_levels)}")

    if frame["source_record_id"].duplicated().any():
        duplicated = sorted(frame.loc[frame["source_record_id"].duplicated(), "source_record_id"])
        raise ValueError(f"duplicate source_record_id values: {', '.join(duplicated)}")
    if not (frame["variant_id"] == VARIANT_ID).all():
        raise ValueError("variant_id must be phenotype:thalassaemia-trait throughout")
    if not frame["population_id"].str.startswith("literature-").all():
        raise ValueError("population_id must be a literature- P0 id")

    if (frame["carriers"] > frame["n_tested"]).any():
        raise ValueError("carriers exceeds n_tested in at least one row")
    if (frame["carriers"] < 0).any() or (frame["n_tested"] <= 0).any():
        raise ValueError("counts out of range")
    # twelve rows report zero carriers (nineteen tested fewer than 50 people), so zero is a value
    if not ((frame["carrier_frequency"] >= 0) & (frame["carrier_frequency"] < 1)).all():
        raise ValueError("carrier_frequency must be a proportion in [0, 1)")
    if not (frame["radius_km"] > 0).all():
        raise ValueError("every radius must be strictly positive")

    # A loader-level coordinate check, so a blank or impossible point fails here and not only in a join.
    for column in ("lat", "lon"):
        numeric = pd.to_numeric(frame[column], errors="coerce")
        if numeric.isna().any():
            raise ValueError(f"{column} must be numeric and present on every row")
        frame[column] = numeric
    if not (frame["lat"].between(-90, 90)).all():
        raise ValueError("latitude must be within [-90, 90]")
    if not (frame["lon"].between(-180, 180)).all():
        raise ValueError("longitude must be within [-180, 180]")
    if not (frame["sampling_year_lower"] <= frame["sampling_year_upper"]).all():
        raise ValueError("sampling_year_lower exceeds sampling_year_upper")
    return frame


@lru_cache(maxsize=1)
def truth_rows() -> pd.DataFrame:
    """One row per screening measurement: place, class, design, counts, frequency and source."""
    return read_truth_rows(DATA_PATH)


def parity_rows(frame: pd.DataFrame | None = None) -> pd.DataFrame:
    """The rows golden test 3 scores against: the `beta-thalassaemia trait` class (85 of 116 rows).

    The other four assay classes stay in the table and are not pooled with this subset.
    """
    frame = truth_rows() if frame is None else frame
    return frame.loc[frame["assay"] == PARITY_ASSAY].reset_index(drop=True)


@lru_cache(maxsize=1)
def populations() -> pd.DataFrame:
    """The 109 reviewed literature populations the truth rows join to (P0 ids)."""
    frame = pd.read_csv(POPULATIONS_PATH, sep="\t", keep_default_na=False)
    if frame["population_id"].duplicated().any():
        raise ValueError("duplicate population_id in the literature populations table")
    return frame


@lru_cache(maxsize=1)
def aliases() -> pd.DataFrame:
    """The place label each literature population is named by, for the #516 alias route."""
    frame = pd.read_csv(ALIASES_PATH, sep="\t", keep_default_na=False)
    return frame
