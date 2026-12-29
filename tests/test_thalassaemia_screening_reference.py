"""Golden test 3 target data for β-thalassaemia (design §8, issue #47, admitted on #515).

These assertions are transcription and arithmetic checks. The truth rows decide whether the
ascertainment correction works, so a row that is silently mis-typed would later read as a model
failure. The table is validated on its own for the same reason `piel2013.py` is: a target that
cannot be trusted cannot score anything.

The checks about shape rather than arithmetic are the ones that would catch a real regression:
counts are printed (or a sum of printed rows), the phenotype classes are not pooled, the
geography joins the reviewed literature registry rather than a gazetteer proposal, and a radius
rule is stated on every row. The 2026-12-21 revision adds pins for each review finding.
"""

import pandas as pd
import pytest

from genomeos.reference.thalassaemia_screening import (
    ALIASES_PATH,
    ASSAY_CLASSES,
    COUNT_BASIS,
    DESIGN_CLASSES,
    PARITY_ASSAY,
    POPULATIONS_PATH,
    READING_LEVELS,
    VARIANT_ID,
    aliases,
    parity_rows,
    populations,
    read_truth_rows,
    truth_rows,
)


@pytest.fixture(scope="module")
def targets():
    return truth_rows()


def test_the_table_is_the_116_rows(targets):
    assert len(targets) == 116
    assert targets["source_record_id"].is_unique


def test_every_row_is_the_admitted_entity_key(targets):
    """#515 decided the entity key: phenotype:thalassaemia-trait."""
    assert (targets["variant_id"] == VARIANT_ID).all()


def test_design_classes_are_from_the_closed_set(targets):
    """`sampling_design` is a closed vocabulary, so a typo here must fail rather than pass through."""
    assert set(targets["design_class"]) <= DESIGN_CLASSES
    assert targets["design_class"].value_counts().to_dict() == {
        "population_random": 94,
        "carrier_screening": 19,
        "healthy_reference": 3,
    }


def test_the_assay_classes_are_not_pooled(targets):
    """Golden test 3 scores against one class only: `parity_rows()` returns the 85
    beta-thalassaemia trait rows and nothing from the other four phenotype classes."""
    assert set(targets["assay"]) == ASSAY_CLASSES
    assert targets["assay"].value_counts().to_dict() == {
        "beta-thalassaemia trait": 85,
        "thalassaemia carrier (alpha or beta combined)": 21,
        "delta-beta thalassaemia": 5,
        "thalassaemia trait": 3,
        "βδ -Thal/ HPFH": 2,
    }
    assert PARITY_ASSAY == "beta-thalassaemia trait"
    parity = parity_rows()
    assert len(parity) == 85
    assert set(parity["assay"]) == {PARITY_ASSAY}
    assert parity["source_record_id"].is_unique
    assert set(parity["source_record_id"]) == set(
        targets.loc[targets["assay"] == PARITY_ASSAY, "source_record_id"]
    )
    assert not (set(parity["assay"]) & (set(ASSAY_CLASSES) - {PARITY_ASSAY}))
    assert len(targets) - len(parity) == 31


def test_counts_are_reported_or_summed_and_not_derived(targets):
    """`reported` prints the count; `summed` is the sum of printed component rows (4 Delhi zones,
    Karditsa). Nothing is reconstructed from a rate."""
    assert set(targets["count_basis"]) <= COUNT_BASIS
    assert targets["count_basis"].value_counts().to_dict() == {"reported": 111, "summed": 5}
    assert set(targets.loc[targets["count_basis"] == "summed", "source_record_id"]) == {
        "GR-1964-KARDITSA",
        "IN-2010-DELHI-CENTRAL-BTT",
        "IN-2010-DELHI-NORTH-BTT",
        "IN-2010-DELHI-SOUTH-BTT",
        "IN-2010-DELHI-WEST-BTT",
    }


def test_every_count_recomputes_its_own_frequency(targets):
    """carrier_frequency is the printed percentage over 100, and it recomputes from carriers/n."""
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
    assert len(pops) == 109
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
    """The rule, not just the number: boundary half-diagonals, with their exceptions."""
    assert targets["radius_rule"].str.strip().ne("").all()
    rules = targets["radius_rule"].value_counts().to_dict()
    assert rules == {
        "half the gazetteer bounding-box diagonal": 107,
        "half the OSM district-boundary bounding-box diagonal": 4,
        "half the gazetteer bounding-box diagonal of the parent administrative unit that matched "
        "(not the named settlement)": 2,
        "half the OSM province-boundary bounding-box diagonal": 1,
        "half the Natural Earth country bounding-box diagonal": 1,
        "half the gazetteer bounding-box diagonal, floored at 10 km": 1,
    }
    assert set(targets.loc[targets["radius_rule"].str.contains("parent"), "source_record_id"]) == {
        "GR-1985-WTHRACE-BTHAL",
        "IN-2010-CHANDNIMAL-BETATHAL-B",
    }
    assert (targets["radius_km"] > 0).all()


