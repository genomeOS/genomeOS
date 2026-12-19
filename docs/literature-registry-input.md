# Literature registry input

`scripts/build_registry.py --literature-populations … --literature-aliases …` admits the
populations that a publication-evidence row names, so that `build_observations.py` can resolve its
`population_label` through an exact P0 alias instead of failing with `UnmappedPopulationError`
(design §6; issue #465).

Two curated TSVs, and neither is generated. They are the review, written down.

## populations.tsv

Tab-separated, exactly these columns in this order:

| column | value |
|---|---|
| `population_id` | the registry key; must begin with `literature-`, for example `literature-sami` |
| `lat` | latitude in degrees, −90 to 90 |
| `lon` | longitude in degrees, −180 to 180 |
| `uncertainty_radius_km` | the extent of the support, strictly positive |
| `location_type` | one of `sampling`, `ancestral`, `inferred` |
| `provenance` | what the coordinate was reviewed against, naming the source or the decision |
| `biocultural_notice` | CARE-aligned notice, or blank |

A trailing `registry_version` column is accepted and ignored: the build stamps the release the
table is published in, so an input cannot disagree with it.

```text
population_id	lat	lon	uncertainty_radius_km	location_type	provenance	biocultural_notice
literature-sami	68.0	24.0	450.0	ancestral	pmid:29063188	
```

## aliases.tsv

| column | value |
|---|---|
| `population_id` | must exist in `populations.tsv` |
| `source` | must be exactly `literature` |
| `label` | the verbatim population string the source prints, with no cleanup |

```text
population_id	source	label
literature-sami	literature	Sami
```

## What is refused

Every one of these is a hard error, and the output directory is not created:

- a header that is not exactly the columns above;
- a blank coordinate, radius, location type or provenance;
- a non-numeric or non-finite coordinate, or a radius that is not strictly positive;
- a `location_type` outside the closed set;
- a `population_id` that does not begin with `literature-`, or that repeats;
- an alias whose `source` is not `literature`, or whose `population_id` is absent from the
  populations table;
- `--literature-populations` without `--literature-aliases`, or the reverse.

Nothing here has a default. `uncertainty_radius_km` in particular has none, because design §7
weights each observation as a disc of the stated radius, and a missing extent has no honest value.

## Why this is a reviewed input rather than a fetcher

The label is the join to a publication-evidence row, and the coordinate is what every downstream
surface and burden calculation inherits. An automated coordinate would be a `proposed_unreviewed`
value pretending to be a registry entry, which the publication-evidence safeguards forbid. So a
person states the coordinate, the extent it honestly covers, and what it was checked against, and
this adapter's job is only to refuse anything incomplete.

`location_type` is required for the same reason the HGDP adapter states `ancestral`: it records
whether the coordinate is where the sample was *taken* or where the population is *from*, and those
are not interchangeable (design §4).
