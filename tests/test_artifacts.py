"""Immutable per-cell surface artifacts (design §5, §6).

Three properties carry the design's weight and are tested directly: an artifact **cannot be
silently overwritten**, the **support mask travels with the numbers**, and the **fit's input
travels with its output** (#45). Everything else about the format is convenience; those three are
what make a published surface citable, honest and checkable.

New artifacts are format 4 (Atlas data platform design 2026-10-18 §2.5): zstd, 8,192-row groups and
each cell's ``h3_r0`` and ``h3_parent_r3``. Formats 1 to 3 stay readable.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from pathlib import Path

import h3
import numpy as np
import pandas as pd
import pyarrow.parquet as pq
import pytest

from genomeos.observations.schema import OBSERVATIONS_SCHEMA
from genomeos.observations.sources import afnd_carriers
from genomeos.surfaces.artifacts import (
    ARTIFACT_COLUMNS,
    ARTIFACT_FORMAT,
    FORMAT_THREE_COLUMNS,
    H3_PARENT_COLUMNS,
    SAMPLING_BUDGET_FIELDS,
    ArtifactManifest,
    SamplingBudget,
    cell_table,
    publish,
    read,
    read_observations,
    sampling_budget,
)
from genomeos.surfaces.fit_input import (
    OBSERVATIONS_FILE,
    observations_record,
    serialize_observations,
)
from genomeos.surfaces.prior import PRIOR_DRAWS, PRIOR_NORMALIZATION
from tests.observation_fixtures import kir_fit_rows, observation_rows

HBS = "chr11-5227002-T-A"


_SUPPORT = ("observed", "interpolated", "unknown", "prior_dominated", "observed")


def _cells(cells: list[str], variant_id: str = HBS) -> pd.DataFrame:
    """Format-4 cells over `cells`, each carrying its parents as `cell_table` writes them."""
    n = len(cells)
    rng = np.random.default_rng(42)
    post_sd = rng.uniform(0.001, 0.05, n)
    prior_sd = rng.uniform(0.06, 0.2, n)
    return pd.DataFrame(
        {
            "h3_index": cells,
            "variant_id": variant_id,
            "post_median": rng.uniform(0, 0.2, n),
            "post_mean": rng.uniform(0, 0.2, n),
            "post_sd": post_sd,
            "prior_frequency_sd": prior_sd,
            "q025": 0.0,
            "q975": 0.3,
            "q25": 0.01,
            "q75": 0.1,
            "support": [_SUPPORT[i % len(_SUPPORT)] for i in range(n)],
            "posterior_contraction": post_sd / prior_sd,
            "dist_nearest_obs_km": rng.uniform(0, 3000, n),
            "model_version": "v1",
            "data_version": "map-2026-08",
            "h3_r0": [h3.cell_to_parent(cell, 0) for cell in cells],
            "h3_parent_r3": [h3.cell_to_parent(cell, 3) for cell in cells],
        },
        columns=list(ARTIFACT_COLUMNS),
    )


def _frame(n: int = 5, variant_id: str = "chr11-5227002-T-A") -> pd.DataFrame:
    """`n` resolution-3 cells (each its own `h3_parent_r3`), matching `_manifest()`."""
    return _cells([f"83{i:04x}fffffffff" for i in range(n)], variant_id)


def _valid_frame(res: int = 4, n: int | None = None) -> pd.DataFrame:
    """The first `n` cells of a 60-ring disc in Ghana at `res` (10,420 cells at res 4)."""
    return _cells(sorted(h3.grid_disk(h3.latlng_to_cell(9.0, -1.5, res), 60))[:n])


def _measurement(variant_id: str) -> str:
    """As the publisher decides it: KIR presence is carrier frequency over individuals (#133)."""
    return "carrier_frequency" if variant_id.startswith("kir:") else "allele_frequency"


def _observations(variant_id: str = HBS) -> pd.DataFrame:
    """The table the fit consumed: what an artifact publishes beside its cells (#45)."""
    if _measurement(variant_id) == "carrier_frequency":
        return kir_fit_rows(variant_id=variant_id)
    return observation_rows(variant_id=variant_id)


def _manifest(variant_id: str = HBS, model_version: str = "v1") -> ArtifactManifest:
    return ArtifactManifest(
        variant_id=variant_id,
        model_version=model_version,
        data_version="map-2026-08",
        resolution=3,
        n_cells=5,
        correlation_range_km=680.0,
        prior_normalization=PRIOR_NORMALIZATION,
        prior_draws=PRIOR_DRAWS,
        prior_seed=42,
        likelihood="beta_binomial",
        lengthscale_sigma=0.7,
        n_observations=6,
        support_counts={"observed": 2},
        target_grid_source="worldpop-1km-unconstrained",
        target_grid_version="fixture-2020",
        measurement=_measurement(variant_id),
        observations=observations_record(_observations(variant_id), measurement=_measurement(variant_id)),
        draws=1200,
        tune=1200,
        chains=4,
        target_accept=0.8,
    )


def test_publishing_twice_is_refused_because_artifacts_are_immutable(tmp_path):
    """§5: a model change publishes new artifacts and never mutates a map someone has cited.

    A silent overwrite is exactly the failure that guarantee exists to prevent, so the second
    write must raise rather than succeed quietly.
    """
    publish(_frame(), tmp_path, manifest=_manifest(), observations=_observations())
    with pytest.raises(FileExistsError, match="immutable"):
        publish(_frame(), tmp_path, manifest=_manifest(), observations=_observations())


def test_a_new_model_version_publishes_alongside_rather_than_replacing(tmp_path):
    """The key is `(variant_id, model_version, data_version)`, so a refit coexists with what it
    supersedes and an older citation keeps resolving."""
    first = publish(_frame(), tmp_path, manifest=_manifest(model_version="v1"), observations=_observations())
    second = publish(_frame(), tmp_path, manifest=_manifest(model_version="v2"), observations=_observations())
    assert first != second
    assert first.exists() and second.exists()


def test_the_support_mask_travels_with_the_numbers(tmp_path):
    """§4's defence against a persuasive-but-unfounded cline is that a consumer can tell measured
    from inferred. An artifact of values without `support` strips the column that makes it honest.
    """
    directory = publish(_frame(), tmp_path, manifest=_manifest(), observations=_observations())
    frame, _ = read(directory)
    assert "support" in frame.columns
    assert "posterior_contraction" in frame.columns
    # The distance is carried too, so a consumer can apply a stricter threshold without refitting.
    assert "dist_nearest_obs_km" in frame.columns
    assert frame["support"].notna().all()


def test_the_manifest_records_what_would_otherwise_be_unrecoverable(tmp_path):
    """A number is not citable without the assumptions behind it. The likelihood and the
    lengthscale prior in particular are per-variant choices (#116) that cannot be recovered from
    the cell values alone."""
    directory = publish(_frame(), tmp_path, manifest=_manifest(), observations=_observations())
    _, manifest = read(directory)
    assert manifest["likelihood"] == "beta_binomial"
    assert manifest["lengthscale_sigma"] == 0.7
    assert manifest["correlation_range_km"] == 680.0
    assert manifest["n_observations"] == 6
    assert manifest["target_grid_source"] == "worldpop-1km-unconstrained"
    assert manifest["target_grid_version"] == "fixture-2020"
    assert manifest["artifact_format"] == ARTIFACT_FORMAT
    assert manifest["prior_normalization"] == PRIOR_NORMALIZATION
    assert manifest["prior_draws"] == PRIOR_DRAWS
    assert manifest["prior_seed"] == 42


def test_a_frozen_format_one_artifact_remains_readable_without_invented_grid_provenance(
    tmp_path,
):
    directory = publish(_frame(), tmp_path, manifest=_manifest(), observations=_observations())
    path = directory / "manifest.json"
    payload = json.loads(path.read_text())
    payload["artifact_format"] = 1
    del payload["prior_normalization"]
    del payload["prior_draws"]
    del payload["prior_seed"]
    del payload["target_grid_source"]
    del payload["target_grid_version"]
    path.write_text(json.dumps(payload))

    legacy_frame = pd.read_parquet(directory / "cells.parquet").drop(
        columns=["prior_frequency_sd", *H3_PARENT_COLUMNS]
    )
    legacy_frame.to_parquet(directory / "cells.parquet", index=False)
    before = {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in directory.iterdir()
    }
    frame, manifest = read(directory)
    after = {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in directory.iterdir()
    }
    assert manifest["artifact_format"] == 1
    assert "prior_frequency_sd" not in frame
    assert "target_grid_source" not in manifest
    assert "target_grid_version" not in manifest
    assert after == before


def test_a_frozen_format_two_artifact_remains_readable_without_invented_local_prior(tmp_path):
    directory = publish(_frame(), tmp_path, manifest=_manifest(), observations=_observations())
    manifest_path = directory / "manifest.json"
    payload = json.loads(manifest_path.read_text())
    payload["artifact_format"] = 2
    payload["prior_frequency_sd"] = 0.119
    for field in ("prior_normalization", "prior_draws", "prior_seed"):
        del payload[field]
    manifest_path.write_text(json.dumps(payload))
    legacy = pd.read_parquet(directory / "cells.parquet").drop(
        columns=["prior_frequency_sd", *H3_PARENT_COLUMNS]
    )
    legacy.to_parquet(directory / "cells.parquet", index=False)
    before = hashlib.sha256((directory / "cells.parquet").read_bytes()).hexdigest()
    frame, loaded = read(directory)
    assert loaded["artifact_format"] == 2
    assert "prior_frequency_sd" not in frame
    assert hashlib.sha256((directory / "cells.parquet").read_bytes()).hexdigest() == before


def test_format_two_still_requires_target_grid_provenance(tmp_path):
    directory = publish(_frame(), tmp_path, manifest=_manifest(), observations=_observations())
    path = directory / "manifest.json"
    payload = json.loads(path.read_text())
    payload["artifact_format"] = 2
    del payload["target_grid_source"]
    path.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="target_grid_source"):
        read(directory)


