"""Golden test 3 target data for SMN1 and HEXA (design §8, issue #47).

CFTR has #498's truth rows and beta-thalassaemia has #521's. These are the other two targets §8 names.
The assertions here are transcription and arithmetic checks, plus the shape checks that would catch a
regression: the Sugarman detection-adjusted risk must not be mistaken for the observed 1-copy rate,
overlapping rows must stay flagged, and the one row without a DOI must be the only one.
"""

import tempfile
from pathlib import Path

import pandas as pd
import pytest

from genomeos.reference import hexa_screening, smn1_screening
from genomeos.reference.hexa_screening import (
    DESIGN_CLASSES as HEXA_DESIGNS,
)
from genomeos.reference.hexa_screening import (
    truth_rows as hexa_truth_rows,
)
from genomeos.reference.smn1_screening import truth_rows as smn1_truth_rows


@pytest.fixture(scope="module")
def smn1():
    return smn1_truth_rows()


@pytest.fixture(scope="module")
def hexa():
    return hexa_truth_rows()


# ---- SMN1 ---------------------------------------------------------------------------------


def test_smn1_is_the_twenty_rows_from_fourteen_sources(smn1):
    assert len(smn1) == 20
    assert smn1["place_id"].is_unique
    assert smn1["source_pmid"].nunique() == 14


def test_smn1_design_and_reading_are_the_expected_mix(smn1):
    assert set(smn1["design_class"]) <= smn1_screening.DESIGN_CLASSES
    assert smn1["design_class"].value_counts().to_dict() == {
        "carrier_screening": 18, "convenience": 2,
    }
    assert smn1["reading_level"].value_counts().to_dict() == {"full_text": 15, "abstract": 5}
    assert smn1["iso3"].value_counts().to_dict() == {
        "CHN": 8, "USA": 7, "TWN": 1, "AUS": 1, "THA": 1, "SAU": 1, "KOR": 1,
    }


def test_smn1_observed_frequency_recomputes_from_its_counts(smn1):
    assert (smn1["carriers"] <= smn1["n_tested"]).all()
    assert (smn1["carriers"] > 0).all()
    diff = (smn1["carrier_frequency"] - smn1["carriers"] / smn1["n_tested"]).abs()
    assert diff.max() <= 1e-5
    assert set(smn1["frequency_source"]) == {"computed"}


def test_smn1_confidence_intervals_contain_their_estimate(smn1):
    ci = smn1.dropna(subset=["ci_lower", "ci_upper"])
    assert len(ci) == 11  # seven Sugarman rows + Shenzhen, Ningde, Nanjing, Seoul
    assert (ci["ci_lower"] < ci["carrier_frequency"]).all()
    assert (ci["carrier_frequency"] < ci["ci_upper"]).all()


def test_sugarman_observed_rate_is_not_its_a_priori_risk(smn1):
    """The observed 1-copy rate and the detection-adjusted a priori risk are two different numbers.

    Table 1 prints 1,162 / 68,471 as 1.7%; Table 3 prints the a priori risk 1:54 because the 1-copy
    test detects 91.2% of carriers. Both live on the row, in different columns.
    """
    sg = smn1[smn1["source_pmid"].astype(str) == "21811307"].set_index("place_id")
    assert len(sg) == 7

    pan = sg.loc["us-pan-ethnic"]
    assert pan["carriers"] == 1162 and pan["n_tested"] == 68471
    assert pan["carrier_frequency"] == pytest.approx(0.016971, abs=1e-5)
    assert pan["a_priori_carrier_frequency"] == pytest.approx(1 / 54, abs=1e-5)
    assert pan["a_priori_carrier_frequency"] > pan["carrier_frequency"]
    assert pan["detection_rate"] == pytest.approx(0.912)

    aa = sg.loc["us-african-american"]
    assert aa["carriers"] == 48 and aa["n_tested"] == 4883
    assert aa["detection_rate"] == pytest.approx(0.705)
    assert aa["a_priori_carrier_frequency"] == pytest.approx(1 / 72, abs=1e-5)

    assert smn1["a_priori_carrier_frequency"].notna().sum() == 7
    assert smn1["detection_rate"].notna().sum() == 7
    assert smn1["a_priori_carrier_frequency"].notna().sum() == 7
    assert (smn1["source_pmid"].astype(str) == "21811307").sum() == 7


