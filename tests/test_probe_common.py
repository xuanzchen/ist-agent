from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from ist_agent.compat.common import ProbeContext, run_probe_cli


class ProbeHarnessTests(unittest.TestCase):
    def test_passed_probe_records_relative_artifact_and_digest(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            work_dir = Path(temporary) / "run"

            def execute(context: ProbeContext) -> dict[str, str]:
                artifact = context.work_dir / "value.txt"
                artifact.write_text("evidence\n", encoding="utf-8")
                context.record_artifact(artifact, media_type="text/plain")
                context.check("value", True, observed=4, expected=4)
                return {"consumer": "test"}

            with contextlib.redirect_stdout(io.StringIO()):
                status = run_probe_cli(
                    "test-probe", execute, distributions=(), argv=["--work-dir", str(work_dir)]
                )
            receipt = json.loads((work_dir / "receipt.json").read_text(encoding="utf-8"))
            self.assertEqual(status, 0)
            self.assertEqual(receipt["status"], "passed")
            self.assertEqual(receipt["artifacts"][0]["path"], "value.txt")
            self.assertEqual(len(receipt["artifacts"][0]["sha256"]), 64)

    def test_exception_is_persisted_as_failure(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            work_dir = Path(temporary) / "run"

            def execute(context: ProbeContext) -> None:
                raise RuntimeError("controlled failure")

            with contextlib.redirect_stdout(io.StringIO()):
                status = run_probe_cli(
                    "test-probe", execute, distributions=(), argv=["--work-dir", str(work_dir)]
                )
            receipt = json.loads((work_dir / "receipt.json").read_text(encoding="utf-8"))
            self.assertEqual(status, 1)
            self.assertEqual(receipt["status"], "failed")
            self.assertEqual(receipt["error"]["type"], "RuntimeError")

    def test_existing_work_directory_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            with self.assertRaisesRegex(ValueError, "new immutable work directory"):
                run_probe_cli(
                    "test-probe",
                    lambda context: None,
                    distributions=(),
                    argv=["--work-dir", temporary],
                )


if __name__ == "__main__":
    unittest.main()
