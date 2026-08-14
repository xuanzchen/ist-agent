"""Relocatable logical dataset catalog and site-local path resolution.

The catalog deliberately does not model scientific acquisition metadata. It
indexes immutable inputs and their lineage; community standards and validated
profiles own microscopy, cyclic-assay, spatial, table, and provenance fields.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Iterable, Mapping, Sequence


_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._/-]*$")
_BINDING_PATTERN = re.compile(r"^[a-z][a-z0-9_]*$")
_LAYERS = frozenset({"S0", "S1", "S2", "S3", "S4", "S5"})
_ROLES = frozenset(
    {
        "remote_record",
        "source_mirror",
        "producer_reference",
        "expert_reference",
        "silver_reference",
        "benchmark_package",
        "tiny_fixture",
    }
)
_AVAILABILITY = frozenset({"available", "planned"})
_ASSET_FIELDS = frozenset(
    {
        "id",
        "binding",
        "layer",
        "role",
        "availability",
        "read_only",
        "description",
        "evidence",
        "derived_from",
    }
)


class RegistryError(ValueError):
    """Raised when a catalog or site binding violates its contract."""


@dataclass(frozen=True)
class DatasetAsset:
    """Logical identity and lineage for one immutable input asset."""

    id: str
    binding: str | None
    layer: str
    role: str
    availability: str
    read_only: bool
    description: str
    evidence: str
    derived_from: tuple[str, ...]


@dataclass(frozen=True)
class DatasetCatalog:
    """Validated collection of logical dataset assets."""

    version: int
    assets: Mapping[str, DatasetAsset]

    def get(self, asset_id: str) -> DatasetAsset:
        try:
            return self.assets[asset_id]
        except KeyError as exc:
            raise RegistryError(f"Unknown dataset asset: {asset_id}") from exc


@dataclass(frozen=True)
class SiteRegistry:
    """Site-local mapping from binding keys to absolute roots."""

    version: int
    bindings: Mapping[str, Path]


@dataclass(frozen=True)
class ResolvedAsset:
    """Logical asset paired with its site-local, read-only root."""

    asset: DatasetAsset
    root: Path


def _load_toml(path: Path) -> dict[str, Any]:
    try:
        with path.open("rb") as handle:
            return tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise RegistryError(f"Cannot load TOML file {path}: {exc}") from exc


def _require_string(value: Any, field: str, context: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise RegistryError(f"{context}.{field} must be a non-empty string")
    return value


def _validate_relative_evidence(value: str, context: str) -> None:
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts:
        raise RegistryError(
            f"{context}.evidence must be a portable repository-relative path"
        )


def _parse_asset(raw: Mapping[str, Any], index: int) -> DatasetAsset:
    context = f"assets[{index}]"
    unknown = set(raw) - _ASSET_FIELDS
    if unknown:
        raise RegistryError(f"{context} has unknown fields: {sorted(unknown)}")

    asset_id = _require_string(raw.get("id"), "id", context)
    if not _ID_PATTERN.fullmatch(asset_id):
        raise RegistryError(f"{context}.id has invalid syntax: {asset_id}")

    layer = _require_string(raw.get("layer"), "layer", context)
    if layer not in _LAYERS:
        raise RegistryError(f"{context}.layer must be one of {sorted(_LAYERS)}")

    role = _require_string(raw.get("role"), "role", context)
    if role not in _ROLES:
        raise RegistryError(f"{context}.role must be one of {sorted(_ROLES)}")

    availability = _require_string(
        raw.get("availability"), "availability", context
    )
    if availability not in _AVAILABILITY:
        raise RegistryError(
            f"{context}.availability must be one of {sorted(_AVAILABILITY)}"
        )

    read_only = raw.get("read_only")
    if read_only is not True:
        raise RegistryError(f"{context}.read_only must be true for input assets")

    binding_value = raw.get("binding")
    binding: str | None
    if binding_value is None:
        binding = None
    else:
        binding = _require_string(binding_value, "binding", context)
        if not _BINDING_PATTERN.fullmatch(binding):
            raise RegistryError(f"{context}.binding has invalid syntax: {binding}")

    if availability == "available" and binding is None:
        raise RegistryError(f"{context} is available but has no site binding key")
    if availability == "planned" and binding is not None:
        raise RegistryError(f"{context} is planned and must not claim a site binding")

    description = _require_string(raw.get("description"), "description", context)
    evidence = _require_string(raw.get("evidence"), "evidence", context)
    _validate_relative_evidence(evidence, context)

    derived_value = raw.get("derived_from")
    if not isinstance(derived_value, list) or not all(
        isinstance(item, str) and item for item in derived_value
    ):
        raise RegistryError(f"{context}.derived_from must be a list of asset IDs")

    return DatasetAsset(
        id=asset_id,
        binding=binding,
        layer=layer,
        role=role,
        availability=availability,
        read_only=True,
        description=description,
        evidence=evidence,
        derived_from=tuple(derived_value),
    )


def _validate_lineage(assets: Mapping[str, DatasetAsset]) -> None:
    for asset in assets.values():
        for parent in asset.derived_from:
            if parent not in assets:
                raise RegistryError(f"{asset.id} references unknown parent {parent}")
            if parent == asset.id:
                raise RegistryError(f"{asset.id} cannot derive from itself")

    state: dict[str, int] = {}

    def visit(asset_id: str, stack: tuple[str, ...]) -> None:
        marker = state.get(asset_id, 0)
        if marker == 2:
            return
        if marker == 1:
            cycle = " -> ".join((*stack, asset_id))
            raise RegistryError(f"Dataset lineage contains a cycle: {cycle}")
        state[asset_id] = 1
        for parent in assets[asset_id].derived_from:
            visit(parent, (*stack, asset_id))
        state[asset_id] = 2

    for asset_id in assets:
        visit(asset_id, ())


def load_catalog(path: Path | str) -> DatasetCatalog:
    """Load and validate the portable logical dataset catalog."""

    catalog_path = Path(path)
    raw = _load_toml(catalog_path)
    if set(raw) != {"catalog_version", "assets"}:
        raise RegistryError(
            "Dataset catalog top level must contain only catalog_version and assets"
        )
    version = raw.get("catalog_version")
    if version != 1:
        raise RegistryError(f"Unsupported dataset catalog version: {version}")
    entries = raw.get("assets")
    if not isinstance(entries, list) or not entries:
        raise RegistryError("Dataset catalog assets must be a non-empty array")

    parsed = [_parse_asset(entry, index) for index, entry in enumerate(entries)]
    assets: dict[str, DatasetAsset] = {}
    bindings: set[str] = set()
    for asset in parsed:
        if asset.id in assets:
            raise RegistryError(f"Duplicate dataset asset ID: {asset.id}")
        if asset.binding is not None and asset.binding in bindings:
            raise RegistryError(f"Duplicate site binding key: {asset.binding}")
        assets[asset.id] = asset
        if asset.binding is not None:
            bindings.add(asset.binding)

    _validate_lineage(assets)
    return DatasetCatalog(version=version, assets=assets)


def load_site_registry(
    path: Path | str, *, require_exists: bool = False
) -> SiteRegistry:
    """Load site-local absolute roots without changing any referenced asset."""

    registry_path = Path(path)
    raw = _load_toml(registry_path)
    if set(raw) != {"registry_version", "bindings"}:
        raise RegistryError(
            "Site registry top level must contain only registry_version and bindings"
        )
    version = raw.get("registry_version")
    if version != 1:
        raise RegistryError(f"Unsupported site registry version: {version}")
    raw_bindings = raw.get("bindings")
    if not isinstance(raw_bindings, dict):
        raise RegistryError("Site registry bindings must be a table")

    bindings: dict[str, Path] = {}
    for key, value in raw_bindings.items():
        if not _BINDING_PATTERN.fullmatch(key):
            raise RegistryError(f"Invalid site binding key: {key}")
        if not isinstance(value, dict) or set(value) != {"root"}:
            raise RegistryError(f"Binding {key} must contain only an absolute root")
        root_value = _require_string(value.get("root"), "root", f"bindings.{key}")
        root = Path(root_value)
        if not root.is_absolute() or ".." in root.parts:
            raise RegistryError(f"Binding {key} root must be an absolute normalized path")
        if require_exists and not root.is_dir():
            raise RegistryError(f"Binding {key} root is not an existing directory: {root}")
        bindings[key] = root

    return SiteRegistry(version=version, bindings=bindings)


def resolve_asset(
    catalog: DatasetCatalog,
    registry: SiteRegistry,
    asset_id: str,
    *,
    require_exists: bool = True,
) -> ResolvedAsset:
    """Resolve one available asset without reading or writing its contents."""

    asset = catalog.get(asset_id)
    if asset.availability != "available" or asset.binding is None:
        raise RegistryError(f"Dataset asset is not currently available: {asset_id}")
    try:
        root = registry.bindings[asset.binding]
    except KeyError as exc:
        raise RegistryError(
            f"Site registry has no binding for {asset.id}: {asset.binding}"
        ) from exc
    if require_exists and not root.is_dir():
        raise RegistryError(f"Dataset root is not an existing directory: {root}")
    return ResolvedAsset(asset=asset, root=root)


def resolve_available_assets(
    catalog: DatasetCatalog,
    registry: SiteRegistry,
    *,
    require_exists: bool = True,
) -> tuple[ResolvedAsset, ...]:
    """Resolve every available catalog asset in deterministic order."""

    return tuple(
        resolve_asset(catalog, registry, asset_id, require_exists=require_exists)
        for asset_id in sorted(catalog.assets)
        if catalog.assets[asset_id].availability == "available"
    )


def _summary(resolved: Iterable[ResolvedAsset]) -> dict[str, Any]:
    assets = list(resolved)
    return {
        "status": "passed",
        "resolved_assets": len(assets),
        "assets": [
            {
                "id": item.asset.id,
                "layer": item.asset.layer,
                "role": item.asset.role,
                "read_only": item.asset.read_only,
                "root": str(item.root),
            }
            for item in assets
        ],
    }


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--catalog", type=Path, default=Path("config/datasets.toml")
    )
    parser.add_argument(
        "--site-registry",
        type=Path,
        default=(
            Path(os.environ["IST_AGENT_SITE_REGISTRY"])
            if "IST_AGENT_SITE_REGISTRY" in os.environ
            else None
        ),
    )
    parser.add_argument("--require-exists", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.site_registry is None:
        raise RegistryError(
            "Provide --site-registry or set IST_AGENT_SITE_REGISTRY"
        )
    catalog = load_catalog(args.catalog)
    registry = load_site_registry(
        args.site_registry, require_exists=args.require_exists
    )
    resolved = resolve_available_assets(
        catalog, registry, require_exists=args.require_exists
    )
    print(json.dumps(_summary(resolved), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
