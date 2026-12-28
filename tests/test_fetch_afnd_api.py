"""AFND JSON-API harvest (P1 acquisition, #520).

AFND was rebuilt and the `.asp` pages the old fetcher read now 404. The replacement reads the JSON
API. These tests target the ways that API can hand back a wrong corpus without erroring:

1. **An unrecognised parameter is ignored rather than rejected.** This is the trap behind every
   other one here. `page` is not the paging parameter -- `currentPage` is -- and asking for `page`
   does not fail, it silently returns the first page every time. The same holds for a misspelled
   `locus`, which returns every locus instead of erroring.
2. **The two frequency fields carry different units.** `geneFrequency` is a fraction and
   `phenoFrequency` a percentage, a 100x difference in one record. Reading one into the other's
   column yields 18 where 0.18 was meant, and `ac <= an` still holds, so nothing downstream
   catches it.
3. **A truncated result looks like a complete one.** `size` caps at 500, so a query must be paged
   to completion or refused; a prefix written as the whole set is what §12 calls a hard error.

The transport is injected, so none of this touches the network.
"""

from __future__ import annotations

import pytest

from scripts import fetch_afnd_frequencies as fa


def page(records: list[dict], total: int | None = None, size: int = 500) -> dict:
    """An API page shaped like AFND's: `content` plus the paging envelope."""
    return {
        "content": records,
        "totalElements": len(records) if total is None else total,
        "currentPage": 1,
        "size": size,
        "totalPages": 1,
    }


def record(allele: str = "A*01", population: str = "Albania pop 2", **over: object) -> dict:
    """An HLA/MIC-shaped record. Verified against the live API on 2026-12-28."""
    return {
        "allele": allele,
        "population": population,
        "populationId": "2699",
        "geneFrequency": 0.0972,
        "phenoFrequency": 18.287,
        "sampleSize": 432,
        "countryCode": "ALB",
        "ethnicity": "Caucasoid",
        "populationStandard": "Bronze",
    } | over


def cytokine_record(**over: object) -> dict:
    """A cytokine record, whose shape differs: its own `gene`, and one `frequency` rather than the
    gene/pheno pair."""
    return {
        "cytokine": "AIF-1/ -932 CC",
        "gene": "AIF-1/",
        "frequency": 84.3,
        "population": "USA Southeast African American Cytokine",
        "populationId": "2158",
        "sampleSize": 250,
    } | over


# --- the units trap -------------------------------------------------------------------------


def test_the_fraction_and_the_percentage_land_in_their_own_columns() -> None:
    """`geneFrequency` is the allele fraction, `phenoFrequency` the individual percentage.

    AFND reports both for one record and they differ by about 100x: allele frequency 0.0972 goes
    with phenotype frequency 18.287 per cent, which is what Hardy-Weinberg predicts for it.
    Swapping them is undetectable downstream.
    """
    row = fa.record_row(record(), "hla", "A", "2026-12-28")
    assert row == ("hla", "A", "A*01", "Albania pop 2", "18.287", "0.0972", "432", "2026-12-28")


def test_a_fraction_above_one_is_refused() -> None:
    """Some records have the two columns transposed, and only the bound catches it.

    Found in the 2026-12-28 harvest: every DRB1, DQA1 and DQB1 record for `Czech Republic pop 3`
    carries the percentage in `geneFrequency` and the fraction in `phenoFrequency` -- 22.2 beside
    0.119, where Hardy-Weinberg gives 1-(1-0.119)^2 = 22.4 per cent. Written as-is, those rows
    enter as allele frequencies of 22. The row is refused rather than swapped back: correcting it
    here would be inventing a value for an upstream error.
    """
    with pytest.raises(ValueError, match="geneFrequency"):
        fa.record_row(record(geneFrequency=18.287), "hla", "A", "2026-12-28")


def test_a_missing_frequency_stays_empty_rather_than_becoming_zero() -> None:
    """A null frequency is unknown, not an observed absence. Publishing it as 0 would assert that a
    rare allele was looked for and not found (#231). KIR relies on this: its records carry a
    phenotype percentage and a null `geneFrequency`.
    """
    row = fa.record_row(record(geneFrequency=None), "hla", "A", "2026-12-28")
    assert row[5] == ""


