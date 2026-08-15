"""SpatialData multi-element write, reload, and independent-inspection probe."""

from __future__ import annotations

import logging
from typing import Any, Sequence

from ist_agent.compat.common import (
    ProbeContext,
    run_probe_cli,
    write_directory_manifest,
)


def execute(context: ProbeContext) -> dict[str, Any]:
    import anndata as ad
    import geopandas as gpd
    import numpy as np
    import pandas as pd
    import pyarrow.parquet as parquet
    import zarr
    from shapely.geometry import Polygon
    from spatialdata import SpatialData
    from spatialdata.models import (
        Image2DModel,
        Labels2DModel,
        PointsModel,
        ShapesModel,
        TableModel,
    )
    from spatialdata.transformations import Scale, get_transformation

    pixel_to_global = Scale([0.25, 0.25], axes=("x", "y"))
    image_values = np.arange(2 * 16 * 16, dtype=np.uint16).reshape((2, 16, 16))
    label_values = np.zeros((16, 16), dtype=np.uint16)
    label_values[2:8, 2:7] = 1
    label_values[8:14, 9:15] = 2
    image = Image2DModel.parse(
        image_values,
        dims=("c", "y", "x"),
        transformations={"global": pixel_to_global},
        c_coords=["nuclei", "boundary"],
    )
    labels = Labels2DModel.parse(
        label_values,
        dims=("y", "x"),
        transformations={"global": pixel_to_global},
    )

    point_frame = pd.DataFrame(
        {
            "x": [1.0, 1.5, 2.75, 3.0],
            "y": [1.0, 1.25, 2.5, 3.0],
            "gene": ["GeneA", "GeneB", "GeneA", "Blank-1"],
            "cell_id": [1, 1, 2, 2],
        }
    )
    points = PointsModel.parse(
        point_frame,
        coordinates={"x": "x", "y": "y"},
        feature_key="gene",
        instance_key="cell_id",
    )

    shape_frame = gpd.GeoDataFrame(
        {"cell_id": [1, 2]},
        geometry=[
            Polygon([(0.5, 0.5), (1.75, 0.5), (1.75, 2.0), (0.5, 2.0)]),
            Polygon([(2.25, 2.0), (3.75, 2.0), (3.75, 3.5), (2.25, 3.5)]),
        ],
        index=pd.Index([1, 2], name="instance_id"),
    )
    shapes = ShapesModel.parse(shape_frame)

    table = ad.AnnData(
        X=np.asarray([[1, 1], [1, 0]], dtype=np.int32),
        obs=pd.DataFrame(
            {
                "region": pd.Categorical(["cell_boundaries", "cell_boundaries"]),
                "instance_id": [1, 2],
            },
            index=pd.Index(["cell-1", "cell-2"], name="cell_id"),
        ),
        var=pd.DataFrame(index=pd.Index(["GeneA", "GeneB"], name="feature_id")),
    )
    table.uns["ist_count_profile"] = {
        "matrix_role": "raw_counts",
        "normalization_state": "none",
    }
    parsed_table = TableModel.parse(
        table,
        region="cell_boundaries",
        region_key="region",
        instance_key="instance_id",
    )

    snapshot = SpatialData(
        images={"raw_image": image},
        labels={"cell_labels": labels},
        points={"transcripts": points},
        shapes={"cell_boundaries": shapes},
        tables={"counts": parsed_table},
    )
    store_path = context.work_dir / "snapshot.zarr"
    snapshot.write(store_path)
    reader_warnings: list[str] = []

    class WarningCollector(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            if record.levelno >= logging.WARNING:
                reader_warnings.append(record.getMessage())

    reader_logger = logging.getLogger("ome_zarr.reader")
    warning_collector = WarningCollector()
    reader_logger.addHandler(warning_collector)
    try:
        reloaded = SpatialData.read(store_path)
        reloaded_image = np.asarray(reloaded.images["raw_image"].compute())
        reloaded_labels = np.asarray(reloaded.labels["cell_labels"].compute())
        reloaded_points = reloaded.points["transcripts"].compute()
        reloaded_table = reloaded.tables["counts"]
    finally:
        reader_logger.removeHandler(warning_collector)

    context.check(
        "element-inventory",
        set(reloaded.images) == {"raw_image"}
        and set(reloaded.labels) == {"cell_labels"}
        and set(reloaded.points) == {"transcripts"}
        and set(reloaded.shapes) == {"cell_boundaries"}
        and set(reloaded.tables) == {"counts"},
        observed={
            "images": sorted(reloaded.images),
            "labels": sorted(reloaded.labels),
            "points": sorted(reloaded.points),
            "shapes": sorted(reloaded.shapes),
            "tables": sorted(reloaded.tables),
        },
        expected={
            "images": ["raw_image"],
            "labels": ["cell_labels"],
            "points": ["transcripts"],
            "shapes": ["cell_boundaries"],
            "tables": ["counts"],
        },
    )
    context.check(
        "element-values",
        np.array_equal(reloaded_image, image_values)
        and np.array_equal(reloaded_labels, label_values)
        and len(reloaded_points) == 4
        and np.array_equal(np.asarray(reloaded_table.X), table.X),
        observed={
            "image_sum": int(reloaded_image.sum()),
            "label_values": np.unique(reloaded_labels).tolist(),
            "points": len(reloaded_points),
            "count_sum": int(reloaded_table.X.sum()),
        },
        expected={
            "image_sum": int(image_values.sum()),
            "label_values": [0, 1, 2],
            "points": 4,
            "count_sum": int(table.X.sum()),
        },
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
        "spatialdata-consumer-warning-classification",
        not unexpected_warnings,
        observed={
            "known_label_parent_warning_count": label_parent_warning_count,
            "unexpected_warnings": unexpected_warnings,
        },
        expected={"unexpected_warnings": []},
    )
    transformations = get_transformation(reloaded.images["raw_image"], get_all=True)
    global_transform = transformations.get("global")
    global_scale = (
        {
            axis: float(value)
            for axis, value in zip(global_transform.axes, global_transform.scale)
        }
        if isinstance(global_transform, Scale)
        else {}
    )
    context.check(
        "coordinate-transformation",
        global_scale.get("x") == 0.25
        and global_scale.get("y") == 0.25
        and all(
            value == 1.0
            for axis, value in global_scale.items()
            if axis not in {"x", "y"}
        ),
        observed={
            "serialized": {
                name: str(transform) for name, transform in transformations.items()
            },
            "scale_by_axis": global_scale,
        },
        expected={"scale_by_axis": {"x": 0.25, "y": 0.25}},
    )

    root = zarr.open_group(store_path, mode="r")
    image_array = root["images/raw_image/s0"]
    label_array = root["labels/cell_labels/s0"]
    table_group = root["tables/counts"]
    context.check(
        "independent-zarr-components",
        np.array_equal(image_array[:], image_values)
        and np.array_equal(label_array[:], label_values)
        and table_group.attrs["encoding-type"] == "anndata",
        observed={
            "image_shape": list(image_array.shape),
            "labels_shape": list(label_array.shape),
            "table_encoding": table_group.attrs["encoding-type"],
        },
        expected={
            "image_shape": [2, 16, 16],
            "labels_shape": [16, 16],
            "table_encoding": "anndata",
        },
    )
    parquet_files = sorted(
        path for path in store_path.rglob("*.parquet") if path.is_file()
    )
    parquet_rows = [parquet.read_metadata(path).num_rows for path in parquet_files]
    context.check(
        "independent-parquet-components",
        len(parquet_files) >= 2 and sum(parquet_rows) >= 6,
        observed={
            "files": [path.relative_to(store_path).as_posix() for path in parquet_files],
            "rows": parquet_rows,
        },
        expected={"minimum_files": 2, "minimum_rows": 6},
    )

    manifest_path = context.work_dir / "spatialdata-manifest.json"
    write_directory_manifest(store_path, manifest_path)
    context.record_artifact(manifest_path, media_type="application/json")
    return {
        "elements": ["images", "labels", "points", "shapes", "tables"],
        "coordinate_systems": ["global"],
        "independent_readers": ["zarr", "pyarrow"],
        "count_matrix_role": "raw_counts",
        "known_consumer_warnings": (
            ["ome-zarr-label-parent-unresolved"]
            if label_parent_warning_count
            else []
        ),
    }


def main(argv: Sequence[str] | None = None) -> int:
    return run_probe_cli(
        "spatialdata",
        execute,
        distributions=(
            "anndata",
            "geopandas",
            "numpy",
            "pandas",
            "pyarrow",
            "shapely",
            "spatialdata",
            "zarr",
        ),
        argv=argv,
    )


if __name__ == "__main__":
    raise SystemExit(main())