def test_the_aliases_join_the_populations(targets):
    """The #516 alias route needs the place label each population is named by."""
    pops, al = populations(), aliases()
    assert len(al) == 109
    assert set(al["population_id"]) == set(pops["population_id"])
    assert set(al["source"]) == {"literature"}
    assert al["label"].str.strip().ne("").all()
    assert set(al["label"]) == set(targets["place"])


def test_the_literature_adapter_accepts_both_tables(targets):
    """The #516 literature route reads these two files; their shape is its documented shape."""
    from genomeos.registry.sources import literature

    pops, al = literature.load(POPULATIONS_PATH, ALIASES_PATH, "0.1.0")
    assert len(pops) == 109 and len(al) == 109
    assert set(pops["population_id"]) == set(targets["population_id"])


def test_reading_level_is_honest(targets):
    """After the revision, every row was read in full text or page images."""
    assert set(targets["reading_level"]) <= READING_LEVELS
    assert targets["reading_level"].value_counts().to_dict() == {"full_text": 116}


def test_every_row_cites_something_a_reader_can_resolve(targets):
    assert targets["source"].str.strip().ne("").all()
    assert targets["source_url"].str.startswith("https://").all()
    assert targets["source_url"].notna().all()
    assert targets["source_pmid"].dropna().astype(int).astype(str).str.fullmatch(r"\d{6,8}").all()
    assert targets["source_doi"].dropna().str.startswith("10.").all()
    # one report has no PMID (Baghdad 1996) and four rows lack a DOI
    assert set(targets.loc[targets["source_pmid"].isna(), "source_record_id"]) == {
        "IQ-1996-BAGHDAD-BETATHAL",
    }
    assert targets["source_pmid"].isna().sum() == 1
    assert targets["source_doi"].isna().sum() == 4


def test_the_sources_and_countries_are_the_expected_ones(targets):
    assert targets["source"].nunique() == 13
    assert targets["iso3"].value_counts().to_dict() == {
        "IND": 79, "CHN": 21, "IRQ": 7, "CYP": 4, "GRC": 2, "ITA": 2, "OMN": 1,
    }
    assert targets["sampling_year_lower"].min() == 1951
    assert targets["sampling_year_upper"].max() == 2012
    assert (targets["sampling_year_lower"] <= targets["sampling_year_upper"]).all()
    assert targets["design_detail"].str.strip().ne("").all()


# ---- the 2026-12-21 review fixes ----------------------------------------------------------


def test_the_refused_rows_are_gone(targets):
    """Eight rows the review found wrong: wrong-state villages, pre-screened Malaysia, the
    reconstructed Greece count, two Mohanty rows that fail the rate rule, two Madan duplicates."""
    gone = {
        "MY-2019-MALAYSIA-THALB", "GR-1992-GREECE-BTHAL",
        "IN-2013-LUDHIANA-BETATHAL", "IN-2013-DIBRUGARH-DELTABET",
        "IN-DELHI-2010", "IN-MUMBAI-2010",
        "IN-2010-LATAGAON-BETATHAL-B", "IN-2010-RANPUR-BETATHAL-B",
    }
    assert not set(targets["source_record_id"]) & gone
    # and the surviving counterparts are kept
    assert {"IN-2010-DELHI-BTT", "IN-2010-MUMBAI-BTT"} <= set(targets["source_record_id"])


def test_the_four_districts_sit_on_their_own_boundaries_not_dohuk_city(targets):
    by = targets.set_index("source_record_id")
    city = (36.8543, 42.9925)
    for rid in ("IQ-2010-AKRE-BTHAL", "IQ-2010-IMADIA-BTHAL", "IQ-2010-SUMEL-BTHAL",
                "IQ-2010-ZAKHO-BTHAL"):
        row = by.loc[rid]
        assert (row["lat"], row["lon"]) != city
        assert "district-boundary" in row["radius_rule"]
    assert by.loc["IQ-2010-AKRE-BTHAL", "radius_km"] == pytest.approx(42.4)
    assert by.loc["IQ-2010-IMADIA-BTHAL", "radius_km"] == pytest.approx(54.7)
    assert by.loc["IQ-2010-SUMEL-BTHAL", "radius_km"] == pytest.approx(31.4)
    assert by.loc["IQ-2010-ZAKHO-BTHAL", "radius_km"] == pytest.approx(34.3)