@pytest.mark.parametrize("field", ["prior_normalization", "prior_draws", "prior_seed"])
def test_format_three_requires_every_prior_protocol_field(tmp_path, field):
    directory = publish(_frame(), tmp_path, manifest=_manifest(), observations=_observations())
    path = directory / "manifest.json"
    payload = json.loads(path.read_text())
    del payload[field]
    path.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match=field):
        read(directory)


def test_an_artifact_from_an_unknown_format_is_refused_not_misread(tmp_path):
    directory = publish(_frame(), tmp_path, manifest=_manifest(), observations=_observations())
    path = directory / "manifest.json"
    payload = json.loads(path.read_text())
    payload["artifact_format"] = 999
    path.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="artifact_format"):
        read(directory)


@pytest.mark.parametrize("bad_format", [True, 2.0, 3.0, 4.0, "3", 2.9])
def test_artifact_read_refuses_noninteger_or_boolean_format(tmp_path, bad_format):
    directory = publish(_frame(), tmp_path, manifest=_manifest(), observations=_observations())
    path = directory / "manifest.json"
    payload = json.loads(path.read_text())
    payload["artifact_format"] = bad_format
    path.write_text(json.dumps(payload))

    with pytest.raises(ValueError, match="artifact_format"):
        read(directory)


def test_a_phenotype_composite_round_trips(tmp_path):
    """`phenotype:g6pd-deficiency` contains a colon, which is not a safe path component
    everywhere; the directory name must be sanitised without losing the id in the data."""
    variant = "phenotype:g6pd-deficiency"
    directory = publish(
        _frame(variant_id=variant),
        tmp_path,
        manifest=_manifest(variant_id=variant),
        observations=_observations(variant),
    )
    assert ":" not in directory.name
    frame, manifest = read(directory)
    assert set(frame["variant_id"]) == {variant}
    assert manifest["variant_id"] == variant