def test_sugarman_group_rows_do_not_sum_to_the_pan_ethnic_row(smn1):
    """Six ethnic groups + 'not provided' leave 2,798 mixed/other people only in the pan-ethnic row.

    A scorer that adds the group rows and calls it the pan-ethnic total would be 2,798 short.
    """
    sg = smn1[smn1["source_pmid"].astype(str) == "21811307"].set_index("place_id")
    groups = ["us-caucasian", "us-ashkenazi-jewish", "us-asian", "us-hispanic",
              "us-asian-indian", "us-african-american"]
    assert sg.loc[groups, "n_tested"].sum() == 48438
    assert sg.loc["us-pan-ethnic", "n_tested"] == 68471
    assert 68471 - 48438 - 17235 == 2798  # mixed/other only in the pan-ethnic total


def test_smn1_the_six_core_programmes_print_the_numbers_they_are_recorded_with(smn1):
    by = smn1.set_index("place_id")
    assert by.loc["taiwan", "n_tested"] == 107611 and by.loc["taiwan", "carriers"] == 2262
    assert by.loc["ningde-fujian", "n_tested"] == 6035 and by.loc["ningde-fujian", "carriers"] == 100
    assert by.loc["shenzhen", "n_tested"] == 22913 and by.loc["shenzhen", "carriers"] == 389
    assert by.loc["chongqing", "n_tested"] == 17926 and by.loc["chongqing", "carriers"] == 298
    assert by.loc["gansu-lanzhou", "n_tested"] == 39647 and by.loc["gansu-lanzhou", "carriers"] == 726
    assert by.loc["dongguan", "n_tested"] == 35145 and by.loc["dongguan", "carriers"] == 635
    vic = by.loc["victoria-australia"]
    assert vic["n_tested"] == 11988 and vic["carriers"] == 241
    assert by.loc["bangkok-thailand", "n_tested"] == 181 and by.loc["bangkok-thailand", "carriers"] == 4
    assert by.loc["nanjing", "n_tested"] == 13069 and by.loc["nanjing", "carriers"] == 231
    assert by.loc["shanghai", "n_tested"] == 4719 and by.loc["shanghai", "carriers"] == 90
    assert by.loc["liuzhou-guangxi", "n_tested"] == 4931 and by.loc["liuzhou-guangxi", "carriers"] == 61
    riyadh = by.loc["saudi-arabia"]
    assert riyadh["n_tested"] == 4198 and riyadh["carriers"] == 108
    assert by.loc["seoul-korea", "n_tested"] == 1581 and by.loc["seoul-korea", "carriers"] == 29


def test_smn1_every_row_cites_a_resolvable_paper(smn1):
    assert smn1["source_pmid"].astype(str).str.fullmatch(r"\d{7,8}").all()
    assert smn1["source_doi"].str.startswith("10.").all()
    assert smn1["design_detail"].str.strip().ne("").all()


# ---- HEXA ---------------------------------------------------------------------------------


def test_hexa_is_the_seven_rows_from_six_sources(hexa):
    assert len(hexa) == 7
    assert hexa["place_id"].is_unique
    assert hexa["source_pmid"].nunique() == 6
    assert hexa["design_class"].value_counts().to_dict() == {"carrier_screening": 7}
    assert set(hexa["design_class"]) <= HEXA_DESIGNS
    assert hexa["reading_level"].value_counts().to_dict() == {"full_text": 5, "abstract": 2}


def test_hexa_frequency_recomputes_from_its_counts(hexa):
    assert (hexa["carriers"] <= hexa["n_tested"]).all()
    assert (hexa["carriers"] > 0).all()
    diff = (hexa["carrier_frequency"] - hexa["carriers"] / hexa["n_tested"]).abs()
    assert diff.max() <= 1e-5


