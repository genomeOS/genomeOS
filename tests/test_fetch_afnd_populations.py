"""`scripts/fetch_afnd.py` against AFND's JSON API (#520).

The population table is the registry's spine: `pop_id` is the key every published artifact's
provenance resolves through, so these tests are mostly about *not changing* it. The API indexes
populations by a numeric id this project has never stored, so the mapping from AFND's name to the
established `pop_id` has to be reproduced rather than re-derived.
"""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from scripts import fetch_afnd as fp


def detail(**overrides: object) -> dict[str, object]:
    """One `population-details` entry, shaped as the live API returns it."""
    record = {
        "population": "Albania",
        "latitude": "41\u00b0 0' N",
        "longitude": "20\u00b0 0' E",
        "family": "Not Known",
        "urbanRural": "Unknown",
        "source": "Anthropology Study",
        "ethnicity": "Caucasoid",
        "geographicalRegion": "Europe",
        "sampleSize": "160",
        "sampleYear": "2009",
        "authorEmail": "someone@example.invalid",
        "authors": "G. Sulcebe, A. Sanchez-Mazas",
        "article": "HLA allele and haplotype frequencies in the Albanian population",
        "notes": "",
    }
    record.update(overrides)
    return record


def test_the_columns_are_the_ones_the_registry_adapter_reads() -> None:
    """The adapter reads this file by column name, so the header is a contract, not a convenience."""
    assert fp.COLUMNS == (
        "pop_id", "population", "latitude", "longitude", "family", "urban_rural",
        "sample_source", "ethnic_origin", "geographic_region", "sample_size", "test_date",
        "source_url", "retrieved_at",
    )


def test_a_record_maps_onto_those_columns() -> None:
    row = fp.record_row(detail(), pop_id="albania", population_id=2699, retrieved="2026-12-28")
    assert dict(zip(fp.COLUMNS, row, strict=True)) == {
        "pop_id": "albania",
        "population": "Albania",
        "latitude": "41\u00b0 0' N",
        "longitude": "20\u00b0 0' E",
        "family": "Not Known",
        "urban_rural": "Unknown",
        "sample_source": "Anthropology Study",
        "ethnic_origin": "Caucasoid",
        "geographic_region": "Europe",
        "sample_size": "160",
        "test_date": "2009",
        "source_url": (
            "https://www.allelefrequencies.net/api/populations/"
            "population-details?populationId=2699"
        ),
        "retrieved_at": "2026-12-28",
    }


def test_the_author_email_is_never_written() -> None:
    """`population-details` carries a personal address. It is irrelevant to a population registry
    and is not collected -- the same position the previous fetcher took about the HTML pages."""
    row = fp.record_row(detail(), pop_id="albania", population_id=2699, retrieved="2026-12-28")
    assert "someone@example.invalid" not in "\t".join(row)
    assert "authorEmail" not in fp.FIELDS


def test_the_degree_sign_is_passed_through_unchanged() -> None:
    """The API prints U+00B0 where the committed table has U+00BA. Both parse, so neither is
    rewritten: a fetcher that edits a character it does not have to is a fetcher that can be wrong
    about which character that was."""
    row = fp.record_row(detail(), pop_id="x", population_id=1, retrieved="2026-12-28")
    assert dict(zip(fp.COLUMNS, row, strict=True))["latitude"] == "41\u00b0 0' N"


def test_a_blank_coordinate_is_written_blank_and_not_defaulted() -> None:
    """§6 gives `uncertainty_radius_km` no default, and the registry adapter is what refuses a
    population with no coordinate. The fetcher's job is to report what AFND holds, exactly."""
    row = fp.record_row(
        detail(latitude="", longitude=""), pop_id="x", population_id=1, retrieved="2026-12-28"
    )
    mapped = dict(zip(fp.COLUMNS, row, strict=True))
    assert mapped["latitude"] == ""
    assert mapped["longitude"] == ""


