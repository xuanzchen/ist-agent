from __future__ import annotations

import json
from importlib.util import find_spec
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from ist_agent.states_pilot import (
    PilotError, audit_method, expected_volumes, fingerprint, load_pilot,
    read_ome, relative_file, require_development, reserve_output, resolve_volumes, write_json,
)


ROOT = Path(__file__).resolve().parents[1]


class StatesPilotTests(unittest.TestCase):
    def test_checked_in_plan(self):
        plan = load_pilot(ROOT / "config/states-pilot.toml")
        self.assertEqual(plan["development_fovs"], [1, 225])
        self.assertEqual(len(plan["methods"]), 3)
        self.assertEqual(plan["baseline_status"], "method_selection_pending")

    def test_round_channel_semantics(self):
        rows = expected_volumes(1)
        self.assertEqual(len(rows), 43)
        self.assertEqual(sum(r["role"] == "sequencing" for r in rows), 32)
        self.assertEqual(sum(r["role"] == "dapi" for r in rows), 11)
        self.assertEqual(sum(r["historical_deconvolution_input"] for r in rows), 34)
        self.assertFalse(any(r["round"] == 11 and r["channel"] == 3 for r in rows))
        dapi2 = next(r for r in rows if r["round"] == 2 and r["channel"] == 0)
        self.assertEqual(dapi2["directory"], "round2dapi")
        self.assertFalse(dapi2["historical_deconvolution_input"])

    def test_invalid_fovs(self):
        for fov in (True, 0, 253, 1.0, "1"):
            with self.subTest(fov=fov), self.assertRaises(PilotError):
                expected_volumes(fov)

    def test_reserved_and_unlisted_access_refused(self):
        plan = load_pilot(ROOT / "config/states-pilot.toml")
        require_development(plan, 1)
        for fov in (True, 126, 127, 2):
            with self.subTest(fov=fov), self.assertRaises(PilotError):
                require_development(plan, fov)

    def test_overlapping_split_refused(self):
        self.check_bad_plan('reserved_fovs = [126, 127]', 'reserved_fovs = [1, 127]')

    def test_historically_processed_reservation_refused(self):
        self.check_bad_plan('reserved_fovs = [126, 127]', 'reserved_fovs = [214, 127]')

    def test_global_geometry_claim_refused(self):
        self.check_bad_plan('coordinate_policy = "fov_local_only"', 'coordinate_policy = "global"')

    def test_unknown_fields_refused(self):
        self.check_bad_plan('pilot_version = 1', 'pilot_version = 1\nunknown = true')

    def test_baseline_claim_refused(self):
        self.check_bad_plan('baseline_status = "method_selection_pending"', 'baseline_status = "accepted"')

    def check_bad_plan(self, old, new):
        text = (ROOT / "config/states-pilot.toml").read_text()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "plan.toml"
            path.write_text(text.replace(old, new))
            with self.assertRaises(PilotError):
                load_pilot(path)

    def test_missing_and_duplicate_sources_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaises(PilotError):
                resolve_volumes(root, 1)
            for row in expected_volumes(1):
                parent = root / row["directory"]
                parent.mkdir(parents=True, exist_ok=True)
                (parent / row["pattern"].replace("*", "native")).touch()
            self.assertEqual(len(resolve_volumes(root, 1)), 43)
            (root / "round1/Position1/duplicate_Position1_ch00.tif").touch()
            with self.assertRaises(PilotError):
                resolve_volumes(root, 1)

    def test_source_symlink_escape_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "raw"
            root.mkdir()
            outside = Path(tmp) / "outside"
            outside.touch()
            (root / "escape").symlink_to(outside)
            with self.assertRaises(PilotError):
                relative_file(root, "escape")
            with self.assertRaises(PilotError):
                relative_file(root, "../outside")

    def test_output_overlap_and_reuse_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            raw = base / "raw"
            raw.mkdir()
            for output in (raw / "output", raw, base):
                with self.subTest(output=output), self.assertRaises(PilotError):
                    reserve_output(output, [raw])
            link = base / "raw-alias"
            link.symlink_to(raw, target_is_directory=True)
            with self.assertRaises(PilotError):
                reserve_output(link / "output", [raw])
            run = reserve_output(base / "run", [raw])
            with self.assertRaises(FileExistsError):
                reserve_output(run, [raw])

    def test_record_not_overwritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "record.json"
            write_json(path, {"state": "failed"})
            with self.assertRaises(FileExistsError):
                write_json(path, {"state": "passed"})
            self.assertEqual(json.loads(path.read_text()), {"state": "failed"})

    def test_source_mutation_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "input"
            path.write_bytes(b"old")
            def mutate(_):
                path.write_bytes(b"changed")
                return "0" * 64
            with patch("ist_agent.states_pilot.digest", side_effect=mutate):
                with self.assertRaises(PilotError):
                    fingerprint(path)

    def test_checkout_drift_refused(self):
        method = load_pilot(ROOT / "config/states-pilot.toml")["methods"][0]
        with patch("ist_agent.states_pilot.git", return_value="0" * 40):
            with self.assertRaises(PilotError):
                audit_method(method, Path("unused"))
        with patch("ist_agent.states_pilot.git", side_effect=[method["commit"], " M modified.m"]):
            with self.assertRaises(PilotError):
                audit_method(method, Path("unused"))


