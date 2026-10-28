"""Install a generated or updated contract into contracts/ and commit it.

    python install_contract.py WORKDIR [--accept "reason"] [--no-commit]

WORKDIR is the orchestrator's work folder. The contract must pass the format check against its
source, and the run must have ended with the checks clean and no audit finding open; otherwise
`--accept` installs it anyway and the reason goes into the commit. contracts/<pipeline id> is
replaced by the new contract, and one commit says which revision it describes (and, for an
update, which revision it came from), its size, the generation's cost and what became of the
audit findings. After an update, memory entries citing source files the update changed get a
`recheck` note, since what they say may no longer hold. Pushing stays with the user.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'packages/iST/mcp'))
from contract import KINDS, as_list, citations          # noqa: E402
from validate import structure                           # noqa: E402

CLEAN = 'checks clean and no audit finding open'


def mark_memory(memory_file: Path, changed: set[str], old: str, new: str) -> list[str]:
    """Add a recheck note to experience whose cited source files changed; return their ids."""
    if not memory_file.is_file():
        return []
    doc = yaml.safe_load(memory_file.read_text()) or {}
    marked = []
    for entry in as_list(doc.get('experience')):
        files = {path for path, _, _ in citations(entry.get('source'))} | \
                {str(p.get('script')) for p in as_list(entry.get('when')) if isinstance(p, dict) and p.get('script')}
        hit = sorted(files & changed)
        if hit:
            entry['recheck'] = f"code changed in {', '.join(hit)} between {old[:12]} and {new[:12]}; check this still holds"
            marked.append(entry.get('id'))
    if marked:
        header = ''.join(line for line in memory_file.read_text().splitlines(True) if line.startswith('#'))
        memory_file.write_text(header + yaml.safe_dump(doc, sort_keys=False, allow_unicode=True, width=100))
    return marked


def install(workdir: Path, repo: Path, accept: str | None = None, commit: bool = True) -> dict:
    workdir = workdir.resolve()
    task = yaml.safe_load((workdir / 'task.yaml').read_text())
    contract, source = workdir / 'contract', Path(task['source']).resolve()
    errors, _, recs = structure(contract, source)
    if errors:
        raise SystemExit(f'the contract does not pass the format check ({len(errors)} errors), e.g. {errors[0]}')
    report = yaml.safe_load((workdir / 'report.yaml').read_text()) if (workdir / 'report.yaml').exists() else {}
    if report.get('stop') != CLEAN and not accept:
        raise SystemExit(f"the run stopped with {report.get('stop')!r}, not {CLEAN!r}; pass --accept with a reason to install it")
    pipeline = recs['pipeline']
    target = repo / 'contracts' / pipeline['id']
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(contract, target)
    state = json.loads((workdir / 'state.json').read_text()) if (workdir / 'state.json').exists() else {}
    update = state.get('update') or {}
    new = str((pipeline.get('source') or {}).get('revision', ''))
    marked = []
    if update and (workdir / 'changes/index.yaml').exists():
        changed = {c.get('old') for c in yaml.safe_load((workdir / 'changes/index.yaml').read_text()) if c.get('old')}
        marked = mark_memory(repo / 'memory' / f"{pipeline['id']}.yaml", changed, update['old'], new)
    findings = report.get('findings') or {}
    subject = (f"contracts({pipeline['id']}): update {update['old'][:7]} -> {new[:7]}" if update
               else f"contracts({pipeline['id']}): revised after a guide change" if state.get('revise')
               else f"contracts({pipeline['id']}): generated from {new[:7]}")
    body = [f"{pipeline.get('name', pipeline['id'])} at {new}.",
            'Records: ' + ', '.join(f'{len(recs[k])} {k}' for k in KINDS) + '.',
            f"Generation: {report.get('usd', '?')} dollars, stop: {report.get('stop', '?')}.",
            'Audit findings: ' + ', '.join(f'{v} {k}' for k, v in findings.items() if v) + '.' if any(findings.values()) else '']
    if update:
        body.append(f"Update: {update.get('affected_records')} of {update.get('total_records')} records affected.")
    if state.get('revise') and task.get('revise_note'):
        body.append(f"Revision: {task['revise_note']}")
    if marked:
        body.append(f"Memory entries to recheck: {', '.join(marked)}.")
    if accept:
        body.append(f'Installed although not clean: {accept}')
    message = subject + '\n\n' + '\n'.join(line for line in body if line) + '\n'
    if commit:
        paths = [str(target.relative_to(repo))] + ([f"memory/{pipeline['id']}.yaml"] if marked else [])
        subprocess.run(['git', '-C', str(repo), 'add', '-A', '--', *paths], check=True)
        subprocess.run(['git', '-C', str(repo), 'commit', '-q', '-m', message], check=True)
    return {'installed': str(target), 'subject': subject, 'memory_rechecks': marked, 'message': message}


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('workdir', type=Path)
    parser.add_argument('--accept', help='install although the run did not end clean, for this reason')
    parser.add_argument('--no-commit', action='store_true')
    args = parser.parse_args()
    result = install(args.workdir, ROOT, args.accept, not args.no_commit)
    print(result['message'])


if __name__ == '__main__':
    main()