def test_the_trailing_space_in_an_api_name_is_stripped() -> None:
    """The API returns `Chile Mapuche ` where the committed table has `Chile Mapuche`. Left alone
    the name joins against nothing and the population looks new."""
    assert fp.slug_for("Chile Mapuche ") == "chile-mapuche"
    row = fp.record_row(
        detail(population="Chile Mapuche "), pop_id="chile-mapuche", population_id=1,
        retrieved="2026-12-28",
    )
    assert dict(zip(fp.COLUMNS, row, strict=True))["population"] == "Chile Mapuche"


class TestPopIdStability:
    """`pop_id` is published provenance: re-deriving it is how an artifact silently re-keys."""

    def test_an_established_id_is_preserved_even_when_the_rule_disagrees(self, tmp_path: Path) -> None:
        """`Mexico Veracruz, Xalapa` is committed as `mexico-veracruz-xalapa-2` because another
        name claimed the bare slug first. Nothing in the name says so, so the only way to get it
        right is to read what was already published."""
        table = tmp_path / "pops.tsv"
        table.write_text(
            "pop_id\tpopulation\n"
            "mexico-veracruz-xalapa\tMexico Veracruz Xalapa\n"
            "mexico-veracruz-xalapa-2\tMexico Veracruz, Xalapa\n",
            encoding="utf-8",
        )
        ids = fp.established_ids(table)
        assert ids["Mexico Veracruz, Xalapa"] == "mexico-veracruz-xalapa-2"
        assert fp.slug_for("Mexico Veracruz, Xalapa") == "mexico-veracruz-xalapa"

    def test_a_new_population_is_minted_from_the_rule(self, tmp_path: Path) -> None:
        table = tmp_path / "pops.tsv"
        table.write_text("pop_id\tpopulation\nalbania\tAlbania\n", encoding="utf-8")
        assigned = fp.assign_ids(["Albania", "China Dalian Han"], fp.established_ids(table))
        assert assigned == {"Albania": "albania", "China Dalian Han": "china-dalian-han"}

    def test_a_new_name_never_takes_an_id_already_in_use(self, tmp_path: Path) -> None:
        """A new population whose name collides with a published one must take the suffix itself.
        The alternative -- renumbering the established row -- changes a key that artifacts cite."""
        table = tmp_path / "pops.tsv"
        table.write_text(
            "pop_id\tpopulation\nmexico-veracruz-xalapa\tMexico Veracruz Xalapa\n", encoding="utf-8"
        )
        assigned = fp.assign_ids(
            ["Mexico Veracruz Xalapa", "Mexico Veracruz, Xalapa"], fp.established_ids(table)
        )
        assert assigned["Mexico Veracruz Xalapa"] == "mexico-veracruz-xalapa"
        assert assigned["Mexico Veracruz, Xalapa"] == "mexico-veracruz-xalapa-2"

    def test_two_new_names_colliding_are_both_given_distinct_ids(self) -> None:
        assigned = fp.assign_ids(["Foo Bar", "Foo, Bar"], {})
        assert sorted(assigned.values()) == ["foo-bar", "foo-bar-2"]

    def test_a_published_population_missing_upstream_is_a_hard_error(self, tmp_path: Path) -> None:
        """§12: never silently drop a row. A population that vanishes from AFND would quietly
        remove coordinates that published artifacts resolve through."""
        table = tmp_path / "pops.tsv"
        table.write_text(
            "pop_id\tpopulation\nalbania\tAlbania\ngone\tVanished Population\n", encoding="utf-8"
        )
        with pytest.raises(fp.PopulationWithdrawn, match="Vanished Population"):
            fp.assign_ids(["Albania"], fp.established_ids(table), require_established=True)


