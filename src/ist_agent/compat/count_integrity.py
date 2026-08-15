"""AnnData H5AD and Zarr count-integrity compatibility probe."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Sequence

from ist_agent.compat.common import (
    ProbeContext,
    run_probe_cli,
    write_directory_manifest,
)


def _strings(values: Any) -> list[str]:
    result = []
    for value in values:
        if isinstance(value, bytes):
            result.append(value.decode("utf-8"))
        else:
            result.append(str(value))
    return result


def _string(value: Any) -> str:
    return value.decode("utf-8") if isinstance(value, bytes) else str(value)


def execute(context: ProbeContext) -> dict[str, Any]:
    import anndata as ad
    import h5py
    import numpy as np
    import pandas as pd
    import zarr

    matrix = np.asarray(
        [[0, 2, 0, 5], [7, 0, 1, 0], [0, 3, 4, 2]], dtype=np.int32
    )
    observation_ids = ["cell-0001", "cell-0002", "cell-0003"]
    feature_ids = ["gene-A", "gene-B", "gene-C", "Blank-1"]
    counts = ad.AnnData(
        X=matrix,
        obs=pd.DataFrame(index=pd.Index(observation_ids, name="cell_id")),
        var=pd.DataFrame(index=pd.Index(feature_ids, name="feature_id")),
    )
    counts.layers["raw_counts"] = matrix.copy()
    counts.uns["ist_count_profile"] = {
        "matrix_role": "raw_counts",
        "normalization_state": "none",
        "integer_values_required": True,
    }

    h5ad_path = context.work_dir / "counts.h5ad"
    zarr_path = context.work_dir / "counts.zarr"
    counts.write_h5ad(h5ad_path)
    counts.write_zarr(zarr_path)

    h5ad = ad.read_h5ad(h5ad_path)
    zarr_data = ad.read_zarr(zarr_path)
    for name, loaded in (("h5ad", h5ad), ("zarr", zarr_data)):
        context.check(
            f"{name}-raw-counts",
            np.array_equal(np.asarray(loaded.X), matrix)
            and np.issubdtype(loaded.X.dtype, np.integer),
            observed={"dtype": str(loaded.X.dtype), "sum": int(loaded.X.sum())},
            expected={"dtype": "int32", "sum": 24},
        )
        context.check(
            f"{name}-identifiers",
            list(loaded.obs_names) == observation_ids
            and list(loaded.var_names) == feature_ids,
            observed={
                "observations": list(loaded.obs_names),
                "features": list(loaded.var_names),
            },
            expected={"observations": observation_ids, "features": feature_ids},
        )
        context.check(
            f"{name}-normalization-state",
            loaded.uns["ist_count_profile"]["normalization_state"] == "none"
            and loaded.uns["ist_count_profile"]["matrix_role"] == "raw_counts",
            observed=dict(loaded.uns["ist_count_profile"]),
            expected={"matrix_role": "raw_counts", "normalization_state": "none"},
        )

    with h5py.File(h5ad_path, "r") as handle:
        h5_obs_index = _string(handle["obs"].attrs["_index"])
        h5_var_index = _string(handle["var"].attrs["_index"])
        h5_observations = _strings(handle["obs"][h5_obs_index][...])
        h5_features = _strings(handle["var"][h5_var_index][...])
        h5_dtype = handle["X"].dtype
        h5_encoding = _string(handle.attrs["encoding-type"])
    context.check(
        "independent-hdf5-inspection",
        h5_observations == observation_ids
        and h5_features == feature_ids
        and np.issubdtype(h5_dtype, np.integer)
        and h5_encoding == "anndata",
        observed={
            "encoding": h5_encoding,
            "dtype": str(h5_dtype),
            "observations": h5_observations,
            "features": h5_features,
        },
        expected={
            "encoding": "anndata",
            "dtype": "int32",
            "observations": observation_ids,
            "features": feature_ids,
        },
    )

    zarr_root = zarr.open_group(zarr_path, mode="r")
    zarr_obs_index = _string(zarr_root["obs"].attrs["_index"])
    zarr_var_index = _string(zarr_root["var"].attrs["_index"])
    zarr_observations = _strings(zarr_root["obs"][zarr_obs_index][:])
    zarr_features = _strings(zarr_root["var"][zarr_var_index][:])
    context.check(
        "independent-zarr-inspection",
        zarr_observations == observation_ids
        and zarr_features == feature_ids
        and np.issubdtype(zarr_root["X"].dtype, np.integer)
        and zarr_root.attrs["encoding-type"] == "anndata",
        observed={
            "encoding": zarr_root.attrs["encoding-type"],
            "dtype": str(zarr_root["X"].dtype),
            "observations": zarr_observations,
            "features": zarr_features,
        },
        expected={
            "encoding": "anndata",
            "dtype": "int32",
            "observations": observation_ids,
            "features": feature_ids,
        },
    )

    zarr_manifest = context.work_dir / "counts-zarr-manifest.json"
    write_directory_manifest(zarr_path, zarr_manifest)
    context.record_artifact(h5ad_path, media_type="application/x-hdf5")
    context.record_artifact(zarr_manifest, media_type="application/json")
    return {
        "matrix_shape": list(matrix.shape),
        "matrix_sum": int(matrix.sum()),
        "canonical_matrix_role": "raw_counts",
        "normalization_state": "none",
        "readers": ["anndata", "h5py", "zarr"],
    }


def main(argv: Sequence[str] | None = None) -> int:
    return run_probe_cli(
        "count-integrity",
        execute,
        distributions=("anndata", "h5py", "numpy", "pandas", "zarr"),
        argv=argv,
    )


if __name__ == "__main__":
    raise SystemExit(main())
