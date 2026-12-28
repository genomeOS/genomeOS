"""Harvest AFND population metadata into the TSV `registry.sources.afnd` consumes (P0, #18).

    python scripts/fetch_afnd.py --out data/raw/afnd_populations.tsv

**Licence status — read before using the output.** AFND publishes no licence. The footer's
"Licensing" link resolves to a page carrying only a disclaimer and a privacy policy, and pages are
marked "©2003-2026 The Allele Frequency Net Database". re3data records the repository as public
domain, but that is third-party catalogue metadata, not a grant. This script exists because the
project owner decided on 2026-08-26 to proceed on an assumed-open basis (#117). **That assumption
is recorded here rather than in someone's memory so it can be revisited**, and it governs
redistribution as much as collection — #66 still applies to anything derived from this data.

**Two hops, both public, both JSON.** AFND's 2026 rebuild retired the `pop6001b.asp` /
`pop6001c.asp` pages this script used to read; they now 404. The same two hops exist over the API:

1. ``/api/populations/by-geographical-region`` — one request, no query, every population with its
   numeric ``id``. There is no ``/api/populations`` collection (404), and this endpoint's count
   agrees with ``/api/populations/summary``.
2. ``/api/populations/population-details?populationId=<id>`` — the coordinate and the
   ascertainment fields, under the names `FIELDS` maps.

**`pop_id` is preserved, never re-derived.** This is the point of the whole script. `pop_id` is the
key published artifacts resolve their provenance through, and the API indexes populations by a
numeric id this project has never stored. The established name-to-id mapping is therefore read back
out of the existing table and kept verbatim; only a name that has never been published gets a new
id, minted by `slug_for`. The rule reproduces 1,820 of the 1,821 published ids on its own, and the
exception shows why reading beats re-deriving: `Mexico Veracruz, Xalapa` is published as
`mexico-veracruz-xalapa-2` because `Mexico Veracruz Xalapa` claimed the bare slug first, and
nothing in the name records that. A new name that collides takes the suffix itself, so an
established id can never be renumbered by something arriving later.

A population that is in the published table but absent upstream raises rather than vanishing from
the output (§12): it would otherwise remove, without a word, the coordinates that published
artifacts resolve through.

**Deliberately polite.** One request at a time with a delay between them, over a single reused
connection — about 1,800 small requests to a public academic server, and no reason to hurry. The
index costs one request; the details cost one each.

**Author e-mail addresses are in these records and are not collected.** `population-details`
returns an `authorEmail`. It is personal data, irrelevant to a population registry, and there is
no reason to hold it — the same position this script took about the HTML pages.
"""

from __future__ import annotations

import argparse
import csv
import http.client
import json
import os
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

from genomeos.registry.sources.afnd import parse_dms

#: The released `afnd-2026-08` registry's input, published at
#: ``releases/2026-10-17/raw/afnd_populations.tsv`` and byte-identical to it. A released registry
#: version is immutable, so a refetch never writes here: it writes a new version's table, and the
#: corrections it carries reach the Atlas when that version is cut, not by rewriting history.
FROZEN_OUT = Path("data/raw/afnd_populations.tsv")
DEFAULT_OUT = Path("data/raw/afnd/2026-12/afnd_populations.tsv")

BASE = "www.allelefrequencies.net"

#: Every population with its numeric id, in one request.
INDEX = "/api/populations/by-geographical-region"

#: One population's coordinate and ascertainment fields.
DETAIL = "/api/populations/population-details?populationId={population_id}"

#: Identifies the fetcher to the server. A client that hides what it is gives an operator no way to
#: contact anyone or to rate-limit it specifically, which is worse for them and for us.
USER_AGENT = "genomeOS-registry/0.1 (+https://github.com/genomeOS/genomeOS; research use)"

#: AFND's API field names mapped to the adapter's column names. `authorEmail` is deliberately
#: absent, and the article and author fields are irrelevant to a population registry.
FIELDS = {
    "latitude": "latitude",
    "longitude": "longitude",
    "family": "family",
    "urbanRural": "urban_rural",
    "source": "sample_source",
    "ethnicity": "ethnic_origin",
    "geographicalRegion": "geographic_region",
    "sampleSize": "sample_size",
    "sampleYear": "test_date",
}

COLUMNS = ("pop_id", "population", *FIELDS.values(), "source_url", "retrieved_at")