def test_hexa_new_york_rows_are_a_subset_and_not_independent(hexa):
    ny = hexa[hexa["source_pmid"].astype(str) == "20672374"].set_index("place_id")
    assert len(ny) == 2
    aj = ny.loc["new-york-ashkenazi-jewish"]
    all_ = ny.loc["new-york-all-screenees"]
    assert aj["n_tested"] == 1015 and aj["carriers"] == 37
    assert all_["n_tested"] == 2198 and all_["carriers"] == 69
    assert aj["n_tested"] < all_["n_tested"]
    assert "do not pool" in all_["note"]


def test_hexa_new_york_sums_exclude_the_pseudodeficiency_alleles(hexa):
    """37 = 32 + 5 and 69 = 55 + 10 + 2 + 2; p.R247W (4 and 1) is excluded by the paper's footnote."""
    assert 32 + 5 == 37
    assert 55 + 10 + 2 + 2 == 69
    aj = hexa.set_index("place_id").loc["new-york-ashkenazi-jewish"]
    assert aj["carrier_frequency"] == pytest.approx(0.036453, abs=1e-5)
    assert "p.R247W" in aj["note"]


def test_hexa_australia_prints_its_ci_and_every_row_matches_its_stated_frequency(hexa):
    au = hexa.set_index("place_id").loc["australia-jewish-highschools"]
    assert au["n_tested"] == 7756 and au["carriers"] == 253
    assert au["carrier_frequency"] == pytest.approx(0.032620, abs=1e-5)
    assert au["ci_lower"] == pytest.approx(0.0289) and au["ci_upper"] == pytest.approx(0.0368)
    assert "3.26%" in au["note"]

    others = hexa.set_index("place_id").drop(index="australia-jewish-highschools")
    assert others["ci_lower"].isna().all() and others["ci_upper"].isna().all()


def test_hexa_is_the_only_table_with_a_row_without_a_doi(hexa):
    missing = hexa.loc[hexa["source_doi"].isna(), "place_id"].tolist()
    assert missing == ["montreal-ashkenazi-students"]
    assert hexa.loc[hexa["place_id"] == "montreal-ashkenazi-students", "source_pmid"].iloc[0] == 8808593
    rest = hexa.dropna(subset=["source_doi"])
    assert rest["source_doi"].str.startswith("10.").all()
    assert rest["source_pmid"].astype(str).str.fullmatch(r"\d{7,8}").all()


def test_hexa_the_two_abstract_only_rows_are_the_expected_ones(hexa):
    assert set(hexa.loc[hexa["reading_level"] == "abstract", "place_id"]) == {
        "us-multisite-ashkenazi", "montreal-ashkenazi-students",
    }


def test_hexa_assay_classes_and_the_parity_subset(hexa):
    """Golden test 3 scores against the DNA-confirmed rows with part_of applied: 1 row, not 2."""
    assert hexa["assay"].value_counts().to_dict() == {
        "enzyme_defined": 4, "dna_confirmed": 2, "unknown": 1,
    }
    assert set(hexa.loc[hexa["assay"] == "dna_confirmed", "place_id"]) == {
        "new-york-ashkenazi-jewish", "new-york-all-screenees",
    }
    parity = hexa_screening.parity_rows()
    assert hexa_screening.PARITY_ASSAY == "dna_confirmed"
    assert set(parity["place_id"]) == {"new-york-all-screenees"}
    assert len(parity) == 1
    assert parity.loc[0, "carriers"] == 69 and parity.loc[0, "n_tested"] == 2198
    # the returned set is non-overlapping: no returned row is part_of another returned row
    assert not parity["part_of"].isin(set(parity["place_id"])).any()


def test_smn1_parity_rows_drop_the_six_contained_group_rows(smn1):
    """Golden test 3 scores against the 14 non-overlapping rows: pan-ethnic plus 13 programmes."""
    parity = smn1_screening.parity_rows()
    groups = {"us-caucasian", "us-ashkenazi-jewish", "us-asian", "us-hispanic",
              "us-asian-indian", "us-african-american"}
    assert len(parity) == 14
    assert set(parity["place_id"]) == set(smn1["place_id"]) - groups
    assert "us-pan-ethnic" in set(parity["place_id"])
    assert not parity["part_of"].isin(set(parity["place_id"])).any()
    assert set(parity["design_class"]) == {"carrier_screening", "convenience"}


