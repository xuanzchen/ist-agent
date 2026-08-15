"""BioImage.IO model validation, tensor, digest, and qualification probe."""

from __future__ import annotations

import json
import urllib.request
from pathlib import Path
from typing import Any, Sequence

from ist_agent.compat.common import (
    ProbeContext,
    run_probe_cli,
    sha256_file,
    write_directory_manifest,
)


MODEL_ID = "affable-shark"
MODEL_VERSION = "1.2"
MODEL_BASE = f"https://hypha.aicell.io/bioimage-io/artifacts/{MODEL_ID}/files"
MODEL_RDF = f"{MODEL_BASE}/rdf.yaml"


def _download(url: str, destination: Path) -> None:
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "iST-Agent-compatibility-probe/0.1"},
    )
    with urllib.request.urlopen(request, timeout=120) as response:
        destination.write_bytes(response.read())


def _model_file_url(name: str) -> str:
    if name.startswith(("http://", "https://")):
        return name
    return f"{MODEL_BASE}/{name}"


def _summary_payload(summary: Any) -> Any:
    if hasattr(summary, "model_dump"):
        return summary.model_dump(mode="json")
    if hasattr(summary, "dict"):
        return summary.dict()
    return str(summary)


def execute(context: ProbeContext) -> dict[str, Any]:
    import torch
    import yaml
    from bioimageio.core import load_model_description, test_model

    model_root = context.work_dir / "model"
    model_root.mkdir()
    descriptor_path = model_root / "rdf.yaml"
    _download(MODEL_RDF, descriptor_path)
    descriptor = yaml.safe_load(descriptor_path.read_text(encoding="utf-8"))
    if (
        descriptor.get("id") != MODEL_ID
        or str(descriptor.get("version")) != MODEL_VERSION
    ):
        raise ValueError(
            f"Unexpected model identity: {descriptor.get('id')}/{descriptor.get('version')}"
        )

    torchscript_weight = descriptor["weights"].get("torchscript")
    if torchscript_weight is None:
        raise ValueError(
            f"{MODEL_ID}/{MODEL_VERSION} does not declare TorchScript weights"
        )
    references = {
        "weight": (
            torchscript_weight["source"],
            torchscript_weight["sha256"],
        ),
        "test_input": (
            descriptor["inputs"][0]["test_tensor"]["source"],
            descriptor["inputs"][0]["test_tensor"]["sha256"],
        ),
        "test_output": (
            descriptor["outputs"][0]["test_tensor"]["source"],
            descriptor["outputs"][0]["test_tensor"]["sha256"],
        ),
    }
    observed_digests: dict[str, str] = {}
    expected_digests: dict[str, str] = {}
    for role, (source, expected_digest) in references.items():
        destination = model_root / Path(source).name
        _download(_model_file_url(source), destination)
        observed_digests[role] = sha256_file(destination)
        expected_digests[role] = expected_digest

    context.check(
        "declared-resource-digests",
        observed_digests == expected_digests,
        observed=observed_digests,
        expected=expected_digests,
    )
    context.check(
        "model-format-and-task",
        str(descriptor["format_version"]).startswith("0.5")
        and descriptor["type"] == "model"
        and any("segmentation" in tag.lower() for tag in descriptor["tags"]),
        observed={
            "format_version": descriptor["format_version"],
            "type": descriptor["type"],
            "tags": descriptor["tags"],
        },
        expected={
            "format_version": "0.5.x",
            "type": "model",
            "task_tag": "segmentation",
        },
    )

    context.check(
        "declared-torchscript-cpu-runtime",
        torch.__version__.startswith("1.13.") and torch.version.cuda is None,
        observed={"pytorch": torch.__version__, "pytorch_cuda": torch.version.cuda},
        expected={"pytorch": "1.13.x", "pytorch_cuda": None},
    )
    model = load_model_description(MODEL_RDF, format_version="latest")
    model_test = test_model(model, weight_format="torchscript", devices=["cpu"])
    context.check(
        "bioimageio-core-test-tensors",
        model_test.status == "passed",
        observed=_summary_payload(model_test),
        expected={"status": "passed"},
    )

    qualification = {
        "qualification_version": 1,
        "model_id": descriptor["id"],
        "model_version": str(descriptor["version"]),
        "bioimageio_format": descriptor["format_version"],
        "portable_model_validation": (
            "passed" if model_test.status == "passed" else "failed"
        ),
        "ist_scientific_qualification": "unqualified",
        "reason": (
            "Format and test-tensor compatibility do not establish suitability "
            "for STATES or MERFISH images."
        ),
        "required_next_evidence": [
            "Declare the intended iST stage and input contract.",
            "Evaluate on development images with frozen segmentation metrics and visual review.",
            "Validate the final selection on held-out acquisition units.",
        ],
        "source": MODEL_RDF,
        "license": descriptor["license"],
        "citations": descriptor["cite"],
        "weight_format": "torchscript",
        "weight_sha256": observed_digests["weight"],
        "runtime_adaptations": [
            "Select the model's TorchScript weight projection rather than its Python architecture.",
            "Run the model-declared PyTorch 1.13 stack on CPU in an isolated environment.",
        ],
    }
    qualification_path = context.work_dir / "scientific-qualification.json"
    qualification_path.write_text(
        json.dumps(qualification, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    model_manifest = context.work_dir / "model-manifest.json"
    write_directory_manifest(model_root, model_manifest)
    context.record_artifact(model_manifest, media_type="application/json")
    context.record_artifact(qualification_path, media_type="application/json")
    return {
        "model_id": descriptor["id"],
        "model_version": str(descriptor["version"]),
        "format_version": descriptor["format_version"],
        "weight_format": "torchscript",
        "weight_sha256": observed_digests["weight"],
        "test_tensor_status": model_test.status,
        "architecture_environment": (
            "The official TorchScript projection runs with the model-declared "
            "PyTorch 1.13 stack on CPU in one isolated environment."
        ),
        "runtime_adaptations": ["torchscript", "cpu"],
        "ist_scientific_qualification": "unqualified",
    }


def main(argv: Sequence[str] | None = None) -> int:
    return run_probe_cli(
        "bioimageio-model",
        execute,
        distributions=(
            "bioimageio.core",
            "bioimageio.spec",
            "numpy",
            "torch",
        ),
        argv=argv,
    )


if __name__ == "__main__":
    raise SystemExit(main())
