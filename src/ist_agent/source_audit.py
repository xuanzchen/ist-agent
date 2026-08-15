"""Read-only, logical-path audit of representative STATES and MERFISH sources."""

from __future__ import annotations

import ast
import csv
import json
import os
import re
import stat
import tomllib
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Mapping, Sequence

from ist_agent.compat.common import ProbeContext, run_probe_cli, sha256_file
from ist_agent.registry import (
    DatasetCatalog,
    SiteRegistry,
    load_catalog,
    load_site_registry,
    resolve_asset,
)


_STATES_FIELDS = frozenset(
    {"raw_asset_id", "reference_asset_id", "native_image", "ome_metadata", "codebook"}
)
_MERFISH_FIELDS = frozenset(
    {
        "raw_asset_id",
        "silver_asset_id",
        "source_run",
        "native_dax",
        "native_info",
        "native_xml",
        "native_offset",
        "native_power",
        "data_organization",
        "codebook",
        "silver_dataset",
        "silver_fovs",
    }
)
_DIMENSIONS = re.compile(r"^(\d+)\s*x\s*(\d+)$")


class SourceAuditError(ValueError):
    """Raised when a source-audit selection violates its portable contract."""


@dataclass(frozen=True)
class SourceAuditConfig:
    """Validated logical selections for the two-assay source audit."""

    version: int
    states: Mapping[str, str]
    merfish: Mapping[str, str]


@dataclass(frozen=True)
class SelectedFile:
    """One source file addressed without a deployment-specific path."""

    asset_id: str
    relative_path: str
    path: Path


def _section(raw: Any, *, name: str, fields: frozenset[str]) -> dict[str, str]:
    if not isinstance(raw, dict) or set(raw) != fields:
        raise SourceAuditError(
            f"{name} must contain exactly these fields: {sorted(fields)}"
        )
    values: dict[str, str] = {}
    for key, value in raw.items():
        if not isinstance(value, str) or not value.strip():
            raise SourceAuditError(f"{name}.{key} must be a non-empty string")
        if key not in {"raw_asset_id", "reference_asset_id", "silver_asset_id", "source_run"}:
            relative = PurePosixPath(value)
            if relative.is_absolute() or ".." in relative.parts:
                raise SourceAuditError(f"{name}.{key} must be a safe relative path")
        values[key] = value
    return values


def load_source_audit_config(path: Path | str) -> SourceAuditConfig:
    """Load the checked-in audit selection without resolving site paths."""

    config_path = Path(path)
    try:
        with config_path.open("rb") as handle:
            raw = tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise SourceAuditError(f"Cannot load source-audit config {config_path}: {exc}") from exc
    if set(raw) != {"audit_version", "states", "merfish"}:
        raise SourceAuditError(
            "Source-audit config must contain only audit_version, states, and merfish"
        )
    if raw["audit_version"] != 1:
        raise SourceAuditError(f"Unsupported source-audit version: {raw['audit_version']}")
    return SourceAuditConfig(
        version=1,
        states=_section(raw["states"], name="states", fields=_STATES_FIELDS),
        merfish=_section(raw["merfish"], name="merfish", fields=_MERFISH_FIELDS),
    )


def _selected_file(
    catalog: DatasetCatalog,
    registry: SiteRegistry,
    asset_id: str,
    relative_path: str,
) -> SelectedFile:
    resolved = resolve_asset(catalog, registry, asset_id, require_exists=True)
    root = resolved.root.resolve()
    path = (root / PurePosixPath(relative_path)).resolve()
    try:
        path.relative_to(root)
    except ValueError as exc:
        raise SourceAuditError(
            f"Selection escapes logical asset {asset_id}: {relative_path}"
        ) from exc
    if not path.is_file():
        raise FileNotFoundError(f"Missing source selection {asset_id}:{relative_path}")
    return SelectedFile(asset_id=asset_id, relative_path=relative_path, path=path)


def _stat_identity(path: Path) -> dict[str, int]:
    value = path.stat()
    return {
        "bytes": value.st_size,
        "device": value.st_dev,
        "inode": value.st_ino,
        "mode": stat.S_IMODE(value.st_mode),
        "mtime_ns": value.st_mtime_ns,
    }


