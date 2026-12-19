"""Golden test 3 target data for β-thalassaemia (design §8, issue #47, admitted on #515).

These assertions are transcription and arithmetic checks. The truth rows decide whether the
ascertainment correction works, so a row that is silently mis-typed would later read as a model
failure. The table is validated on its own for the same reason `piel2013.py` is: a target that
cannot be trusted cannot score anything.

The checks about shape rather than arithmetic are the ones that would catch a real regression:
every count is printed (nothing reconstructed), the six phenotype classes are not pooled, the
geography joins the reviewed literature registry rather than a gazetteer proposal, and a radius
rule is stated on every row.
"""

import pandas as pd
import pytest

from genomeos.reference.thalassaemia_screening import (
    ALIASES_PATH,
    ASSAY_CLASSES,
    COUNT_BASIS,
    DESIGN_CLASSES,
    POPULATIONS_PATH,
    READING_LEVELS,
    VARIANT_ID,
    aliases,
    populations,
    read_truth_rows,
    truth_rows,
)


@pytest.fixture(scope="module")
def targets():
    return truth_rows()


def test_the_table_is_the_123_rows(targets):
    assert len(targets) == 123
    assert targets["source_record_id"].is_unique


def test_every_row_is_the_admitted_entity_key(targets):
    """#515 decided the entity key: phenotype:thalassaemia-trait."""
    assert (targets["variant_id"] == VARIANT_ID).all()


def test_design_classes_are_from_the_closed_set(targets):
    """`sampling_design` is a closed vocabulary, so a typo here must fail rather than pass through."""
    assert set(targets["design_class"]) <= DESIGN_CLASSES
    assert targets["design_class"].value_counts().to_dict() == {
        "population_random": 90,
        "carrier_screening": 30,
        "healthy_reference": 3,
    }


def test_the_six_assay_classes_are_not_pooled(targets):
    """A combined alpha-or-beta screen is not a beta-thalassaemia trait rate.

    Six phenotype classes are carried as the ledger records them. Pooling them, or letting a
    seventh wording in silently, would score a different measurement.
    """
    assert set(targets["assay"]) == ASSAY_CLASSES
    assert targets["assay"].value_counts().to_dict() == {
        "beta-thalassaemia trait": 90,
        "thalassaemia carrier (alpha or beta combined)": 21,
        "delta-beta thalassaemia": 6,
        "thalassaemia trait": 3,
        "βδ -Thal/ HPFH": 2,
        "beta-thalassaemia carrier": 1,
    }


def test_every_count_is_reported_not_derived(targets):
    """count_basis is reported throughout: the source prints the count, nothing is derived."""
    assert set(targets["count_basis"]) <= COUNT_BASIS
    assert set(targets["count_basis"]) == {"reported"}


def test_every_count_recomputes_its_own_frequency(targets):
    """carrier_frequency is the printed percentage over 100, and the printed percentage recomputes
    from carriers / n_tested within the ledger's rounding tolerance."""
    gap = (targets["carrier_frequency"] - targets["carriers"] / targets["n_tested"]).abs()
    assert gap.max() <= 0.001
    assert (targets["carrier_frequency"] >= 0).all()
    assert (targets["carrier_frequency"] < 1).all()


def test_carriers_cannot_exceed_the_number_tested(targets):
    assert (targets["carriers"] <= targets["n_tested"]).all()
    assert (targets["carriers"] >= 0).all()
    assert (targets["n_tested"] > 0).all()


def test_tiny_and_zero_carrier_rows_are_kept_not_hidden(targets):
    """Nineteen rows tested fewer than 50 people, all community subgroups of Madan 2010, and 12
    rows report zero carriers. They are printed counts and stay in; a scorer can filter on n."""
    assert (targets["n_tested"] < 50).sum() == 19
    assert (targets["carriers"] == 0).sum() == 12
    assert targets["n_tested"].min() == 1


def test_geography_joins_the_literature_registry(targets):
    """population_id is a P0 literature- id, not a gazetteer proposal, and it resolves."""
    pops = populations()
    assert len(pops) == 114
    assert set(targets["population_id"]) == set(pops["population_id"])
    assert pops["population_id"].is_unique
    assert targets["population_id"].str.startswith("literature-").all()
    assert set(pops["location_type"]) <= {"sampling", "ancestral", "inferred"}

    merged = targets.merge(pops, on="population_id", suffixes=("", "_pop"))
    assert len(merged) == len(targets)
    assert (merged["lat"] == merged["lat_pop"]).all()
    assert (merged["lon"] == merged["lon_pop"]).all()
    assert (merged["radius_km"] == merged["uncertainty_radius_km"]).all()


