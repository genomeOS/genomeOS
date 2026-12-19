"""Browser-export contracts for the Cesium explorer (design §11)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import h3
import pandas as pd
import pytest

from genomeos.observations.sources import map_surveys
from genomeos.publication import web_observations as wo
from genomeos.publication.surface_codec import GosaError
from genomeos.publication.web_format import WEB_FORMAT_VERSION
from genomeos.registry.variants import load as load_variant_registry
from genomeos.registry.variants import normalized_identity
from genomeos.surfaces import artifacts
from genomeos.surfaces.fit_input import OBSERVATIONS_FILE, serialize_observations
from genomeos.surfaces.prior import PRIOR_DRAWS, PRIOR_NORMALIZATION
from genomeos.tables import reference
from scripts import build_tables, encode_atlas_web, encode_natural_earth_borders, export_atlas_web
from tests import test_reference_tables

HF_REVISION = "fc17bc1c1d96a0d0766746dcf26277ccdc669717"
VARIANT_ID = "chr11-5227002-T-A"
PUBLIC_ALLOWLIST = Path("website/src/atlas/public-artifacts.json")
CURATED_HBS = Path(__file__).parent / "fixtures" / "map_hbs_curated_synthetic.csv"


def _write_source_tree(root: Path) -> Path:
    artifact = root / "artifacts" / "hbs-test__v1__map-test"
    artifact.mkdir(parents=True)
    cells = pd.DataFrame(
        {
            "h3_index": ["831f8dfffffffff", "831f8cfffffffff"],
            "variant_id": [VARIANT_ID, VARIANT_ID],
            "post_median": [0.1, 0.2],
            "post_mean": [0.11, 0.21],
            "post_sd": [0.01, 0.03],
            "q025": [0.08, 0.15],
            "q975": [0.14, 0.27],
            "q25": [0.1, 0.19],
            "q75": [0.12, 0.23],
            "support": ["observed", "unknown"],
            "posterior_contraction": [0.2, 0.9],
            "dist_nearest_obs_km": [0.0, 1200.0],
            "model_version": ["v1", "v1"],
            "data_version": ["map-test", "map-test"],
        }
    )
    cells.to_parquet(artifact / "cells.parquet", index=False)
    (artifact / "manifest.json").write_text(
        json.dumps(
            {
                "artifact_format": 1,
                "correlation_range_km": 500.0,
                "data_version": "map-test",
                "lengthscale_sigma": 0.5,
                "likelihood": "beta_binomial",
                "model_version": "v1",
                "n_cells": 2,
                "n_observations": 1,
                "prior_frequency_sd": 0.1,
                "resolution": 3,
                "support_counts": {"observed": 1, "unknown": 1},
                "variant_id": VARIANT_ID,
            }
        )
    )
    (root / "catalog-metadata.json").write_text(
        json.dumps(
            {
                "artifact_version": "atlas-test-v1",
                "registry_version": "map-test-registry",
                "created_at": "2026-09-06T00:00:00Z",
                "assumptions": ["test catalog"],
                "discovery_groups": [
                    {
                        "id": "red-blood-cell-disorders",
                        "label": "Red blood cell disorders",
                        "summary": "Hemoglobin and red-cell enzyme traits.",
                        "biology": "These maps describe variation affecting red blood cells.",
                        "references": [
                            {
                                "label": "NIH overview",
                                "url": "https://www.nhlbi.nih.gov/health/anemia",
                            }
                        ],
                    }
                ],
                "discovery": {
                    VARIANT_ID: {
                        "group_id": "red-blood-cell-disorders",
                        "map_measures": "Frequency of the HbS allele in sampled populations.",
                        "symbol_expansion": "Hemoglobin S, HBB rs334",
                        "relevance": "HbS is the causal hemoglobin variant in sickle cell disease.",
                        "aliases": ["sickle hemoglobin", "HBB"],
                        "references": [
                            {
                                "label": "MedlinePlus Genetics: sickle cell disease",
                                "url": "https://medlineplus.gov/genetics/condition/sickle-cell-disease/",
                            }
                        ],
                    }
                },
                "variants": {
                    VARIANT_ID: {
                        "label": "HbS (rs334)",
                        "entity_type": "variant",
                        "measurement": "allele_frequency",
                        "surface_eligible": True,
                        "assumptions": ["test surface"],
                    }
                },
            }
        )
    )
    cache = root / "external" / "gnomad" / "chr11-5227002-t-a.json"
    cache.parent.mkdir(parents=True)
    cache.write_text(
        json.dumps(
            {
                "query": {
                    "dataset": "gnomad_r4",
                    "normalized_variant_id": VARIANT_ID,
                },
                "record": {"fixture": True},
                "retrieved_at": "2026-09-07T00:00:00Z",
                "schema_version": 2,
                "source": "gnomad",
                "source_release": "gnomad_r4",
            }
        )
    )
    return artifact


def test_public_catalog_inventory_has_two_map_and_twenty_eight_afnd_entries() -> None:
    allowlist = json.loads(PUBLIC_ALLOWLIST.read_text())
    entries = allowlist["artifacts"]
    assert len(entries) == 30
    assert len({entry["id"] for entry in entries}) == 30
    assert len({entry["artifact_dir"] for entry in entries}) == 30
    assert sum(entry["observation_source"] is not None for entry in entries) == 30
    families = {entry["variant_id"].split(":", 1)[0] for entry in entries}
    assert families == {"chr11-5227002-T-A", "phenotype", "cyt", "hla", "kir"}
    assert sum(entry["variant_id"].startswith("cyt:") for entry in entries) == 4
    assert sum(entry["variant_id"].startswith("hla:") for entry in entries) == 20
    assert sum(entry["variant_id"].startswith("kir:") for entry in entries) == 4
    rs334 = next(entry for entry in entries if entry["id"] == "hbs-rs334")
    assert {r["source"] for r in rs334["external_resources"]} == {
        "gnomad",
        "dbsnp",
        "alphagenome",
    }


def test_every_declared_external_resource_resolves_against_the_real_registry() -> None:
    """The real allowlist joined to the real registry — the only test that reads both.

    Exporting was previously the sole place these two files met, so a row becoming unresolvable
    (pending verification, refused, or removed) broke a published artifact with nothing failing
    first. It also catches the opposite mistake: declaring an external resource for a locus whose
    row is still pending.
    """
    allowlist = json.loads(PUBLIC_ALLOWLIST.read_text())
    registry = load_variant_registry(export_atlas_web.VARIANT_REGISTRY_PATH)
    declaring = [entry for entry in allowlist["artifacts"] if entry.get("external_resources")]
    assert declaring, "expected at least one allowlisted artifact to declare an external resource"
    assert [
        entry["id"]
        for entry in declaring
        if normalized_identity(entry["variant_id"], registry) is None
    ] == []


def _write_hbs_csv(path: Path) -> None:
    pd.read_csv(CURATED_HBS).iloc[[0]].to_csv(path, index=False)


def _write_allowlist(path: Path) -> None:
    path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "hf_dataset": "bschilder/genomeos-data",
                "hf_revision": HF_REVISION,
                "artifacts": [
                    {
                        "id": "hbs-rs334",
                        "variant_id": VARIANT_ID,
                        "artifact_dir": "hbs-test__v1__map-test",
                        "observation_source": "map_hbs_surveys.csv",
                        "external_resources": [
                            {
                                "source": "gnomad",
                                "normalized_variant_id": VARIANT_ID,
                                "dataset": "gnomad_r4",
                                "cache_file": "external/gnomad/chr11-5227002-t-a.json",
                                "commercial_use": {
                                    "finding": "explicitly_open",
                                    "restricted_fields": [],
                                    "checked_at": "2026-09-15",
                                    "terms_url": "https://gnomad.broadinstitute.org/policies",
                                    "recorded_in": "docs/non-commercial-data.md",
                                },
                            }
                        ],
                    }
                ],
            }
        )
    )


@pytest.fixture
def export_inputs(tmp_path: Path) -> dict[str, Path]:
    store = tmp_path / "store"
    _write_source_tree(store)
    hbs = tmp_path / "map_hbs_surveys.csv"
    g6pd = tmp_path / "map_g6pd_surveys.csv"
    allowlist = tmp_path / "allowlist.json"
    _write_hbs_csv(hbs)
    g6pd.write_text("id,latitude,longitude\n")
    _write_allowlist(allowlist)
    return {
        "store": store,
        "hbs": hbs,
        "g6pd": g6pd,
        "allowlist": allowlist,
        "out": tmp_path / "web",
    }


def _export(inputs: dict[str, Path], **kwargs: object) -> list[Path]:
    return export_atlas_web.export_catalog(
        source_root=inputs["store"],
        hbs_csv=inputs["hbs"],
        g6pd_csv=inputs["g6pd"],
        allowlist_path=inputs["allowlist"],
        out_dir=inputs["out"],
        hf_revision=HF_REVISION,
        **kwargs,
    )


def test_export_preserves_support_versions_and_observation_evidence(
    export_inputs: dict[str, Path],
) -> None:
    paths = _export(export_inputs)
    assert {path.relative_to(export_inputs["out"]).as_posix() for path in paths} == {
        "catalog.json",
        "external/gnomad/chr11-5227002-t-a.json",
        "hbs-rs334.manifest.json",
        "hbs-rs334.observations.json",
        "hbs-rs334.surface.json",
    }

    surface = json.loads((export_inputs["out"] / "hbs-rs334.surface.json").read_text())
    observations = json.loads((export_inputs["out"] / "hbs-rs334.observations.json").read_text())
    catalog = json.loads((export_inputs["out"] / "catalog.json").read_text())

    assert {cell["support"] for cell in surface["cells"]} == {"observed", "unknown"}
    assert surface["artifact"]["hf_revision"] == HF_REVISION
    assert surface["artifact"]["model_version"] == "v1"
    assert observations["observations"][0]["radius_km"] == 73.25
    assert observations["observations"][0]["source_record_id"] == "map-surveys:9001"
    assert observations["observations"][0]["citation_text"] == (
        "Synthetic contract example; not a publication"
    )
    assert observations["observations"][0]["population_label"] == "Synthetic"
    assert observations["observations"][0]["study_id"] == "map-study-SYNTHETIC-001"
    assert observations["observations"][0]["study_label"] == "SYNTHETIC-001"
    assert catalog["artifacts"][0]["surface_sha256"]
    assert catalog["artifacts"][0]["observations_sha256"]
    assert catalog["artifacts"][0]["downloads"]["manifest"]["sha256"]
    assert catalog["discovery_groups"][0]["label"] == "Red blood cell disorders"
    assert catalog["artifacts"][0]["discovery"] == {
        "group_id": "red-blood-cell-disorders",
        "map_measures": "Frequency of the HbS allele in sampled populations.",
        "symbol_expansion": "Hemoglobin S, HBB rs334",
        "relevance": "HbS is the causal hemoglobin variant in sickle cell disease.",
        "aliases": ["sickle hemoglobin", "HBB"],
        "references": [
            {
                "label": "MedlinePlus Genetics: sickle cell disease",
                "url": "https://medlineplus.gov/genetics/condition/sickle-cell-disease/",
            }
        ],
    }
    assert catalog["artifacts"][0]["external_resources"] == [
        {
            "cache_sha256": catalog["artifacts"][0]["external_resources"][0]["cache_sha256"],
            "cache_url": "external/gnomad/chr11-5227002-t-a.json",
            "commercial_use": {
                "checked_at": "2026-09-15",
                "finding": "explicitly_open",
                "recorded_in": "docs/non-commercial-data.md",
                "restricted_fields": [],
                "terms_url": "https://gnomad.broadinstitute.org/policies",
            },
            "dataset": "gnomad_r4",
            "normalized_variant_id": VARIANT_ID,
            "source": "gnomad",
        }
    ]


def test_export_declares_the_compact_borders_the_site_ships(export_inputs: dict[str, Path]) -> None:
    _export(export_inputs)
    catalog = json.loads((export_inputs["out"] / "catalog.json").read_text())
    borders = encode_natural_earth_borders
    # The served file is derived; its provenance stays the pinned upstream GeoJSON (issue #445).
    assert catalog["context_sources"][0] == {
        "id": "natural-earth-admin-0",
        "label": "Natural Earth country boundaries",
        "license": "public_domain",
        "revision": borders.SOURCE_REVISION,
        "source_url": borders.SOURCE_URL,
        "url": "ne-50m-admin-0.borders.bin",
    }
    published = json.loads((export_atlas_web.ROOT / "website/public/data/atlas/catalog.json").read_text())
    assert published["context_sources"] == catalog["context_sources"]


def test_export_stamps_the_web_format_version_it_writes(export_inputs: dict[str, Path]) -> None:
    """The catalog names its format (docs/web-data-format.md); the pre-#467 integer is not kept beside it."""
    _export(export_inputs)
    catalog = json.loads((export_inputs["out"] / "catalog.json").read_text())
    assert catalog["format_version"] == WEB_FORMAT_VERSION
    assert "schema_version" not in catalog


