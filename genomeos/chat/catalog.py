"""Read adapter for the published web catalog; Atlas design §§5, 11, 13, 16.

The model receives metadata through this bounded read interface, never file access.
Publication admission is the existing reviewed allowlist, matched to exact immutable
identities. No burden or general-purpose surface endpoint is exposed by this app.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from genomeos.publication.web_format import require_known

#: What the model may read about each map: its id, label and search aliases, and nothing else
#: (design §7.1, §10 item 1). The whole list is bounded so a growing catalog cannot grow the bill.
PROMPT_FIELDS = ("id", "label", "aliases")
MAX_PROMPT_BYTES = 8 * 1024


class PublishedCatalog:
    def __init__(self, catalog: dict[str, Any], allowlist: dict[str, Any]) -> None:
        # The catalog's version lives in one place, as format_version (docs/web-data-format.md,
        # #467); the pre-#467 schema_version this adapter first read is gone. A newer MINOR may
        # name keys this reader cannot know, so the assistant refuses to start rather than
        # describe maps from a catalog shape it only half understands.
        require_known(catalog)
        if allowlist["schema_version"] != 1:
            raise ValueError("Unsupported publication catalog")
        if any(catalog[key] != allowlist[key] for key in ("hf_dataset", "hf_revision")):
            raise ValueError("Publication revision mismatch")
        allowed = {item["id"]: item for item in allowlist["artifacts"]}
        self.entries: dict[str, dict[str, Any]] = {}
        for entry in catalog["artifacts"]:
            identity = allowed.get(entry["id"])
            if identity is None or identity["variant_id"] != entry["variant_id"]:
                raise ValueError("Unadmitted artifact")
            variant_key = entry["variant_id"].replace(":", "__")
            expected = f"{variant_key}__{entry['model_version']}__{entry['data_version']}"
            if identity["artifact_dir"] != expected or entry["id"] in self.entries:
                raise ValueError("Ambiguous artifact identity")
            if entry["measurement"] not in {"allele_frequency", "phenotype_frequency", "carrier_frequency"}:
                raise ValueError("Unsupported measurement")
            self.entries[entry["id"]] = entry
        if not self.entries or len(self.entries) > 100:
            raise ValueError("Publication catalog must contain 1–100 maps")
        encoded = json.dumps(catalog, sort_keys=True, separators=(",", ":")).encode()
        self.revision = hashlib.sha256(encoded).hexdigest()
        sent = len(json.dumps(self.prompt_metadata(), ensure_ascii=False, separators=(",", ":")).encode())
        if sent > MAX_PROMPT_BYTES:
            raise ValueError(
                f"The catalog sent to the model is {sent} bytes, over the 8 KB bound (design §7.1)"
            )

    @classmethod
    def load(cls, catalog_path: Path, allowlist_path: Path) -> PublishedCatalog:
        return cls(json.loads(catalog_path.read_text()), json.loads(allowlist_path.read_text()))

    def entry(self, identifier: str, version: str | None = None) -> dict[str, Any]:
        entry = self.entries.get(identifier)
        if entry is None or (version is not None and version != self.version(entry)):
            raise ValueError("Artifact ID or version is not published")
        return entry

    @staticmethod
    def version(entry: dict[str, Any]) -> str:
        return f"{entry['model_version']}/{entry['data_version']}"

    def prompt_metadata(self) -> list[dict[str, Any]]:
        """Exactly what the model is sent: no versions, hashes, assumptions or source terms."""
        return [
            {"id": entry["id"], "label": entry["label"], "aliases": entry["discovery"]["aliases"]}
            for entry in self.entries.values()
        ]

    def metadata(self) -> list[dict[str, Any]]:
        fields = (
            "id",
            "label",
            "variant_id",
            "entity_type",
            "measurement",
            "model_version",
            "data_version",
            "registry_version",
            "hf_dataset",
            "hf_revision",
            "surface_sha256",
            "observations_sha256",
            "observations_available",
            "assumptions",
            "discovery",
        )
        return [{key: entry[key] for key in fields} for entry in self.entries.values()]
