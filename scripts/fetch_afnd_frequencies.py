"""Harvest AFND allele frequencies from its JSON API (P1 acquisition, #520).

    python scripts/fetch_afnd_frequencies.py --out data/raw/afnd_frequencies.tsv

AFND was rebuilt in late 2026. The `.asp` result pages this script used to read all return 404 and
the site now serves a JSON API, documented at https://www.allelefrequencies.net/api-documentation/.
The output columns are unchanged, so `genomeos.observations.sources.afnd_frequencies`,
`afnd_cytokines`, `afnd_carriers` and the registry source need no edit.

**The frequency fields map onto the existing columns without conversion.** `geneFrequency` is a
fraction and `phenoFrequency` a percentage -- the same 100x split the old columns carried, which
the adapter already validates through `MAX_FRACTION`. A record showing `geneFrequency` 0.0972
beside `phenoFrequency` 18.287 confirms it: Hardy-Weinberg puts the carrier rate for an allele
frequency of 0.0972 at 18.49 per cent.

## The one trap that produces every other one

**An unrecognised parameter is ignored rather than rejected.** Nothing errors, nothing warns, and
the response is simply the unfiltered or unpaged set. Two consequences, both verified 2026-12-28:

- **The paging parameter is `currentPage`, not `page`.** `page`, `page=0`, `pageNumber`, `offset`,
  `from`, `start` and `pageIndex` are all ignored, so a fetcher asking for `page` receives the
  first `size` records every time and collects duplicates indefinitely. `iter_records` raises
  `PagingNotHonoured` the moment a page repeats its predecessor, so a name that stops working is
  loud rather than silent.
- **A misspelled filter widens the query instead of failing it.** A mistyped `locus` returns every
  locus, and those rows would be filed under the gene that was asked for, so `record_row` refuses a
  record whose allele names a different gene.

`size` caps at 500; `size=501` answers HTTP 400. At least one filter is required; a bare search
answers 400 `INVALID_SEARCH_CRITERIA`.

## The four families, and where each keeps its data

Each names its unit of work with a different parameter, which is what made two of them look broken:
KIR takes `gene` rather than `locus`, and cytokine frequencies live under `cytokine-frequencies`
rather than `allele-frequencies`. Querying either the other way answers 500 or 404.

Work units are read from AFND's own vocabulary endpoints rather than listed here. The old fetcher
took loci from the search form's `<select>` for the same reason -- a hard-coded list silently omits
whatever AFND adds -- and probing a guessed list is worse still, since it finds only the units that
currently hold records: probing found 17 HLA loci where `/hla/loci` reports 35.

Cytokine records have their own shape: a `gene` field of their own and a single `frequency`
percentage rather than the gene/pheno pair. KIR gene frequencies are presence/absence, so they
carry a phenotype percentage and a null `geneFrequency`, which lands as an empty cell rather than a
zero -- a null frequency is unknown, not a measured absence (#231).

One residual puzzle, reported rather than hidden: DPA1 reports 476 records and returns 475 however
it is paged, and per-region totals sum to one more than per-locus totals. One record in 164,507 is
counted but not served.

Population coordinates are **not** fetched here. `/populations/population-details?populationId=N`
restores what `pop6001c.asp` used to give, including `latitude` and `longitude` in the same
degrees-minutes form as the committed table, so `fetch_afnd.py` is repairable the same way. That
record also carries an `authorEmail`, which is a personal address and is not something to harvest
or commit.
"""

from __future__ import annotations

import argparse
import http.client
import json
import sys
import time
import urllib.parse
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

BASE = "www.allelefrequencies.net"
API = "/api"
USER_AGENT = "genomeOS-registry/0.1 (+https://github.com/genomeOS/genomeOS; research use)"

#: `size=501` answers HTTP 400, so this is the server's ceiling, not a politeness choice.
MAX_PAGE_SIZE = 500

#: A fraction column above 1.0 means the release changed units under us. The adapter makes the same
#: check on the written file; making it here means the bad value never reaches disk.
MAX_FRACTION = 1.0

#: Records AFND counts but will not serve, which is why `totalElements` is a cross-check rather
#: than the definition of completeness: DPA1 claims 476 and serves 475, DPB1 claims 5,848 and
#: serves 5,845, and per-region totals sum to one more than per-locus totals. A walk therefore
#: continues until the server returns an **empty** page rather than a short one, so "there is no
#: more" is something the server said and not something this script assumed. Any remaining gap is
#: reported per unit with both numbers and makes the run exit non-zero.


