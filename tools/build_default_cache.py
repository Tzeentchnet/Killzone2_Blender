"""Rebuild the asset cache that is bundled with the extension.

The cache lets the add-on list every entity and map of the supported retail
archive without a scan. It holds names, object IDs and positions only, and is
matched to a data source by the archive's fingerprint. Rebuild it whenever the
CORE framing, the entity decoder or a cache version changes::

    python tools/build_default_cache.py <data_ps3.psarc or ISO>
"""

from __future__ import annotations

import argparse
import os
import sqlite3
import sys
import tempfile
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from io_scene_killzone2.kz2_assets.asset_catalog import (  # noqa: E402
    EntityAssetCatalog,
    scan_entity_asset_catalog,
)
from io_scene_killzone2.kz2_assets.resource_index import (  # noqa: E402
    RESOURCE_INDEX_VERSION,
)

DEFAULT_CACHE = ROOT / "io_scene_killzone2" / "default_cache"


def build_default_cache(source: Path, output_dir: Path) -> EntityAssetCatalog:
    """Scan ``source`` and write a cache without machine-specific fields."""

    output_dir.mkdir(parents=True, exist_ok=True)
    index_path = output_dir / f"resource-index-v{RESOURCE_INDEX_VERSION}.sqlite3"
    catalog_path = output_dir / "asset-catalog.json"
    with tempfile.TemporaryDirectory(dir=output_dir) as temporary:
        scanned_index = Path(temporary) / index_path.name
        catalog = scan_entity_asset_catalog(
            source,
            resource_index_path=scanned_index,
        )
        if catalog.issues:
            raise RuntimeError(
                f"{len(catalog.issues)} resources could not be indexed, "
                f"first: {catalog.issues[0].path}: {catalog.issues[0].message}"
            )
        _anonymize_index(scanned_index)
        catalog = replace(
            catalog,
            source_path="",
            source_size=0,
            source_mtime_ns=0,
            resource_index_path="",
        )
        scanned_catalog = Path(temporary) / catalog_path.name
        scanned_catalog.write_text(catalog.to_json(), encoding="utf-8")
        os.replace(scanned_index, index_path)
        os.replace(scanned_catalog, catalog_path)
    return catalog


def _anonymize_index(path: Path) -> None:
    connection = sqlite3.connect(path)
    try:
        with connection:
            connection.executemany(
                "UPDATE metadata SET value = ? WHERE key = ?",
                (
                    ("", "source_path"),
                    ("0", "source_size"),
                    ("0", "source_mtime_ns"),
                ),
            )
        connection.execute("VACUUM")
    finally:
        connection.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("source", type=Path, help="data_ps3.psarc or decrypted ISO")
    parser.add_argument("--output", type=Path, default=DEFAULT_CACHE)
    arguments = parser.parse_args()
    catalog = build_default_cache(arguments.source, arguments.output)
    print(f"{len(catalog.entities)} entities, {len(catalog.levels)} levels")


if __name__ == "__main__":
    main()