class TestDetailEntries:
    def test_one_entry_is_the_normal_case(self) -> None:
        assert fp.single_entry([detail()], population_id=1)["population"] == "Albania"

    def test_entries_that_agree_on_every_mapped_field_collapse_to_one(self) -> None:
        """Only the mapped fields matter; two entries differing solely in their article citation
        describe the same population."""
        entries = [detail(article="First paper"), detail(article="Second paper")]
        assert fp.single_entry(entries, population_id=1)["population"] == "Albania"

    def test_entries_that_disagree_on_a_mapped_field_are_refused(self) -> None:
        """Picking one silently would publish a coordinate chosen by arrival order."""
        entries = [detail(), detail(latitude="9\u00b0 0' S")]
        with pytest.raises(fp.ConflictingDetail, match="latitude"):
            fp.single_entry(entries, population_id=1)

    def test_no_entry_at_all_is_refused(self) -> None:
        with pytest.raises(fp.ConflictingDetail, match="no detail"):
            fp.single_entry([], population_id=1)


def test_the_index_endpoint_is_the_one_that_lists_every_population() -> None:
    """`/populations/summary` totals 1,826 and this endpoint returns 1,826 entries; there is no
    `/populations` collection (404)."""
    assert fp.INDEX == "/api/populations/by-geographical-region"


def test_a_written_file_round_trips_through_the_reader_the_adapter_uses(tmp_path: Path) -> None:
    out = tmp_path / "afnd_populations.tsv"
    rows = [fp.record_row(detail(), pop_id="albania", population_id=2699, retrieved="2026-12-28")]
    fp.write_table(out, rows)
    parsed = list(csv.DictReader(out.open(encoding="utf-8"), delimiter="\t"))
    assert parsed[0]["pop_id"] == "albania"
    assert parsed[0]["latitude"] == "41\u00b0 0' N"
    assert len(parsed) == 1


class TestTheFrozenTableIsNotOverwritten:
    """`data/raw/afnd_populations.tsv` is the released `afnd-2026-08` registry's input, published at
    `releases/2026-10-17/raw/afnd_populations.tsv` and byte-identical to it. Rewriting it would
    retroactively change what a released registry version means, so a refetch goes to a new path and
    becomes a new registry version."""

    def test_the_legacy_path_is_refused_as_an_output(self) -> None:
        with pytest.raises(fp.FrozenTable, match="released"):
            fp.check_out_path(Path("data/raw/afnd_populations.tsv"))

    def test_the_legacy_path_is_refused_however_it_is_spelled(self) -> None:
        with pytest.raises(fp.FrozenTable):
            fp.check_out_path(Path("./data/raw/./afnd_populations.tsv"))

    def test_a_versioned_path_is_accepted(self) -> None:
        fp.check_out_path(Path("data/raw/afnd/2026-12/afnd_populations.tsv"))

    def test_the_default_output_is_versioned(self) -> None:
        assert fp.DEFAULT_OUT == Path("data/raw/afnd/2026-12/afnd_populations.tsv")


class TestUnplaceablePopulations:
    """The registry build refuses *any* refused row (v1 §12), so a row the registry cannot place
    cannot be written as though it could. AFND publishes three such populations: `0\u00b0 0'` with no
    hemisphere, which is not a coordinate."""

    def test_a_coordinate_with_no_hemisphere_is_unplaceable(self) -> None:
        assert not fp.is_placeable({"latitude": "0\u00b0 0'", "longitude": "0\u00b0 0'"})

    def test_a_real_coordinate_is_placeable(self) -> None:
        assert fp.is_placeable({"latitude": "41\u00b0 0' N", "longitude": "20\u00b0 0' E"})

    def test_placeability_is_decided_by_the_registry_adapter_itself(self) -> None:
        """Not by a second rule kept in step by hand: the fetcher asks the same parser the registry
        uses, so the two cannot drift apart."""
        from genomeos.registry.sources import afnd as registry
        assert fp.parse_dms is registry.parse_dms

    def test_a_blank_coordinate_is_unplaceable_too(self) -> None:
        assert not fp.is_placeable({"latitude": "", "longitude": ""})