def test_a_manifest_must_say_which_quantity_it_holds():
    """An artifact of carrier frequencies over individuals and one of allele frequencies over
    chromosomes are indistinguishable by inspection, and a consumer averaging across both is
    wrong in a way nothing downstream can detect (#133). So the field is required and checked."""
    with pytest.raises(ValueError, match="unknown measurement"):
        ArtifactManifest(
            variant_id="kir:2dl1",
            model_version="v2",
            data_version="afnd-2026-08",
            resolution=3,
            n_cells=1,
            correlation_range_km=1000.0,
            prior_normalization=PRIOR_NORMALIZATION,
            prior_draws=PRIOR_DRAWS,
            prior_seed=42,
            likelihood="beta_binomial",
            lengthscale_sigma=0.7,
            n_observations=6,
            support_counts={},
            target_grid_source="worldpop-1km-unconstrained",
            target_grid_version="fixture-2020",
            measurement="whatever",
            observations=observations_record(_observations("kir:2dl1"), measurement="carrier_frequency"),
            draws=1200,
            tune=1200,
            chains=4,
            target_accept=0.8,
        )


@pytest.mark.parametrize("field", ["target_grid_source", "target_grid_version"])
def test_a_new_manifest_refuses_blank_target_grid_provenance(field):
    values = {
        "variant_id": "chr11-5227002-T-A",
        "model_version": "v2",
        "data_version": "map-2026-08",
        "resolution": 3,
        "n_cells": 1,
        "correlation_range_km": 680.0,
        "prior_normalization": PRIOR_NORMALIZATION,
        "prior_draws": PRIOR_DRAWS,
        "prior_seed": 42,
        "likelihood": "beta_binomial",
        "lengthscale_sigma": 0.7,
        "n_observations": 6,
        "support_counts": {"observed": 1},
        "target_grid_source": "worldpop-1km-unconstrained",
        "target_grid_version": "fixture-2020",
        "measurement": "allele_frequency",
        "observations": observations_record(_observations(), measurement="allele_frequency"),
        "draws": 1200,
        "tune": 1200,
        "chains": 4,
        "target_accept": 0.8,
    }
    values[field] = ""
    with pytest.raises(ValueError, match=field):
        ArtifactManifest(**values)


@pytest.mark.parametrize(
    "field,value,match",
    [
        ("artifact_format", 2, "artifact_format"),
        ("artifact_format", 3, "artifact_format"),
        ("prior_normalization", "scalar", "prior_normalization"),
        ("prior_draws", 499, "prior_draws"),
        ("prior_draws", 500.0, "prior_draws"),
        ("prior_seed", -1, "prior_seed"),
        ("prior_seed", True, "prior_seed"),
    ],
)
def test_new_manifest_refuses_wrong_prior_protocol(field, value, match):
    values = _manifest().__dict__.copy()
    values[field] = value
    with pytest.raises(ValueError, match=match):
        ArtifactManifest(**values)


