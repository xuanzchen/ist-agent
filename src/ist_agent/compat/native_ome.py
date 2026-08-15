"""Native DAX companion and OME projection compatibility probe."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Sequence

from ist_agent.compat.common import ProbeContext, run_probe_cli, sha256_file


_DIMENSIONS = re.compile(r"^frame dimensions\s*=\s*(\d+)\s*x\s*(\d+)\s*$", re.I)
_FRAMES = re.compile(r"^number of frames\s*=\s*(\d+)\s*$", re.I)
_ENDIAN = re.compile(r"^machine endian\s*=\s*(little|big)\s*$", re.I)


def _parse_dax(path: Path, info_path: Path) -> tuple[Any, dict[str, Any]]:
    import numpy as np

    width = height = frames = None
    endian = None
    declared: dict[str, str] = {}
    for line in info_path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if match := _DIMENSIONS.match(stripped):
            width, height = (int(match.group(1)), int(match.group(2)))
        elif match := _FRAMES.match(stripped):
            frames = int(match.group(1))
        elif match := _ENDIAN.match(stripped):
            endian = match.group(1).lower()
        elif "=" in stripped:
            key, value = stripped.split("=", 1)
            declared[key.strip()] = value.strip()
    if None in (width, height, frames) or endian is None:
        raise ValueError("DAX information file lacks dimensions, frame count, or endian")

    dtype = np.dtype("<u2" if endian == "little" else ">u2")
    pixels = np.fromfile(path, dtype=dtype)
    expected_values = frames * height * width
    if pixels.size != expected_values:
        raise ValueError(
            f"DAX byte count encodes {pixels.size} values, expected {expected_values}"
        )
    return pixels.reshape((frames, height, width)), {
        "size_x": width,
        "size_y": height,
        "size_z": frames,
        "endian": endian,
        "declared": declared,
    }


def _ome_projection(metadata: dict[str, Any]) -> str:
    stage_x = metadata["declared"]["Stage X"]
    stage_y = metadata["declared"]["Stage Y"]
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06" Creator="iST Agent compatibility probe">
  <Instrument ID="Instrument:0">
    <Detector ID="Detector:0:0" Model="synthetic-camera" Type="CMOS"/>
  </Instrument>
  <Image ID="Image:0" Name="synthetic-dax">
    <InstrumentRef ID="Instrument:0"/>
    <Pixels ID="Pixels:0" DimensionOrder="XYZCT" Type="uint16" SizeX="{metadata['size_x']}" SizeY="{metadata['size_y']}" SizeZ="{metadata['size_z']}" SizeC="1" SizeT="1" PhysicalSizeX="0.108" PhysicalSizeXUnit="&#181;m" PhysicalSizeY="0.108" PhysicalSizeYUnit="&#181;m" PhysicalSizeZ="1.5" PhysicalSizeZUnit="&#181;m">
      <Channel ID="Channel:0:0" Name="readout" SamplesPerPixel="1"/>
      <MetadataOnly/>
      <Plane TheC="0" TheZ="0" TheT="0" PositionX="{stage_x}" PositionXUnit="&#181;m" PositionY="{stage_y}" PositionYUnit="&#181;m"/>
    </Pixels>
  </Image>
</OME>
"""


def _write_source_fixture(root: Path) -> dict[str, Path]:
    import numpy as np
    import tifffile

    root.mkdir()
    pixels = np.arange(3 * 8 * 10, dtype=np.uint16).reshape((3, 8, 10))
    dax = root / "synthetic.dax"
    pixels.astype("<u2", copy=False).tofile(dax)
    info = root / "synthetic.inf"
    info.write_text(
        "frame dimensions = 10 x 8\n"
        "number of frames = 3\n"
        "machine endian = little\n"
        "Stage X = 120.25\n"
        "Stage Y = -34.5\n",
        encoding="utf-8",
    )
    xml = root / "synthetic.xml"
    xml.write_text(
        "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n"
        "<acquisition><camera model=\"synthetic-camera\"/>"
        "<illumination wavelength_nm=\"647\"/></acquisition>\n",
        encoding="utf-8",
    )
    offset = root / "synthetic.off"
    offset.write_text("0\n", encoding="utf-8")
    power = root / "synthetic.power"
    power.write_text("1.0\n", encoding="utf-8")

    ome_tiff = root / "synthetic.ome.tiff"
    tifffile.imwrite(
        ome_tiff,
        pixels,
        ome=True,
        photometric="minisblack",
        metadata={
            "axes": "ZYX",
            "PhysicalSizeX": 0.108,
            "PhysicalSizeXUnit": "µm",
            "PhysicalSizeY": 0.108,
            "PhysicalSizeYUnit": "µm",
            "PhysicalSizeZ": 1.5,
            "PhysicalSizeZUnit": "µm",
        },
    )
    return {
        "dax": dax,
        "info": info,
        "xml": xml,
        "offset": offset,
        "power": power,
        "ome_tiff": ome_tiff,
    }