def test_every_population_carries_a_radius_and_a_provenance(targets):
    pops = populations()
    assert (pops["uncertainty_radius_km"] > 0).all()
    assert pops["provenance"].str.strip().ne("").all()
    assert "gazetteer match" in pops["provenance"].iloc[0]


def test_the_radius_rule_is_stated_on_every_row(targets):
    """The rule, not just the number: half the bounding-box diagonal, with its two exceptions."""
    assert targets["radius_rule"].str.strip().ne("").all()
    rules = targets["radius_rule"].value_counts().to_dict()
    assert rules == {
        "half the gazetteer bounding-box diagonal": 114,
        "half the gazetteer bounding-box diagonal of the parent administrative unit that matched "
        "(not the named settlement)": 6,
        "half the gazetteer bounding-box diagonal, floored at 10 km": 3,
    }
    assert set(targets.loc[targets["radius_rule"].str.contains("parent"), "source_record_id"]) == {
        "GR-1985-WTHRACE-BTHAL",
        "IN-2010-CHANDNIMAL-BETATHAL-B",
        "IQ-2010-AKRE-BTHAL",
        "IQ-2010-IMADIA-BTHAL",
        "IQ-2010-SUMEL-BTHAL",
        "IQ-2010-ZAKHO-BTHAL",
    }
    assert (targets["radius_km"] > 0).all()


def test_the_aliases_join_the_populations(targets):
    """The #516 alias route needs the place label each population is named by."""
    pops, al = populations(), aliases()
    assert len(al) == 114
    assert set(al["population_id"]) == set(pops["population_id"])
    assert set(al["source"]) == {"literature"}
    assert al["label"].str.strip().ne("").all()
    assert set(al["label"]) == set(targets["place"])


def test_the_literature_adapter_accepts_both_tables(targets):
    """The #516 literature route reads these two files; their shape is its documented shape."""
    from genomeos.registry.sources import literature

    pops, al = literature.load(POPULATIONS_PATH, ALIASES_PATH, "0.1.0")
    assert len(pops) == 114 and len(al) == 114
    assert set(pops["population_id"]) == set(targets["population_id"])


def test_reading_level_is_honest(targets):
    """One row read only the PubMed abstract (Tegos 1992); every other row was read in full."""
    assert set(targets["reading_level"]) <= READING_LEVELS
    assert targets["reading_level"].value_counts().to_dict() == {"full_text": 122, "abstract": 1}
    assert set(targets.loc[targets["reading_level"] == "abstract", "source_record_id"]) == {
        "GR-1992-GREECE-BTHAL"
    }


def test_every_row_cites_something_a_reader_can_resolve(targets):
    assert targets["source"].str.strip().ne("").all()
    assert targets["source_url"].str.startswith("https://").all()
    assert targets["source_url"].notna().all()
    assert targets["source_pmid"].dropna().astype(int).astype(str).str.fullmatch(r"\d{6,8}").all()
    assert targets["source_doi"].dropna().str.startswith("10.").all()
    # three reports have no PMID: two EMHJ papers and the Malaysia annual report; 6 rows lack a DOI
    assert set(targets.loc[targets["source_pmid"].isna(), "source_record_id"]) == {
        "IQ-1996-BAGHDAD-BETATHAL",
        "MY-2019-MALAYSIA-THALB",
        "OM-2001-NATIONAL-BETATHAL",
    }
    assert targets["source_pmid"].isna().sum() == 3
    assert targets["source_doi"].isna().sum() == 6


def test_the_sources_and_countries_are_the_expected_ones(targets):
    assert targets["source"].nunique() == 16
    assert targets["iso3"].value_counts().to_dict() == {
        "IND": 84, "CHN": 21, "IRQ": 7, "CYP": 4, "GRC": 3, "ITA": 2, "MYS": 1, "OMN": 1,
    }
    assert targets["date_lower"].min() == 1951
    assert targets["date_upper"].max() == 2019
    assert (targets["date_lower"] <= targets["date_upper"]).all()
    assert targets["design_detail"].str.strip().ne("").all()


def test_the_loader_refuses_a_bad_row(targets):
    """Validation is structural: a typo in a closed vocabulary or a duplicate id is a hard error."""
    broken = targets.copy()
    broken.loc[0, "design_class"] = "convenience_sampling"
    with pytest.raises(ValueError, match="design_class"):
        read_truth_rows_from_frame(broken)

    dup = targets.copy()
    dup.loc[1, "source_record_id"] = dup.loc[0, "source_record_id"]
    with pytest.raises(ValueError, match="duplicate source_record_id"):
        read_truth_rows_from_frame(dup)


def read_truth_rows_from_frame(frame: pd.DataFrame) -> pd.DataFrame:
    """Run `read_truth_rows` against an in-memory frame by writing it to a temporary CSV."""
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "truth.csv"
        frame.to_csv(path, index=False)
        return read_truth_rows(path)