@dataclass(frozen=True)
class Family:
    """One AFND polymorphism family: where it is searched, how its unit of work is named, where its
    vocabulary comes from, and which fields its records use."""

    search: str
    param: str
    vocabulary: tuple[str, ...]
    allele_field: str = "allele"
    gene_field: str | None = None
    fraction_field: str | None = "geneFrequency"
    percent_field: str = "phenoFrequency"


FAMILIES: dict[str, Family] = {
    "hla": Family(
        search="/hla/allele-frequencies/search",
        param="locus",
        vocabulary=("/hla/loci?hlaType=classical", "/hla/loci?hlaType=non-classical"),
    ),
    "mic": Family(
        search="/mic/allele-frequencies/search",
        param="locus",
        vocabulary=("/mic/loci",),
    ),
    # Gene presence/absence, so there is no allele fraction: the percentage column carries it.
    "kir": Family(
        search="/kir/gene-frequencies/search",
        param="gene",
        vocabulary=("/kir/genes",),
        fraction_field=None,
    ),
    # Genotype frequencies. `afnd_cytokines` splits the allele column on its last space into locus
    # and genotype call, so the whole `AIF-1/ -932 CC` string has to survive.
    "cyt": Family(
        search="/cytokine/cytokine-frequencies/search",
        param="cytokine",
        vocabulary=("/cytokine/cytokines",),
        allele_field="cytokine",
        gene_field="gene",
        fraction_field=None,
        percent_field="frequency",
    ),
}

COLUMNS = ("group", "gene", "allele", "population", "indivs_over_n", "alleles_over_2n", "n",
           "retrieved_at")


class PagingNotHonoured(RuntimeError):
    """The server returned the same page twice, so the paging parameter is not being read."""


class IncompleteHarvest(RuntimeError):
    """Fewer records came back than the server said exist."""


def family_for(name: str) -> Family:
    key = name.strip().lower()
    if key not in FAMILIES:
        raise ValueError(f"unknown AFND family {name!r}; expected one of {sorted(FAMILIES)}")
    return FAMILIES[key]


def endpoint_for(name: str) -> str:
    return family_for(name).search


def _number(value: object, field: str) -> str:
    """A frequency as the TSV carries it: the printed value, or empty where AFND has none.

    A null frequency is unknown, not a measured zero. Writing 0 would assert that a rare allele was
    looked for and not found, the claim #231 refused.
    """
    if value is None or value == "":
        return ""
    if field == "geneFrequency" and float(value) > MAX_FRACTION:
        raise ValueError(
            f"{field} is {value}, above {MAX_FRACTION}: AFND reports the allele fraction here and "
            f"the individual percentage in phenoFrequency. A fraction over 1.0 means the release "
            f"changed units, which is a hard error rather than something to rescale (§12)."
        )
    return str(value)


def gene_for(record: dict, group: str, unit: str) -> str:
    """The gene a record belongs to.

    HLA alleles name their gene (`DQB1*03:01`); MIC and KIR alleles do not (`A10` under MICA,
    `2DL1` under gene 2DL1); cytokine records carry a `gene` of their own. Reading the allele for
    all of them would file every MIC record under gene `A10`, and the variant id asserts family and
    gene, so a wrong one misstates what was measured (#134).
    """
    family = family_for(group)
    if family.gene_field:
        named = str(record.get(family.gene_field, "")).strip()
        if named:
            return named
    allele = str(record.get(family.allele_field, "")).strip()
    if group != "hla" or "*" not in allele:
        return unit
    named = allele.split("*", 1)[0]
    if named.upper() != unit.strip().upper():
        raise ValueError(
            f"record for allele {allele!r} names gene {named!r} but the query asked for locus "
            f"{unit!r}. AFND ignores a parameter it does not recognise instead of rejecting it, so "
            f"a misspelled locus returns every locus; these rows would be filed under the wrong "
            f"gene."
        )
    return named