def test_sassari_is_the_province_boundary(targets):
    row = targets.set_index("source_record_id").loc["IT-1978-SASSARI-BTT"]
    assert row["radius_km"] == pytest.approx(66.7)
    assert "province-boundary" in row["radius_rule"]
    assert row["lat"] == pytest.approx(40.6346) and row["lon"] == pytest.approx(8.6799)


def test_oman_is_a_country_extent_probability_sample(targets):
    row = targets.set_index("source_record_id").loc["OM-2001-NATIONAL-BETATHAL"]
    assert row["design_class"] == "population_random"
    assert row["sampling_year_lower"] == 1995 and row["sampling_year_upper"] == 1995
    assert row["radius_km"] == pytest.approx(674.6)
    assert "country bounding-box" in row["radius_rule"]
    assert row["lat"] == pytest.approx(21.5024) and row["lon"] == pytest.approx(55.9076)
    assert int(row["source_pmid"]) == 15332742


def test_sampling_years_come_from_the_papers(targets):
    by = targets.set_index("source_record_id")
    for rid in ("IQ-2010-AKRE-BTHAL", "IQ-2010-IMADIA-BTHAL", "IQ-2010-SUMEL-BTHAL",
                "IQ-2010-ZAKHO-BTHAL", "IQ-2010-BARDARASH-BTHAL", "IQ-2010-CENTRALDOHUK-BTHAL"):
        assert by.loc[rid, "sampling_year_lower"] == 2006 and by.loc[rid, "sampling_year_upper"] == 2006
    assert by.loc["IQ-1996-BAGHDAD-BETATHAL", "sampling_year_lower"] == 1990
    assert by.loc["GR-1964-KARDITSA", "sampling_year_lower"] == 1961
    assert by.loc["GR-1964-KARDITSA", "sampling_year_upper"] == 1962
    for rid in ("IN-2010-CHANDNIMAL-BETATHAL-B", "IN-2010-ALLKHARIA-BETATHAL-B",
                "IN-2010-DUDHKHARIA-BETATHAL-B"):
        assert by.loc[rid, "sampling_year_lower"] == 2000
        assert by.loc[rid, "sampling_year_upper"] == 2004


def test_balgir_is_the_real_title_and_randomised_survey(targets):
    b = targets[targets["source_record_id"].str.startswith("IN-2010-")]
    b = b[b["source"].str.contains("Balgir")]
    assert len(b) >= 3
    assert b["source"].str.contains("Genetic diversity of hemoglobinopathies").all()
    assert (b["design_class"] == "population_random").all()


def test_truncated_labels_are_fixed(targets):
    assert "Delhi, family origin Haryana" in set(targets["place"])
    assert "Delhi, family origin Maharashtra" in set(targets["place"])
    assert not targets["place"].str.contains("Haryan$|Maharashtr$").any()


def test_mumbai_bohri_is_added(targets):
    by = targets.set_index("source_record_id")
    row = by.loc["IN-2010-MUMBAI-BOHRI-BTT"]
    assert row["n_tested"] == 76 and row["carriers"] == 3
    assert row["carrier_frequency"] == pytest.approx(3 / 76, abs=1e-5)
    assert row["population_id"] == "literature-india-mumbai-bohri"


def test_the_guangdong_note_uses_the_combined_total(targets):
    g = targets[targets["source_record_id"] == "CN-2012-CHAOZHOU-THAL"].iloc[0]
    assert "0.63" in g["note"]
    assert "combined 0.12 per cent" not in g["note"]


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

    bad_lat = targets.copy()
    bad_lat.loc[0, "lat"] = 123.0
    with pytest.raises(ValueError, match="latitude"):
        read_truth_rows_from_frame(bad_lat)

    blank_lon = targets.copy()
    blank_lon.loc[0, "lon"] = None
    with pytest.raises(ValueError, match="lon"):
        read_truth_rows_from_frame(blank_lon)


def read_truth_rows_from_frame(frame: pd.DataFrame) -> pd.DataFrame:
    """Run `read_truth_rows` against an in-memory frame by writing it to a temporary CSV."""
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "truth.csv"
        frame.to_csv(path, index=False)
        return read_truth_rows(path)
