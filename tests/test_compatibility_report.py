from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from ist_agent.compat.report import CompatibilityReportError, aggregate, markdown


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
CATALOG = REPOSITORY_ROOT / "config" / "compatibility-probes.toml"


def receipt(path: Path, probe_id: str, status: str = "passed") -> Path:
    path.write_text(
        json.dumps(
            {
                "receipt_version": 1,
                "probe_id": probe_id,
                "status": status,
                "duration_seconds": 0.1,
                "runtime": {"packages": {"example": "1.0"}},
                "assertions": [{"name": "example", "passed": status == "passed"}],
                "artifacts": [],
                "details": {},
            }
        ),
        encoding="utf-8",
    )
    return path


class CompatibilityReportTests(unittest.TestCase):
    def test_missing_receipts_remain_explicit(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            one = receipt(Path(temporary) / "native.json", "native-ome")
            report = aggregate(CATALOG, [one])
            self.assertEqual(report["summary"], {"passed": 1, "failed": 0, "not_run": 8})
            self.assertEqual(report["overall_status"], "incomplete")
            self.assertIn("not_run", markdown(report))

    def test_duplicate_receipt_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            first = receipt(Path(temporary) / "first.json", "native-ome")
            second = receipt(Path(temporary) / "second.json", "native-ome")
            with self.assertRaisesRegex(CompatibilityReportError, "Duplicate receipt"):
                aggregate(CATALOG, [first, second])


if __name__ == "__main__":
    unittest.main()
