"""Provenance Run Crate and adaptive-trial relationship probe."""

from __future__ import annotations

import json
from typing import Any, Sequence

from ist_agent.compat.common import (
    ProbeContext,
    run_probe_cli,
    sha256_file,
    write_directory_manifest,
)


PROFILE = "https://w3id.org/ro/wfrun/provenance/0.5"


def _ref(identifier: str) -> dict[str, str]:
    return {"@id": identifier}


def _write_crate(context: ProbeContext) -> Any:
    crate = context.work_dir / "trial-crate"
    crate.mkdir()
    workflow_path = crate / "workflow.cwl"
    workflow_path.write_text(
        "cwlVersion: v1.2\nclass: Workflow\ninputs: {source: File}\noutputs: {result: File}\nsteps: {}\n",
        encoding="utf-8",
    )
    environment_path = crate / "environment.yml"
    environment_path.write_text(
        "channels: [conda-forge]\ndependencies: [python=3.11]\n", encoding="utf-8"
    )
    input_path = crate / "input.txt"
    input_path.write_text("source evidence\n", encoding="utf-8")
    baseline_path = crate / "baseline.txt"
    baseline_path.write_text("baseline result\n", encoding="utf-8")
    trial_path = crate / "trial.txt"
    trial_path.write_text("child trial result\n", encoding="utf-8")

    profile_entities = [
        {
            "@id": "https://w3id.org/ro/wfrun/process/0.5",
            "@type": ["CreativeWork", "Profile"],
            "name": "Process Run Crate profile",
            "version": "0.5",
        },
        {
            "@id": "https://w3id.org/ro/wfrun/workflow/0.5",
            "@type": ["CreativeWork", "Profile"],
            "name": "Workflow Run Crate profile",
            "version": "0.5",
        },
        {
            "@id": PROFILE,
            "@type": ["CreativeWork", "Profile"],
            "name": "Provenance Run Crate profile",
            "version": "0.5",
        },
        {
            "@id": "https://w3id.org/workflowhub/workflow-ro-crate/1.0",
            "@type": ["CreativeWork", "Profile"],
            "name": "Workflow RO-Crate profile",
            "version": "1.0",
        },
    ]
    graph: list[dict[str, Any]] = [
        {
            "@id": "ro-crate-metadata.json",
            "@type": "CreativeWork",
            "about": _ref("./"),
            "conformsTo": _ref("https://w3id.org/ro/crate/1.1"),
        },
        {
            "@id": "./",
            "@type": "Dataset",
            "name": "Synthetic iST baseline and child trial",
            "description": "A tiny compatibility crate; it is not a scientific result.",
            "datePublished": "2026-08-14",
            "license": _ref("https://creativecommons.org/publicdomain/zero/1.0/"),
            "conformsTo": [
                _ref("https://w3id.org/ro/wfrun/process/0.5"),
                _ref("https://w3id.org/ro/wfrun/workflow/0.5"),
                _ref(PROFILE),
                _ref("https://w3id.org/workflowhub/workflow-ro-crate/1.0"),
            ],
            "mainEntity": _ref("workflow.cwl"),
            "hasPart": [
                _ref("workflow.cwl"),
                _ref("environment.yml"),
                _ref("input.txt"),
                _ref("baseline.txt"),
                _ref("trial.txt"),
            ],
            "mentions": [
                _ref("#baseline-run"),
                _ref("#trial-run"),
                _ref("#trial-review"),
                _ref("#promotion-decision"),
            ],
        },
        *profile_entities,
        {
            "@id": "workflow.cwl",
            "@type": ["File", "SoftwareSourceCode", "ComputationalWorkflow", "HowTo"],
            "name": "Synthetic iST compatibility workflow",
            "description": "A one-step deterministic compatibility workflow.",
            "license": _ref("https://creativecommons.org/publicdomain/zero/1.0/"),
            "programmingLanguage": _ref("https://w3id.org/workflowhub/workflow-ro-crate#cwl"),
            "input": [_ref("workflow.cwl#source")],
            "output": [_ref("workflow.cwl#result")],
            "hasPart": [_ref("#copy-tool")],
            "step": [_ref("#copy-step")],
            "buildInstructions": _ref("environment.yml"),
        },
        {
            "@id": "https://w3id.org/workflowhub/workflow-ro-crate#cwl",
            "@type": "ComputerLanguage",
            "name": "Common Workflow Language",
            "alternateName": "CWL",
            "version": "v1.2",
            "identifier": _ref("https://w3id.org/cwl/v1.2/"),
            "url": _ref("https://www.commonwl.org/"),
        },
        {
            "@id": "workflow.cwl#source",
            "@type": "FormalParameter",
            "name": "source",
            "additionalType": "File",
            "encodingFormat": "text/plain",
        },
        {
            "@id": "workflow.cwl#result",
            "@type": "FormalParameter",
            "name": "result",
            "additionalType": "File",
            "encodingFormat": "text/plain",
        },
        {
            "@id": "#copy-tool",
            "@type": "SoftwareApplication",
            "name": "Synthetic deterministic copy tool",
            "softwareVersion": "1.0",
            "input": [_ref("workflow.cwl#source")],
            "output": [_ref("workflow.cwl#result")],
        },
        {
            "@id": "#copy-step",
            "@type": "HowToStep",
            "name": "Copy source evidence",
            "position": "1",
            "workExample": _ref("#copy-tool"),
        },
        {
            "@id": "environment.yml",
            "@type": ["File", "SoftwareSourceCode"],
            "name": "Micromamba environment specification",
            "encodingFormat": "application/yaml",
            "sha256": sha256_file(environment_path),
        },
        {
            "@id": "input.txt",
            "@type": "File",
            "name": "Synthetic source evidence",
            "encodingFormat": "text/plain",
            "sha256": sha256_file(input_path),
            "exampleOfWork": _ref("workflow.cwl#source"),
        },
        {
            "@id": "baseline.txt",
            "@type": "File",
            "name": "Frozen baseline result",
            "encodingFormat": "text/plain",
            "sha256": sha256_file(baseline_path),
            "exampleOfWork": _ref("workflow.cwl#result"),
        },
        {
            "@id": "trial.txt",
            "@type": "File",
            "name": "Child trial result",
            "encodingFormat": "text/plain",
            "sha256": sha256_file(trial_path),
            "exampleOfWork": _ref("workflow.cwl#result"),
        },
        {
            "@id": "#agent",
            "@type": "SoftwareApplication",
            "name": "Synthetic iST coding worker",
            "softwareVersion": "0.1.0",
        },
        {
            "@id": "#baseline-run",
            "@type": "CreateAction",
            "name": "Frozen baseline run",
            "actionStatus": _ref("http://schema.org/CompletedActionStatus"),
            "agent": _ref("#agent"),
            "instrument": _ref("workflow.cwl"),
            "object": [_ref("input.txt"), _ref("environment.yml")],
            "result": _ref("baseline.txt"),
            "startTime": "2026-08-14T10:00:00Z",
            "endTime": "2026-08-14T10:00:01Z",
            "ist:environmentIdentity": "sha256:synthetic-environment",
        },
        {
            "@id": "#baseline-tool-run",
            "@type": "CreateAction",
            "name": "Baseline copy step run",
            "actionStatus": _ref("http://schema.org/CompletedActionStatus"),
            "instrument": _ref("#copy-tool"),
            "object": _ref("input.txt"),
            "result": _ref("baseline.txt"),
            "startTime": "2026-08-14T10:00:00Z",
            "endTime": "2026-08-14T10:00:01Z",
        },
        {
            "@id": "#baseline-step-run",
            "@type": "ControlAction",
            "name": "Orchestrate baseline copy step",
            "instrument": _ref("#copy-step"),
            "object": _ref("#baseline-tool-run"),
        },
        {
            "@id": "#trial-run",
            "@type": "CreateAction",
            "name": "Child parameter trial",
            "description": "Hypothesis: an explicit child intervention preserves deterministic output semantics.",
            "actionStatus": _ref("http://schema.org/CompletedActionStatus"),
            "agent": _ref("#agent"),
            "instrument": _ref("workflow.cwl"),
            "object": [_ref("input.txt"), _ref("environment.yml"), _ref("baseline.txt")],
            "result": _ref("trial.txt"),
            "startTime": "2026-08-14T10:01:00Z",
            "endTime": "2026-08-14T10:01:01Z",
            "ist:parentRun": _ref("#baseline-run"),
            "ist:environmentIdentity": "sha256:synthetic-environment",
            "ist:review": _ref("#trial-review"),
            "ist:decision": _ref("#promotion-decision"),
        },
        {
            "@id": "#trial-tool-run",
            "@type": "CreateAction",
            "name": "Child trial copy step run",
            "actionStatus": _ref("http://schema.org/CompletedActionStatus"),
            "instrument": _ref("#copy-tool"),
            "object": _ref("input.txt"),
            "result": _ref("trial.txt"),
            "startTime": "2026-08-14T10:01:00Z",
            "endTime": "2026-08-14T10:01:01Z",
        },
        {
            "@id": "#trial-step-run",
            "@type": "ControlAction",
            "name": "Orchestrate child trial copy step",
            "instrument": _ref("#copy-step"),
            "object": _ref("#trial-tool-run"),
        },
        {
            "@id": "#trial-review",
            "@type": "Review",
            "name": "Independent synthetic trial review",
            "itemReviewed": _ref("trial.txt"),
            "reviewBody": "The deterministic evidence matches the frozen acceptance rule.",
            "author": _ref("#reviewer"),
        },
        {
            "@id": "#reviewer",
            "@type": "SoftwareApplication",
            "name": "Synthetic independent reviewer",
            "softwareVersion": "0.1.0",
        },
        {
            "@id": "#promotion-decision",
            "@type": "ChooseAction",
            "name": "Synthetic promotion decision",
            "actionStatus": _ref("http://schema.org/CompletedActionStatus"),
            "object": _ref("#trial-run"),
            "result": _ref("#accepted"),
        },
        {
            "@id": "#accepted",
            "@type": "PropertyValue",
            "name": "promotion status",
            "propertyID": "urn:ist-agent:probe:promotion-status",
            "value": "accepted",
        },
        {
            "@id": "#engine",
            "@type": "SoftwareApplication",
            "name": "Synthetic workflow engine",
            "softwareVersion": "1.0",
        },
        {
            "@id": "#engine-run",
            "@type": "OrganizeAction",
            "name": "Orchestrate baseline and child trial",
            "instrument": _ref("#engine"),
            "object": [_ref("#baseline-step-run"), _ref("#trial-step-run")],
            "result": [_ref("#baseline-run"), _ref("#trial-run")],
            "startTime": "2026-08-14T10:00:00Z",
            "endTime": "2026-08-14T10:01:01Z",
        },
    ]
    metadata = {
        "@context": [
            "https://w3id.org/ro/crate/1.1/context",
            "https://w3id.org/ro/terms/workflow-run",
            {
                "buildInstructions": "https://codemeta.github.io/terms/buildInstructions",
                "ist": "urn:ist-agent:probe:",
            },
        ],
        "@graph": graph,
    }
    metadata_path = crate / "ro-crate-metadata.json"
    metadata_path.write_text(
        json.dumps(metadata, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return crate, metadata


def execute(context: ProbeContext) -> dict[str, Any]:
    from rocrate_validator import models, services
    from rocrate.rocrate import ROCrate

    crate_path, metadata = _write_crate(context)
    settings = services.ValidationSettings(
        rocrate_uri=str(crate_path),
        profile_identifier="provenance-run-crate-0.5",
        requirement_severity=models.Severity.REQUIRED,
    )
    validation = services.validate(settings)
    issues = [
        {
            "check": issue.check.identifier,
            "message": issue.message,
            "severity": issue.severity.name,
        }
        for issue in validation.get_issues()
    ]
    validation_path = context.work_dir / "rocrate-validation.json"
    validation_path.write_text(
        json.dumps(
            {
                "profile": "provenance-run-crate-0.5",
                "requirement_severity": "REQUIRED",
                "valid": not validation.has_issues(),
                "issues": issues,
            },
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    context.check(
        "official-profile-validator",
        not validation.has_issues(),
        observed={"issues": issues, "profile": "provenance-run-crate-0.5"},
        expected={"issues": [], "profile": "provenance-run-crate-0.5"},
    )

    loaded = ROCrate(crate_path)
    trial = loaded.dereference("#trial-run")
    baseline = loaded.dereference("#baseline-run")
    context.check(
        "rocrate-independent-reader",
        loaded.root_dataset is not None and trial is not None and baseline is not None,
        observed={
            "root": loaded.root_dataset.id if loaded.root_dataset is not None else None,
            "trial": trial.id if trial is not None else None,
            "baseline": baseline.id if baseline is not None else None,
        },
        expected={"root": "./", "trial": "#trial-run", "baseline": "#baseline-run"},
    )

    entities = {entity["@id"]: entity for entity in metadata["@graph"]}
    child = entities["#trial-run"]
    context.check(
        "adaptive-trial-extension",
        child["ist:parentRun"] == _ref("#baseline-run")
        and child["ist:review"] == _ref("#trial-review")
        and child["ist:decision"] == _ref("#promotion-decision")
        and child["ist:environmentIdentity"] == "sha256:synthetic-environment",
        observed={
            key: value for key, value in child.items() if key.startswith("ist:")
        },
        expected={
            "parent": "#baseline-run",
            "review": "#trial-review",
            "decision": "#promotion-decision",
            "environment": "sha256:synthetic-environment",
        },
    )
    context.check(
        "step-level-provenance",
        all(
            identifier in entities
            for identifier in (
                "#baseline-tool-run",
                "#baseline-step-run",
                "#trial-tool-run",
                "#trial-step-run",
            )
        ),
        observed=sorted(
            identifier
            for identifier in entities
            if identifier.endswith("tool-run") or identifier.endswith("step-run")
        ),
        expected=[
            "#baseline-step-run",
            "#baseline-tool-run",
            "#trial-step-run",
            "#trial-tool-run",
        ],
    )

    manifest_path = context.work_dir / "trial-crate-manifest.json"
    write_directory_manifest(crate_path, manifest_path)
    context.record_artifact(manifest_path, media_type="application/json")
    context.record_artifact(validation_path, media_type="application/json")
    return {
        "ro_crate_version": "1.1",
        "profile": PROFILE,
        "run_count": 2,
        "step_run_count": 2,
        "extension_namespace": "urn:ist-agent:probe:",
        "extension_status": "probe-only; publication namespace and terms remain design-gated",
    }


def main(argv: Sequence[str] | None = None) -> int:
    return run_probe_cli(
        "provenance",
        execute,
        distributions=("roc-validator", "rocrate"),
        argv=argv,
    )


if __name__ == "__main__":
    raise SystemExit(main())
