from __future__ import annotations

import tempfile
import textwrap
import unittest
from pathlib import Path

from ist_agent.probe_catalog import ProbeCatalogError, load_probe_catalog


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]


class ProbeCatalogTests(unittest.TestCase):
    def test_checked_in_catalog_has_all_nine_gates(self) -> None:
        catalog = load_probe_catalog(
            REPOSITORY_ROOT / "config" / "compatibility-probes.toml"
        )
        self.assertEqual(catalog.version, 1)
        self.assertEqual(len(catalog.probes), 9)
        self.assertEqual(
            {probe.environment for probe in catalog.probes.values()},
            {"formats", "model", "spacetx"},
        )

    def test_incomplete_catalog_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "probes.toml"
            path.write_text(
                textwrap.dedent(
                    """
                    catalog_version = 1
                    [[probes]]
                    id = "native-ome"
                    module = "ist_agent.compat.native_ome"
                    environment = "formats"
                    standards = ["OME"]
                    claim = "Test claim."
                    """
                ),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ProbeCatalogError, "each required probe"):
                load_probe_catalog(path)


if __name__ == "__main__":
    unittest.main()