def test_export_is_byte_deterministic(export_inputs: dict[str, Path]) -> None:
    _export(export_inputs)
    before = {
        path.relative_to(export_inputs["out"]).as_posix(): path.read_bytes()
        for path in sorted(export_inputs["out"].rglob("*"))
        if path.is_file()
    }
    _export(export_inputs)
    after = {
        path.relative_to(export_inputs["out"]).as_posix(): path.read_bytes()
        for path in sorted(export_inputs["out"].rglob("*"))
        if path.is_file()
    }
    assert after == before


def test_export_output_is_an_intermediate_until_the_web_encoder_runs(
    export_inputs: dict[str, Path],
) -> None:
    """The exporter never writes web objects, and its descending fixture grid is refused.

    `_write_source_tree` lists 831f8dfffffffff before 831f8cfffffffff. Positional GOSA columns
    require one sorted grid, so the encoder must refuse it loudly rather than reorder it (§B.5).
    """
    _export(export_inputs)
    catalog = json.loads((export_inputs["out"] / "catalog.json").read_text())
    assert "grids" not in catalog
    assert {"web", "observations_bytes"}.isdisjoint(catalog["artifacts"][0])
    with pytest.raises(GosaError, match="grid not strictly increasing"):
        encode_atlas_web.encode_export(export_inputs["out"], export_inputs["out"])
    assert json.loads((export_inputs["out"] / "catalog.json").read_text()) == catalog