def test_the_manifest_round_trips_full_float_precision(tmp_path):
    """Fitted range metadata remains full precision in the versioned manifest."""
    rho = 2149.3847562819374
    manifest = ArtifactManifest(
        variant_id="chr11-5227002-T-A",
        model_version="v1",
        data_version="map-2026-08",
        resolution=3,
        n_cells=5,
        correlation_range_km=rho,
        prior_normalization=PRIOR_NORMALIZATION,
        prior_draws=PRIOR_DRAWS,
        prior_seed=42,
        likelihood="beta_binomial",
        lengthscale_sigma=0.7,
        n_observations=6,
        support_counts={"observed": 2},
        target_grid_source="worldpop-1km-unconstrained",
        target_grid_version="test",
        measurement="allele_frequency",
        observations=observations_record(_observations(), measurement="allele_frequency"),
        draws=1200,
        tune=1200,
        chains=4,
        target_accept=0.8,
    )
    published = json.loads(manifest.to_json())
    assert published["prior_normalization"] == PRIOR_NORMALIZATION
    assert published["correlation_range_km"] == rho

    directory = publish(_frame(), tmp_path, manifest=manifest, observations=_observations())
    on_disk = json.loads((directory / "manifest.json").read_text())
    assert on_disk["correlation_range_km"] == rho


@pytest.mark.parametrize("bad", [0.0, np.nan])
def test_format_three_refuses_malformed_per_cell_prior_before_creating_directory(tmp_path, bad):
    frame = _frame()
    frame.loc[2, "prior_frequency_sd"] = bad
    with pytest.raises(ValueError, match="prior_frequency_sd"):
        publish(frame, tmp_path, manifest=_manifest(), observations=_observations())
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("column", ["prior_frequency_sd", "post_sd", "posterior_contraction"])
@pytest.mark.parametrize("bad_kind", ["numeric_strings", "booleans"])
def test_format_three_publish_refuses_nonnumeric_sd_columns_before_creating_directory(
    tmp_path, column, bad_kind
):
    frame = _frame()
    if bad_kind == "numeric_strings":
        frame[column] = frame[column].map(str)
    else:
        frame[column] = True

    with pytest.raises(ValueError, match="numeric.*Boolean"):
        publish(frame, tmp_path, manifest=_manifest(), observations=_observations())
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("column", ["prior_frequency_sd", "post_sd", "posterior_contraction"])
@pytest.mark.parametrize("bad_kind", ["numeric_strings", "booleans"])
def test_format_three_read_refuses_nonnumeric_sd_columns(tmp_path, column, bad_kind):
    directory = publish(_frame(), tmp_path, manifest=_manifest(), observations=_observations())
    path = directory / "cells.parquet"
    frame = pd.read_parquet(path)
    if bad_kind == "numeric_strings":
        frame[column] = frame[column].map(str)
    else:
        frame[column] = True
    frame.to_parquet(path, index=False, compression="zstd")  # still format 4's encoding

    with pytest.raises(ValueError, match="numeric.*Boolean"):
        read(directory)


def test_format_three_refuses_inconsistent_contraction(tmp_path):
    frame = _frame()
    frame.loc[0, "posterior_contraction"] += 1e-6
    with pytest.raises(ValueError, match="inconsistent"):
        publish(frame, tmp_path, manifest=_manifest(), observations=_observations())


def test_format_three_read_refuses_invalid_measurement(tmp_path):
    directory = publish(_frame(), tmp_path, manifest=_manifest(), observations=_observations())
    path = directory / "manifest.json"
    payload = json.loads(path.read_text())
    payload["measurement"] = "plausible-frequency"
    path.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="measurement"):
        read(directory)


def test_format_three_round_trips_nontrivial_binary64_prior_values(tmp_path):
    frame = _frame()
    values = np.array([0.12518374619283746, 0.11900000000000001, 0.13, 0.17, 0.09])
    frame["prior_frequency_sd"] = values
    frame["posterior_contraction"] = frame["post_sd"].to_numpy() / values
    restored, _ = read(publish(frame, tmp_path, manifest=_manifest(), observations=_observations()))
    np.testing.assert_array_equal(restored["prior_frequency_sd"].to_numpy(), values)