class FrozenTable(Exception):
    """The output path is a released registry version's input, which cannot be rewritten."""


class PopulationWithdrawn(Exception):
    """A published population is absent upstream. §12: never silently drop a row."""


class ConflictingDetail(Exception):
    """`population-details` returned nothing, or entries that disagree about the population."""


def check_out_path(out: Path) -> None:
    """Refuse to write over a released registry version's input."""
    if Path(os.path.normpath(out)).parts[-len(FROZEN_OUT.parts) :] == FROZEN_OUT.parts:
        raise FrozenTable(
            f"{out} is the released afnd-2026-08 registry's input, published byte-for-byte at "
            f"releases/2026-10-17/raw/afnd_populations.tsv. A released registry version is "
            f"immutable: write a new version's table instead (default {DEFAULT_OUT})."
        )


def is_placeable(row: object) -> bool:
    """Whether the registry can place this row, decided by the registry's own parser.

    The registry build refuses *any* refused row (v1 §12), so a row it cannot place must not be
    written as though it could. AFND publishes three populations whose coordinate is ``0\u00b0 0'``
    with no hemisphere, which is not a coordinate: `parse_dms` reads it as unreadable and the
    registry would stop the build over it.
    """
    if not isinstance(row, dict):
        return False
    lat = parse_dms(row.get("latitude"), axis="lat")
    lon = parse_dms(row.get("longitude"), axis="lon")
    return lat is not None and lon is not None


def slug_for(name: str) -> str:
    """The `pop_id` shape, for a name that has never been published.

    Non-ASCII letters are separators rather than being folded to ASCII, because that is what the
    published ids did: `Brazil   Paraná Caucasian` is `brazil-paran-caucasian`, not
    `brazil-parana-caucasian`. Reproducing the quirk is the point — a tidier rule would re-key 14
    published populations.
    """
    out: list[str] = []
    for char in name.strip().lower():
        out.append(char if ("a" <= char <= "z" or "0" <= char <= "9") else "-")
    return "-".join(part for part in "".join(out).split("-") if part)


def established_ids(table: Path) -> dict[str, str]:
    """The published name-to-`pop_id` mapping, or an empty mapping if there is no table yet."""
    if not table.exists():
        return {}
    with table.open(encoding="utf-8") as stream:
        return {
            row["population"].strip(): row["pop_id"]
            for row in csv.DictReader(stream, delimiter="\t")
        }


def assign_ids(
    names: list[str],
    established: dict[str, str],
    *,
    require_established: bool = False,
) -> dict[str, str]:
    """Map every upstream name to its `pop_id`, keeping published ids exactly as published."""
    stripped = [name.strip() for name in names]
    if require_established:
        missing = sorted(set(established) - set(stripped))
        if missing:
            raise PopulationWithdrawn(
                f"{len(missing)} published population(s) are absent upstream and would disappear "
                f"from the table: {', '.join(missing[:5])}"
                f"{', ...' if len(missing) > 5 else ''}. Published artifacts resolve their "
                f"provenance through these ids, so this stops rather than dropping them (§12)."
            )
    assigned: dict[str, str] = {}
    taken = set(established.values())
    for name in stripped:
        if name in established:
            assigned[name] = established[name]
    for name in stripped:
        if name in assigned:
            continue
        base = slug_for(name)
        candidate, suffix = base, 1
        while candidate in taken:
            suffix += 1
            candidate = f"{base}-{suffix}"
        assigned[name] = candidate
        taken.add(candidate)
    return assigned


def single_entry(entries: list[dict[str, object]], *, population_id: int) -> dict[str, object]:
    """The one entry describing this population, refusing anything ambiguous."""
    if not entries:
        raise ConflictingDetail(f"population {population_id} returned no detail entry")
    first = entries[0]
    for other in entries[1:]:
        for field in FIELDS:
            if str(other.get(field, "")) != str(first.get(field, "")):
                raise ConflictingDetail(
                    f"population {population_id} returned {len(entries)} entries that disagree on "
                    f"{field}: {first.get(field)!r} and {other.get(field)!r}. Choosing one would "
                    f"publish a value picked by arrival order."
                )
    return first


