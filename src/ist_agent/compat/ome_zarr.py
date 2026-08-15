"""OME-NGFF 0.5 multiscale image and label compatibility probe."""

from __future__ import annotations

import logging
from typing import Any, Sequence

from ist_agent.compat.common import (
    ProbeContext,
    run_probe_cli,
    write_directory_manifest,
)


def _multiscales(axes: list[dict[str, str]], scales: list[list[float]]) -> list[dict[str, Any]]:
    return [
        {
            "name": "synthetic-image",
            "axes": axes,
            "datasets": [
                {
                    "path": str(index),
                    "coordinateTransformations": [
                        {"type": "scale", "scale": scale},
                    ],
                }
                for index, scale in enumerate(scales)
            ],
        }
    ]


def execute(context: ProbeContext) -> dict[str, Any]:
    import numpy as np
    import tensorstore as ts
    import zarr
    from ome_zarr.io import parse_url
    from ome_zarr.reader import Reader

    store_path = context.work_dir / "synthetic.ome.zarr"
    image = np.arange(256, dtype=np.uint16).reshape((1, 16, 16))
    image_low = image[:, ::2, ::2]
    labels = np.zeros((16, 16), dtype=np.uint16)
    labels[2:8, 2:7] = 1
    labels[8:14, 9:15] = 2
    labels_low = labels[::2, ::2]

    root = zarr.open_group(store_path, mode="w", zarr_format=3)
    root.create_array(
        "0",
        data=image,
        chunks=(1, 8, 8),
        dimension_names=("c", "y", "x"),
    )
    root.create_array(
        "1",
        data=image_low,
        chunks=(1, 8, 8),
        dimension_names=("c", "y", "x"),
    )
    image_axes = [
        {"name": "c", "type": "channel"},
        {"name": "y", "type": "space", "unit": "micrometer"},
        {"name": "x", "type": "space", "unit": "micrometer"},
    ]
    root.attrs["ome"] = {
        "version": "0.5",
        "multiscales": _multiscales(
            image_axes,
            [[1.0, 0.25, 0.25], [1.0, 0.5, 0.5]],
        ),
    }

    labels_group = root.create_group("labels")
    labels_group.attrs["ome"] = {"version": "0.5", "labels": ["cells"]}
    cells = labels_group.create_group("cells")
    cells.create_array(
        "0", data=labels, chunks=(8, 8), dimension_names=("y", "x")
    )
    cells.create_array(
        "1", data=labels_low, chunks=(8, 8), dimension_names=("y", "x")
    )
    label_axes = [
        {"name": "y", "type": "space", "unit": "micrometer"},
        {"name": "x", "type": "space", "unit": "micrometer"},
    ]
    cells.attrs["ome"] = {
        "version": "0.5",
        "multiscales": _multiscales(
            label_axes,
            [[0.25, 0.25], [0.5, 0.5]],
        ),
        "image-label": {
            "version": "0.5",
            "colors": [
                {"label-value": 1, "rgba": [255, 0, 0, 255]},
                {"label-value": 2, "rgba": [0, 255, 0, 255]},
            ],
            "source": {"image": "../../"},
        },
    }

    direct = zarr.open_group(store_path, mode="r")
    direct_ome = direct.attrs["ome"]
    context.check(
        "ngff-version-and-zarr-format",
        direct_ome["version"] == "0.5"
        and direct.metadata.zarr_format == 3
        and direct["0"].metadata.dimension_names == ("c", "y", "x"),
        observed={
            "ngff": direct_ome["version"],
            "zarr": direct.metadata.zarr_format,
            "dimensions": list(direct["0"].metadata.dimension_names),
        },
        expected={"ngff": "0.5", "zarr": 3, "dimensions": ["c", "y", "x"]},
    )
    context.check(
        "zarr-direct-array-integrity",
        np.array_equal(direct["0"][:], image)
        and np.array_equal(direct["1"][:], image_low)
        and np.array_equal(direct["labels/cells/0"][:], labels),
        observed={
            "image_sum": int(direct["0"][:].sum()),
            "low_sum": int(direct["1"][:].sum()),
            "label_values": np.unique(direct["labels/cells/0"][:]).tolist(),
        },
        expected={
            "image_sum": int(image.sum()),
            "low_sum": int(image_low.sum()),
            "label_values": [0, 1, 2],
        },
    )
    context.check(
        "transform-and-label-metadata",
        direct_ome["multiscales"][0]["datasets"][1]["coordinateTransformations"]
        == [{"type": "scale", "scale": [1.0, 0.5, 0.5]}]
        and direct["labels"].attrs["ome"]["labels"] == ["cells"]
        and direct["labels/cells"].attrs["ome"]["image-label"]["source"]["image"]
        == "../../",
        observed={
            "level_1": direct_ome["multiscales"][0]["datasets"][1],
            "labels": direct["labels"].attrs["ome"]["labels"],
            "source": direct["labels/cells"].attrs["ome"]["image-label"]["source"],
        },
        expected={
            "level_1_scale": [1.0, 0.5, 0.5],
            "labels": ["cells"],
            "source": {"image": "../../"},
        },
    )

    location = parse_url(str(store_path), mode="r")
    if location is None:
        raise ValueError("ome-zarr could not parse the generated store URL")
    reader_warnings: list[str] = []

    class WarningCollector(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            if record.levelno >= logging.WARNING:
                reader_warnings.append(record.getMessage())

    reader_logger = logging.getLogger("ome_zarr.reader")
    warning_collector = WarningCollector()
    reader_logger.addHandler(warning_collector)
    try:
        nodes = list(Reader(location)())
        readable_arrays = []
        for node in nodes:
            for array in node.data or []:
                readable_arrays.append(np.asarray(array.compute()))
    finally:
        reader_logger.removeHandler(warning_collector)
    context.check(
        "ome-zarr-consumer",
        any(np.array_equal(array, image) for array in readable_arrays)
        and any(np.array_equal(array, labels) for array in readable_arrays),
        observed=[list(array.shape) for array in readable_arrays],
        expected=[[1, 16, 16], [1, 8, 8], [16, 16], [8, 8]],
    )
    unexpected_warnings = [
        warning
        for warning in reader_warnings
        if not warning.startswith("no parent found for")
    ]
    label_parent_warning_count = sum(
        warning.startswith("no parent found for") for warning in reader_warnings
    )
    context.check(
        "ome-zarr-consumer-warning-classification",
        not unexpected_warnings,
        observed={
            "known_label_parent_warning_count": label_parent_warning_count,
            "unexpected_warnings": unexpected_warnings,
        },
        expected={"unexpected_warnings": []},
    )

    tensorstore_array = ts.open(
        {
            "driver": "zarr3",
            "kvstore": {"driver": "file", "path": str(store_path / "0")},
        },
        open=True,
    ).result()
    tensorstore_pixels = np.asarray(tensorstore_array.read().result())
    context.check(
        "tensorstore-independent-consumer",
        np.array_equal(tensorstore_pixels, image),
        observed={"shape": list(tensorstore_pixels.shape), "sum": int(tensorstore_pixels.sum())},
        expected={"shape": [1, 16, 16], "sum": int(image.sum())},
    )

    manifest_path = context.work_dir / "ome-zarr-manifest.json"
    write_directory_manifest(store_path, manifest_path)
    context.record_artifact(manifest_path, media_type="application/json")
    return {
        "ome_ngff_version": "0.5",
        "zarr_format": 3,
        "levels": 2,
        "consumers": ["zarr", "ome-zarr", "tensorstore"],
        "known_consumer_warnings": (
            ["ome-zarr-label-parent-unresolved"]
            if label_parent_warning_count
            else []
        ),
        "label_dtype": str(labels.dtype),
    }


def main(argv: Sequence[str] | None = None) -> int:
    return run_probe_cli(
        "ome-zarr",
        execute,
        distributions=("numpy", "ome-zarr", "tensorstore", "zarr"),
        argv=argv,
    )


if __name__ == "__main__":
    raise SystemExit(main())