def test_cell_table_normalizes_by_aligned_local_prior_sd_and_preserves_support_rules():
    class Fit:
        correlation_range_km = 1000.0

        def __init__(self, post_sd):
            self.post_sd = post_sd

        def predict(self, lat, lon):
            return pd.DataFrame(
                {
                    "post_median": [0.1, 0.2, 0.3],
                    "post_mean": [0.1, 0.2, 0.3],
                    "post_sd": self.post_sd,
                    "q025": [0.01, 0.02, 0.03],
                    "q975": [0.2, 0.3, 0.4],
                    "q25": [0.05, 0.1, 0.15],
                    "q75": [0.15, 0.25, 0.35],
                }
            )

        def prior_frequency_sd_at(self, lat, lon):
            return np.array([0.05, 0.10, 0.20])

    frame = cell_table(
        Fit([0.05, 0.10, 0.20]),
        h3_index=["83754efffffffff", "837541fffffffff", "837543fffffffff"],
        lat=np.array([0.0, 0.0, 0.0]),
        lon=np.array([0.0, 4.0, 30.0]),
        observations=pd.DataFrame({"lat": [0.0], "lon": [0.0]}),
        variant_id="chr11-5227002-T-A",
        model_version="v2",
        data_version="test",
    )
    np.testing.assert_array_equal(frame["prior_frequency_sd"], [0.05, 0.10, 0.20])
    np.testing.assert_allclose(frame["posterior_contraction"], 1.0, rtol=0, atol=0)
    assert frame["support"].tolist() == ["observed", "prior_dominated", "unknown"]

    contracted = cell_table(
        Fit([0.05, 0.08, 0.20]),
        h3_index=frame["h3_index"].tolist(),
        lat=np.array([0.0, 0.0, 0.0]),
        lon=np.array([0.0, 4.0, 30.0]),
        observations=pd.DataFrame({"lat": [0.0], "lon": [0.0]}),
        variant_id="chr11-5227002-T-A",
        model_version="v2",
        data_version="test",
    )
    assert contracted.loc[1, "posterior_contraction"] == pytest.approx(0.8)
    assert contracted.loc[1, "support"] == "interpolated"


@pytest.mark.parametrize(
    "bad_prior",
    [np.array([0.0]), np.array([np.nan]), 0.05, np.array([0.05, 0.06])],
    ids=["zero", "nan", "scalar", "misaligned"],
)
def test_cell_table_refuses_malformed_local_prior_provider(bad_prior):
    class Fit:
        correlation_range_km = 1000.0

        def predict(self, lat, lon):
            return pd.DataFrame(
                {
                    "post_median": [0.1], "post_mean": [0.1], "post_sd": [0.05],
                    "q025": [0.01], "q975": [0.2], "q25": [0.05], "q75": [0.15],
                }
            )

        def prior_frequency_sd_at(self, lat, lon):
            return bad_prior

    with pytest.raises(ValueError, match="finite positive vector"):
        cell_table(
            Fit(),
            h3_index=["83754efffffffff"],
            lat=np.array([0.0]),
            lon=np.array([0.0]),
            observations=pd.DataFrame({"lat": [0.0], "lon": [0.0]}),
            variant_id="chr11-5227002-T-A",
            model_version="v2",
            data_version="test",
        )


# --- inputs travel with outputs (#45) ---


def test_the_fits_input_travels_with_the_cells(tmp_path):
    """The rows the fit consumed sit beside the cells, and the manifest names their exact bytes."""
    directory = publish(_frame(), tmp_path, manifest=_manifest(), observations=_observations())
    payload = (directory / OBSERVATIONS_FILE).read_bytes()
    _, manifest = read(directory)
    record = manifest["observations"]
    assert record["sha256"] == hashlib.sha256(payload).hexdigest()
    assert record["bytes"] == len(payload)
    assert record["row_count"] == manifest["n_observations"] == 6
    assert record["columns"][6:8] == ["ac", "an"]
    pd.testing.assert_frame_equal(read_observations(directory), _observations())


def test_the_manifest_is_written_last(tmp_path, monkeypatch):
    """A manifest is the claim that the directory is complete, so nothing may follow it."""
    write_bytes = Path.write_bytes

    def fail_on_input(path, data):
        if path.name == OBSERVATIONS_FILE:
            raise OSError("disk full")
        return write_bytes(path, data)

    monkeypatch.setattr(Path, "write_bytes", fail_on_input)
    with pytest.raises(OSError, match="disk full"):
        publish(_frame(), tmp_path, manifest=_manifest(), observations=_observations())
    (directory,) = tmp_path.iterdir()
    assert not (directory / "manifest.json").exists()


def test_overwriting_removes_the_old_manifest_before_writing_anything(tmp_path, monkeypatch):
    directory = publish(_frame(), tmp_path, manifest=_manifest(), observations=_observations())
    write_bytes = Path.write_bytes

    def fail_on_input(path, data):
        if path.name == OBSERVATIONS_FILE:
            raise OSError("disk full")
        return write_bytes(path, data)

    monkeypatch.setattr(Path, "write_bytes", fail_on_input)
    with pytest.raises(OSError, match="disk full"):
        publish(_frame(), tmp_path, manifest=_manifest(), observations=_observations(), overwrite=True)
    assert not (directory / "manifest.json").exists()


def test_publish_refuses_a_record_that_does_not_describe_the_table(tmp_path):
    with pytest.raises(ValueError, match="does not describe"):
        publish(_frame(), tmp_path, manifest=_manifest(), observations=observation_rows(5))
    assert not list(tmp_path.iterdir())