def record_row(record: dict, group: str, unit: str, retrieved_at: str) -> tuple[str, ...]:
    """One API record as a row of the output table."""
    family = family_for(group)
    allele = str(record.get(family.allele_field, "")).strip()
    population = str(record.get("population", "")).strip()
    if not allele or not population:
        raise ValueError(f"record has no {family.allele_field} or no population: {record!r}")
    sample = record.get("sampleSize")
    fraction = (
        "" if family.fraction_field is None
        else _number(record.get(family.fraction_field), family.fraction_field)
    )
    return (
        group,
        gene_for(record, group, unit),
        allele,
        population,
        _number(record.get(family.percent_field), family.percent_field),
        fraction,
        "" if sample is None else str(sample),
        retrieved_at,
    )


def search_path(family: str, filters: dict[str, str], page: int, size: int) -> str:
    """The request path for one page of a search.

    `currentPage` is the paging parameter. `page` is not one this API has, and it answers an
    unknown parameter by ignoring it, so spelling it that way returns page one every time.
    """
    query = urllib.parse.urlencode({**filters, "currentPage": page, "size": size})
    return f"{API}{endpoint_for(family)}?{query}"


def iter_records(
    fetch: Callable[[str], dict],
    family: str,
    filters: dict[str, str],
    size: int = MAX_PAGE_SIZE,
) -> Iterator[dict]:
    """Every record matching `filters`, walking pages until the server's own total is reached."""
    if size > MAX_PAGE_SIZE:
        raise ValueError(
            f"size {size} exceeds the server's cap of {MAX_PAGE_SIZE}; "
            f"size={MAX_PAGE_SIZE + 1} answers HTTP 400"
        )
    if not filters:
        raise ValueError(
            "a search needs at least one filter: a bare query answers HTTP 400 "
            "INVALID_SEARCH_CRITERIA, and an unrecognised parameter is ignored rather than "
            "rejected, so an empty filter set would read as the unfiltered corpus"
        )

    collected = 0
    total: int | None = None
    previous: tuple[str, str] | None = None
    page = 1
    while True:
        payload = fetch(search_path(family, filters, page, size))
        content = list(payload.get("content") or [])
        if total is None:
            total = int(payload.get("totalElements") or 0)
        if not content:
            break

        allele_field = family_for(family).allele_field
        first = (str(content[0].get(allele_field)), str(content[0].get("populationId")))
        if previous is not None and first == previous:
            raise PagingNotHonoured(
                f"page {page} of {family} {filters} repeats page {page - 1}: the server is not "
                f"reading the currentPage parameter and is answering every request with the first "
                f"{size} records, so pages cannot be walked"
            )
        previous = first

        yield from content
        collected += len(content)
        if collected >= total:
            break
        # Deliberately not `len(content) < size`: AFND counts records it will not serve, so a short
        # page is not proof of the end. Asking once more and seeing an empty page is.
        page += 1

    shortfall = (total or 0) - collected
    if shortfall > 0:
        raise IncompleteHarvest(
            f"{family} {filters} served {collected} of the {total} it counts, {shortfall} short, "
            f"and then returned an empty page. AFND counts records it will not serve, so this is "
            f"most likely its arithmetic rather than a lost row -- but it is reported rather than "
            f"assumed."
        )


def work_units(fetch_json: Callable[[str], object], family: str) -> list[str]:
    """The loci, genes or genotypes to harvest, read from AFND's own vocabulary endpoints.

    De-duplicated, because HLA is read from two lists: a locus named by both `classical` and
    `non-classical` would otherwise be harvested twice and double every one of its rows.
    """
    units: list[str] = []
    for path in family_for(family).vocabulary:
        answer = fetch_json(f"{API}{path}")
        if isinstance(answer, list):
            units.extend(str(v) for v in answer if str(v).strip())
    return list(dict.fromkeys(units))


class Session:
    """One HTTPS connection, reused. Opening a fresh one per request would cost the server far more
    than it costs us."""

    def __init__(self, timeout: int) -> None:
        self.timeout = timeout
        self._conn: http.client.HTTPSConnection | None = None

    def get(self, path: str) -> object:
        for attempt in range(3):
            try:
                if self._conn is None:
                    self._conn = http.client.HTTPSConnection(BASE, timeout=self.timeout)
                self._conn.request(
                    "GET", path,
                    headers={"User-Agent": USER_AGENT, "Accept": "application/json",
                             "Connection": "keep-alive"},
                )
                response = self._conn.getresponse()
                body = response.read()
                if response.status != 200:
                    raise RuntimeError(f"HTTP {response.status} for {path}: {body[:200]!r}")
                return json.loads(body.decode("utf-8", errors="replace"))
            except Exception:  # noqa: BLE001 - retried; a dead connection must not poison the run
                if self._conn is not None:
                    self._conn.close()
                self._conn = None
                if attempt == 2:
                    raise
                time.sleep(2 * (attempt + 1))
        raise RuntimeError("unreachable")

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()