# --- the gene column, per family --------------------------------------------------------------


def test_each_family_takes_its_gene_from_the_right_place() -> None:
    """HLA alleles name their gene (`DQB1*03:01`); MIC and KIR alleles do not (`A10` under MICA,
    `2DL1` under gene 2DL1); cytokine records carry their own `gene`.

    Reading the allele for all of them would file every MIC row under gene `A10`. The variant id
    asserts family and gene, so a wrong one misstates what was measured (#134).
    """
    assert fa.record_row(record("DQB1*03:01"), "hla", "DQB1", "D")[1] == "DQB1"
    assert fa.record_row(record("A10"), "mic", "MICA", "D")[1] == "MICA"
    assert fa.record_row(record("2DL1", geneFrequency=None), "kir", "2DL1", "D")[1] == "2DL1"
    assert fa.record_row(cytokine_record(), "cyt", "AIF-1/ -932 CC", "D")[1] == "AIF-1/"


def test_the_cytokine_allele_keeps_the_genotype_the_adapter_splits_off() -> None:
    """`afnd_cytokines` splits this column on its last space into locus and genotype call, so the
    full `AIF-1/ -932 CC` string has to survive, and the genotype percentage belongs in the
    percentage column with no allele fraction beside it."""
    row = fa.record_row(cytokine_record(), "cyt", "AIF-1/ -932 CC", "2026-12-28")
    assert row[2] == "AIF-1/ -932 CC"
    assert row[4] == "84.3"
    assert row[5] == ""


def test_an_allele_from_another_gene_means_the_locus_filter_was_dropped() -> None:
    """The API ignores a parameter it does not recognise instead of rejecting it, so a misspelled
    `locus` returns every locus and those rows would be filed under the gene that was asked for. A
    record whose allele names a different gene is the signal that happened."""
    with pytest.raises(ValueError, match="locus"):
        fa.record_row(record("B*07:02"), "hla", "A", "2026-12-28")


# --- paging ------------------------------------------------------------------------------------


def test_the_paging_parameter_is_currentpage() -> None:
    """`page` is not a parameter this API has, and it answers an unknown parameter by ignoring it,
    so asking for `page` returns page one every time without error. Verified 2026-12-28:
    `currentPage` pages correctly while `page`, `page=0`, `pageNumber`, `offset`, `from`, `start`
    and `pageIndex` are all ignored. Pinned because the failure is silent.
    """
    path = fa.search_path("hla", {"locus": "A"}, page=3, size=100)
    assert "currentPage=3" in path
    assert "page=3" not in path.replace("currentPage=3", "")


def test_a_repeated_first_record_raises_instead_of_duplicating_the_page() -> None:
    """The guard that catches a paging parameter the server does not know.

    If the name is ever wrong again -- renamed upstream, or mistyped here -- every request returns
    the same first page, and without this the harvest is a pile of duplicates that still looks
    like a successful run.
    """
    same = [record("A*01"), record("A*02")]
    calls: list[int] = []

    def fetch(path: str) -> dict:
        calls.append(len(calls) + 1)
        return page(same, total=500, size=2)

    with pytest.raises(fa.PagingNotHonoured, match="currentPage"):
        list(fa.iter_records(fetch, "hla", {"locus": "A"}, size=2))
    assert len(calls) == 2, "it must stop at the first repeat, not keep requesting"


def test_records_are_collected_across_pages() -> None:
    pages = {
        1: page([record("A*01")], total=2, size=1),
        2: page([record("A*02")], total=2, size=1),
    }

    def fetch(path: str) -> dict:
        return pages[int(path.split("currentPage=")[1].split("&")[0])]

    got = list(fa.iter_records(fetch, "hla", {"locus": "A"}, size=1))
    assert [r["allele"] for r in got] == ["A*01", "A*02"]


