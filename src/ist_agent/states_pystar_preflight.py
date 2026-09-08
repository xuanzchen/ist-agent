"""Inspect the pinned native PyStar contract inside its own runtime.

This worker creates only a configuration probe, a lazy acquisition view, and
an environment receipt. It never runs preprocessing, registration, detection,
extraction, or decoding and must not be presented as a numerical baseline.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import sys


def write(path: Path, value: object) -> None:
    with path.open("x", encoding="utf-8") as handle:
        json.dump(value, handle, indent=2, sort_keys=True, allow_nan=False)
        handle.write("\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("source", "raw-root", "reference-root", "output"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--fov", type=int, required=True)
    args = parser.parse_args()
    if not os.environ.get("SLURM_JOB_ID"):
        parser.error("A scheduler allocation is required")
    source = args.source.resolve(strict=True)
    sys.path.insert(0, str(source))
    import yaml
    from pystar.infrastructure import load_config
    from pystar.io import ImageLoader

    upstream = source / "config/experiment_config.yaml"
    with (args.output / "PYSTAR_LICENSE.txt").open("x", encoding="utf-8") as handle:
        handle.write((source / "LICENSE").read_text(encoding="utf-8"))
    config = yaml.safe_load(upstream.read_text(encoding="utf-8"))
    index = json.loads((args.output / "native-source-index.json").read_text(encoding="utf-8"))
    scale = index["ome_metadata"][0]["physical_sizes"]
    if scale["x"] != scale["y"]:
        raise ValueError("The PyStar dataset contract requires equal X/Y pixel sizes")
    config["dataset"] = {
        "raw_data_path": str(args.raw_root),
        "filename_pattern": "round{round}/Position{fov}/*_Position{fov}_ch{ch}.tif",
        "pixel_size_xy_nm": scale["x"]["value"] * 1000,
        "pixel_size_z_nm": scale["z"]["value"] * 1000,
        "dimensions": {"z": 42, "width": 3072, "height": 3072},
        "io_chunk_size": {"z": 42, "y": 512, "x": 512},
        "fov_list": [args.fov],
        "round_structure": {r: [1, 2, 3] if r < 11 else [1, 2] for r in range(1, 12)},
        "channel_roles": {1: "seq", 2: "seq", 3: "seq"},
    }
    config["codebook"]["gene_list"] = str(args.reference_root / "codebook/genes.csv")
    config["pipeline"]["registration"]["source"]["mip_channels"] = [1, 2, 3]
    config["pipeline"]["output"]["directory"] = str(args.output / "not-executed")
    probe_path = args.output / "pystar-schema-probe.json"
    write(probe_path, config)
    cfg = load_config(str(probe_path))
    data = ImageLoader(cfg).load_fov(args.fov)
    expected = (11, 3, 42, 3072, 3072)
    if tuple(data.shape) != expected or tuple(data.dims) != ("round", "channel", "z", "y", "x"):
        raise ValueError("Native lazy input shape or axes violate the STATES contract")
    if data.attrs["valid_channels_map"][11] != [1, 2]:
        raise ValueError("Absent round-11 channel semantics were lost")
    modules = {}
    for name in ("preprocessing", "registration", "spot_finding", "mining", "decoding"):
        module = importlib.import_module(f"pystar.{name}")
        path = Path(module.__file__).resolve()
        if not path.is_relative_to(source):
            raise ValueError("PyStar imported outside the pinned source checkout")
        modules[name] = path.relative_to(source).as_posix()
    packages = sorted(
        [{"name": d.metadata["Name"], "version": d.version}
         for d in importlib.metadata.distributions() if d.metadata["Name"]],
        key=lambda row: (row["name"].lower(), row["version"]),
    )
    conda = []
    for path in sorted((Path(sys.prefix) / "conda-meta").glob("*.json")):
        record = json.loads(path.read_text(encoding="utf-8"))
        conda.append({key: record.get(key) for key in
                      ("name", "version", "build", "subdir", "sha256", "md5")})
    write(args.output / "pystar-environment.json", {
        "receipt_version": 1, "python": platform.python_version(),
        "platform": platform.platform(), "packages": packages, "conda_packages": conda,
        "status": "observed_existing_development_runtime_not_promotion_approved",
        "source_modules": modules,
        "limitation": "Package identities are recorded; this is not a rebuild test or a hash audit of every installed binary.",
    })
    write(args.output / "pystar-preflight.json", {
        "status": "passed", "scope": "schema_and_lazy_input_only",
        "fov": args.fov, "task_id": 1, "shape": list(data.shape), "axes": list(data.dims),
        "upstream_config_sha256": hashlib.sha256(upstream.read_bytes()).hexdigest(),
        "source_volume_count": 32,
        "absent_readout": {"round": 11, "channel": 3,
                           "representation": "upstream_virtual_zero_volume_with_valid_channels_map",
                           "interpretation": "not_an_acquired_channel"},
        "config_adaptations": ["dataset.*", "codebook.gene_list",
                               "pipeline.registration.source.mip_channels", "pipeline.output.directory"],
        "scientific_stages_executed": [],
        "warning": "Raw acquisition is used only to inspect the loader. This config is not approved for the sparse-deconvolution numerical route.",
    })
    print("Native PyStar schema, stage imports, and lazy input contract passed; no scientific stages executed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
