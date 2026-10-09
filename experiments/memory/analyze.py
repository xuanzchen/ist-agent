"""Compare the conditions of one phase of the memory experiment.

    python experiments/memory/analyze.py PHASE [--a frozen] [--b off]

Reads .local/experiments/runs/PHASE-*/results.yaml. Per task and condition: runs, success rate
and the mean of each measure. Across tasks: the mean paired difference (A minus B) of each
measure, an exact two-sided sign test over tasks and an exact permutation test (all sign flips
of the per-task differences). Writes .local/experiments/plans/PHASE-analysis.md and prints it.
"""
from __future__ import annotations

import argparse
import itertools
import math
import statistics
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
EXP = ROOT / '.local/experiments'
MEASURES = ['success', 'failed_submissions', 'failed_jobs', 'failed_cpu_hours', 'cpu_hours', 'usd', 'wakes', 'minutes']


def sign_test(diffs: list[float]) -> float | None:
    nonzero = [d for d in diffs if d != 0]
    n = len(nonzero)
    if not n:
        return None
    k = min(sum(d > 0 for d in nonzero), sum(d < 0 for d in nonzero))
    return min(1.0, 2 * sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n)


def permutation_test(diffs: list[float]) -> float | None:
    if not diffs or all(d == 0 for d in diffs):
        return None
    observed = abs(sum(diffs))
    flips = list(itertools.product((1, -1), repeat=len(diffs)))
    return sum(abs(sum(s * d for s, d in zip(signs, diffs))) >= observed - 1e-12 for signs in flips) / len(flips)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('phase')
    parser.add_argument('--a', default='frozen')
    parser.add_argument('--b', default='off')
    args = parser.parse_args()
    rows = [yaml.safe_load(p.read_text()) for p in sorted((EXP / 'runs').glob(f'{args.phase}-*/results.yaml'))]
    if not rows:
        raise SystemExit(f'no results for phase {args.phase}')
    cells = {}
    for row in rows:
        cells.setdefault((row['task'], row['condition']), []).append(row)
    tasks = sorted({t for t, _ in cells})
    lines = [f'# {args.phase}: {args.a} vs {args.b}', '', '| task | condition | runs | ' + ' | '.join(MEASURES) + ' |',
             '|' + '---|' * (len(MEASURES) + 3)]
    means = {}
    for task in tasks:
        for condition in (args.a, args.b):
            runs = cells.get((task, condition), [])
            values = {m: statistics.mean(float(r[m]) for r in runs) if runs else None for m in MEASURES}
            means[(task, condition)] = values
            lines.append(f'| {task} | {condition} | {len(runs)} | ' +
                         ' | '.join('-' if v is None else f'{v:.2f}' for v in values.values()) + ' |')
    lines += ['', f'Paired over tasks ({args.a} minus {args.b}):', '',
              '| measure | tasks | mean difference | sign test p | permutation p |', '|---|---|---|---|---|']
    for m in MEASURES:
        diffs = [means[(t, args.a)][m] - means[(t, args.b)][m] for t in tasks
                 if means[(t, args.a)][m] is not None and means[(t, args.b)][m] is not None]
        p1, p2 = sign_test(diffs), permutation_test(diffs)
        lines.append(f"| {m} | {len(diffs)} | {statistics.mean(diffs) if diffs else float('nan'):.3f} | "
                     f"{'-' if p1 is None else f'{p1:.3f}'} | {'-' if p2 is None else f'{p2:.3f}'} |")
    side = [r for r in rows if r['condition'] == args.a and r.get('memory_hits')]
    lines += ['', f'Runs where memory came into play ({args.a}): {len(side)} of '
                  f"{sum(r['condition'] == args.a for r in rows)}"]
    text = '\n'.join(lines) + '\n'
    (EXP / 'plans').mkdir(parents=True, exist_ok=True)
    (EXP / 'plans' / f'{args.phase}-analysis.md').write_text(text)
    print(text)


if __name__ == '__main__':
    main()