def test_a_harvest_shorter_than_the_claimed_total_is_an_error() -> None:
    """A prefix must not be written as if it were the set. The message names both numbers."""

    def fetch(path: str) -> dict:
        number = int(path.split("currentPage=")[1].split("&")[0])
        return page([record("B*07:02")] if number == 1 else [], total=57086, size=500)

    with pytest.raises(fa.IncompleteHarvest, match="57086"):
        list(fa.iter_records(fetch, "hla", {"locus": "B"}))


def test_every_served_record_is_kept_even_when_the_count_does_not_match() -> None:
    """AFND counts records it will not serve: DPA1 claims 476 and serves 475, DPB1 claims 5,848 and
    serves 5,845. The rows it does serve are still the data, so they are yielded before the gap is
    reported -- the caller keeps them and the run exits non-zero.
    """
    served = [record(f"DPA1*{n:02d}") for n in range(3)]

    def fetch(path: str) -> dict:
        number = int(path.split("currentPage=")[1].split("&")[0])
        return page(served if number == 1 else [], total=len(served) + 1, size=500)

    collected = []
    with pytest.raises(fa.IncompleteHarvest, match="1 short"):
        for item in fa.iter_records(fetch, "hla", {"locus": "DPA1"}):
            collected.append(item)
    assert len(collected) == len(served), "the served rows must reach the caller"


def test_a_page_size_over_the_server_cap_is_refused_before_the_request() -> None:
    """`size=501` answers HTTP 400; naming it locally beats decoding a 400."""
    with pytest.raises(ValueError, match="500"):
        list(fa.iter_records(lambda path: page([]), "hla", {"locus": "A"}, size=501))


def test_a_query_with_no_filter_is_refused() -> None:
    """A bare search answers 400 INVALID_SEARCH_CRITERIA, and since an unknown parameter is
    ignored, an empty filter set would read as the unfiltered corpus."""
    with pytest.raises(ValueError, match="filter"):
        list(fa.iter_records(lambda path: page([]), "hla", {}))


# --- the four families ---------------------------------------------------------------------


def test_all_four_families_have_an_endpoint_and_a_filter_parameter() -> None:
    """Each family names its unit of work with a different parameter, and #520 recorded KIR and
    cytokines as unreachable because it queried them with the wrong one: KIR takes `gene`, not
    `locus`, and cytokine frequencies live under `cytokine-frequencies`, not `allele-frequencies`.
    All four answered on 2026-12-28.
    """
    assert fa.FAMILIES["hla"].search == "/hla/allele-frequencies/search"
    assert fa.FAMILIES["mic"].search == "/mic/allele-frequencies/search"
    assert fa.FAMILIES["kir"].search == "/kir/gene-frequencies/search"
    assert fa.FAMILIES["cyt"].search == "/cytokine/cytokine-frequencies/search"
    assert [fa.FAMILIES[f].param for f in ("hla", "mic", "kir", "cyt")] == [
        "locus", "locus", "gene", "cytokine",
    ]


def test_an_unknown_family_is_refused() -> None:
    with pytest.raises(ValueError, match="unknown AFND family"):
        fa.endpoint_for("hlaa")


def test_the_work_units_come_from_the_api_not_from_a_list_here() -> None:
    """The loci, genes and cytokine genotypes are read from AFND's own vocabulary endpoints.

    The old fetcher read them from the search form's `<select>` for the same reason: a hard-coded
    list silently omits whatever AFND adds. Probing a guessed list also under-reports -- it finds
    only the units that currently hold records, where `/hla/loci` returns the full set.
    """
    asked: list[str] = []

    def vocabulary(path: str) -> object:
        asked.append(path)
        return ["A", "B"] if "classical" in path and "non-" not in path else ["B", "DRB9"]

    # HLA is read from two lists, so a locus named by both must be harvested once, not twice.
    assert fa.work_units(vocabulary, "hla") == ["A", "B", "DRB9"]
    assert asked == [
        "/api/hla/loci?hlaType=classical",
        "/api/hla/loci?hlaType=non-classical",
    ]
    assert fa.FAMILIES["kir"].vocabulary == ("/kir/genes",)
