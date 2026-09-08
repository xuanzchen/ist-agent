"""Read-only STATES pilot preflight; never executes a scientific pipeline.

The native source index and import receipt are the first AcquisitionBundle
components, not a new image format or a complete bundle. OME remains the
metadata owner; native PyStar owns its executable configuration schema.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import re
import signal
import subprocess
import sys
import tomllib
import traceback
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path, PurePosixPath
from typing import Any

from ist_agent.registry import load_catalog, load_site_registry, resolve_asset


class PilotError(ValueError):
    """An input, identity, or development-boundary check failed."""


def digest(path: Path) -> str:
    value = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(4 * 1024 * 1024), b""):
            value.update(block)
    return value.hexdigest()


def write_json(path: Path, value: Any) -> None:
    """Create a new record; a completed or failed record cannot be overwritten."""
    with path.open("x", encoding="utf-8") as handle:
        json.dump(value, handle, indent=2, sort_keys=True, allow_nan=False)
        handle.write("\n")


def relative_file(root: Path, relative: str) -> Path:
    logical = PurePosixPath(relative)
    if logical.is_absolute() or ".." in logical.parts or not logical.parts:
        raise PilotError("Expected a nonempty, safe relative source path")
    path = (root / logical).resolve(strict=True)
    if not path.is_relative_to(root.resolve()) or not path.is_file():
        raise PilotError(f"Source escapes its registered root: {relative}")
    return path


def load_pilot(path: Path) -> dict[str, Any]:
    with path.open("rb") as handle:
        plan = tomllib.load(handle)
    required = {
        "pilot_version", "id", "raw_asset_id", "reference_asset_id",
        "development_fovs", "reserved_fovs", "historical_processing_fovs",
        "selection_status", "selection_reason", "prior_exposure",
        "coordinate_policy", "baseline_status", "codebook_sha256",
        "decon_script_sha256", "decon_config_sha256", "methods",
    }
    if set(plan) != required or type(plan["pilot_version"]) is not int or plan["pilot_version"] != 1:
        raise PilotError("Unsupported or incomplete pilot configuration")
    for key in ("development_fovs", "reserved_fovs", "historical_processing_fovs"):
        values = plan[key]
        if (not isinstance(values, list) or not values
                or any(type(v) is not int or not 1 <= v <= 252 for v in values)
                or len(set(values)) != len(values)):
            raise PilotError(f"{key} requires unique integer FOVs in 1..252")
    reserved = set(plan["reserved_fovs"])
    if reserved & (set(plan["development_fovs"]) | set(plan["historical_processing_fovs"])):
        raise PilotError("Reserved FOVs overlap development or known processing evidence")
    if plan["coordinate_policy"] != "fov_local_only":
        raise PilotError("Global STATES geometry is not qualified")
    if plan["selection_status"] != "prospective_reservation_not_qualified_holdout":
        raise PilotError("This preflight cannot qualify a held-out evaluation split")
    if plan["baseline_status"] != "method_selection_pending":
        raise PilotError("This preflight cannot freeze or promote a numerical baseline")
    for key in ("codebook_sha256", "decon_script_sha256", "decon_config_sha256"):
        if not isinstance(plan[key], str) or not re.fullmatch(r"[0-9a-f]{64}", plan[key]):
            raise PilotError(f"Invalid digest: {key}")
    methods = plan["methods"]
    if not isinstance(methods, list) or not methods:
        raise PilotError("At least one method source is required")
    seen = set()
    for method in methods:
        fields = {"id", "site_key", "repository_url", "commit", "license", "entrypoint",
                  "contract", "scope", "qualification", "evidence_files"}
        if not isinstance(method, dict) or set(method) != fields:
            raise PilotError("Invalid method source record")
        if method["id"] in seen or not re.fullmatch(r"[0-9a-f]{40}", method["commit"]):
            raise PilotError("Duplicate method or invalid source commit")
        seen.add(method["id"])
        if method["license"] != "MIT":
            raise PilotError("This pilot has qualified only its declared MIT references")
        paths = [method["entrypoint"], *method["evidence_files"]]
        if any(not isinstance(p, str) or not p or PurePosixPath(p).is_absolute()
               or ".." in PurePosixPath(p).parts for p in paths):
            raise PilotError("Method file paths must be portable and contained")
    return plan


def require_development(plan: dict[str, Any], fov: int) -> None:
    if type(fov) is not int or fov not in plan["development_fovs"]:
        raise PilotError("This command can inspect development FOVs only")


def expected_volumes(fov: int) -> list[dict[str, Any]]:
    """Resolve acquisition roles, retaining all DAPI rounds separately."""
    if type(fov) is not int or not 1 <= fov <= 252:
        raise PilotError("FOV must be an integer in 1..252")
    rows = []
    for round_id in range(1, 12):
        for channel in range(4 if round_id < 11 else 3):
            directory = f"round{round_id}"
            if channel == 0 and 2 <= round_id <= 10:
                directory += "dapi"
            else:
                directory += f"/Position{fov}"
            rows.append({
                "fov": fov, "round": round_id, "channel": channel,
                "role": "dapi" if channel == 0 else "sequencing",
                "directory": directory,
                "pattern": f"*_Position{fov}_ch{channel:02d}.tif",
                "historical_deconvolution_input": channel != 0 or round_id in (1, 11),
            })
    return rows


def resolve_volumes(raw_root: Path, fov: int) -> list[dict[str, Any]]:
    rows = []
    for expected in expected_volumes(fov):
        directory = raw_root / expected["directory"]
        matches = sorted(directory.glob(expected["pattern"]))
        if len(matches) != 1:
            raise PilotError(f"Expected exactly one {expected['directory']}/{expected['pattern']}; got {len(matches)}")
        relative = matches[0].relative_to(raw_root).as_posix()
        path = relative_file(raw_root, relative)
        rows.append({**expected, "relative_path": relative, "path": path})
    return rows


def reserve_output(path: Path, protected_roots: list[Path]) -> Path:
    output = path.resolve()
    for root in protected_roots:
        protected = root.resolve()
        if output.is_relative_to(protected) or protected.is_relative_to(output):
            raise PilotError("Output overlaps a protected input or source root")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.mkdir(exist_ok=False)
    return output


def fingerprint(path: Path) -> dict[str, Any]:
    before = path.stat()
    sha256 = digest(path)
    after = path.stat()
    signature = lambda s: (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)
    if signature(before) != signature(after):
        raise PilotError("Source changed while computing its identity")
    return {"bytes": before.st_size, "sha256": sha256}


def git(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(root), *args], check=True,
                          capture_output=True, text=True).stdout.strip()


def audit_method(method: dict[str, Any], root: Path) -> dict[str, Any]:
    head = git(root, "rev-parse", "HEAD")
    if head != method["commit"] or git(root, "status", "--porcelain", "--untracked-files=all"):
        raise PilotError(f"Method {method['id']} is not the clean pinned checkout")
    files = [{"path": relative, **fingerprint(relative_file(root, relative))}
             for relative in method["evidence_files"]]
    license_text = relative_file(root, "LICENSE").read_text(encoding="utf-8")
    if "MIT License" not in license_text or "Permission is hereby granted" not in license_text:
        raise PilotError(f"Unverified license for {method['id']}")
    return {**method, "observed_commit": head, "files": files,
            "execution_status": "not_executed", "numerical_parity": "not_established"}


def validate_tiff(path: Path) -> dict[str, Any]:
    import tifffile

    with tifffile.TiffFile(path) as handle:
        if len(handle.series) != 1:
            raise PilotError("STATES native image must have exactly one series")
        series = handle.series[0]
        observed = {"shape": list(series.shape), "dtype": str(series.dtype),
                    "native_axes": series.axes, "pages": len(handle.pages)}
    if (observed["shape"] != [42, 3072, 3072] or observed["dtype"] != "uint8"
            or observed["pages"] != 42):
        raise PilotError(f"Unexpected STATES TIFF layout: {observed}")
    # QYX is a TIFF page axis, not proof of Z. OME and the transfer crosswalk
    # supply that interpretation, explicitly recorded in the import receipt.
    return observed


def read_ome(path: Path, fov: int, round_id: int) -> dict[str, Any]:
    import ome_types
    from lxml import etree
    from ome_types import from_xml

    # Use the unchanged OME schema shipped by the pinned reader. Validation
    # consumes the ENTIRE source; clearing parsed elements bounds tree memory.
    # Only the selected Image becomes a Python model. See lxml's documented
    # iterparse/schema and element-clearing interfaces, not a custom XML schema.
    xsd = Path(ome_types.__file__).parent / "ome-2016-06.xsd"
    schema = etree.XMLSchema(etree.parse(str(xsd), etree.XMLParser(no_network=True)))
    namespace = "{http://www.openmicroscopy.org/Schemas/OME/2016-06}"
    matches = []
    capture = None
    with path.open("rb") as source:
        iterator = etree.iterparse(source, events=("start", "end"), schema=schema,
                                   no_network=True, resolve_entities=False)
        for event, element in iterator:
            if event == "start":
                if (element.tag == namespace + "Image" and
                        re.search(rf"(?:^|[^A-Za-z0-9])Position0*{fov}(?:$|[^0-9])", element.get("Name", ""))):
                    capture = element
                continue
            if element is capture:
                try:
                    matches.append(from_xml(etree.tostring(element), validate=True))
                except ValueError as exc:
                    raise PilotError(f"Selected OME Image failed native validation: {exc}") from exc
                capture = None
            if capture is None:
                element.clear(keep_tail=True)
                parent = element.getparent()
                if parent is not None:
                    while element.getprevious() is not None:
                        del parent[0]
    if len(matches) != 1:
        raise PilotError(f"OME needs one explicitly named Position{fov}; found {len(matches)} in round {round_id}")
    image = matches[0]
    pixels = image.pixels
    if [pixels.size_z, pixels.size_y, pixels.size_x] != [42, 3072, 3072]:
        raise PilotError("OME and native TIFF dimensions disagree")
    if pixels.size_c != (4 if round_id < 11 else 3) or pixels.size_t != 1:
        raise PilotError("OME channel/time layout disagrees with the acquisition crosswalk")
    scales = {}
    for axis in "xyz":
        scale = getattr(pixels, f"physical_size_{axis}")
        unit = getattr(pixels, f"physical_size_{axis}_unit").value
        if scale is None or not math.isfinite(scale) or scale <= 0 or unit != "µm":
            raise PilotError("Missing or unsupported OME physical scale")
        scales[axis] = {"value": float(scale), "unit": "micrometer"}
    return {"round": round_id, "ome_image_id": image.id, "ome_image_name": image.name,
            "physical_sizes": scales, "fact_state": "declared_in_source_ome",
            "validation_scope": "complete_source_xml_against_bundled_ome_2016_06_xsd",
            "schema_sha256": digest(xsd),
            "global_position_status": "unresolved_not_exported"}


def run_preflight(args: argparse.Namespace) -> dict[str, Any]:
    plan = load_pilot(args.plan)
    require_development(plan, args.fov)
    with args.site.open("rb") as handle:
        site = tomllib.load(handle)
    if set(site) != {"site_version", "sources", "runtimes"} or site["site_version"] != 1:
        raise PilotError("Invalid pilot site bindings")
    catalog = load_catalog(args.catalog)
    registry = load_site_registry(args.site_registry)
    raw = resolve_asset(catalog, registry, plan["raw_asset_id"]).root.resolve()
    reference = resolve_asset(catalog, registry, plan["reference_asset_id"]).root.resolve()
    sources = {key: Path(value).resolve(strict=True) for key, value in site["sources"].items()}
    output = reserve_output(args.output, [*registry.bindings.values(), *sources.values()])
    started = datetime.now(timezone.utc).isoformat()
    receipt: dict[str, Any] = {
        "receipt_version": 1, "pilot_id": plan["id"], "fov": args.fov,
        "started_at": started, "status": "running", "scientific_status": "not_evaluated",
        "plan_sha256": digest(args.plan), "catalog_sha256": digest(args.catalog),
        "implementation_sha256": digest(Path(__file__)),
        "scheduler": {"job_id": os.environ.get("SLURM_JOB_ID"),
                      "partition": os.environ.get("SLURM_JOB_PARTITION")},
        "selection": {k: plan[k] for k in ("development_fovs", "reserved_fovs",
                      "selection_status", "selection_reason", "prior_exposure")},
        "scope": "native_acquisition_index_and_method_preflight_not_pipeline_execution",
        "limitations": [
            "Not a complete AcquisitionBundle: working OME-Zarr and lossless SpaceTx image views remain unbuilt.",
            "No numerical baseline, SpatialData result, review, or promotion is produced.",
            "Raw read-only access is an application contract, not an OS sandbox for generated code.",
            "No reserved FOV pixels or results are accessed; shared source-wide OME validation reads metadata for all FOVs. Reservations are not qualified acceptance units.",
            "No blank-based FDR can be evaluated for this STATES codebook.",
        ],
    }
    before: dict[Path, tuple[int, ...]] = {}
    def track(path: Path) -> None:
        st = path.stat()
        before[path] = (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
    try:
        write_json(output / "pilot-plan.json", plan)
        implementation = [Path(__file__), Path(__file__).with_name("states_pystar_preflight.py"),
                          Path(__file__).with_name("registry.py")]
        write_json(output / "implementation-snapshot.json", {
            "files": [{"path": p.name, "sha256": digest(p), "text": p.read_text(encoding="utf-8")}
                      for p in implementation]})
        methods = [audit_method(m, sources[m["site_key"]]) for m in plan["methods"]]
        write_json(output / "method-audit.json", methods)
        files = []
        for volume in resolve_volumes(raw, args.fov):
            path = volume["path"]
            track(path)
            files.append({k: v for k, v in volume.items() if k not in {"path", "pattern", "directory"}}
                         | {"asset_id": plan["raw_asset_id"], **fingerprint(path), **validate_tiff(path)})
            print(json.dumps({"event": "source_volume_verified", "round": volume["round"],
                              "channel": volume["channel"], "fov": args.fov}), flush=True)
        metadata_views = []
        for round_id in range(1, 12):
            relative = f"round{round_id}/metadata.xml"
            path = relative_file(raw, relative)
            track(path)
            metadata_views.append({"asset_id": plan["raw_asset_id"], "relative_path": relative,
                                   **fingerprint(path), **read_ome(path, args.fov, round_id)})
            print(json.dumps({"event": "source_ome_verified", "round": round_id,
                              "fov": args.fov}), flush=True)
        scales = [view["physical_sizes"] for view in metadata_views]
        if any(scale != scales[0] for scale in scales[1:]):
            raise PilotError("Physical scales differ across rounds; an explicit transform is required")
        reference_files = []
        for relative, key in (("codebook/genes.csv", "codebook_sha256"),
                              ("provenance/deconvolution/decon_mod.py", "decon_script_sha256"),
                              ("provenance/deconvolution/config_level2.ini", "decon_config_sha256")):
            path = relative_file(reference, relative)
            track(path)
            identity = fingerprint(path)
            if identity["sha256"] != plan[key]:
                raise PilotError(f"Reference identity changed: {relative}")
            reference_files.append({"asset_id": plan["reference_asset_id"],
                                    "relative_path": relative, **identity})
        with (reference / "codebook/genes.csv").open(newline="", encoding="utf-8") as handle:
            codebook = list(csv.reader(handle))
        if (len(codebook) != 6038 or any(len(row) != 2 or not re.fullmatch("[ACGT]{14}", row[1]) for row in codebook)
                or len({row[0] for row in codebook}) != 6038 or len({row[1] for row in codebook}) != 6038):
            raise PilotError("Codebook violates the frozen source profile")
        manifest = {"index_version": 1, "files": files, "ome_metadata": metadata_views,
                    "reference_files": reference_files,
                    "axis_interpretation": {"array": "zyx", "state": "inferred_from_source_ome_and_transfer_crosswalk",
                                            "evidence": "docs/FIELD_CROSSWALK.md"},
                    "coordinate_policy": plan["coordinate_policy"],
                    "counts": {"native_volumes": len(files),
                               "sequencing_volumes": sum(f["role"] == "sequencing" for f in files),
                               "dapi_volumes": sum(f["role"] == "dapi" for f in files),
                               "historical_deconvolution_inputs": sum(f["historical_deconvolution_input"] for f in files)}}
        write_json(output / "native-source-index.json", manifest)
        receipt["input_index_sha256"] = digest(output / "native-source-index.json")
        receipt["counts"] = manifest["counts"]
        worker = Path(__file__).with_name("states_pystar_preflight.py")
        python = Path(site["runtimes"]["pystar_python"])
        if not python.is_absolute() or not python.is_file():
            raise PilotError("PyStar preflight requires a configured absolute Python executable")
        env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "PYTHONNOUSERSITE": "1",
               "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1", "MKL_NUM_THREADS": "1"}
        env.pop("PYTHONPATH", None)
        command = [str(python), "-s", str(worker), "--source", str(sources["pystar"]),
                   "--raw-root", str(raw), "--reference-root", str(reference),
                   "--output", str(output), "--fov", str(args.fov)]
        with (output / "pystar-preflight.log").open("x", encoding="utf-8") as log:
            result = subprocess.run(command, env=env, stdout=log, stderr=subprocess.STDOUT,
                                    cwd=output, timeout=180, check=False)
        if result.returncode:
            raise PilotError("Native PyStar preflight failed; inspect pystar-preflight.log")
        # Recheck tracked source identity after all read operations. Full byte
        # hashes above bind inputs; stat checks detect normal concurrent writes.
        for path, identity in before.items():
            st = path.stat()
            if (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns) != identity:
                raise PilotError("A source changed during preflight")
        for method in plan["methods"]:
            if audit_method(method, sources[method["site_key"]]) not in methods:
                raise PilotError("A method source changed during preflight")
        receipt["status"] = "passed"
        receipt["source_stat_unchanged"] = True
        receipt["reader_versions"] = {p: metadata.version(p) for p in ("tifffile", "ome-types", "lxml")}
    except Exception as exc:
        receipt["status"] = "failed"
        receipt["error"] = {"type": type(exc).__name__, "message": str(exc)}
        with (output / "failure.txt").open("x", encoding="utf-8") as handle:
            handle.write(traceback.format_exc())
    receipt["finished_at"] = datetime.now(timezone.utc).isoformat()
    receipt["artifacts"] = [{"path": p.name, **fingerprint(p)} for p in sorted(output.iterdir()) if p.is_file()]
    write_json(output / "receipt.json", receipt)
    return receipt


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, default=Path("config/states-pilot.toml"))
    parser.add_argument("--catalog", type=Path, default=Path("config/datasets.toml"))
    parser.add_argument("--site-registry", type=Path, default=Path(".local/site-registry.toml"))
    parser.add_argument("--site", type=Path, default=Path(".local/states-site.toml"))
    parser.add_argument("--fov", type=int, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not os.environ.get("SLURM_JOB_ID"):
        parser.error("Run source preflight on a scheduler-allocated compute node")
    def interrupted(signum: int, frame: Any) -> None:
        raise InterruptedError(f"Preflight interrupted by signal {signum}")
    signal.signal(signal.SIGTERM, interrupted)
    receipt = run_preflight(args)
    print(json.dumps(receipt, indent=2))
    return 0 if receipt["status"] == "passed" else 1


if __name__ == "__main__":
    sys.exit(main())