def main() -> int:
    ap = argparse.ArgumentParser(description="Harvest AFND frequencies from the JSON API.")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--families", nargs="*", default=list(FAMILIES))
    ap.add_argument("--delay", type=float, default=0.25)
    ap.add_argument("--timeout", type=int, default=120)
    ap.add_argument("--size", type=int, default=MAX_PAGE_SIZE)
    ap.add_argument("--units", nargs="*", help="harvest only these loci/genes, for a trial run")
    ap.add_argument("--survey", action="store_true",
                    help="report the work units and their record counts, and write nothing")
    args = ap.parse_args()

    session = Session(args.timeout)
    retrieved = datetime.now(UTC).date().isoformat()

    def fetch(path: str) -> dict:
        payload = session.get(path)
        time.sleep(args.delay)
        return payload if isinstance(payload, dict) else {}

    def fetch_json(path: str) -> object:
        payload = session.get(path)
        time.sleep(args.delay)
        return payload

    rows: list[tuple[str, ...]] = []
    failures: list[str] = []
    shortfalls: list[str] = []
    refusals: list[str] = []
    try:
        for name in args.families:
            family = family_for(name)
            units = work_units(fetch_json, name)
            if args.units:
                wanted = {u.lower() for u in args.units}
                units = [u for u in units if u.lower() in wanted]
            print(f"{name}: {len(units)} {family.param} value(s)", flush=True)

            for unit in units:
                filters = {family.param: unit}
                if args.survey:
                    head = fetch(search_path(name, filters, 1, 1))
                    total = int(head.get("totalElements") or 0)
                    if total:
                        print(f"  {name}/{unit}: {total:,}", flush=True)
                    continue
                found = 0
                refused: list[str] = []
                try:
                    for record in iter_records(fetch, name, filters, args.size):
                        # A record is refused on its own, not with its locus: one population with
                        # its two frequency columns transposed must not cost the other 38,000 rows.
                        try:
                            rows.append(record_row(record, name, unit, retrieved))
                        except ValueError as exc:
                            refused.append(
                                f"{record.get('population')!r} {record.get(family.allele_field)!r}:"
                                f" {exc}"
                            )
                            continue
                        found += 1
                except IncompleteHarvest as exc:
                    shortfalls.append(f"{name}/{unit}: {exc}")
                except (PagingNotHonoured, ValueError) as exc:
                    failures.append(f"{name}/{unit}: {exc}")
                    print(f"  FAIL {name}/{unit}: {exc}", file=sys.stderr)
                if refused:
                    refusals.extend(f"{name}/{unit} {note}" for note in refused)
                if found or refused:
                    print(f"  {name}/{unit}: {found:,} rows"
                          f"{f', {len(refused)} refused' if refused else ''}", flush=True)
    finally:
        session.close()

    if args.survey:
        return 0

    if rows:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("w", encoding="utf-8") as stream:
            stream.write("\t".join(COLUMNS) + "\n")
            for row in rows:
                stream.write("\t".join(str(c).replace("\t", " ") for c in row) + "\n")
        print(f"\nwrote {args.out}: {len(rows):,} rows")

    if refusals:
        print(f"\n{len(refusals)} record(s) refused, and left out of the file:", file=sys.stderr)
        for note in refusals:
            print(f"  - {note}", file=sys.stderr)
    if shortfalls:
        print(f"\n{len(shortfalls)} unit(s) served fewer records than AFND counts. The rows it "
              f"did serve are in the file; the gap is AFND's count, reported rather than "
              f"assumed:", file=sys.stderr)
        for note in shortfalls:
            print(f"  - {note}", file=sys.stderr)
    if failures:
        print(f"\n{len(failures)} unit(s) failed outright; the file is incomplete for them:",
              file=sys.stderr)
        for note in failures:
            print(f"  - {note}", file=sys.stderr)
    return 1 if (failures or shortfalls or refusals) else 0


if __name__ == "__main__":
    raise SystemExit(main())
