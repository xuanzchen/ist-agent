"""Shared, read-only inputs for memory-experiment runs (docs/DESIGN.md, "Memory experiment").

    python experiments/memory/prepare.py TASK.yaml [TASK.yaml ...]

Copies the raw images of each task's sample and fields of view from the lab share into
.local/experiments/data/<sample>/01_data (once; later tasks reuse them) and checks out the
pipeline at the contract's revision in .local/experiments/native-<revision>. Both are made
read-only, so neither a session nor the jobs it submits can change them. Run inside Slurm.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
EXP = ROOT / '.local/experiments'


def load_task(path: Path) -> dict:
    """A task file, merged over the file its `base` key names (paths relative to the task)."""
    task = yaml.safe_load(Path(path).read_text())
    if task.get('base'):
        base = load_task(Path(path).parent / task.pop('base'))
        task = {**base, **task}
    return task


def lock(path: Path):
    subprocess.run(['chmod', '-R', 'a-w', str(path)], check=True)


def unlock(path: Path):
    subprocess.run(['chmod', '-R', 'u+w', str(path)], check=True)


def native(revision: str, clone: Path) -> Path:
    target = EXP / f'native-{revision[:7]}'
    if not target.exists():
        subprocess.run(['git', 'clone', '-q', str(clone), str(target)], check=True)
        subprocess.run(['git', '-C', str(target), 'checkout', '-q', revision], check=True)
        lock(target)
    return target


def data(sample: str, fovs: list[str], raw_root: Path, folder: str | None = None) -> Path:
    """Copy these fields of view into EXP/data/<folder>/01_data (folder: the sample, or a task's data_folder)."""
    source, target = raw_root / sample / '01_data', EXP / 'data' / (folder or sample) / '01_data'
    target.mkdir(parents=True, exist_ok=True)
    unlock(target)
    for item in source.iterdir():
        if item.is_file():
            shutil.copy2(item, target / item.name)           # gene list, codebook
            continue
        for fov in fovs:
            if (item / fov).is_dir() and not (target / item.name / fov).exists():
                (target / item.name).mkdir(exist_ok=True)
                shutil.copytree(item / fov, target / item.name / fov)
    lock(target)
    return target


def main():
    for path in sys.argv[1:]:
        task = load_task(Path(path))
        contract = yaml.safe_load((ROOT / 'contracts' / task['pipeline'] / 'pipeline.yaml').read_text())
        print(native(contract['source']['revision'], ROOT / task['clone']))
        print(data(task['sample'], task['fovs'], Path(task['raw_root']), task.get('data_folder')))


if __name__ == '__main__':
    main()
