"""CLI route for reviewed literature populations and aliases (design §6; issue #465).

The promotion path already refused an unmapped label with `UnmappedPopulationError`, but the
registry could only carry a literature alias when a test built it in-process. These tests
exercise the documented commands instead.

`publish_registry` fsyncs the output directory by opening it with `os.open`, which Windows
cannot do, so the two tests that publish are skipped there and CI is the authority for them.
The adapter's own validation and every refusal path run on both platforms.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from genomeos.registry.publication import read_registry
from genomeos.registry.sources import literature

FIXTURES = Path(__file__).parent / "fixtures"
LITERATURE = FIXTURES / "literature" / "promotable"
ROOT = Path(__file__).parents[1]

WINDOWS = sys.platform == "win32"
PUBLISH_REASON = "publish_registry fsyncs the output directory, which Windows cannot open"


def _run(command: list[str]) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT)
    return subprocess.run(command, cwd=ROOT, env=env, capture_output=True, text=True)


def _registry_command(
    out: Path,
    populations: Path | None = None,
    aliases: Path | None = None,
    release_version: str = "0.1.0",
) -> list[str]:
    command = [
        sys.executable,
        str(ROOT / "scripts" / "build_registry.py"),
        "--hgdp",
        str(FIXTURES / "hgdp_populations.tsv"),
        "--release-version",
        release_version,
        "--out",
        str(out),
    ]
    if populations is not None:
        command += ["--literature-populations", str(populations)]
    if aliases is not None:
        command += ["--literature-aliases", str(aliases)]
    return command


def _observations_command(registry: Path, out: Path) -> list[str]:
    return [
        sys.executable,
        str(ROOT / "scripts" / "build_observations.py"),
        "--registry",
        str(registry),
        "--gnomad",
        str(FIXTURES / "gnomad_hgdp_1kg_freqs.tsv"),
        "--map-surveys",
        str(FIXTURES / "map_hbs_curated_synthetic.csv"),
        "--literature-evidence",
        str(LITERATURE / "evidence.tsv"),
        "--literature-field-evidence",
        str(LITERATURE / "field_evidence.tsv"),
        "--out",
        str(out),
    ]


# --- the adapter's own contract, no publication involved -------------------------------------


def test_load_carries_the_population_and_alias():
    populations, aliases = literature.load(
        LITERATURE / "populations.tsv", LITERATURE / "aliases.tsv", "0.1.0"
    )

    assert populations["population_id"].tolist() == ["literature-sami"]
    row = populations.iloc[0]
    assert (row["lat"], row["lon"]) == (68.0, 24.0)
    assert row["uncertainty_radius_km"] == 450.0
    assert row["location_type"] == "ancestral"
    # the build stamps the release; the input's own registry_version cannot override it
    assert row["registry_version"] == "0.1.0"
    assert aliases.to_dict("records") == [
        {"population_id": "literature-sami", "source": "literature", "label": "Sami"}
    ]


def test_load_refuses_a_blank_radius(tmp_path):
    path = tmp_path / "populations.tsv"
    path.write_text(
        "population_id\tlat\tlon\tuncertainty_radius_km\tlocation_type\tprovenance\t"
        "biocultural_notice\n"
        "literature-sami\t68.0\t24.0\t\tancestral\tpmid:29063188\t\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="uncertainty_radius_km"):
        literature.load(path, LITERATURE / "aliases.tsv", "0.1.0")


def test_load_refuses_an_unknown_location_type(tmp_path):
    path = tmp_path / "populations.tsv"
    path.write_text(
        "population_id\tlat\tlon\tuncertainty_radius_km\tlocation_type\tprovenance\t"
        "biocultural_notice\n"
        "literature-sami\t68.0\t24.0\t450.0\tapproximate\tpmid:29063188\t\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="location_type"):
        literature.load(path, LITERATURE / "aliases.tsv", "0.1.0")


def test_load_refuses_a_population_id_outside_the_literature_namespace(tmp_path):
    path = tmp_path / "populations.tsv"
    path.write_text(
        "population_id\tlat\tlon\tuncertainty_radius_km\tlocation_type\tprovenance\t"
        "biocultural_notice\n"
        "sami\t68.0\t24.0\t450.0\tancestral\tpmid:29063188\t\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="literature-"):
        literature.load(path, LITERATURE / "aliases.tsv", "0.1.0")


def test_load_refuses_a_non_literature_alias_source(tmp_path):
    aliases = tmp_path / "aliases.tsv"
    aliases.write_text(
        "population_id\tsource\tlabel\nliterature-sami\thgdp\tSami\n", encoding="utf-8"
    )

    with pytest.raises(ValueError, match="source must be 'literature'"):
        literature.load(LITERATURE / "populations.tsv", aliases, "0.1.0")


def test_load_refuses_an_alias_for_an_unknown_population(tmp_path):
    aliases = tmp_path / "aliases.tsv"
    aliases.write_text(
        "population_id\tsource\tlabel\nliterature-absent\tliterature\tAbsent\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="absent from the populations table"):
        literature.load(LITERATURE / "populations.tsv", aliases, "0.1.0")


def test_load_refuses_a_duplicate_population(tmp_path):
    path = tmp_path / "populations.tsv"
    row = "literature-sami\t68.0\t24.0\t450.0\tancestral\tpmid:29063188\t\n"
    path.write_text(
        "population_id\tlat\tlon\tuncertainty_radius_km\tlocation_type\tprovenance\t"
        "biocultural_notice\n" + row + row,
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="duplicate population_id"):
        literature.load(path, LITERATURE / "aliases.tsv", "0.1.0")


# --- the CLI route ---------------------------------------------------------------------------


@pytest.mark.skipif(WINDOWS, reason=PUBLISH_REASON)
def test_registry_cli_carries_literature_population_and_alias(tmp_path):
    out = tmp_path / "registry"

    completed = _run(
        _registry_command(out, LITERATURE / "populations.tsv", LITERATURE / "aliases.tsv")
    )

    assert completed.returncode == 0, completed.stderr
    populations, aliases = read_registry(out)
    row = populations.loc[populations["population_id"] == "literature-sami"].iloc[0]
    assert (row["lat"], row["lon"], row["uncertainty_radius_km"]) == (68.0, 24.0, 450.0)
    assert row["registry_version"].startswith("0.1.0+sha256.")
    assert (aliases["label"] == "Sami").any()
    assert (aliases.loc[aliases["label"] == "Sami", "source"] == "literature").all()


@pytest.mark.skipif(WINDOWS, reason=PUBLISH_REASON)
def test_registry_cli_to_observations_promotes_the_fixture_row(tmp_path):
    registry = tmp_path / "registry"
    observations = tmp_path / "observations"

    built = _run(
        _registry_command(registry, LITERATURE / "populations.tsv", LITERATURE / "aliases.tsv")
    )
    assert built.returncode == 0, built.stderr

    promoted = _run(_observations_command(registry, observations))

    assert promoted.returncode == 0, promoted.stderr
    assert "1/1 literature records promoted" in promoted.stdout


def test_registry_cli_refuses_literature_options_alone(tmp_path):
    out = tmp_path / "registry"

    completed = _run(_registry_command(out, LITERATURE / "populations.tsv", None))

    assert completed.returncode != 0
    assert "must be supplied together" in completed.stderr
    assert not out.exists()


def test_registry_cli_refuses_a_bad_literature_input(tmp_path):
    aliases = tmp_path / "aliases.tsv"
    aliases.write_text(
        "population_id\tsource\tlabel\nliterature-absent\tliterature\tAbsent\n",
        encoding="utf-8",
    )
    out = tmp_path / "registry"

    completed = _run(_registry_command(out, LITERATURE / "populations.tsv", aliases))

    assert completed.returncode != 0
    assert "absent from the populations table" in completed.stderr
    assert not out.exists()
