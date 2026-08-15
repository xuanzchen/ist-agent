"""Native CLI and CWL-backed iST tool-adapter compatibility probe."""

from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

from ist_agent.compat.common import ProbeContext, run_probe_cli, sha256_file


_CWL = """cwlVersion: v1.2
class: CommandLineTool
baseCommand: [python]
inputs:
  script:
    type: File
    inputBinding:
      position: 1
  image:
    type: File
    inputBinding:
      position: 10
      prefix: --input
  threshold:
    type: float
    inputBinding:
      position: 20
      prefix: --threshold
arguments:
  - position: 30
    valueFrom: --output
  - position: 31
    valueFrom: thresholded.npy
outputs:
  result:
    type: File
    outputBinding:
      glob: thresholded.npy
requirements:
  NetworkAccess:
    networkAccess: false
"""


@dataclass(frozen=True)
class ToolRun:
    command: tuple[str, ...]
    returncode: int
    stdout: str
    stderr: str
    output: Path


def _run_native(image: Path, threshold: float, output: Path) -> ToolRun:
    command = (
        sys.executable,
        "-m",
        "ist_agent.compat.threshold_tool",
        "--input",
        str(image),
        "--output",
        str(output),
        "--threshold",
        str(threshold),
    )
    completed = subprocess.run(command, text=True, capture_output=True, check=False)
    return ToolRun(command, completed.returncode, completed.stdout, completed.stderr, output)


def _run_adapter(image: Path, threshold: float, root: Path) -> ToolRun:
    root.mkdir()
    output_directory = root / "output"
    output_directory.mkdir()
    tool_path = root / "threshold.cwl"
    tool_path.write_text(_CWL, encoding="utf-8")
    job_path = root / "job.json"
    job_path.write_text(
        json.dumps(
            {
                "script": {
                    "class": "File",
                    "path": str(Path(__file__).with_name("threshold_tool.py")),
                },
                "image": {"class": "File", "path": str(image)},
                "threshold": threshold,
            },
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    command = (
        "cwltool",
        "--quiet",
        "--outdir",
        str(output_directory),
        str(tool_path),
        str(job_path),
    )
    completed = subprocess.run(command, text=True, capture_output=True, check=False)
    return ToolRun(
        command,
        completed.returncode,
        completed.stdout,
        completed.stderr,
        output_directory / "thresholded.npy",
    )


def execute(context: ProbeContext) -> dict[str, Any]:
    import numpy as np

    image = np.asarray([[0, 2, 4], [5, 3, 9]], dtype=np.uint16)
    input_path = context.work_dir / "input.npy"
    np.save(input_path, image, allow_pickle=False)
    input_checksum = sha256_file(input_path)
    threshold = 4.0

    native = _run_native(input_path, threshold, context.work_dir / "native.npy")
    adapter = _run_adapter(input_path, threshold, context.work_dir / "adapter")
    context.check(
        "success-exit-semantics",
        native.returncode == 0 and adapter.returncode == 0,
        observed={"native": native.returncode, "adapter": adapter.returncode},
        expected={"native": 0, "adapter": 0},
    )
    if not native.output.is_file() or not adapter.output.is_file():
        raise FileNotFoundError(
            f"Tool output missing; native stderr={native.stderr!r}, "
            f"adapter stderr={adapter.stderr!r}"
        )

    native_result = np.load(native.output, allow_pickle=False)
    adapter_result = np.load(adapter.output, allow_pickle=False)
    expected = np.asarray([[0, 0, 1], [1, 0, 1]], dtype=np.uint8)
    context.check(
        "native-expected-output",
        np.array_equal(native_result, expected),
        observed=native_result.tolist(),
        expected=expected.tolist(),
    )
    context.check(
        "adapter-output-equivalence",
        np.array_equal(adapter_result, native_result)
        and sha256_file(adapter.output) == sha256_file(native.output),
        observed={
            "values": adapter_result.tolist(),
            "sha256": sha256_file(adapter.output),
        },
        expected={
            "values": native_result.tolist(),
            "sha256": sha256_file(native.output),
        },
    )
    context.check(
        "input-immutability",
        sha256_file(input_path) == input_checksum,
        observed=sha256_file(input_path),
        expected=input_checksum,
    )

    run_record_path = context.work_dir / "tool-run-record.json"
    run_record_path.write_text(
        json.dumps(
            {
                "record_version": 1,
                "method": "binary threshold",
                "parameters": {"threshold": threshold},
                "input": {"path": "input.npy", "sha256": input_checksum},
                "native": {
                    "command": list(native.command),
                    "exit_code": native.returncode,
                    "output": "native.npy",
                    "output_sha256": sha256_file(native.output),
                },
                "adapter": {
                    "contract": "CWL CommandLineTool v1.2",
                    "command": list(adapter.command),
                    "exit_code": adapter.returncode,
                    "output": "adapter/output/thresholded.npy",
                    "output_sha256": sha256_file(adapter.output),
                },
            },
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    context.record_artifact(input_path, media_type="application/octet-stream")
    context.record_artifact(native.output, media_type="application/octet-stream")
    context.record_artifact(adapter.output, media_type="application/octet-stream")
    context.record_artifact(
        context.work_dir / "adapter" / "threshold.cwl", media_type="text/yaml"
    )
    context.record_artifact(
        context.work_dir / "adapter" / "job.json", media_type="application/json"
    )
    context.record_artifact(run_record_path, media_type="application/json")
    return {
        "contract": "CWL CommandLineTool v1.2",
        "method": "binary threshold",
        "parameter": {"threshold": threshold},
        "outputs_byte_identical": True,
    }


def main(argv: Sequence[str] | None = None) -> int:
    return run_probe_cli(
        "tool-contract",
        execute,
        distributions=("cwltool", "numpy"),
        argv=argv,
    )


if __name__ == "__main__":
    raise SystemExit(main())