def test_publish_refuses_another_variants_rows_as_the_input(tmp_path):
    rows = _observations("kir:2dl1")
    manifest = replace(_manifest(), observations=observations_record(rows, measurement="allele_frequency"))
    with pytest.raises(ValueError, match="kir:2dl1"):
        publish(_frame(), tmp_path, manifest=manifest, observations=rows)
    assert not list(tmp_path.iterdir())


def test_a_manifest_refuses_an_input_record_of_another_size():
    with pytest.raises(ValueError, match="n_observations"):
        replace(_manifest(), n_observations=1071)
    with pytest.raises(ValueError, match="ObservationsRecord"):
        replace(_manifest(), observations={"row_count": 6})


def test_reading_the_input_refuses_bytes_that_are_not_the_recorded_table(tmp_path):
    directory = publish(_frame(), tmp_path, manifest=_manifest(), observations=_observations())
    other = serialize_observations(observation_rows(5), measurement="allele_frequency")[0]
    (directory / OBSERVATIONS_FILE).write_bytes(other)
    with pytest.raises(ValueError, match="sha256"):
        read_observations(directory)


def test_an_artifact_published_before_the_rule_has_no_input_to_read(tmp_path):
    directory = publish(_frame(), tmp_path, manifest=_manifest(), observations=_observations())
    path = directory / "manifest.json"
    payload = json.loads(path.read_text())
    del payload["observations"]
    path.write_text(json.dumps(payload))
    (directory / OBSERVATIONS_FILE).unlink()
    read(directory)  # the cells stay readable
    with pytest.raises(ValueError, match="does not carry"):
        read_observations(directory)


# --- a KIR artifact's input is carriers over individuals, never allele counts (#133) ---


def test_a_manifest_refuses_an_input_record_of_another_measurement():
    """The input's measurement is the artifact's: a carrier surface cannot cite an allele-count table."""
    allele_record = observations_record(kir_fit_rows(), measurement="allele_frequency")
    with pytest.raises(ValueError, match="measurement"):
        replace(_manifest("kir:2dl1"), observations=allele_record)
    with pytest.raises(ValueError, match="measurement"):
        replace(_manifest(), measurement="carrier_frequency")


def test_a_kir_artifact_publishes_its_input_under_the_carrier_contract(tmp_path):
    variant = "kir:2dl1"
    consumed = _observations(variant)
    directory = publish(
        _frame(variant_id=variant), tmp_path, manifest=_manifest(variant), observations=consumed
    )
    _, manifest = read(directory)
    record = manifest["observations"]
    assert manifest["measurement"] == record["measurement"] == "carrier_frequency"
    assert record["schema"] == "contract/carrier_observations.schema.json"
    assert record["columns"][6:8] == ["carriers", "n_individuals"]
    on_disk = pd.read_parquet(directory / OBSERVATIONS_FILE)
    assert not {"ac", "an"} & set(on_disk.columns)
    published = read_observations(directory)
    pd.testing.assert_frame_equal(
        OBSERVATIONS_SCHEMA.validate(afnd_carriers.as_binomial(published)), consumed
    )


def test_reading_an_input_refuses_a_record_of_another_measurement(tmp_path):
    directory = publish(_frame(), tmp_path, manifest=_manifest(), observations=_observations())
    path = directory / "manifest.json"
    payload = json.loads(path.read_text())
    payload["measurement"] = "carrier_frequency"
    path.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="measurement"):
        read_observations(directory)


# --- format 4: zstd, 8,192-row groups, h3 parents (Atlas data platform design 2026-10-18 §2.5) ---


def test_a_new_artifact_is_format_4_with_h3_parents(tmp_path):
    frame = _valid_frame(3, 50)
    manifest = replace(_manifest(), n_cells=50)
    cells, on_disk = read(publish(frame, tmp_path, manifest=manifest, observations=_observations()))
    assert on_disk["artifact_format"] == ARTIFACT_FORMAT == 4
    assert tuple(cells.columns) == ARTIFACT_COLUMNS == FORMAT_THREE_COLUMNS + ("h3_r0", "h3_parent_r3")
    assert cells["h3_parent_r3"].tolist() == cells["h3_index"].tolist()  # a res-3 cell is its own parent
    assert cells["h3_r0"].map(h3.get_resolution).eq(0).all()
    assert cells["h3_r0"].map(h3.get_base_cell_number).tolist() == (
        cells["h3_index"].map(h3.get_base_cell_number).tolist()
    )


def _cells_metadata(directory: Path) -> list:
    metadata = pq.ParquetFile(directory / "cells.parquet").metadata
    return [metadata.row_group(i) for i in range(metadata.num_row_groups)]


