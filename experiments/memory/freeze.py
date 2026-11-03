"""Freeze a learned memory for the test phase: a read-only copy with a manifest.

    python experiments/memory/freeze.py LEARNED_DIR NAME

Writes .local/experiments/memory/frozen-NAME/ (the memory files, read-only) and its
manifest.yaml (sha256 of every file, the entry ids of each pipeline, the date). The test phase
reads only the frozen copy; the manifest is published with the results (docs/DESIGN.md, Evaluation).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import shutil
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


def main():
    learned, name = Path(sys.argv[1]).resolve(), sys.argv[2]
    target = ROOT / '.local/experiments/memory' / f'frozen-{name}'
    if target.exists():
        sys.exit(f'{target} exists; a frozen memory never changes, choose another name')
    shutil.copytree(learned, target)
    files = sorted(p for p in target.glob('*.yaml'))
    manifest = {'from': str(learned), 'frozen': dt.datetime.now().isoformat(timespec='seconds'),
                'files': {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in files},
                'entries': {p.stem: [e.get('id') for e in (yaml.safe_load(p.read_text()) or {}).get('experience') or []]
                            for p in files}}
    manifest['hash'] = hashlib.sha256(yaml.safe_dump(manifest['files']).encode()).hexdigest()[:16]
    (target / 'manifest.yaml').write_text(yaml.safe_dump(manifest, sort_keys=False))
    subprocess.run(['chmod', '-R', 'a-w', str(target)], check=True)
    print(f"{target}: {sum(len(v) for v in manifest['entries'].values())} entries, hash {manifest['hash']}")


if __name__ == '__main__':
    main()