def test_hexa_part_of_marks_the_subset_row(hexa):
    by = hexa.set_index("place_id")
    assert by.loc["new-york-ashkenazi-jewish", "part_of"] == "new-york-all-screenees"
    assert pd.isna(by.loc["new-york-all-screenees", "part_of"])


def test_smn1_part_of_marks_the_six_group_rows(smn1):
    by = smn1.set_index("place_id")
    for g in ("us-caucasian", "us-ashkenazi-jewish", "us-asian", "us-hispanic",
              "us-asian-indian", "us-african-american"):
        assert by.loc[g, "part_of"] == "us-pan-ethnic"
    assert pd.isna(by.loc["us-pan-ethnic", "part_of"])


def test_the_sugarman_note_calls_the_36_false_positives_outside_the_count(smn1):
    """The 36 are false positives outside the 1,162 (PPV 1,162/(1,162+36)=97%), not part of it."""
    sg = smn1[smn1["source_pmid"].astype(str) == "21811307"].set_index("place_id")
    for pid in ("us-pan-ethnic", "us-caucasian", "us-ashkenazi-jewish", "us-hispanic"):
        n = sg.loc[pid, "note"]
        assert "false positives outside the 1,162" in n
        assert "1-copy count includes 36" not in n
    for pid in ("us-asian", "us-asian-indian", "us-african-american"):
        assert "36" not in sg.loc[pid, "note"]


def test_new_england_quotes_the_full_text_count(hexa):
    row = hexa.set_index("place_id").loc["new-england-franco-american"]
    assert row["reading_level"] == "full_text"
    assert "reduced to 38" in row["note"]
    assert row["carriers"] == 38


def test_zero_carrier_rows_are_allowed_by_the_loader():
    """A zero out of n is a real measurement; the loader must not refuse it."""
    frame = hexa_screening.truth_rows().copy()
    i = frame.index[frame["place_id"] == "madison-wisconsin"][0]
    frame.loc[i, "carriers"] = 0
    frame.loc[i, "carrier_frequency"] = 0.0
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "truth.csv"
        frame.to_csv(path, index=False)
        out = hexa_screening.read_truth_rows(path)
    assert out.loc[i, "carriers"] == 0


def test_hexa_the_remaining_core_numbers(hexa):
    by = hexa.set_index("place_id")
    assert by.loc["madison-wisconsin", "n_tested"] == 1599 and by.loc["madison-wisconsin", "carriers"] == 65
    assert by.loc["new-england-franco-american", "n_tested"] == 2783
    assert by.loc["new-england-franco-american", "carriers"] == 38
    assert by.loc["us-multisite-ashkenazi", "n_tested"] == 1036
    assert by.loc["us-multisite-ashkenazi", "carriers"] == 35
    assert by.loc["montreal-ashkenazi-students", "n_tested"] == 14844
    assert by.loc["montreal-ashkenazi-students", "carriers"] == 521


# ---- both tables ---------------------------------------------------------------------------


@pytest.mark.parametrize("module", [smn1_screening, hexa_screening])
def test_a_bad_row_is_refused(module):
    """Validation is structural: a typo in a closed vocabulary or a duplicate id is a hard error."""
    import tempfile
    from pathlib import Path

    frame = module.truth_rows().copy()
    broken = frame.copy()
    broken.loc[0, "design_class"] = "not_a_design"
    with pytest.raises(ValueError, match="design_class"):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "truth.csv"
            broken.to_csv(path, index=False)
            module.read_truth_rows(path)

    dup = frame.copy()
    dup.loc[1, "place_id"] = dup.loc[0, "place_id"]
    with pytest.raises(ValueError, match="place_id"):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "truth.csv"
            dup.to_csv(path, index=False)
            module.read_truth_rows(path)
