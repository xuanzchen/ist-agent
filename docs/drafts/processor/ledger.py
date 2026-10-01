#!/usr/bin/env python3
"""Run ledger: the durable submission record a native pipeline does not keep.

All contract interpretation lives in contract.py, which is pipeline-agnostic. This file adds
only the ledger itself: freezing a run identity, recording receipts, and judging completion by
expected artifacts rather than by scheduler state. Scope units are enumerated by the mechanism
the contract declares, so nothing here knows what a "Position" or a "FOV" is.

Every ledger event is also an M2 (experiential memory) record, appended as JSONL.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import contract as K                                                   # noqa: E402
from preflight import run as run_preflight                             # noqa: E402


def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def digest(text):
    return 'sha256:' + hashlib.sha256(text.encode()).hexdigest()[:16]


def freeze_scopes(ctx, unit):
    """Enumerate every declared scope once; this listing is part of run identity."""
    out, problems = {}, {}
    for key in ctx.scope_keys:
        try:
            out[key] = ctx.scope(unit, key)
        except K.Unsupported as error:
            problems[key] = str(error)
    return out, problems


def expected(ctx, unit, stage, instances):
    rows = []
    for aid in K.stage_outputs(ctx.contract, stage):
        art = ctx.artifact(aid) or {}
        pattern, unresolved = ctx.artifact_pattern(unit, art)
        if pattern is None:
            rows.append({'artifact': aid, 'resolved': False,
                         'reason': f"{art.get('kind', 'artifact')} has no path; not checkable on disk"})
            continue
        missing_scope = [k for k in (art.get('scope') or []) if k not in instances]
        if missing_scope:
            rows.append({'artifact': aid, 'resolved': False,
                         'reason': f'scope {missing_scope} could not be enumerated'})
            continue
        for bound, path in K.expand_scope(pattern, art.get('scope'), instances):
            rows.append({'artifact': aid, 'scope': art.get('scope'), 'bound': bound,
                         'path': path, 'glob': '*' in path or bool(unresolved),
                         'unresolved': unresolved, 'resolved': True})
    return rows


# --- commands --------------------------------------------------------------

def cmd_init(args):
    ctx = K.Ctx.open(args.contract, args.config, args.data_root)
    contract = ctx.contract
    report = run_preflight(args.contract, args.memory, args.config, args.data_root)
    if report['blocked'] and not args.force:
        print('refusing to open a run: blocking preflight gates ' + ', '.join(report['blocked']))
        print('  rerun preflight.py for detail, or pass --force to record an override')
        return 2

    instances, problems = freeze_scopes(ctx, args.unit)
    values = ctx.values(args.unit)
    run = {
        'run_id': args.run_id, 'opened': now(),
        'pipeline': contract.get('pipeline', {}).get('name'),
        'source_revision': contract.get('pipeline', {}).get('source', {}).get('revision'),
        'contract': {'path': str(args.contract), 'digest': digest(Path(args.contract).read_text())},
        'memory': ({'path': str(args.memory), 'digest': digest(Path(args.memory).read_text())}
                   if args.memory else None),
        'config': {'path': str(args.config), 'unit': args.unit,
                   'effective_digest': digest(json.dumps(values, sort_keys=True))},
        'scopes': {k: {'count': len(v), 'instances': v} for k, v in instances.items()},
        'scope_problems': problems,
        'preflight': {'blocked': report['blocked'], 'forced': bool(args.force)},
        'submissions': [],
    }
    out = Path(args.ledger)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(run, indent=2) + '\n')
    emit(args, {'kind': 'run_opened', 'run': args.run_id, 'blocked': report['blocked'],
                'forced': bool(args.force),
                'scopes': {k: len(v) for k, v in instances.items()}})
    print(f"opened run {args.run_id}: {run['pipeline']} @ {run['source_revision']}")
    print(f"  effective config {run['config']['effective_digest']}  unit {args.unit}")
    for key, value in instances.items():
        print(f"  frozen scope {key}: {len(value)} instance(s)")
    for key, reason in problems.items():
        print(f"  scope {key} NOT frozen: {reason}")
    return 0


def cmd_record(args):
    run = json.loads(Path(args.ledger).read_text())
    receipt = {'recorded': now(), 'stage': args.stage, 'job_id': args.job_id,
               'array': args.array, 'offset': args.offset, 'command': args.command}
    run['submissions'].append(receipt)
    Path(args.ledger).write_text(json.dumps(run, indent=2) + '\n')
    emit(args, {'kind': 'submission', 'run': run['run_id'], **receipt})
    print(f"recorded {args.stage} job {args.job_id}")
    return 0


def _instances(args, ctx):
    """Prefer the listing frozen at init; fall back to enumerating now."""
    if Path(args.ledger).exists():
        run = json.loads(Path(args.ledger).read_text())
        if run.get('scopes'):
            return {k: v['instances'] for k, v in run['scopes'].items()}, run
    frozen, _ = freeze_scopes(ctx, args.unit)
    return frozen, {}


def cmd_expect(args):
    ctx = K.Ctx.open(args.contract, args.config)
    instances, _ = _instances(args, ctx)
    rows = expected(ctx, args.unit, args.stage, instances)
    for row in rows:
        if not row['resolved']:
            print(f"  [unresolvable] {row['artifact']}: {row['reason']}")
    checkable = [r for r in rows if r['resolved']]
    sizes = ', '.join(f'{k}={len(v)}' for k, v in instances.items())
    print(f"stage {args.stage}: {len(checkable)} expected artifact instance(s)  [{sizes}]")
    for row in checkable[:args.limit]:
        print(f"  {row['artifact']:26s} {row['path']}")
    if len(checkable) > args.limit:
        print(f"  ... {len(checkable) - args.limit} more")
    return 0


def cmd_reconcile(args):
    ctx = K.Ctx.open(args.contract, args.config)
    instances, run = _instances(args, ctx)
    summary, total_missing = [], 0
    for stage in args.stages:
        rows = [r for r in expected(ctx, args.unit, stage, instances) if r['resolved']]
        present, missing = [], []
        for row in rows:
            hits = sorted(Path('/').glob(row['path'].lstrip('/'))) if row['glob'] \
                else ([Path(row['path'])] if Path(row['path']).exists() else [])
            (present if hits else missing).append(row)
        incomplete = sorted({json.dumps(m['bound'], sort_keys=True) for m in missing if m['bound']})
        summary.append({'stage': stage, 'expected': len(rows), 'present': len(present),
                        'missing': len(missing), 'incomplete_units': incomplete})
        total_missing += len(missing)
    for s in summary:
        mark = 'complete' if s['missing'] == 0 else f"INCOMPLETE ({s['missing']} missing)"
        print(f"  {s['stage']:14s} {s['present']:5d}/{s['expected']:<5d} {mark}")
        for unit in s['incomplete_units'][:6]:
            print(f"                 {unit}")
        if len(s['incomplete_units']) > 6:
            print(f"                 ... +{len(s['incomplete_units']) - 6} more")
    emit(args, {'kind': 'coverage', 'run': run.get('run_id'), 'by_stage': summary})
    print('  => ' + ('all stages complete by artifact' if not total_missing
                     else f'{total_missing} artifact instance(s) missing'))
    return 1 if total_missing else 0


def emit(args, record):
    if not getattr(args, 'm2', None):
        return
    path = Path(args.m2)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a') as handle:
        handle.write(json.dumps({'ts': now(), 'kind_of_memory': 'M2', **record}) + '\n')


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument('--ledger', required=True)
    p.add_argument('--m2', help='append every event to this JSONL as experiential memory')
    sub = p.add_subparsers(dest='cmd', required=True)

    common = lambda q: (q.add_argument('--contract', required=True),
                        q.add_argument('--config', required=True),
                        q.add_argument('--unit', required=True))

    i = sub.add_parser('init'); i.set_defaults(fn=cmd_init); common(i)
    i.add_argument('--memory'); i.add_argument('--run-id', required=True)
    i.add_argument('--data-root'); i.add_argument('--force', action='store_true')

    r = sub.add_parser('record'); r.set_defaults(fn=cmd_record)
    r.add_argument('--stage', required=True); r.add_argument('--job-id', required=True)
    r.add_argument('--array'); r.add_argument('--offset'); r.add_argument('--command')

    e = sub.add_parser('expect'); e.set_defaults(fn=cmd_expect); common(e)
    e.add_argument('--stage', required=True); e.add_argument('--limit', type=int, default=8)

    c = sub.add_parser('reconcile'); c.set_defaults(fn=cmd_reconcile); common(c)
    c.add_argument('--stages', nargs='+', required=True)

    args = p.parse_args()
    try:
        return args.fn(args)
    except K.Unsupported as error:
        print(f'unsupported by this adapter: {error}')
        return 3


if __name__ == '__main__':
    sys.exit(main())
