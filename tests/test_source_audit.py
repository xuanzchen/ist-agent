from __future__ import annotations

import json
import tempfile
import textwrap
import unittest
from pathlib import Path

from ist_agent.source_audit import SourceAuditError, load_source_audit_config


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]


class SourceAuditConfigTests(unittest.TestCase):
    def test_checked_in_selections_are_portable(self) -> None:
        path = REPOSITORY_ROOT / "config" / "source-audit.toml"
        configuration = load_source_audit_config(path)
        self.assertEqual(configuration.version, 1)
        self.assertEqual(
            configuration.states["raw_asset_id"],
            "states-mouse-brain-20250114/raw-source",
        )
        self.assertEqual(
            configuration.merfish["silver_asset_id"],
            "merfish-mouse-liver/silver-v1-source",
        )
        self.assertNotIn("/scratch/", path.read_text(encoding="utf-8"))

    def test_parent_traversal_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "source-audit.toml"
            path.write_text(
                textwrap.dedent(
                    """
                    audit_version = 1
                    [states]
                    raw_asset_id = "states/raw"
                    reference_asset_id = "states/reference"
                    native_image = "../escape.tif"
                    ome_metadata = "metadata.xml"
                    codebook = "codebook.csv"
                    [merfish]
                    raw_asset_id = "merfish/raw"
                    silver_asset_id = "merfish/silver"
                    source_run = "run"
                    native_dax = "image.dax"
                    native_info = "image.inf"
                    native_xml = "image.xml"
                    native_offset = "image.off"
                    native_power = "image.power"
                    data_organization = "dataorganization.csv"
                    codebook = "codebook.csv"
                    silver_dataset = "dataset.json"
                    silver_fovs = "fovs.parquet"
                    """
                ),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(SourceAuditError, "safe relative path"):
                load_source_audit_config(path)

    def test_source_identity_manifest_is_portable(self) -> None:
        path = REPOSITORY_ROOT / "evidence" / "phase-1" / "source-selection-manifest.json"
        manifest = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(manifest["manifest_version"], 1)
        self.assertEqual(len(manifest["files"]), 12)
        for entry in manifest["files"]:
            self.assertEqual(
                set(entry), {"asset_id", "bytes", "relative_path", "role", "sha256"}
            )
            self.assertFalse(entry["relative_path"].startswith("/"))
        self.assertNotIn("/scratch/", path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