def test_export_publishes_alphagenome_cache_with_pinned_model_version(
    tmp_path: Path,
) -> None:
    model_version = "AlphaGenome (Avsec et al. 2026); Atlas AVI, accessed 2026-09-09"
    store = tmp_path / "store"
    out = tmp_path / "web"
    cache_dir = store / "external" / "alphagenome"
    cache_dir.mkdir(parents=True)
    cache_path = cache_dir / "chr11-5227002-t-a.json"
    cache_path.write_text(
        json.dumps(
            {
                "query": {"normalized_variant_id": VARIANT_ID},
                "record": {
                    "avi_phred": 11.77,
                    "avi_raw_score": 0.2093,
                    "avi_tail_quantile": 0.0665,
                    "deep_link": (
                        "https://deepmind.google.com/science/alphagenome/atlas"
                        "?q=chr11:5227002:T%3EA&m=variant"
                    ),
                    "dominant_modality": "ALPHAMISSENSE",
                    "model_version": model_version,
                    "prediction_class": "predicted_impact",
                },
                "method": "atlas_lookup",
                "retrieved_at": "2026-09-09T06:39:18.081934Z",
                "schema_version": 1,
                "source": "alphagenome",
                "source_release": "AlphaGenome Atlas AVI (2026-09)",
            }
        )
    )
    entry = {
        "external_resources": [
            {
                "source": "alphagenome",
                "method": "atlas_lookup",
                "normalized_variant_id": VARIANT_ID,
                "model_version": model_version,
                "cache_file": "external/alphagenome/chr11-5227002-t-a.json",
                "commercial_use": {
                    "finding": "explicitly_open",
                    "restricted_fields": [],
                    "checked_at": "2026-09-10",
                    "terms_url": "https://deepmind.google.com/science/alphagenome/terms",
                    "recorded_in": "docs/audits/alphagenome-avi-licensing.md",
                },
            }
        ]
    }
    resources, written = export_atlas_web._external_resources(
        entry,
        artifact_id="hbs-test",
        variant_id=VARIANT_ID,
        entity_type="variant",
        source_root=store,
        out_dir=out,
        variant_registry=load_variant_registry(export_atlas_web.VARIANT_REGISTRY_PATH),
    )
    assert len(resources) == 1
    assert resources[0]["source"] == "alphagenome"
    assert resources[0]["method"] == "atlas_lookup"
    assert resources[0]["model_version"] == model_version
    assert resources[0]["cache_sha256"]
    assert written[0].exists()

    # a model-version mismatch must fail loudly
    import pytest

    with pytest.raises(ValueError, match="model_version mismatch"):
        export_atlas_web._external_resources(
            {
                "external_resources": [
                    {
                        "source": "alphagenome",
                        "method": "atlas_lookup",
                        "normalized_variant_id": VARIANT_ID,
                        "model_version": "stale-model",
                        "cache_file": "external/alphagenome/chr11-5227002-t-a.json",
                        "commercial_use": {
                            "finding": "explicitly_open",
                            "restricted_fields": [],
                            "checked_at": "2026-09-10",
                            "terms_url": "https://deepmind.google.com/science/alphagenome/terms",
                            "recorded_in": "docs/audits/alphagenome-avi-licensing.md",
                        },
                    }
                ]
            },
            artifact_id="hbs-test",
            variant_id=VARIANT_ID,
            entity_type="variant",
            source_root=store,
            out_dir=out,
            variant_registry=load_variant_registry(export_atlas_web.VARIANT_REGISTRY_PATH),
        )


def test_export_refuses_a_lookup_for_a_row_that_is_not_yet_verified(tmp_path: Path) -> None:
    """The registry is the single gate for a coordinate-keyed external resource.

    A composite locus id is typed `variant` but names a promoter offset, so it can carry a
    coordinate-keyed lookup only once its reviewed mapping row is `verified`; until then
    `normalized_identity` returns None and the export refuses. This replaces the shape regex this
    PR first carried: the coordinate shape was a proxy for "resolved", and the registry states
    that directly, so a locus the registry has not resolved is refused on the fact rather than on
    the spelling of its id (#207 review). The browser contract is unchanged and still enforces the
    shape on what is published.
    """
    registry = load_variant_registry(export_atlas_web.VARIANT_REGISTRY_PATH)
    composite_id = "cyt:il-6-174-c"
    row = registry.loc[registry["variant_id"] == composite_id].iloc[0]
    if row["verification_status"] == "verified":
        pytest.skip("mapping row is now verified, so this locus is eligible on purpose")
    with pytest.raises(ValueError, match="no reviewed normalization"):
        export_atlas_web._external_resources(
            {
                "external_resources": [
                    {
                        "source": "alphagenome",
                        "method": "atlas_lookup",
                        "normalized_variant_id": composite_id,
                        "model_version": "AlphaGenome (Avsec et al. 2026); Atlas AVI",
                        "cache_file": "external/alphagenome/cyt-il-6-174-c.json",
                        "commercial_use": {
                            "finding": "explicitly_open",
                            "restricted_fields": [],
                            "checked_at": "2026-09-10",
                            "terms_url": "https://deepmind.google.com/science/alphagenome/terms",
                            "recorded_in": "docs/audits/alphagenome-avi-licensing.md",
                        },
                    }
                ]
            },
            artifact_id="cyt-il-6-174-c",
            variant_id=composite_id,
            entity_type="variant",
            source_root=tmp_path,
            out_dir=tmp_path / "out",
            variant_registry=registry,
        )


