"""Official SpaceTx schema validation and starfish loading probe."""

from __future__ import annotations

from typing import Any, Mapping, Sequence, Union

from ist_agent.compat.common import (
    ProbeContext,
    run_probe_cli,
    sha256_file,
    write_directory_manifest,
)


def execute(context: ProbeContext) -> dict[str, Any]:
    import numpy as np
    from slicedimage import ImageFormat
    from starfish import Codebook, Experiment
    from starfish.experiment.builder import FetchedTile, TileFetcher, write_experiment_json
    from starfish.core.spacetx_format import validate_sptx
    from starfish.types import Axes, Coordinates, CoordinateValue

    class SyntheticTile(FetchedTile):
        def __init__(self, round_label: int, ch_label: int, zplane_label: int) -> None:
            self.round_label = round_label
            self.ch_label = ch_label
            self.zplane_label = zplane_label

        @property
        def shape(self) -> Mapping[Axes, int]:
            return {Axes.Y: 8, Axes.X: 10}

        @property
        def coordinates(
            self,
        ) -> Mapping[Union[str, Coordinates], CoordinateValue]:
            return {
                Coordinates.X: (0.0, 1.08),
                Coordinates.Y: (0.0, 0.864),
                Coordinates.Z: (self.zplane_label * 1.5, (self.zplane_label + 1) * 1.5),
            }

        def tile_data(self) -> np.ndarray:
            base = self.round_label * 1000 + self.ch_label * 100 + self.zplane_label * 10
            return base + np.arange(80, dtype=np.uint16).reshape((8, 10))

    class SyntheticFetcher(TileFetcher):
        def get_tile(
            self,
            fov_id: int,
            round_label: int,
            ch_label: int,
            zplane_label: int,
        ) -> FetchedTile:
            if fov_id != 0:
                raise ValueError(f"Unexpected FOV: {fov_id}")
            return SyntheticTile(round_label, ch_label, zplane_label)

    experiment_root = context.work_dir / "experiment"
    experiment_root.mkdir()
    write_experiment_json(
        str(experiment_root),
        fov_count=1,
        tile_format=ImageFormat.TIFF,
        primary_image_dimensions={Axes.ROUND: 2, Axes.CH: 2, Axes.ZPLANE: 2},
        aux_name_to_dimensions={},
        primary_tile_fetcher=SyntheticFetcher(),
        default_shape={Axes.Y: 8, Axes.X: 10},
    )
    codebook = Codebook.from_code_array(
        [
            {
                "target": "GeneA",
                "codeword": [
                    {"r": 0, "c": 0, "v": 1},
                    {"r": 1, "c": 1, "v": 1},
                ],
            },
            {
                "target": "Blank-1",
                "codeword": [
                    {"r": 0, "c": 1, "v": 1},
                    {"r": 1, "c": 0, "v": 1},
                ],
            },
        ]
    )
    codebook.to_json(str(experiment_root / "codebook.json"))
    experiment_json = experiment_root / "experiment.json"
    source_digest = sha256_file(experiment_json)

    valid = validate_sptx.validate(str(experiment_json))
    context.check(
        "official-spacetx-schema-validation",
        valid is True,
        observed=valid,
        expected=True,
    )
    loaded = Experiment.from_json(str(experiment_json))
    field = loaded.fov()
    primary = field.get_image("primary")
    array = primary.xarray
    context.check(
        "starfish-loads-cyclic-image",
        tuple(array.shape) == (2, 2, 2, 8, 10),
        observed={"dims": list(array.dims), "shape": list(array.shape)},
        expected={"dims": ["r", "c", "z", "y", "x"], "shape": [2, 2, 2, 8, 10]},
    )
    context.check(
        "starfish-loads-codebook",
        set(loaded.codebook.target.values.tolist()) == {"GeneA", "Blank-1"}
        and loaded.codebook.sizes[Axes.ROUND.value] == 2
        and loaded.codebook.sizes[Axes.CH.value] == 2,
        observed={
            "targets": loaded.codebook.target.values.tolist(),
            "sizes": dict(loaded.codebook.sizes),
        },
        expected={"targets": ["GeneA", "Blank-1"], "rounds": 2, "channels": 2},
    )
    context.check(
        "manifest-immutability",
        sha256_file(experiment_json) == source_digest,
        observed=sha256_file(experiment_json),
        expected=source_digest,
    )

    manifest_path = context.work_dir / "spacetx-manifest.json"
    write_directory_manifest(experiment_root, manifest_path)
    context.record_artifact(manifest_path, media_type="application/json")
    return {
        "experiment_version": loaded.extras.get("version", "declared in experiment.json"),
        "axes": ["round", "channel", "z", "y", "x"],
        "shape": [2, 2, 2, 8, 10],
        "targets": 2,
        "validator": "starfish official SpaceTx JSON schemas",
        "known_profile_gaps": [
            "SpaceTx cannot distinguish an explicit forbidden zero from an unspecified codebook cell.",
            "The documented SpaceTx tile limit still requires a separate 3072-pixel STATES strategy.",
        ],
    }


def main(argv: Sequence[str] | None = None) -> int:
    return run_probe_cli(
        "spacetx",
        execute,
        distributions=("numpy", "slicedimage", "starfish"),
        argv=argv,
    )


if __name__ == "__main__":
    raise SystemExit(main())