@unittest.skipUnless(find_spec("ome_types") and find_spec("lxml"), "Requires the scheduler-backed reader environment")
class StatesOmeStreamingTests(unittest.TestCase):
    def image_xml(self, image_id=0, name="Position001", channels=4, scale="0.09463529794855095"):
        channel_xml = "".join(f'<Channel ID="Channel:{image_id}:{c}" SamplesPerPixel="1"/>' for c in range(channels))
        return (f'<Image ID="Image:{image_id}" Name="{name}">'
                f'<Pixels ID="Pixels:{image_id}" DimensionOrder="XYZCT" Type="uint8" '
                f'SizeX="3072" SizeY="3072" SizeZ="42" SizeC="{channels}" SizeT="1" '
                f'PhysicalSizeX="{scale}" PhysicalSizeY="{scale}" PhysicalSizeZ="0.37289">'
                f'{channel_xml}<MetadataOnly/></Pixels></Image>')

    def read_fixture(self, content, round_id=1):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "metadata.xml"
            path.write_text('<OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06">' + content + '</OME>')
            return read_ome(path, 1, round_id)

    def test_matches_padded_name_not_position11(self):
        result = self.read_fixture(self.image_xml() + self.image_xml(1, "Position011"))
        self.assertEqual(result["ome_image_id"], "Image:0")
        self.assertEqual(result["physical_sizes"]["z"]["value"], 0.37289)
        self.assertEqual(len(result["schema_sha256"]), 64)

    def test_validates_unselected_images_too(self):
        from lxml.etree import XMLSyntaxError
        invalid = '<Image ID="Image:1" Name="Position002"><Pixels/></Image>'
        with self.assertRaises(XMLSyntaxError):
            self.read_fixture(self.image_xml() + invalid)

    def test_validates_document_wide_reference_integrity(self):
        from lxml.etree import XMLSyntaxError
        invalid = self.image_xml(1, "Position002").replace(
            "<Pixels ", '<InstrumentRef ID="Instrument:999"/><Pixels ', 1)
        with self.assertRaises(XMLSyntaxError):
            self.read_fixture(self.image_xml() + invalid)

    def test_rejects_ambiguous_fov_names(self):
        with self.assertRaisesRegex(PilotError, "found 2"):
            self.read_fixture(self.image_xml() + self.image_xml(1))

    def test_rejects_missing_fov(self):
        with self.assertRaisesRegex(PilotError, "found 0"):
            self.read_fixture(self.image_xml(name="Position002"))

    def test_round11_has_three_acquired_channels_including_dapi(self):
        result = self.read_fixture(self.image_xml(channels=3), round_id=11)
        self.assertEqual(result["round"], 11)
        with self.assertRaisesRegex(PilotError, "channel/time"):
            self.read_fixture(self.image_xml(channels=4), round_id=11)

    def test_rejects_invalid_scale(self):
        from lxml.etree import XMLSyntaxError
        with self.assertRaises((XMLSyntaxError, PilotError)):
            self.read_fixture(self.image_xml(scale="-1"))


if __name__ == "__main__":
    unittest.main()
