"""Aggregate immutable probe receipts into a publication-facing status report."""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

from ist_agent.probe_catalog import load_probe_catalog


class CompatibilityReportError(ValueError):
    """Raised when receipts cannot support a coherent compatibility report."""


def _load_receipt(path: Path) -> dict[str, Any]:
    try:
        receipt = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CompatibilityReportError(f"Cannot load probe receipt {path}: {exc}") from exc
    if not isinstance(receipt, dict) or receipt.get("receipt_version") != 1:
        raise CompatibilityReportError(f"Unsupported probe receipt: {path}")
    if receipt.get("status") not in {"passed", "failed"}:
        raise CompatibilityReportError(f"Invalid probe status in {path}")
    if not isinstance(receipt.get("probe_id"), str):
        raise CompatibilityReportError(f"Missing probe ID in {path}")
    return receipt


def aggregate(
    catalog_path: Path,
    receipt_paths: Sequence[Path],
) -> dict[str, Any]:
    """Join exact probe claims to receipts and expose missing gates explicitly."""

    catalog = load_probe_catalog(catalog_path)
    receipts: dict[str, dict[str, Any]] = {}
    for path in receipt_paths:
        receipt = _load_receipt(path)
        probe_id = receipt["probe_id"]
        if probe_id not in catalog.probes:
            raise CompatibilityReportError(f"Receipt has unknown probe ID: {probe_id}")
        if probe_id in receipts:
            raise CompatibilityReportError(f"Duplicate receipt for probe: {probe_id}")
        receipts[probe_id] = receipt

    probes = []
    for probe_id, specification in catalog.probes.items():
        receipt = receipts.get(probe_id)
        if receipt is None:
            probes.append(
                {
                    "id": probe_id,
                    "status": "not_run",
                    "environment": specification.environment,
                    "standards": list(specification.standards),
                    "claim": specification.claim,
                }
            )
            continue
        assertions = receipt.get("assertions", [])
        probes.append(
            {
                "id": probe_id,
                "status": receipt["status"],
                "environment": specification.environment,
                "standards": list(specification.standards),
                "claim": specification.claim,
                "packages": receipt["runtime"]["packages"],
                "assertions": {
                    "passed": sum(item["passed"] is True for item in assertions),
                    "total": len(assertions),
                },
                "artifacts": len(receipt.get("artifacts", [])),
                "duration_seconds": receipt.get("duration_seconds"),
                "details": receipt.get("details", {}),
                "error": receipt.get("error"),
            }
        )

    counts = {
        status: sum(probe["status"] == status for probe in probes)
        for status in ("passed", "failed", "not_run")
    }
    return {
        "report_version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "overall_status": "passed" if counts == {"passed": 9, "failed": 0, "not_run": 0} else "incomplete",
        "summary": counts,
        "probes": probes,
    }


def markdown(report: Mapping[str, Any]) -> str:
    """Render a concise English report without overstating unexecuted claims."""

    lines = [
        "# Standards Compatibility Probe Report",
        "",
        f"> **Generated:** {report['generated_at']}",
        ">",
        f"> **Overall status:** {report['overall_status']}",
        "",
        "A passing row means only that the stated small-fixture interoperability claim passed",
        "with the package versions shown in its immutable JSON receipt. It is not evidence of",
        "whole-pipeline scientific accuracy or assay generalization.",
        "",
        "| Probe | Status | Assertions | Environment | Standards |",
        "|---|---|---:|---|---|",
    ]
    for probe in report["probes"]:
        assertions = probe.get("assertions")
        assertion_text = (
            f"{assertions['passed']}/{assertions['total']}" if assertions else "not run"
        )
        lines.append(
            f"| `{probe['id']}` | {probe['status']} | {assertion_text} | "
            f"`{probe['environment']}` | {'; '.join(probe['standards'])} |"
        )

    lines.extend(["", "## Probe Claims", ""])
    for probe in report["probes"]:
        lines.extend(
            [
                f"### `{probe['id']}`",
                "",
                probe["claim"],
                "",
            ]
        )
        packages = probe.get("packages")
        if packages:
            versions = ", ".join(f"`{name} {version}`" for name, version in sorted(packages.items()))
            lines.extend([f"Tested packages: {versions}.", ""])
        if probe.get("error"):
            lines.extend(
                [
                    f"Failure: `{probe['error']['type']}` — {probe['error']['message']}",
                    "",
                ]
            )
    return "\n".join(lines).rstrip() + "\n"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--catalog", type=Path, default=Path("config/compatibility-probes.toml")
    )
    parser.add_argument("--receipt", type=Path, action="append", default=[])
    parser.add_argument("--json", type=Path, required=True)
    parser.add_argument("--markdown", type=Path, required=True)
    parser.add_argument("--require-passed", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    report = aggregate(args.catalog, args.receipt)
    args.json.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    args.markdown.write_text(markdown(report), encoding="utf-8")
    if args.require_passed and report["overall_status"] != "passed":
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