def test_export_refuses_an_alphagenome_method_mismatch(tmp_path: Path) -> None:
    store = tmp_path / "store"
    out = tmp_path / "web"
    cache_dir = store / "external" / "alphagenome"
    cache_dir.mkdir(parents=True)
    (cache_dir / "chr11-5227002-t-a.json").write_text(
        json.dumps(
            {
                "query": {"normalized_variant_id": VARIANT_ID},
                "method": "model_inference",
                "record": {
                    "avi_phred": 11.77,
                    "avi_raw_score": 0.2093,
                    "avi_tail_quantile": 0.0665,
                    "deep_link": "https://deepmind.google.com/science/alphagenome/atlas",
                    "dominant_modality": "ALPHAMISSENSE",
                    "model_version": "v",
                    "prediction_class": "predicted_impact",
                },
                "retrieved_at": "2026-09-09T06:39:18.081934Z",
                "schema_version": 1,
                "source": "alphagenome",
                "source_release": "AlphaGenome Atlas AVI (2026-09)",
            }
        )
    )
    with pytest.raises(ValueError, match="method mismatch"):
        export_atlas_web._external_resources(
            {
                "external_resources": [
                    {
                        "source": "alphagenome",
                        "method": "atlas_lookup",
                        "normalized_variant_id": VARIANT_ID,
                        "model_version": "v",
                        "cache_file": "external/alphagenome/chr11-5227002-t-a.json",
                        "commercial_use": {
                            "finding": "explicitly_open",
                            "restricted_fields": [],
                            "checked_at": "2026-09-10",
                            "terms_url": "https://deepmind.google.com/science/alphagenome/terms",
                            "recorded_in": "docs/audits/alphagenome-avi-licensing.md",
                        },
                    }
                ]
            },
            artifact_id="hbs-test",
            variant_id=VARIANT_ID,
            entity_type="variant",
            source_root=store,
            out_dir=out,
            variant_registry=load_variant_registry(export_atlas_web.VARIANT_REGISTRY_PATH),
        )


def test_export_refuses_an_artifact_outside_the_allowlist(
    export_inputs: dict[str, Path],
) -> None:
    with pytest.raises(ValueError, match="not allowlisted"):
        _export(export_inputs, requested_ids=["hla:a-02-01"])


def test_export_refuses_missing_observation_radius(
    export_inputs: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    real_load = export_atlas_web.map_surveys.load

    def load_without_radius(*args: object, **kwargs: object):
        frame, report = real_load(*args, **kwargs)
        return frame.drop(columns="radius_km"), report

    monkeypatch.setattr(export_atlas_web.map_surveys, "load", load_without_radius)
    with pytest.raises(ValueError, match="radius_km"):
        _export(export_inputs)


def test_export_refuses_hbs_source_without_explicit_support_before_catalog_write(
    export_inputs: dict[str, Path],
) -> None:
    source = pd.read_csv(export_inputs["hbs"]).drop(
        columns=["radius_km", "support_kind", "coordinate_provenance", "radius_provenance"]
    )
    source.to_csv(export_inputs["hbs"], index=False)

    with pytest.raises(ValueError, match="explicit spatial support"):
        _export(export_inputs)

    assert not (export_inputs["out"] / "catalog.json").exists()


def test_export_refuses_missing_discovery_metadata(export_inputs: dict[str, Path]) -> None:
    metadata_path = export_inputs["store"] / "catalog-metadata.json"
    metadata = json.loads(metadata_path.read_text())
    del metadata["discovery"][VARIANT_ID]
    metadata_path.write_text(json.dumps(metadata))

    with pytest.raises(ValueError, match="discovery"):
        _export(export_inputs)


def test_export_refuses_missing_source_native_study_label(
    export_inputs: dict[str, Path],
) -> None:
    source = pd.read_csv(export_inputs["hbs"])
    source.loc[0, "source"] = ""
    source.to_csv(export_inputs["hbs"], index=False)
    with pytest.raises(ValueError, match="study_label"):
        _export(export_inputs)


def test_export_refuses_non_finite_surface_values(export_inputs: dict[str, Path]) -> None:
    artifact = export_inputs["store"] / "artifacts" / "hbs-test__v1__map-test"
    cells = pd.read_parquet(artifact / "cells.parquet")
    cells.loc[0, "post_mean"] = float("nan")
    cells.to_parquet(artifact / "cells.parquet", index=False)
    with pytest.raises(ValueError, match="post_mean must be finite"):
        _export(export_inputs)


def test_export_accepts_contraction_ratio_above_one_and_refuses_negative(
    export_inputs: dict[str, Path],
) -> None:
    artifact = export_inputs["store"] / "artifacts" / "hbs-test__v1__map-test"
    cells_path = artifact / "cells.parquet"
    cells = pd.read_parquet(cells_path)
    cells.loc[0, "posterior_contraction"] = 1.37
    cells.to_parquet(cells_path, index=False)

    _export(export_inputs)

    cells.loc[0, "posterior_contraction"] = -0.01
    cells.to_parquet(cells_path, index=False)
    with pytest.raises(ValueError, match="posterior_contraction must be non-negative"):
        _export(export_inputs)


def test_export_refuses_missing_manifest_version(export_inputs: dict[str, Path]) -> None:
    manifest_path = export_inputs["store"] / "artifacts" / "hbs-test__v1__map-test" / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    del manifest["model_version"]
    manifest_path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="model_version"):
        _export(export_inputs)


def _upgrade_fixture_to_format_three(export_inputs: dict[str, Path]) -> Path:
    artifact = export_inputs["store"] / "artifacts" / "hbs-test__v1__map-test"
    cells_path = artifact / "cells.parquet"
    cells = pd.read_parquet(cells_path)
    cells["prior_frequency_sd"] = cells["post_sd"] / cells["posterior_contraction"]
    cells.to_parquet(cells_path, index=False)
    manifest_path = artifact / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest.update(
        {
            "artifact_format": 3,
            "prior_normalization": PRIOR_NORMALIZATION,
            "prior_draws": PRIOR_DRAWS,
            "prior_seed": 42,
            "measurement": "allele_frequency",
            "target_grid_source": "worldpop-1km-unconstrained",
            "target_grid_version": "fixture-2020",
        }
    )
    manifest.pop("prior_frequency_sd", None)
    manifest_path.write_text(json.dumps(manifest))
    return artifact


