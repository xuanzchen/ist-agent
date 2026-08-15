"""Shared evidence harness for isolated compatibility probes."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import traceback
from dataclasses import dataclass, field
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence


def sha256_file(path: Path, *, block_size: int = 1024 * 1024) -> str:
    """Compute a file digest without loading the complete artifact in memory."""

    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while block := handle.read(block_size):
            digest.update(block)
    return digest.hexdigest()


def write_directory_manifest(root: Path, output: Path) -> None:
    """Write a deterministic digest inventory for a generated directory tree."""

    if not root.is_dir():
        raise NotADirectoryError(root)
    entries = []
    for path in sorted(item for item in root.rglob("*") if item.is_file()):
        entries.append(
            {
                "path": path.relative_to(root).as_posix(),
                "bytes": path.stat().st_size,
                "sha256": sha256_file(path),
            }
        )
    payload = {
        "manifest_version": 1,
        "root": root.name,
        "files": entries,
    }
    output.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


def _json_value(value: Any) -> Any:
    try:
        json.dumps(value)
    except (TypeError, ValueError):
        return repr(value)
    return value


@dataclass
class ProbeContext:
    """Mutable evidence collector scoped to one new run directory."""

    probe_id: str
    work_dir: Path
    assertions: list[dict[str, Any]] = field(default_factory=list)
    artifacts: list[dict[str, Any]] = field(default_factory=list)

    def check(
        self,
        name: str,
        condition: bool,
        *,
        observed: Any,
        expected: Any,
    ) -> None:
        """Record a deterministic assertion without stopping later checks."""

        self.assertions.append(
            {
                "name": name,
                "passed": bool(condition),
                "observed": _json_value(observed),
                "expected": _json_value(expected),
            }
        )

    def record_artifact(self, path: Path, *, media_type: str) -> None:
        """Record one generated file using a run-relative path and digest."""

        resolved_work = self.work_dir.resolve()
        resolved_path = path.resolve()
        if not resolved_path.is_file():
            raise FileNotFoundError(f"Probe artifact is not a file: {path}")
        try:
            relative = resolved_path.relative_to(resolved_work)
        except ValueError as exc:
            raise ValueError(
                f"Probe artifact must remain inside its run directory: {path}"
            ) from exc
        self.artifacts.append(
            {
                "path": relative.as_posix(),
                "media_type": media_type,
                "bytes": resolved_path.stat().st_size,
                "sha256": sha256_file(resolved_path),
            }
        )


ProbeFunction = Callable[[ProbeContext], Mapping[str, Any] | None]


def _package_versions(distributions: Sequence[str]) -> dict[str, str]:
    versions: dict[str, str] = {}
    for distribution in distributions:
        try:
            versions[distribution] = metadata.version(distribution)
        except metadata.PackageNotFoundError:
            versions[distribution] = "not-installed"
    return versions


def _write_json_atomic(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temporary.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    temporary.replace(path)


def run_probe_cli(
    probe_id: str,
    execute: ProbeFunction,
    *,
    distributions: Sequence[str],
    argv: Sequence[str] | None = None,
) -> int:
    """Execute one probe, persist its evidence even on failure, and return status."""

    parser = argparse.ArgumentParser(description=f"Run the {probe_id} compatibility probe")
    parser.add_argument("--work-dir", required=True, type=Path)
    parser.add_argument("--receipt", type=Path)
    args = parser.parse_args(argv)

    work_dir = args.work_dir.resolve()
    try:
        work_dir.mkdir(parents=True, exist_ok=False)
    except FileExistsError as exc:
        raise ValueError(
            f"Compatibility probes require a new immutable work directory: {work_dir}"
        ) from exc
    receipt_path = (
        args.receipt.resolve() if args.receipt is not None else work_dir / "receipt.json"
    )
    started = datetime.now(timezone.utc)
    context = ProbeContext(probe_id=probe_id, work_dir=work_dir)
    details: Mapping[str, Any] = {}
    error: dict[str, str] | None = None

    try:
        returned = execute(context)
        if returned is not None:
            details = returned
    except Exception as exc:  # Evidence must survive scientific and runtime failures.
        error = {
            "type": type(exc).__name__,
            "message": str(exc),
            "traceback": traceback.format_exc(),
        }

    failed_assertions = [
        assertion for assertion in context.assertions if not assertion["passed"]
    ]
    status = "passed" if error is None and not failed_assertions else "failed"
    completed = datetime.now(timezone.utc)
    receipt: dict[str, Any] = {
        "receipt_version": 1,
        "probe_id": probe_id,
        "status": status,
        "started_at": started.isoformat(),
        "completed_at": completed.isoformat(),
        "duration_seconds": (completed - started).total_seconds(),
        "runtime": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "packages": _package_versions(distributions),
        },
        "assertions": context.assertions,
        "artifacts": context.artifacts,
        "details": _json_value(details),
    }
    if error is not None:
        receipt["error"] = error
    _write_json_atomic(receipt_path, receipt)
    print(json.dumps(receipt, indent=2, sort_keys=True))
    return 0 if status == "passed" else 1