def test_format_4_writes_zstd_8192_row_groups(tmp_path):
    manifest = replace(_manifest(), resolution=4, n_cells=8_292)
    directory = publish(_valid_frame(4, 8_292), tmp_path, manifest=manifest, observations=_observations())
    groups = _cells_metadata(directory)
    assert [group.num_rows for group in groups] == [8_192, 100]
    assert {group.column(i).compression for group in groups for i in range(group.num_columns)} == {"ZSTD"}
    cells, _ = read(directory)
    assert len(cells) == 8_292


def test_cell_table_writes_the_parents():
    """Each cell carries its resolution-0 ancestor and its resolution-3 parent."""

    class Fit:
        correlation_range_km = 1000.0

        def predict(self, lat, lon):
            quantities = ("post_median", "post_mean", "post_sd", "q025", "q975", "q25", "q75")
            return pd.DataFrame({name: [0.1] * len(lat) for name in quantities})

        def prior_frequency_sd_at(self, lat, lon):
            return np.full(len(lat), 0.2)

    lagos, london = "84589c9ffffffff", "84194adffffffff"
    frame = cell_table(
        Fit(),
        h3_index=[lagos, london],
        lat=np.array([6.5244, 51.5072]),
        lon=np.array([3.3792, -0.1276]),
        observations=pd.DataFrame({"lat": [6.5244], "lon": [3.3792]}),
        variant_id=HBS,
        model_version="v2",
        data_version="test",
    )
    assert tuple(frame.columns) == ARTIFACT_COLUMNS
    assert frame["h3_r0"].tolist() == ["8059fffffffffff", "8019fffffffffff"]
    assert frame["h3_parent_r3"].tolist() == ["83589cfffffffff", "83194afffffffff"]


@pytest.mark.parametrize(
    "column, wrong",
    [("h3_r0", "8075fffffffffff"), ("h3_parent_r3", "83754efffffffff"), ("h3_r0", None)],
    ids=["another-base-cell", "another-res-3-parent", "missing"],
)
def test_bad_parents_are_refused_before_any_file_exists(tmp_path, column, wrong):
    frame = _frame()
    if wrong is None:
        frame = frame.drop(columns=column)
    else:
        frame.loc[1, column] = wrong
    with pytest.raises(ValueError, match=column):
        publish(frame, tmp_path, manifest=_manifest(), observations=_observations())
    assert not list(tmp_path.iterdir())


def test_an_off_resolution_cell_or_resolution_2_is_refused(tmp_path):
    frame = _valid_frame(4, 20)
    # A res-5 child keeps its res-4 parent's ancestors, so only its resolution is wrong.
    frame.loc[3, "h3_index"] = h3.cell_to_center_child(frame.loc[3, "h3_index"], 5)
    manifest = replace(_manifest(), resolution=4, n_cells=20)
    with pytest.raises(ValueError, match="manifest's resolution 4"):
        publish(frame, tmp_path, manifest=manifest, observations=_observations())
    assert not list(tmp_path.iterdir())

    with pytest.raises(ValueError, match="resolution 2"):
        replace(_manifest(), resolution=2)
    directory = publish(_frame(), tmp_path, manifest=_manifest(), observations=_observations())
    path = directory / "manifest.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "resolution": 2}))
    with pytest.raises(ValueError, match="resolution 2"):
        read(directory)


def test_a_format_4_file_rewritten_as_snappy_is_refused_on_read(tmp_path):
    directory = publish(_frame(), tmp_path, manifest=_manifest(), observations=_observations())
    path = directory / "cells.parquet"
    pd.read_parquet(path).to_parquet(path, index=False, compression="snappy")
    with pytest.raises(ValueError, match="zstd"):
        read(directory)


@pytest.mark.parametrize("row_group_size", [4_096, 10_000])
def test_a_format_4_file_rewritten_in_other_row_groups_is_refused_on_read(tmp_path, row_group_size):
    manifest = replace(_manifest(), resolution=4, n_cells=8_292)
    directory = publish(_valid_frame(4, 8_292), tmp_path, manifest=manifest, observations=_observations())
    path = directory / "cells.parquet"
    pd.read_parquet(path).to_parquet(path, index=False, compression="zstd", row_group_size=row_group_size)
    with pytest.raises(ValueError, match="8,192"):
        read(directory)


def _hand_written_format_three(root: Path) -> Path:
    """A format-3 artifact as `publish()` wrote it before format 4: no parents, pandas' default
    snappy, one row group. `publish()` writes only the current format, so this one is written by hand."""
    directory = root / f"{HBS}__v1__map-2026-08"
    directory.mkdir(parents=True)
    _frame()[list(FORMAT_THREE_COLUMNS)].to_parquet(directory / "cells.parquet", index=False)
    payload, _ = serialize_observations(_observations(), measurement="allele_frequency")
    (directory / OBSERVATIONS_FILE).write_bytes(payload)
    manifest = {**json.loads(_manifest().to_json()), "artifact_format": 3}
    (directory / "manifest.json").write_text(json.dumps(manifest))
    return directory