def test_export_accepts_validated_format_three_and_preserves_grid_identity(
    export_inputs: dict[str, Path],
) -> None:
    _upgrade_fixture_to_format_three(export_inputs)
    _export(export_inputs)
    surface = json.loads((export_inputs["out"] / "hbs-rs334.surface.json").read_text())
    assert surface["artifact"]["artifact_format"] == 3
    assert surface["artifact"]["target_grid_source"] == "worldpop-1km-unconstrained"
    assert surface["artifact"]["target_grid_version"] == "fixture-2020"


def test_export_refuses_malformed_format_three_and_unknown_versions(
    export_inputs: dict[str, Path],
) -> None:
    artifact = _upgrade_fixture_to_format_three(export_inputs)
    cells = pd.read_parquet(artifact / "cells.parquet").drop(columns="prior_frequency_sd")
    cells.to_parquet(artifact / "cells.parquet", index=False)
    with pytest.raises(ValueError, match="prior_frequency_sd|format-3"):
        _export(export_inputs)

    manifest_path = artifact / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["artifact_format"] = 999
    manifest_path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="artifact_format"):
        _export(export_inputs)


@pytest.mark.parametrize("bad_format", [True, 2.0, 3.0, "3", 2.9])
def test_export_refuses_noninteger_or_boolean_artifact_format(
    export_inputs: dict[str, Path], bad_format
) -> None:
    artifact = _upgrade_fixture_to_format_three(export_inputs)
    manifest_path = artifact / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["artifact_format"] = bad_format
    manifest_path.write_text(json.dumps(manifest))

    with pytest.raises(ValueError, match="artifact_format"):
        _export(export_inputs)


def test_the_exporter_refuses_format_4_before_writing(export_inputs: dict[str, Path]) -> None:
    """A format-4 artifact (Atlas data platform design 2026-10-18 §2.5) is valid in the data store, but
    a new artifact_format value is a web format MAJOR, so the export stops before any JSON exists."""
    artifact = _upgrade_fixture_to_format_three(export_inputs)
    cells = pd.read_parquet(artifact / "cells.parquet")
    cells["h3_r0"] = [h3.cell_to_parent(cell, 0) for cell in cells["h3_index"]]
    cells["h3_parent_r3"] = cells["h3_index"]  # the fixture's cells are res 3, each its own parent
    cells.to_parquet(
        artifact / "cells.parquet",
        index=False,
        compression=artifacts.CELLS_COMPRESSION,
        row_group_size=artifacts.CELLS_ROW_GROUP_ROWS,
    )
    manifest_path = artifact / "manifest.json"
    # A format-4 manifest always carries the sampling budget its publisher requires (#522).
    budget = {"draws": 1200, "tune": 1200, "chains": 4, "target_accept": 0.8}
    manifest_path.write_text(
        json.dumps({**json.loads(manifest_path.read_text()), "artifact_format": 4, **budget})
    )
    assert artifacts.read(artifact)[1]["artifact_format"] == 4  # the refusal is the web's, not the reader's
    with pytest.raises(ValueError, match=r"artifact_format 4.*docs/web-data-format\.md"):
        _export(export_inputs)
    assert not list(export_inputs["out"].rglob("*.json"))


# --- an artifact that carries the table its fit consumed (#45) ---


def _pin_fixture_input(
    export_inputs: dict[str, Path], *, measurement: str = "allele_frequency", change=lambda rows: rows
) -> tuple[Path, dict]:
    """The fixture artifact as `publish()` writes it now, with `observations.parquet` and its record.

    The pinned table is the rows the exporter reloads from the HbS CSV, after `change`.
    """
    artifact = _upgrade_fixture_to_format_three(export_inputs)
    reloaded, _ = map_surveys.load(export_inputs["hbs"], "map-test")
    payload, record = serialize_observations(change(reloaded), measurement=measurement)
    (artifact / OBSERVATIONS_FILE).write_bytes(payload)
    manifest_path = artifact / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest.update(
        measurement=measurement,
        n_observations=record.row_count,
        observations={**record.__dict__, "columns": list(record.columns)},
    )
    manifest_path.write_text(json.dumps(manifest))
    return artifact, manifest


def _served_manifest(export_inputs: dict[str, Path]) -> dict:
    return json.loads((export_inputs["out"] / "hbs-rs334.manifest.json").read_text())


ARTIFACT_DIR = "hbs-test__v1__map-test"
#: The fixture row's population, as `map_surveys` names it, in the fixture's pinned registry.
REGISTRY = wo.PinnedRegistry("map-test-registry", frozenset({"map-hbs-9001"}))


def _projecting(manifest: dict, *, registry: wo.PinnedRegistry = REGISTRY) -> dict[str, object]:
    """What a projection needs (web format 1.1): the pinned registry, and a committed release that
    holds the artifact's fit input under the sha256 its manifest records."""
    return {"registry": registry, "released_inputs": {ARTIFACT_DIR: manifest["observations"]["sha256"]}}


def test_export_serves_a_pinned_input_record_without_its_data_store_path(
    export_inputs: dict[str, Path],
) -> None:
    """`observations.path` names a file beside the artifact in the data store, not in the bucket."""
    _, manifest = _pin_fixture_input(export_inputs)
    _export(export_inputs, **_projecting(manifest))
    served = _served_manifest(export_inputs)
    record = manifest.pop("observations")
    assert served.pop("observations") == {key: value for key, value in record.items() if key != "path"}
    assert served == manifest
    assert {"sha256", "bytes", "row_count", "columns", "schema", "schema_sha256"} <= set(record)


@pytest.mark.parametrize(
    "change",
    [lambda rows: rows.assign(an=rows["an"] + 1), lambda rows: rows.assign(lat=rows["lat"] + 0.5)],
    ids=["a-count", "a-coordinate"],
)
def test_export_refuses_reloaded_rows_that_are_not_the_input_the_fit_consumed(
    export_inputs: dict[str, Path], change
) -> None:
    """As many rows is not the same rows: the site must not show a surface beside other data."""
    _, manifest = _pin_fixture_input(export_inputs, change=change)
    with pytest.raises(ValueError, match="differ in .* from the table its fit consumed"):
        _export(export_inputs, **_projecting(manifest))
    assert not (export_inputs["out"] / "catalog.json").exists()


def test_export_reads_a_carrier_input_back_in_the_fit_shape(export_inputs: dict[str, Path]) -> None:
    """A carrier input is published as carriers over individuals (#133); the reload is `ac`/`an`."""
    metadata_path = export_inputs["store"] / "catalog-metadata.json"
    metadata = json.loads(metadata_path.read_text())
    metadata["variants"][VARIANT_ID]["measurement"] = "carrier_frequency"
    metadata_path.write_text(json.dumps(metadata))
    _, manifest = _pin_fixture_input(export_inputs, measurement="carrier_frequency")
    _export(export_inputs, **_projecting(manifest))
    assert _served_manifest(export_inputs)["observations"]["columns"][6:8] == ["carriers", "n_individuals"]