def _manifest(files: Mapping[str, SelectedFile]) -> dict[str, Any]:
    entries = []
    for role, selected in sorted(files.items()):
        identity = _stat_identity(selected.path)
        entries.append(
            {
                "role": role,
                "asset_id": selected.asset_id,
                "relative_path": selected.relative_path,
                "bytes": identity["bytes"],
                "sha256": sha256_file(selected.path),
            }
        )
    return {
        "manifest_version": 1,
        "scope": "format-only development source audit; not an S5 fixture or evaluation result",
        "files": entries,
    }


def _parse_info(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            values[key.strip().lower()] = value.strip()
    return values


def execute(context: ProbeContext) -> dict[str, Any]:
    """Audit actual source files while writing only inside the run directory."""

    import numpy as np
    import pyarrow.parquet as parquet
    import tifffile
    from ome_types import from_xml

    repository_root = Path(
        os.environ.get("IST_AGENT_REPOSITORY_ROOT", Path.cwd())
    ).resolve()
    site_registry_path = os.environ.get("IST_AGENT_SITE_REGISTRY")
    if site_registry_path is None:
        raise SourceAuditError("IST_AGENT_SITE_REGISTRY is required")
    configuration = load_source_audit_config(
        repository_root / "config" / "source-audit.toml"
    )
    catalog = load_catalog(repository_root / "config" / "datasets.toml")
    registry = load_site_registry(site_registry_path, require_exists=True)

    states = configuration.states
    merfish = configuration.merfish
    files = {
        "states_native_image": _selected_file(
            catalog, registry, states["raw_asset_id"], states["native_image"]
        ),
        "states_ome_metadata": _selected_file(
            catalog, registry, states["raw_asset_id"], states["ome_metadata"]
        ),
        "states_codebook": _selected_file(
            catalog, registry, states["reference_asset_id"], states["codebook"]
        ),
        "merfish_native_dax": _selected_file(
            catalog, registry, merfish["raw_asset_id"], merfish["native_dax"]
        ),
        "merfish_native_info": _selected_file(
            catalog, registry, merfish["raw_asset_id"], merfish["native_info"]
        ),
        "merfish_native_xml": _selected_file(
            catalog, registry, merfish["raw_asset_id"], merfish["native_xml"]
        ),
        "merfish_native_offset": _selected_file(
            catalog, registry, merfish["raw_asset_id"], merfish["native_offset"]
        ),
        "merfish_native_power": _selected_file(
            catalog, registry, merfish["raw_asset_id"], merfish["native_power"]
        ),
        "merfish_data_organization": _selected_file(
            catalog, registry, merfish["raw_asset_id"], merfish["data_organization"]
        ),
        "merfish_codebook": _selected_file(
            catalog, registry, merfish["raw_asset_id"], merfish["codebook"]
        ),
        "merfish_silver_dataset": _selected_file(
            catalog, registry, merfish["silver_asset_id"], merfish["silver_dataset"]
        ),
        "merfish_silver_fovs": _selected_file(
            catalog, registry, merfish["silver_asset_id"], merfish["silver_fovs"]
        ),
    }
    before = {role: _stat_identity(item.path) for role, item in files.items()}
    manifest = _manifest(files)
    manifest_path = context.work_dir / "source-selection-manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    context.record_artifact(manifest_path, media_type="application/json")
    expected_manifest_path = (
        repository_root / "evidence" / "phase-1" / "source-selection-manifest.json"
    )
    expected_manifest = json.loads(expected_manifest_path.read_text(encoding="utf-8"))
    context.check(
        "source-selection-identity",
        manifest == expected_manifest,
        observed=manifest,
        expected=expected_manifest,
    )

    with tifffile.TiffFile(files["states_native_image"].path) as handle:
        series = handle.series[0]
        tiff_observed = {
            "axes": series.axes,
            "dtype": str(series.dtype),
            "pages": len(handle.pages),
            "shape": list(series.shape),
        }
    context.check(
        "states-native-tiff",
        tiff_observed["shape"] == [42, 3072, 3072]
        and tiff_observed["dtype"] == "uint8"
        and tiff_observed["pages"] == 42,
        observed=tiff_observed,
        expected={"shape": [42, 3072, 3072], "dtype": "uint8", "pages": 42},
    )

    ome = from_xml(files["states_ome_metadata"].path, validate=True)
    first_pixels = ome.images[0].pixels
    ome_observed = {
        "images": len(ome.images),
        "physical_size_x": float(first_pixels.physical_size_x or 0),
        "physical_size_y": float(first_pixels.physical_size_y or 0),
        "physical_size_z": float(first_pixels.physical_size_z or 0),
        "size_c": first_pixels.size_c,
        "size_x": first_pixels.size_x,
        "size_y": first_pixels.size_y,
        "size_z": first_pixels.size_z,
        "type": getattr(first_pixels.type, "value", str(first_pixels.type)),
    }
    context.check(
        "states-ome-schema-and-dimensions",
        ome_observed["images"] == 252
        and ome_observed["size_c"] == 4
        and ome_observed["size_x"] == 3072
        and ome_observed["size_y"] == 3072
        and ome_observed["size_z"] == 42
        and ome_observed["type"] == "uint8",
        observed=ome_observed,
        expected={
            "images": 252,
            "size_c": 4,
            "size_x": 3072,
            "size_y": 3072,
            "size_z": 42,
            "type": "uint8",
        },
    )

    with files["states_codebook"].path.open(
        encoding="utf-8-sig", newline=""
    ) as handle:
        states_codebook = list(csv.reader(handle))
    states_targets = [row[0] for row in states_codebook if len(row) == 2]
    states_codes = [row[1] for row in states_codebook if len(row) == 2]
    context.check(
        "states-codebook",
        len(states_codebook) == 6038
        and len(states_targets) == len(set(states_targets))
        and len(states_codes) == len(set(states_codes))
        and all(len(code) == 14 and set(code) <= set("ACGT") for code in states_codes),
        observed={
            "rows": len(states_codebook),
            "unique_codes": len(set(states_codes)),
            "unique_targets": len(set(states_targets)),
        },
        expected={"rows": 6038, "unique_codes": 6038, "unique_targets": 6038},
    )

    info = _parse_info(files["merfish_native_info"].path)
    dimensions_match = _DIMENSIONS.fullmatch(info.get("frame dimensions", ""))
    if dimensions_match is None:
        raise SourceAuditError("MERFISH INF lacks parseable frame dimensions")
    width, height = (int(dimensions_match.group(1)), int(dimensions_match.group(2)))
    frames = int(info["number of frames"])
    expected_bytes = frames * height * width * np.dtype("<u2").itemsize
    dax = np.memmap(
        files["merfish_native_dax"].path,
        dtype="<u2",
        mode="r",
        shape=(frames, height, width),
    )
    dax_observed = {
        "bytes": files["merfish_native_dax"].path.stat().st_size,
        "dtype": str(dax.dtype),
        "first_value": int(dax[0, 0, 0]),
        "last_value": int(dax[-1, -1, -1]),
        "shape": list(dax.shape),
    }
    del dax
    context.check(
        "merfish-native-dax-and-companions",
        dax_observed["shape"] == [22, 2048, 2048]
        and dax_observed["dtype"] == "uint16"
        and dax_observed["bytes"] == expected_bytes
        and all(
            files[name].path.is_file()
            for name in (
                "merfish_native_info",
                "merfish_native_xml",
                "merfish_native_offset",
                "merfish_native_power",
            )
        ),
        observed=dax_observed,
        expected={
            "bytes": 184549376,
            "dtype": "uint16",
            "shape": [22, 2048, 2048],
        },
    )

    with files["merfish_data_organization"].path.open(
        encoding="utf-8-sig", newline=""
    ) as handle:
        organization = list(csv.DictReader(handle))
    primary_rows = [row for row in organization if row["bitNumber"].strip()]
    primary_rounds = {int(row["imagingRound"]) for row in primary_rows}
    primary_colors = {int(row["color"]) for row in primary_rows}
    descending_z = sum(
        list(ast.literal_eval(row["zPos"]))
        == sorted(ast.literal_eval(row["zPos"]), reverse=True)
        for row in primary_rows
    )
    context.check(
        "merfish-round-channel-z-semantics",
        len(primary_rows) == 24
        and primary_rounds == set(range(8))
        and primary_colors == {546, 638, 749}
        and descending_z == 8,
        observed={
            "primary_rows": len(primary_rows),
            "rounds": sorted(primary_rounds),
            "colors_nm": sorted(primary_colors),
            "descending_z_rows": descending_z,
        },
        expected={
            "primary_rows": 24,
            "rounds": list(range(8)),
            "colors_nm": [546, 638, 749],
            "descending_z_rows": 8,
        },
    )

    with files["merfish_codebook"].path.open(
        encoding="utf-8-sig", newline=""
    ) as handle:
        codebook_reader = csv.DictReader(handle)
        codebook_fields = list(codebook_reader.fieldnames or [])
        codebook_rows = list(codebook_reader)
    readout_fields = [field for field in codebook_fields if field.startswith("V")]
    missing_readouts = sorted(
        {"V0020T8B1", "V0024T8B1"} - set(readout_fields)
    )
    blanks = sum(row["name"].startswith("Blank-") for row in codebook_rows)
    context.check(
        "merfish-codebook-grid-gap",
        len(codebook_rows) == 385
        and len(readout_fields) == 22
        and missing_readouts == ["V0020T8B1", "V0024T8B1"]
        and blanks == 78,
        observed={
            "rows": len(codebook_rows),
            "readout_columns": len(readout_fields),
            "imaged_but_absent_readouts": missing_readouts,
            "blank_controls": blanks,
        },
        expected={
            "rows": 385,
            "readout_columns": 22,
            "imaged_but_absent_readouts": ["V0020T8B1", "V0024T8B1"],
            "blank_controls": 78,
        },
    )

    silver = json.loads(files["merfish_silver_dataset"].path.read_text(encoding="utf-8"))
    fov_metadata = parquet.read_metadata(files["merfish_silver_fovs"].path)
    silver_observed = {
        "fov_rows": fov_metadata.num_rows,
        "source_run": silver.get("source_run"),
        "train": silver.get("splits", {}).get("buffered_split_counts", {}).get("train"),
        "validation": silver.get("splits", {}).get("buffered_split_counts", {}).get("validation"),
        "test": silver.get("splits", {}).get("buffered_split_counts", {}).get("test"),
        "buffer": silver.get("splits", {}).get("buffered_split_counts", {}).get("buffer"),
    }
    context.check(
        "merfish-silver-lineage-and-splits",
        silver_observed
        == {
            "fov_rows": 526,
            "source_run": merfish["source_run"],
            "train": 328,
            "validation": 29,
            "test": 67,
            "buffer": 58,
        },
        observed=silver_observed,
        expected={
            "fov_rows": 526,
            "source_run": merfish["source_run"],
            "train": 328,
            "validation": 29,
            "test": 67,
            "buffer": 58,
        },
    )

    after = {role: _stat_identity(item.path) for role, item in files.items()}
    context.check(
        "source-stat-immutability",
        before == after,
        observed=after,
        expected=before,
    )
    writable = [
        role for role, identity in after.items() if identity["mode"] & 0o222
    ]
    return {
        "assays": ["STATES", "MERFISH"],
        "logical_read_only": True,
        "manifested_files": len(files),
        "physical_write_bits_present_for": writable,
        "s5_fixture_status": "planned; no source bytes were copied by this audit",
        "scientific_scope": "format and lineage compatibility only",
    }


def main(argv: Sequence[str] | None = None) -> int:
    return run_probe_cli(
        "source-audit",
        execute,
        distributions=("numpy", "ome-types", "pyarrow", "tifffile"),
        argv=argv,
    )


if __name__ == "__main__":
    raise SystemExit(main())
