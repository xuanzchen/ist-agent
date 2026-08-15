"""Validated inventory for the standards compatibility probes."""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping


_PROBE_IDS = (
    "native-ome",
    "spacetx",
    "ome-zarr",
    "spatialdata",
    "count-integrity",
    "metadata-crosswalk",
    "tool-contract",
    "bioimageio-model",
    "provenance",
)
_PROBE_FIELDS = frozenset(
    {"id", "module", "environment", "standards", "claim"}
)
_MODULE_PATTERN = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$")
_ENVIRONMENT_PATTERN = re.compile(r"^[a-z][a-z0-9-]*$")


class ProbeCatalogError(ValueError):
    """Raised when the operational probe inventory is invalid."""


@dataclass(frozen=True)
class ProbeSpec:
    """One executable standards claim and its isolated environment."""

    id: str
    module: str
    environment: str
    standards: tuple[str, ...]
    claim: str


@dataclass(frozen=True)
class ProbeCatalog:
    """Complete inventory of the nine required compatibility probes."""

    version: int
    probes: Mapping[str, ProbeSpec]


def _nonempty_string(value: Any, field: str, context: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ProbeCatalogError(f"{context}.{field} must be a non-empty string")
    return value


def _parse_probe(raw: Any, index: int) -> ProbeSpec:
    context = f"probes[{index}]"
    if not isinstance(raw, dict):
        raise ProbeCatalogError(f"{context} must be a table")
    if set(raw) != _PROBE_FIELDS:
        missing = sorted(_PROBE_FIELDS - set(raw))
        unknown = sorted(set(raw) - _PROBE_FIELDS)
        raise ProbeCatalogError(
            f"{context} has missing fields {missing} and unknown fields {unknown}"
        )

    probe_id = _nonempty_string(raw["id"], "id", context)
    module = _nonempty_string(raw["module"], "module", context)
    environment = _nonempty_string(raw["environment"], "environment", context)
    claim = _nonempty_string(raw["claim"], "claim", context)
    standards = raw["standards"]

    if probe_id not in _PROBE_IDS:
        raise ProbeCatalogError(f"{context}.id is not a required probe: {probe_id}")
    if not _MODULE_PATTERN.fullmatch(module):
        raise ProbeCatalogError(f"{context}.module has invalid syntax: {module}")
    if not _ENVIRONMENT_PATTERN.fullmatch(environment):
        raise ProbeCatalogError(
            f"{context}.environment has invalid syntax: {environment}"
        )
    if not isinstance(standards, list) or not standards or not all(
        isinstance(item, str) and item.strip() for item in standards
    ):
        raise ProbeCatalogError(
            f"{context}.standards must be a non-empty list of strings"
        )

    return ProbeSpec(
        id=probe_id,
        module=module,
        environment=environment,
        standards=tuple(standards),
        claim=claim,
    )


def load_probe_catalog(path: Path | str) -> ProbeCatalog:
    """Load the complete probe inventory and reject missing or duplicate gates."""

    catalog_path = Path(path)
    try:
        with catalog_path.open("rb") as handle:
            raw = tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ProbeCatalogError(f"Cannot load probe catalog {catalog_path}: {exc}") from exc

    if set(raw) != {"catalog_version", "probes"}:
        raise ProbeCatalogError(
            "Probe catalog must contain only catalog_version and probes"
        )
    if raw["catalog_version"] != 1:
        raise ProbeCatalogError(
            f"Unsupported probe catalog version: {raw['catalog_version']}"
        )
    entries = raw["probes"]
    if not isinstance(entries, list):
        raise ProbeCatalogError("Probe catalog probes must be an array")

    parsed = [_parse_probe(entry, index) for index, entry in enumerate(entries)]
    probes: dict[str, ProbeSpec] = {}
    for probe in parsed:
        if probe.id in probes:
            raise ProbeCatalogError(f"Duplicate probe ID: {probe.id}")
        probes[probe.id] = probe

    missing = sorted(set(_PROBE_IDS) - set(probes))
    extra = sorted(set(probes) - set(_PROBE_IDS))
    if missing or extra or len(probes) != len(_PROBE_IDS):
        raise ProbeCatalogError(
            f"Probe catalog must contain each required probe once; "
            f"missing={missing}, extra={extra}"
        )
    return ProbeCatalog(version=1, probes=probes)