def execute(context: ProbeContext) -> dict[str, Any]:
    import numpy as np
    import tifffile
    from ome_types import from_xml

    sources = _write_source_fixture(context.work_dir / "source")
    checksums_before = {name: sha256_file(path) for name, path in sources.items()}
    pixels, metadata = _parse_dax(sources["dax"], sources["info"])

    context.check(
        "dax-shape",
        pixels.shape == (3, 8, 10),
        observed=list(pixels.shape),
        expected=[3, 8, 10],
    )
    context.check(
        "dax-values",
        np.array_equal(pixels.ravel(), np.arange(240, dtype=np.uint16)),
        observed=[int(pixels.min()), int(pixels.max()), int(pixels.sum())],
        expected=[0, 239, 28680],
    )
    context.check(
        "required-dax-companions",
        all(sources[name].is_file() for name in ("info", "xml", "offset", "power")),
        observed=sorted(path.suffix for path in sources.values()),
        expected=[".dax", ".inf", ".off", ".power", ".tiff", ".xml"],
    )

    projection_path = context.work_dir / "projection.ome.xml"
    projection_path.write_text(_ome_projection(metadata), encoding="utf-8")
    projection = from_xml(projection_path, validate=True)
    projected_pixels = projection.images[0].pixels
    context.check(
        "ome-projection-validation",
        (projected_pixels.size_x, projected_pixels.size_y, projected_pixels.size_z)
        == (10, 8, 3),
        observed=[
            projected_pixels.size_x,
            projected_pixels.size_y,
            projected_pixels.size_z,
        ],
        expected=[10, 8, 3],
    )

    with tifffile.TiffFile(sources["ome_tiff"]) as handle:
        ome_tiff_pixels = handle.asarray()
        ome_tiff_xml = handle.ome_metadata
    if ome_tiff_xml is None:
        raise ValueError("Synthetic OME-TIFF has no embedded OME-XML")
    parsed_tiff_xml = from_xml(ome_tiff_xml, validate=True)
    context.check(
        "ome-tiff-round-trip",
        np.array_equal(ome_tiff_pixels, pixels)
        and parsed_tiff_xml.images[0].pixels.size_z == 3,
        observed={
            "shape": list(ome_tiff_pixels.shape),
            "size_z": parsed_tiff_xml.images[0].pixels.size_z,
        },
        expected={"shape": [3, 8, 10], "size_z": 3},
    )

    checksums_after = {name: sha256_file(path) for name, path in sources.items()}
    context.check(
        "source-immutability",
        checksums_before == checksums_after,
        observed=checksums_after,
        expected=checksums_before,
    )

    field_receipt = {
        "receipt_version": 1,
        "source_format": "DAX with INF, XML, OFF, and POWER companions",
        "projection": "OME-XML 2016-06 MetadataOnly",
        "fields": [
            {"ome_field": "Pixels.SizeX", "value": 10, "source": "synthetic.inf:frame dimensions", "state": "declared"},
            {"ome_field": "Pixels.SizeY", "value": 8, "source": "synthetic.inf:frame dimensions", "state": "declared"},
            {"ome_field": "Pixels.SizeZ", "value": 3, "source": "synthetic.inf:number of frames", "state": "declared"},
            {"ome_field": "Plane.PositionX", "value": 120.25, "unit": "micrometer", "source": "synthetic.inf:Stage X", "state": "declared"},
            {"ome_field": "Plane.PositionY", "value": -34.5, "unit": "micrometer", "source": "synthetic.inf:Stage Y", "state": "declared"},
            {"ome_field": "Instrument.Detector.Model", "value": "synthetic-camera", "source": "synthetic.xml:camera/@model", "state": "declared"},
        ],
        "missing_fields": [
            {"field": "Instrument.Manufacturer", "action": "Request acquisition metadata; do not infer from the camera model."},
            {"field": "Objective.NominalMagnification", "action": "Request microscope configuration or laboratory record."},
        ],
    }
    field_receipt_path = context.work_dir / "projection-field-provenance.json"
    field_receipt_path.write_text(
        json.dumps(field_receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )

    for path in sources.values():
        context.record_artifact(path, media_type="application/octet-stream")
    context.record_artifact(projection_path, media_type="application/xml")
    context.record_artifact(field_receipt_path, media_type="application/json")
    return {
        "ome_xml_schema": "2016-06",
        "source_checksums_preserved": True,
        "field_states": ["declared", "unresolved"],
        "missing_field_count": len(field_receipt["missing_fields"]),
    }


def main(argv: Sequence[str] | None = None) -> int:
    return run_probe_cli(
        "native-ome",
        execute,
        distributions=("numpy", "ome-types", "tifffile"),
        argv=argv,
    )


if __name__ == "__main__":
    raise SystemExit(main())
