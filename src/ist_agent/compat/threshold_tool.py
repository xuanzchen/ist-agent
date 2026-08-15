"""Deterministic threshold method used only by the tool-contract probe."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Sequence


def main(argv: Sequence[str] | None = None) -> int:
    import numpy as np

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--threshold", required=True, type=float)
    args = parser.parse_args(argv)

    image = np.load(args.input, allow_pickle=False)
    result = (image >= args.threshold).astype(np.uint8)
    np.save(args.output, result, allow_pickle=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