def test_export_refuses_a_pinned_input_whose_bytes_its_manifest_does_not_name(
    export_inputs: dict[str, Path],
) -> None:
    """The served record advertises a sha256, so it is checked even when no rows are reloaded."""
    artifact, _ = _pin_fixture_input(export_inputs)
    other, _ = serialize_observations(
        map_surveys.load(export_inputs["hbs"], "map-test")[0].assign(an=51), measurement="allele_frequency"
    )
    (artifact / OBSERVATIONS_FILE).write_bytes(other)
    allowlist = json.loads(export_inputs["allowlist"].read_text())
    allowlist["artifacts"][0]["observation_source"] = None
    export_inputs["allowlist"].write_text(json.dumps(allowlist))
    with pytest.raises(ValueError, match="sha256"):
        _export(export_inputs)


def test_export_without_a_pinned_input_copies_the_manifest_and_reads_no_input(
    export_inputs: dict[str, Path],
) -> None:
    """An artifact released before #45 is exported exactly as before: no record, nothing read."""
    artifact = _upgrade_fixture_to_format_three(export_inputs)
    (artifact / OBSERVATIONS_FILE).write_bytes(b"not parquet, and named by no record")
    _export(export_inputs)
    assert _served_manifest(export_inputs) == json.loads((artifact / "manifest.json").read_text())


# --- web format 1.1: an artifact released with its fit input serves its projection (§2.8, step 1.10) ---


def _served_observations(export_inputs: dict[str, Path]) -> dict:
    return json.loads((export_inputs["out"] / "hbs-rs334.observations.json").read_text())


def _set_web_measurement(export_inputs: dict[str, Path], measurement: str) -> None:
    metadata_path = export_inputs["store"] / "catalog-metadata.json"
    metadata = json.loads(metadata_path.read_text())
    metadata["variants"][VARIANT_ID]["measurement"] = measurement
    metadata_path.write_text(json.dumps(metadata))


