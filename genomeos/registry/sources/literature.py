"""Literature registry adapter for reviewed publication populations (design §6; P0).

Every registry source module exposes a `load(...)` that returns `(populations, aliases)`
conforming to `registry.schema`. This one admits the populations a publication-evidence row
names, which is the join the literature promotion path needs: without a reviewed `literature`
alias, `build_observations.py` refuses a promotable row with `UnmappedPopulationError`.

Two curated inputs, and neither is generated:

- the populations table, one row per reviewed population, carrying the coordinate, the
  uncertainty radius, the location type, and provenance naming the review;
- the aliases table, one row per `(source, label)` pair, where `label` is the verbatim
  population string the source prints.

Nothing here is defaulted. A blank coordinate, a blank radius, or a blank location type is an
error rather than a coercion, because design §7 weighs each observation as a disc of the stated
radius and a missing extent has no honest value. `registry_version` comes from the build, not
from the file, so an input cannot disagree with the release it is published in.
"""

from __future__ import annotations

import math
from pathlib import Path

import pandas as pd

from genomeos.registry.schema import ALIASES_SCHEMA, LOCATION_TYPES, POPULATIONS_SCHEMA

SOURCE = "literature"
ID_PREFIX = "literature-"

POPULATION_COLUMNS = (
    "population_id",
    "lat",
    "lon",
    "uncertainty_radius_km",
    "location_type",
    "provenance",
    "biocultural_notice",
)
# A curated input may carry its own `registry_version`. It is accepted and ignored, because the
# build stamps the release the table is published in and the two must not be able to disagree.
_POPULATION_HEADERS = (POPULATION_COLUMNS, POPULATION_COLUMNS + ("registry_version",))
ALIAS_COLUMNS = ("population_id", "source", "label")


def _read(path: Path, allowed: tuple[tuple[str, ...], ...]) -> pd.DataFrame:
    """Read a curated TSV and refuse anything that is not exactly one of the allowed contracts."""
    try:
        raw = pd.read_csv(
            path, sep="\t", dtype=str, keep_default_na=False, na_values=[], quoting=3
        )
    except (OSError, pd.errors.ParserError) as exc:
        raise ValueError(f"{path}: unreadable TSV") from exc
    if tuple(raw.columns) not in allowed:
        expected = " or ".join(str(list(header)) for header in allowed)
        raise ValueError(
            f"{path}: expected exactly the columns {expected}, got {list(raw.columns)}"
        )
    if raw.empty:
        raise ValueError(f"{path}: no rows")
    return raw


def _require_text(raw: pd.DataFrame, columns: tuple[str, ...], path: Path) -> None:
    for column in columns:
        if raw[column].str.strip().eq("").any():
            raise ValueError(f"{path}: blank required value in {column}")


def load(
    populations_path: Path, aliases_path: Path, registry_version: str
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Load reviewed literature populations and their aliases into P0 registry tables."""
    raw_populations = _read(populations_path, _POPULATION_HEADERS)
    raw_aliases = _read(aliases_path, (ALIAS_COLUMNS,))

    _require_text(
        raw_populations, ("population_id", "location_type", "provenance"), populations_path
    )
    _require_text(raw_aliases, ("population_id", "source", "label"), aliases_path)

    ids = raw_populations["population_id"].str.strip()
    if not ids.str.startswith(ID_PREFIX).all():
        bad = sorted(ids[~ids.str.startswith(ID_PREFIX)].tolist())
        raise ValueError(f"{populations_path}: population_id must start with {ID_PREFIX!r}: {bad}")
    if ids.duplicated().any():
        duplicate = sorted(ids[ids.duplicated()].tolist())
        raise ValueError(f"{populations_path}: duplicate population_id {duplicate}")

    location_types = raw_populations["location_type"].str.strip()
    unknown = sorted(set(location_types) - set(LOCATION_TYPES))
    if unknown:
        raise ValueError(
            f"{populations_path}: location_type must be one of {list(LOCATION_TYPES)}, got {unknown}"
        )

    numeric: dict[str, pd.Series] = {}
    for column in ("lat", "lon", "uncertainty_radius_km"):
        try:
            values = pd.to_numeric(raw_populations[column].str.strip(), errors="raise").astype(float)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{populations_path}: invalid numeric value in {column}") from exc
        if not values.map(math.isfinite).all():
            raise ValueError(f"{populations_path}: nonfinite value in {column}")
        numeric[column] = values
    if (numeric["uncertainty_radius_km"] <= 0).any():
        raise ValueError(f"{populations_path}: uncertainty_radius_km must be strictly positive")

    sources = raw_aliases["source"].str.strip()
    if not sources.eq(SOURCE).all():
        bad = sorted(set(sources[~sources.eq(SOURCE)]))
        raise ValueError(f"{aliases_path}: source must be {SOURCE!r}, got {bad}")

    alias_ids = raw_aliases["population_id"].str.strip()
    unknown_ids = sorted(set(alias_ids) - set(ids))
    if unknown_ids:
        raise ValueError(
            f"{aliases_path}: alias population_id absent from the populations table: {unknown_ids}"
        )

    populations = pd.DataFrame(
        {
            "population_id": ids,
            "lat": numeric["lat"],
            "lon": numeric["lon"],
            "uncertainty_radius_km": numeric["uncertainty_radius_km"],
            "location_type": location_types,
            "provenance": raw_populations["provenance"],
            "biocultural_notice": raw_populations["biocultural_notice"].replace("", pd.NA),
            "registry_version": registry_version,
        }
    )
    aliases = pd.DataFrame(
        {
            "population_id": alias_ids,
            "source": sources,
            "label": raw_aliases["label"],
        }
    )
    return POPULATIONS_SCHEMA.validate(populations), ALIASES_SCHEMA.validate(aliases)
