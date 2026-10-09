"""Check every contract against its pipeline's upstream repository (code only, no model).

    python check_updates.py [--contracts DIR] [--out DIR] [--no-fetch]

For each contract the repository's local clone (config/external-repositories.tsv) is fetched and
the contract's revision compared with the upstream head. When they differ, OUT/<pipeline>.yaml
gets the new commits, what the change touches (contract_diff.impact), whether it would be an
update or a full regeneration, and a rough cost; OUT/summary.log gets one line. The user decides
whether to update. Run it inside a Slurm job with network access.
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from contract_diff import git, impact          # noqa: E402

GENERATION_USD = 75          # run o3, a full Auto_starFinder generation


def clones() -> list[tuple[Path, str]]:
    rows = []
    for line in (ROOT / 'config/external-repositories.tsv').read_text().splitlines():
        if line.strip() and not line.startswith('#'):
            path, url = line.split('\t')[:2]
            rows.append((ROOT / '.local' / path, url))
    return rows


def name_of(url: str) -> str:
    return url.rstrip('/').split('/')[-1].split(':')[-1].removesuffix('.git')


def clone_for(repository: str) -> Path | None:
    """The clone of this repository (by URL, else by folder name), not a pinned copy such as X-514ce35."""
    def same(a: str, b: str) -> bool:
        return name_of(a).lower() == name_of(b).lower() and a.split('github.com')[-1].strip(':/').removesuffix('.git').lower() \
            == b.split('github.com')[-1].strip(':/').removesuffix('.git').lower()
    rows = clones()
    by_url = [path for path, url in rows if '/' in repository and same(url, repository)]
    by_name = [path for path, _ in rows if path.name == name_of(repository)]
    for path in sorted(by_url, key=lambda p: len(p.name)) + by_name:     # the shortest name is the unpinned clone
        return path
    return None


def upstream_head(clone: Path) -> str:
    for ref in ('origin/HEAD', 'origin/main', 'origin/master'):
        try:
            return git(clone, 'rev-parse', ref).strip()
        except RuntimeError:
            continue
    raise RuntimeError(f'{clone}: no origin/HEAD, origin/main or origin/master')


def estimate(plan: dict) -> float:
    """Rough model cost: about $1.5 per entry to update, $0.5 per issue to re-read, $3 for checks."""
    if plan['full_regeneration']:
        return GENERATION_USD
    return round(3 + 1.5 * (len(plan['entries']['changed']) + len(plan['entries']['deleted']))
                 + 0.5 * len(plan['issues']['touched']), 1)


def check(contract: Path, fetch: bool) -> dict:
    meta = yaml.safe_load((contract / 'pipeline.yaml').read_text())
    source = meta.get('source') or {}
    clone = clone_for(str(source.get('repository', '')))
    if clone is None or not (clone / '.git').exists():
        return {'pipeline': meta.get('id'), 'status': f"no local clone for repository {source.get('repository')!r}"}
    if fetch:
        git(clone, 'fetch', '-q', 'origin')
    head, revision = upstream_head(clone), str(source.get('revision', ''))
    result = {'pipeline': meta.get('id'), 'contract': str(contract), 'clone': str(clone), 'contract_revision': revision,
              'upstream_head': head, 'checked': dt.datetime.now().isoformat(timespec='minutes')}
    if head.startswith(revision) or revision.startswith(head):
        return {**result, 'status': 'up to date'}
    plan = impact(contract, clone, head)
    commits = git(clone, 'log', '--format=%h %ad %s', '--date=short', f'{revision}..{head}').splitlines()
    return {**result, 'status': 'full regeneration needed' if plan['full_regeneration'] else 'update available',
            'commits': commits,
            'touches': {'entries': len(plan['entries']['changed']) + len(plan['entries']['deleted']),
                        'issues to re-read': len(plan['issues']['touched']),
                        'citations moved by code': len(plan['issues']['moved']),
                        'config keys added/removed/changed': [len(plan['config'][k]) for k in ('added', 'removed', 'changed')],
                        'new scripts': len(plan['new_files'])},
            'affected_records': f"{plan['affected_records']} of {plan['total_records']} ({plan['share']:.0%})",
            'estimated_usd': estimate(plan), 'plan': {k: v for k, v in plan.items() if k != 'files'}}


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--contracts', type=Path, default=ROOT / 'docs/drafts/contracts')
    parser.add_argument('--out', type=Path, default=ROOT / '.local/updates')
    parser.add_argument('--no-fetch', action='store_true')
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    for contract in sorted(p.parent for p in args.contracts.glob('*/pipeline.yaml')):
        try:
            result = check(contract, not args.no_fetch)
        except RuntimeError as error:
            result = {'pipeline': contract.name, 'status': f'check failed: {error}'}
        (args.out / f"{result['pipeline']}.yaml").write_text(yaml.safe_dump(result, sort_keys=False, width=110))
        line = (f"{dt.date.today()} {result['pipeline']}: {result['status']}"
                + (f"; {len(result['commits'])} commits, {result['affected_records']} records, about "
                   f"${result['estimated_usd']}" if 'commits' in result else ''))
        with (args.out / 'summary.log').open('a') as log:
            log.write(line + '\n')
        print(line)


if __name__ == '__main__':
    main()