def test_an_artifact_with_a_fit_input_serves_its_projection(
    export_inputs: dict[str, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    _, manifest = _pin_fixture_input(export_inputs)
    _export(export_inputs, **_projecting(manifest))
    (row,) = _served_observations(export_inputs)["observations"]
    assert {key: row[key] for key in wo.PROJECTION_FIELDS} == {
        "measurement": "allele_frequency",
        "population_id": "map-hbs-9001",
        "rsid": "rs334",
        "source": "map_surveys",
    }
    assert row["radius_km"] == 73.25
    assert set(row) == {*wo.LEGACY_ROW_FIELDS, *wo.PROJECTION_FIELDS}
    assert "projected observations: 1" in capsys.readouterr().out


def test_an_artifact_without_a_fit_input_serves_legacy_rows_only(
    export_inputs: dict[str, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    _export(export_inputs, registry=REGISTRY)
    rows = _served_observations(export_inputs)["observations"]
    assert rows and [set(row) for row in rows] == [set(wo.LEGACY_ROW_FIELDS)] * len(rows)
    assert "projected observations: 0" in capsys.readouterr().out


def test_a_projection_without_a_registry_writes_nothing(export_inputs: dict[str, Path]) -> None:
    _, manifest = _pin_fixture_input(export_inputs)
    released = _projecting(manifest)["released_inputs"]
    with pytest.raises(ValueError, match="--registry"):
        _export(export_inputs, released_inputs=released)
    assert not [path for path in export_inputs["out"].rglob("*") if path.is_file()]


def test_a_projection_under_another_registry_is_refused(export_inputs: dict[str, Path]) -> None:
    _, manifest = _pin_fixture_input(export_inputs)
    other = wo.PinnedRegistry(reference.AFND_LEGACY, REGISTRY.population_ids)
    with pytest.raises(ValueError, match="map-test-registry") as refused:
        _export(export_inputs, **_projecting(manifest, registry=other))
    assert reference.AFND_LEGACY in str(refused.value)


def test_a_projection_needs_a_committed_release(export_inputs: dict[str, Path]) -> None:
    _, manifest = _pin_fixture_input(export_inputs)
    with pytest.raises(ValueError, match="no committed release"):
        _export(export_inputs, registry=REGISTRY)
    with pytest.raises(ValueError, match="committed release holds 0{64}"):
        _export(export_inputs, registry=REGISTRY, released_inputs={ARTIFACT_DIR: "0" * 64})


def test_a_carrier_artifact_projects_carrier_rows(export_inputs: dict[str, Path]) -> None:
    """KIR presence is fitted as carriers over individuals in the `ac`/`an` shape (#133)."""
    _set_web_measurement(export_inputs, "carrier_frequency")
    _, manifest = _pin_fixture_input(export_inputs, measurement="carrier_frequency")
    _export(export_inputs, **_projecting(manifest))
    (row,) = _served_observations(export_inputs)["observations"]
    assert (row["measurement"], row["ac"], row["an"]) == ("carrier_frequency", 6, 50)


@pytest.mark.parametrize(
    ("web", "fit"),
    [("allele_frequency", "carrier_frequency"), ("carrier_frequency", "allele_frequency")],
)
def test_a_contradicting_measurement_is_refused(export_inputs: dict[str, Path], web: str, fit: str) -> None:
    _set_web_measurement(export_inputs, web)
    _, manifest = _pin_fixture_input(export_inputs, measurement=fit)
    with pytest.raises(ValueError, match="carrier_frequency"):
        _export(export_inputs, **_projecting(manifest))
    assert not (export_inputs["out"] / "hbs-rs334.observations.json").exists()


def test_a_changed_reexport_is_refused(export_inputs: dict[str, Path]) -> None:
    """A published observations JSON is cited by its sha256: the same identity never gets other bytes."""
    _, manifest = _pin_fixture_input(export_inputs)
    _export(export_inputs, **_projecting(manifest))
    published = json.loads((export_inputs["out"] / "catalog.json").read_text())
    served = (export_inputs["out"] / "hbs-rs334.observations.json").read_bytes()
    _export(export_inputs, **_projecting(manifest), published_catalog=published)
    source = pd.read_csv(export_inputs["hbs"])
    source.loc[0, "citation"] = "Another synthetic citation"
    source.to_csv(export_inputs["hbs"], index=False)
    with pytest.raises(ValueError, match=r"never regenerated.*observations_sha256"):
        _export(export_inputs, **_projecting(manifest), published_catalog=published)
    assert (export_inputs["out"] / "hbs-rs334.observations.json").read_bytes() == served


def test_the_cli_reads_the_registry_folder_and_the_committed_releases(
    export_inputs: dict[str, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`--registry` is a registry folder (`reference.read_reference`); the released inputs are those of
    the committed manifests, which hold none, so a fit input is refused there and nowhere earlier."""
    tree = test_reference_tables._tree(tmp_path / "reference")
    build_tables.build_reference(tree.ctx)
    folder = (tree.data / reference.reference_paths(reference.MAP_LEGACY)[1]).parent
    argv = ["export_atlas_web.py", "--registry", str(folder)]
    for flag, key in (("--store", "store"), ("--hbs-csv", "hbs"), ("--g6pd-csv", "g6pd")):
        argv += [flag, str(export_inputs[key])]
    argv += ["--allowlist", str(export_inputs["allowlist"]), "--out", str(export_inputs["out"])]
    monkeypatch.setattr(sys, "argv", argv)
    assert export_atlas_web.main() == 0
    doctored = json.loads((export_inputs["out"] / "catalog.json").read_text())
    doctored["artifacts"][0]["observations_sha256"] = "0" * 64
    (tmp_path / "published.json").write_text(json.dumps(doctored))
    monkeypatch.setattr(sys, "argv", [*argv, "--published-catalog", str(tmp_path / "published.json")])
    with pytest.raises(ValueError, match="never regenerated"):
        export_atlas_web.main()
    metadata_path = export_inputs["store"] / "catalog-metadata.json"
    metadata = json.loads(metadata_path.read_text())
    metadata_path.write_text(json.dumps({**metadata, "registry_version": reference.MAP_LEGACY}))
    _pin_fixture_input(export_inputs)
    monkeypatch.setattr(sys, "argv", argv)
    with pytest.raises(ValueError, match="no committed release"):
        export_atlas_web.main()


def test_export_refuses_variant_mismatch(export_inputs: dict[str, Path]) -> None:
    artifact = export_inputs["store"] / "artifacts" / "hbs-test__v1__map-test"
    cells = pd.read_parquet(artifact / "cells.parquet")
    cells.loc[0, "variant_id"] = "chr1-1-A-C"
    cells.to_parquet(artifact / "cells.parquet", index=False)
    with pytest.raises(ValueError, match="variant_id"):
        _export(export_inputs)


def test_export_keeps_reviewed_surface_when_observations_are_unavailable(
    export_inputs: dict[str, Path],
) -> None:
    allowlist = json.loads(export_inputs["allowlist"].read_text())
    allowlist["artifacts"][0]["observation_source"] = None
    export_inputs["allowlist"].write_text(json.dumps(allowlist))
    metadata_path = export_inputs["store"] / "catalog-metadata.json"
    metadata = json.loads(metadata_path.read_text())
    metadata["variants"][VARIANT_ID]["registry_version"] = "afnd-test-registry"
    metadata_path.write_text(json.dumps(metadata))

    paths = _export(export_inputs)

    assert {path.relative_to(export_inputs["out"]).as_posix() for path in paths} == {
        "catalog.json",
        "external/gnomad/chr11-5227002-t-a.json",
        "hbs-rs334.manifest.json",
        "hbs-rs334.surface.json",
    }
    catalog = json.loads((export_inputs["out"] / "catalog.json").read_text())
    artifact = catalog["artifacts"][0]
    assert artifact["registry_version"] == "afnd-test-registry"
    assert artifact["n_observations"] == 1
    assert artifact["observations_available"] is False
    assert artifact["observations_sha256"] is None
    assert artifact["observations_url"] is None
    assert catalog["registry_versions"] == ["afnd-test-registry"]


def test_a_coordinate_keyed_resource_needs_a_reviewed_normalization(tmp_path):
    """A cytokine locus is entity_type=variant but has a composite id, so it must refuse until
    the registry says otherwise. Previously this passed the exporter and failed in the browser."""
    from genomeos.registry.variants import VARIANT_NORMALIZATION_SCHEMA

    empty = VARIANT_NORMALIZATION_SCHEMA.validate(
        pd.DataFrame(columns=list(VARIANT_NORMALIZATION_SCHEMA.columns))
    )
    entry = {
        "external_resources": [
            {
                "source": "gnomad",
                "normalized_variant_id": "cyt:il-6-174-c",
                "dataset": "gnomad_r4",
                "cache_file": "external/gnomad/cyt.json",
            }
        ]
    }
    with pytest.raises(ValueError, match="no reviewed normalization"):
        export_atlas_web._external_resources(
            entry,
            artifact_id="cyt-il-6-174-c",
            variant_id="cyt:il-6-174-c",
            entity_type="variant",
            source_root=tmp_path,
            out_dir=tmp_path / "out",
            variant_registry=empty,
        )


# ---------------------------------------------------------------------------
# Commercial-use marking
#
# genomeOS may publish data under a non-commercial licence, but every such field has to be
# declared where a human reviews it, so a future commercial component can find and remove all of
# it with one command. The tests below pin the two halves that make that work: a declaration
# travels with the published resource, and restricted data can never ship undeclared.
# ---------------------------------------------------------------------------

AVI_MODEL_VERSION = "AlphaGenome (Avsec et al. 2026); Atlas AVI, accessed 2026-09-09"
ALPHAGENOME_TERMS = "https://deepmind.google.com/science/alphagenome/terms"
AVI_BREAKDOWN = [{"feature": "ALPHAMISSENSE", "value": 0.1662}]


def _alphagenome_store(root: Path, **record_extra: object) -> Path:
    """A minimal AlphaGenome cache tree; `record_extra` adds fields to the record."""
    store = root / "store"
    cache_dir = store / "external" / "alphagenome"
    cache_dir.mkdir(parents=True)
    record: dict[str, object] = {
        "avi_phred": 11.77,
        "avi_raw_score": 0.2093,
        "avi_tail_quantile": 0.0665,
        "deep_link": (
            "https://deepmind.google.com/science/alphagenome/atlas?q=chr11:5227002:T%3EA&m=variant"
        ),
        "dominant_modality": "ALPHAMISSENSE",
        "model_version": AVI_MODEL_VERSION,
        "prediction_class": "predicted_impact",
    }
    record.update(record_extra)
    (cache_dir / "chr11-5227002-t-a.json").write_text(
        json.dumps(
            {
                "query": {"normalized_variant_id": VARIANT_ID},
                "method": "atlas_lookup",
                "record": record,
                "retrieved_at": "2026-09-09T06:39:18.081934Z",
                "schema_version": 1,
                "source": "alphagenome",
                "source_release": "AlphaGenome Atlas AVI (2026-09)",
            }
        )
    )
    return store


def _alphagenome_entry(commercial_use: object) -> dict[str, object]:
    resource: dict[str, object] = {
        "source": "alphagenome",
        "method": "atlas_lookup",
        "normalized_variant_id": VARIANT_ID,
        "model_version": AVI_MODEL_VERSION,
        "cache_file": "external/alphagenome/chr11-5227002-t-a.json",
    }
    if commercial_use is not _OMIT:
        resource["commercial_use"] = commercial_use
    return {"external_resources": [resource]}


_OMIT = object()


def _run_external(entry: dict[str, object], store: Path, out: Path):
    return export_atlas_web._external_resources(
        entry,
        artifact_id="hbs-test",
        variant_id=VARIANT_ID,
        entity_type="variant",
        source_root=store,
        out_dir=out,
        variant_registry=load_variant_registry(export_atlas_web.VARIANT_REGISTRY_PATH),
    )


def _restricted_breakdown() -> dict[str, object]:
    return {
        "finding": "restricted",
        "restricted_fields": ["top_attributions"],
        "checked_at": "2026-09-10",
        "terms_url": ALPHAGENOME_TERMS,
        "recorded_in": "docs/audits/alphagenome-avi-licensing.md",
    }


def test_export_publishes_marked_non_commercial_data_and_carries_the_marking(
    tmp_path: Path,
) -> None:
    """Non-commercial data may ship, but the published entry has to say so.

    The marking travels with the resource rather than living only in the exporter, so a consumer
    of the published catalog — including a future commercial build of this project — can select
    the restricted rows without reading our source.
    """
    store = _alphagenome_store(tmp_path, top_attributions=AVI_BREAKDOWN)
    resources, _ = _run_external(
        _alphagenome_entry(_restricted_breakdown()), store, tmp_path / "web"
    )
    assert resources[0]["commercial_use"] == {
        "checked_at": "2026-09-10",
        "finding": "restricted",
        "recorded_in": "docs/audits/alphagenome-avi-licensing.md",
        "restricted_fields": ["top_attributions"],
        "terms_url": ALPHAGENOME_TERMS,
    }


def test_export_refuses_a_known_restricted_field_that_was_not_declared(tmp_path: Path) -> None:
    """The tripwire. Restricted data may ship marked; it may never ship unmarked.

    This is what the old blanket refusal of `top_attributions` becomes. Dropping the refusal
    entirely would let the breakdown re-enter the payload silently, which is the failure the
    original gate existed to prevent.
    """
    store = _alphagenome_store(tmp_path, top_attributions=AVI_BREAKDOWN)
    undeclared = {
        "finding": "explicitly_open",
        "restricted_fields": [],
        "checked_at": "2026-09-10",
        "terms_url": ALPHAGENOME_TERMS,
        "recorded_in": "docs/audits/alphagenome-avi-licensing.md",
    }
    with pytest.raises(ValueError, match="undeclared non-commercial field"):
        _run_external(_alphagenome_entry(undeclared), store, tmp_path / "web")


def test_export_refuses_an_external_resource_with_no_commercial_use_declaration(
    tmp_path: Path,
) -> None:
    store = _alphagenome_store(tmp_path)
    with pytest.raises(ValueError, match="commercial_use"):
        _run_external(_alphagenome_entry(_OMIT), store, tmp_path / "web")


def test_export_refuses_a_finding_outside_the_closed_vocabulary(tmp_path: Path) -> None:
    store = _alphagenome_store(tmp_path)
    bogus = {
        "finding": "probably_fine",
        "restricted_fields": [],
        "checked_at": "2026-09-10",
        "terms_url": ALPHAGENOME_TERMS,
        "recorded_in": "docs/audits/alphagenome-avi-licensing.md",
    }
    with pytest.raises(ValueError, match="commercial_use finding must be one of"):
        _run_external(_alphagenome_entry(bogus), store, tmp_path / "web")


def test_export_refuses_a_restricted_field_that_is_not_in_the_record(tmp_path: Path) -> None:
    """A declaration naming a field the payload does not carry is rot, not caution.

    Left unchecked it would inflate the extraction list with fields that do not exist, and hide a
    rename of a field that does.
    """
    store = _alphagenome_store(tmp_path)  # no top_attributions in the record
    with pytest.raises(ValueError, match="names a field absent from the record"):
        _run_external(_alphagenome_entry(_restricted_breakdown()), store, tmp_path / "web")


def test_export_refuses_a_restricted_finding_that_names_no_fields(tmp_path: Path) -> None:
    store = _alphagenome_store(tmp_path, top_attributions=AVI_BREAKDOWN)
    empty = {
        "finding": "restricted",
        "restricted_fields": [],
        "checked_at": "2026-09-10",
        "terms_url": ALPHAGENOME_TERMS,
        "recorded_in": "docs/audits/alphagenome-avi-licensing.md",
    }
    with pytest.raises(ValueError, match="must name at least one restricted field"):
        _run_external(_alphagenome_entry(empty), store, tmp_path / "web")


def test_export_refuses_restricted_fields_on_an_unrestricted_finding(tmp_path: Path) -> None:
    store = _alphagenome_store(tmp_path, top_attributions=AVI_BREAKDOWN)
    contradictory = {
        "finding": "explicitly_open",
        "restricted_fields": ["top_attributions"],
        "checked_at": "2026-09-10",
        "terms_url": ALPHAGENOME_TERMS,
        "recorded_in": "docs/audits/alphagenome-avi-licensing.md",
    }
    with pytest.raises(ValueError, match="only a restricted finding may name fields"):
        _run_external(_alphagenome_entry(contradictory), store, tmp_path / "web")


def test_export_accepts_not_checked_without_a_date_or_terms_url(tmp_path: Path) -> None:
    """`not_checked` stays publishable, and stays honest.

    Refusing it would push a contributor to invent a licence finding to make the export run, which
    is exactly the fabrication the publication-evidence safeguards forbid. The check script lists
    these as unresolved instead, so they are still visible to an extraction.
    """
    store = _alphagenome_store(tmp_path)
    resources, _ = _run_external(
        _alphagenome_entry({"finding": "not_checked", "restricted_fields": []}),
        store,
        tmp_path / "web",
    )
    assert resources[0]["commercial_use"] == {"finding": "not_checked", "restricted_fields": []}


def test_export_refuses_a_checked_finding_with_no_terms_url(tmp_path: Path) -> None:
    store = _alphagenome_store(tmp_path)
    no_url = {
        "finding": "explicitly_open",
        "restricted_fields": [],
        "checked_at": "2026-09-10",
        "recorded_in": "docs/audits/alphagenome-avi-licensing.md",
    }
    with pytest.raises(ValueError, match="checked_at, terms_url and recorded_in"):
        _run_external(_alphagenome_entry(no_url), store, tmp_path / "web")
