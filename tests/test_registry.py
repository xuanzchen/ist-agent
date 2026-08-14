from __future__ import annotations

import tempfile
import textwrap
import unittest
from pathlib import Path

from ist_agent.registry import (
    RegistryError,
    load_catalog,
    load_site_registry,
    resolve_asset,
)


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]


def write(path: Path, content: str) -> Path:
    path.write_text(textwrap.dedent(content), encoding="utf-8")
    return path


class DatasetRegistryTests(unittest.TestCase):
    def test_checked_in_catalog_is_portable_and_valid(self) -> None:
        path = REPOSITORY_ROOT / "config" / "datasets.toml"
        catalog = load_catalog(path)
        self.assertEqual(catalog.version, 1)
        self.assertEqual(len(catalog.assets), 7)
        self.assertNotIn("/scratch/", path.read_text(encoding="utf-8"))
        self.assertEqual(
            catalog.get("merfish-mouse-liver/fixture-v1").availability,
            "planned",
        )

    def test_site_binding_resolves_an_existing_directory(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            data = root / "raw"
            data.mkdir()
            catalog_path = write(
                root / "catalog.toml",
                """
                catalog_version = 1
                [[assets]]
                id = "assay/raw"
                binding = "assay_raw"
                layer = "S1"
                role = "source_mirror"
                availability = "available"
                read_only = true
                description = "Test source."
                evidence = "docs/evidence.md"
                derived_from = []
                """,
            )
            registry_path = write(
                root / "site.toml",
                f"""
                registry_version = 1
                [bindings.assay_raw]
                root = "{data}"
                """,
            )
            catalog = load_catalog(catalog_path)
            registry = load_site_registry(registry_path, require_exists=True)
            resolved = resolve_asset(catalog, registry, "assay/raw")
            self.assertEqual(resolved.root, data)
            self.assertTrue(resolved.asset.read_only)

    def test_relative_site_root_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path = write(
                Path(temporary) / "site.toml",
                """
                registry_version = 1
                [bindings.assay_raw]
                root = "relative/data"
                """,
            )
            with self.assertRaisesRegex(RegistryError, "absolute normalized"):
                load_site_registry(path)

    def test_unknown_lineage_parent_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path = write(
                Path(temporary) / "catalog.toml",
                """
                catalog_version = 1
                [[assets]]
                id = "assay/derived"
                binding = "assay_derived"
                layer = "S3"
                role = "silver_reference"
                availability = "available"
                read_only = true
                description = "Test reference."
                evidence = "docs/evidence.md"
                derived_from = ["assay/missing"]
                """,
            )
            with self.assertRaisesRegex(RegistryError, "unknown parent"):
                load_catalog(path)

    def test_lineage_cycle_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path = write(
                Path(temporary) / "catalog.toml",
                """
                catalog_version = 1
                [[assets]]
                id = "assay/a"
                binding = "assay_a"
                layer = "S1"
                role = "source_mirror"
                availability = "available"
                read_only = true
                description = "A."
                evidence = "docs/evidence.md"
                derived_from = ["assay/b"]

                [[assets]]
                id = "assay/b"
                binding = "assay_b"
                layer = "S2"
                role = "expert_reference"
                availability = "available"
                read_only = true
                description = "B."
                evidence = "docs/evidence.md"
                derived_from = ["assay/a"]
                """,
            )
            with self.assertRaisesRegex(RegistryError, "cycle"):
                load_catalog(path)

    def test_planned_asset_cannot_claim_binding(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path = write(
                Path(temporary) / "catalog.toml",
                """
                catalog_version = 1
                [[assets]]
                id = "assay/fixture"
                binding = "assay_fixture"
                layer = "S5"
                role = "tiny_fixture"
                availability = "planned"
                read_only = true
                description = "Fixture."
                evidence = "docs/evidence.md"
                derived_from = []
                """,
            )
            with self.assertRaisesRegex(RegistryError, "must not claim"):
                load_catalog(path)


if __name__ == "__main__":
    unittest.main()