def test_format_3_stays_readable_without_the_parents(tmp_path):
    directory = _hand_written_format_three(tmp_path)
    assert {group.column(0).compression for group in _cells_metadata(directory)} == {"SNAPPY"}
    frame, manifest = read(directory)
    assert manifest["artifact_format"] == 3
    assert tuple(frame.columns) == FORMAT_THREE_COLUMNS
    pd.testing.assert_frame_equal(read_observations(directory), _observations())

    # It is still held to format 3's own rules.
    cells = frame.drop(columns="prior_frequency_sd")
    cells.to_parquet(directory / "cells.parquet", index=False)
    with pytest.raises(ValueError, match="format-3 columns"):
        read(directory)


# --- The sampling budget a surface was fitted at (§6; #522) -----------------------------------
#
# A published surface fitted at 400 draws and one fitted at 1,200 are indistinguishable by
# inspection, and 400 is the budget at which HbS missed the ESS floor and G6PD never mixed
# (#111). A manifest that cannot say which it was leaves a reader unable to judge the surface it
# is citing, so the budget is required on write, and absent on read only for the artifacts that
# were published before this record existed.


def test_a_published_manifest_records_the_sampling_budget_it_was_fitted_at(tmp_path):
    directory = publish(_frame(), tmp_path, manifest=_manifest(), observations=_observations())
    on_disk = json.loads((directory / "manifest.json").read_text())
    assert on_disk["draws"] == 1200
    assert on_disk["tune"] == 1200
    assert on_disk["chains"] == 4
    assert on_disk["target_accept"] == 0.8
    assert sampling_budget(on_disk) == SamplingBudget(
        draws=1200, tune=1200, chains=4, target_accept=0.8
    )


def test_a_manifest_cannot_be_written_without_a_sampling_budget():
    """No default. A publisher that cannot say what budget it fitted at is incomplete, not ready
    to publish — the same rule the ascertainment fields follow (§6)."""
    values = _manifest().__dict__.copy()
    for field in SAMPLING_BUDGET_FIELDS:
        del values[field]
    with pytest.raises(TypeError, match="draws"):
        ArtifactManifest(**values)


@pytest.mark.parametrize(
    "field,value",
    [
        ("draws", 0),
        ("draws", -1),
        ("draws", 1200.0),
        ("draws", True),
        ("tune", 0),
        ("chains", 0),
        ("chains", 1.5),
        ("target_accept", 0.0),
        ("target_accept", 1.0),
        ("target_accept", float("nan")),
    ],
)
def test_a_new_manifest_refuses_an_impossible_sampling_budget(field, value):
    values = _manifest().__dict__.copy()
    values[field] = value
    with pytest.raises(ValueError, match=field):
        ArtifactManifest(**values)


def _without_the_budget(directory: Path) -> None:
    path = directory / "manifest.json"
    stored = json.loads(path.read_text())
    for field in SAMPLING_BUDGET_FIELDS:
        del stored[field]
    path.write_text(json.dumps(stored, indent=2, sort_keys=True) + "\n")


def test_an_artifact_published_before_the_budget_was_recorded_still_reads(tmp_path):
    """§5 forbids rewriting a published artifact, so the ones already in the data store will never
    carry a budget. They are format 3 or older: they must keep reading, and report the budget as
    unknown rather than guess."""
    directory = _hand_written_format_three(tmp_path)
    _without_the_budget(directory)

    _, manifest = read(directory)
    assert manifest["artifact_format"] == 3
    assert sampling_budget(manifest) is None


def test_a_format_4_artifact_without_the_budget_is_refused_on_read(tmp_path):
    """Format 4 has only ever been written by a publisher that requires the budget, so a format-4
    manifest without one was not written by `publish`, and it is not read as "not recorded"."""
    directory = publish(_frame(), tmp_path, manifest=_manifest(), observations=_observations())
    _without_the_budget(directory)

    with pytest.raises(ValueError, match=r"artifact_format 4 requires the sampling budget"):
        read(directory)


def test_a_half_recorded_sampling_budget_is_refused_on_read(tmp_path):
    """Draws without chains answers nothing: r_hat is a between-chain statistic, so 1,200 draws
    over one chain is not the 1,200 the project means. A partial record is refused, not read."""
    directory = publish(_frame(), tmp_path, manifest=_manifest(), observations=_observations())
    path = directory / "manifest.json"
    stored = json.loads(path.read_text())
    del stored["chains"]
    path.write_text(json.dumps(stored, indent=2, sort_keys=True) + "\n")

    with pytest.raises(ValueError, match="chains"):
        read(directory)


def test_a_malformed_sampling_budget_is_refused_on_read(tmp_path):
    directory = publish(_frame(), tmp_path, manifest=_manifest(), observations=_observations())
    path = directory / "manifest.json"
    stored = json.loads(path.read_text())
    stored["draws"] = 0
    path.write_text(json.dumps(stored, indent=2, sort_keys=True) + "\n")

    with pytest.raises(ValueError, match="draws"):
        read(directory)