def record_row(
    entry: dict[str, object], *, pop_id: str, population_id: int, retrieved: str
) -> tuple[str, ...]:
    """One output row. Values are reported as AFND gives them, only stripped of surrounding space.

    The degree sign is not rewritten: AFND's pages wrote U+00BA and the API writes U+00B0, the
    registry adapter parses both, and a fetcher that edits a character it does not have to is a
    fetcher that can be wrong about which character that was.
    """
    values = {column: str(entry.get(field, "") or "").strip() for field, column in FIELDS.items()}
    return (
        pop_id,
        str(entry.get("population", "") or "").strip(),
        *(values[column] for column in FIELDS.values()),
        f"https://{BASE}{DETAIL.format(population_id=population_id)}",
        retrieved,
    )


def write_table(out: Path, rows: list[tuple[str, ...]]) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
        writer.writerow(COLUMNS)
        writer.writerows(rows)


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
                    "GET",
                    path,
                    headers={
                        "User-Agent": USER_AGENT,
                        "Accept": "application/json",
                        "Connection": "keep-alive",
                    },
                )
                response = self._conn.getresponse()
                body = response.read()
                if response.status != 200:
                    raise ConflictingDetail(f"{path} returned HTTP {response.status}")
                return json.loads(body)
            except (http.client.HTTPException, OSError):
                if self._conn is not None:
                    self._conn.close()
                self._conn = None
                if attempt == 2:
                    raise
                time.sleep(2 * (attempt + 1))
        raise AssertionError("unreachable")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--delay", type=float, default=0.25, help="seconds between requests")
    parser.add_argument("--timeout", type=int, default=60)
    parser.add_argument(
        "--allow-withdrawn",
        action="store_true",
        help="write the table even if a published population is absent upstream",
    )
    args = parser.parse_args()

    check_out_path(args.out)
    retrieved = datetime.now(UTC).date().isoformat()
    session = Session(args.timeout)

    index = session.get(INDEX)
    if not isinstance(index, list):
        raise ConflictingDetail(f"{INDEX} did not return a list")
    numeric = {str(entry["population"]).strip(): int(entry["id"]) for entry in index}
    print(f"index: {len(numeric):,} populations", flush=True)

    established = established_ids(args.out)
    print(f"published table: {len(established):,} populations", flush=True)
    assigned = assign_ids(
        list(numeric), established, require_established=not args.allow_withdrawn
    )
    minted = sorted(set(assigned) - set(established))
    if minted:
        print(f"new populations: {len(minted)}", flush=True)
        for name in minted:
            print(f"  + {assigned[name]}  {name!r}", flush=True)

    rows: list[tuple[str, ...]] = []
    failures: list[str] = []
    unplaceable: list[str] = []
    for position, (name, population_id) in enumerate(sorted(numeric.items()), start=1):
        time.sleep(args.delay)
        try:
            entries = session.get(DETAIL.format(population_id=population_id))
            if not isinstance(entries, list):
                raise ConflictingDetail(f"population {population_id} did not return a list")
            entry = single_entry(entries, population_id=population_id)
        except ConflictingDetail as exc:
            failures.append(f"{assigned[name]}: {exc}")
            print(f"  FAIL {assigned[name]}: {exc}", file=sys.stderr, flush=True)
            continue
        if not is_placeable(entry):
            unplaceable.append(
                f"{assigned[name]}  {name!r}  latitude={entry.get('latitude')!r} "
                f"longitude={entry.get('longitude')!r}"
            )
            continue
        rows.append(
            record_row(
                entry, pop_id=assigned[name], population_id=population_id, retrieved=retrieved
            )
        )
        if position % 200 == 0:
            print(f"  {position:,}/{len(numeric):,}", flush=True)

    write_table(args.out, rows)
    print(f"\nwrote {args.out}: {len(rows):,} rows")
    if unplaceable:
        print(
            f"\n{len(unplaceable)} population(s) AFND publishes without a usable coordinate, left "
            f"out because the registry build refuses a row it cannot place (§12). They are named "
            f"here rather than dropped quietly, and this run exits non-zero so a script cannot miss "
            f"them:",
            file=sys.stderr,
        )
        for note in unplaceable:
            print(f"  - {note}", file=sys.stderr)
    if failures:
        print(
            f"\n{len(failures)} population(s) failed; the table is incomplete for them:",
            file=sys.stderr,
        )
        for note in failures:
            print(f"  - {note}", file=sys.stderr)
    return 1 if (failures or unplaceable) else 0


if __name__ == "__main__":
    raise SystemExit(main())
