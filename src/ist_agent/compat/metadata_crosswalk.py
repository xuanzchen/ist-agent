"""Executable metadata-profile crosswalk and missing-field probe."""

from __future__ import annotations

import json
import tomllib
from pathlib import Path
from typing import Any, Mapping, Sequence

from ist_agent.compat.common import ProbeContext, run_probe_cli, sha256_file


REPOSITORY_ROOT = Path(__file__).resolve().parents[3]


def _value_at(source: Mapping[str, Any], dotted_path: str) -> Any:
    current: Any = source
    for part in dotted_path.split("."):
        if not isinstance(current, dict) or part not in current:
            return None
        current = current[part]
    return current


def execute(context: ProbeContext) -> dict[str, Any]:
    profile_path = REPOSITORY_ROOT / "config" / "metadata-crosswalk.toml"
    fixture_path = REPOSITORY_ROOT / "fixtures" / "metadata" / "partial-ist-assay.toml"
    with profile_path.open("rb") as handle:
        profile = tomllib.load(handle)
    with fixture_path.open("rb") as handle:
        fixture = tomllib.load(handle)

    fields = profile["fields"]
    records = []
    for field in fields:
        value = _value_at(fixture, field["source_path"])
        records.append(
            {
                "field_id": field["id"],
                "source_path": field["source_path"],
                "profiles": field["profiles"],
                "state": "declared" if value is not None else "unresolved",
                "value": value,
                "action": None if value is not None else field["action"],
            }
        )

    missing = [record for record in records if record["state"] == "unresolved"]
    present = [record for record in records if record["state"] == "declared"]
    expected_missing = {
        "study.description",
        "study.contact",
        "biosample.donor_or_specimen_id",
        "specimen.preservation",
        "assay.probe_panel",
        "acquisition.instrument",
        "analysis.segmentation_method",
        "annotation.confidence",
    }
    observed_missing = {record["field_id"] for record in missing}
    context.check(
        "missing-fields-detected",
        observed_missing == expected_missing,
        observed=sorted(observed_missing),
        expected=sorted(expected_missing),
    )
    context.check(
        "missing-fields-are-actionable",
        all(record["value"] is None and record["action"] for record in missing),
        observed=sum(bool(record["action"]) for record in missing),
        expected=len(missing),
    )
    context.check(
        "declared-values-retain-source-values",
        all(
            record["value"] == _value_at(fixture, record["source_path"])
            for record in present
        ),
        observed=len(present),
        expected=len(fields) - len(expected_missing),
    )
    context.check(
        "profile-coverage",
        {profile_name for record in records for profile_name in record["profiles"]}
        == {"EMBL-EBI-ST", "REMBI", "MITI", "MIFA"},
        observed=sorted(
            {profile_name for record in records for profile_name in record["profiles"]}
        ),
        expected=["EMBL-EBI-ST", "MIFA", "MITI", "REMBI"],
    )

    report = {
        "report_version": 1,
        "fixture_id": fixture["fixture_id"],
        "scope": "Executable crosswalk; not an official unified validator or exhaustive submission checklist.",
        "source": {
            "fixture": "fixtures/metadata/partial-ist-assay.toml",
            "sha256": sha256_file(fixture_path),
        },
        "profile_mapping": {
            "path": "config/metadata-crosswalk.toml",
            "sha256": sha256_file(profile_path),
        },
        "summary": {
            "fields": len(records),
            "declared": len(present),
            "unresolved": len(missing),
            "inferred": 0,
        },
        "fields": records,
    }
    report_path = context.work_dir / "metadata-completeness-report.json"
    report_path.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    context.record_artifact(report_path, media_type="application/json")
    return report["summary"] | {
        "profiles": ["EMBL-EBI-ST", "REMBI", "MITI", "MIFA"],
        "official_unified_validator": False,
    }


def main(argv: Sequence[str] | None = None) -> int:
    return run_probe_cli(
        "metadata-crosswalk",
        execute,
        distributions=(),
        argv=argv,
    )


if __name__ == "__main__":
    raise SystemExit(main())
