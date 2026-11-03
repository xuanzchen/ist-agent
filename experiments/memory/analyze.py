"""Compare two conditions of one phase, per model, as pre-registered in docs/DESIGN.md.

    python experiments/memory/analyze.py PHASE [--a frozen] [--b off]

Reads .local/experiments/runs/PHASE-*/results.yaml. Tasks are the unit: each task's runs are
averaged per condition, and a's minus b's mean is that task's paired difference.
- Primary: success (the task's checks passed). The mean paired difference over tasks, a 95%
  bootstrap interval (tasks resampled, 10,000 times, seed 0), an exact two-sided sign-flip
  permutation p over tasks, Holm-adjusted across models.
- Secondary: failed CPU hours (mean paired difference) and model cost (ratio of geometric means,
  from the mean per-task log ratio), each with its bootstrap interval; read only if success is not
  worse by more than 10 points.
- Also: pass^k (tasks whose every run passed), harm (tasks where a failed and b passed in most
  runs), memory shown and hit, and the means of the other measures, unadjusted and descriptive.
Writes .local/experiments/plans/PHASE-analysis.md and prints it.
"""
from __future__ import annotations

import argparse
import itertools
import math
import random
import statistics
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
EXP = ROOT / '.local/experiments'
DESCRIBED = ['score', 'tokens', 'failed_jobs', 'cpu_hours', 'wakes', 'minutes']


def bootstrap(diffs: list[float], resamples: int = 10000) -> tuple[float, float] | None:
    if len(diffs) < 2:
        return None
    rng = random.Random(0)
    means = sorted(statistics.mean(rng.choices(diffs, k=len(diffs))) for _ in range(resamples))
    return means[int(0.025 * resamples)], means[int(0.975 * resamples) - 1]


def permutation(diffs: list[float]) -> float | None:
    """Exact two-sided sign-flip p over tasks (all 2^n flips; n is at most a few dozen tasks)."""
    if not diffs or all(d == 0 for d in diffs):
        return None
    observed = abs(sum(diffs))
    flips = list(itertools.product((1, -1), repeat=len(diffs)))
    return sum(abs(sum(s * d for s, d in zip(signs, diffs))) >= observed - 1e-12 for signs in flips) / len(flips)


def holm(ps: dict) -> dict:
    """Holm-adjusted p for each key."""
    ordered = sorted((p, k) for k, p in ps.items() if p is not None)
    adjusted, running = {}, 0.0
    for i, (p, k) in enumerate(ordered):
        running = max(running, min(1.0, (len(ordered) - i) * p))
        adjusted[k] = running
    return adjusted


def measure(run: dict, name: str) -> float:
    return float(run['success']) if name == 'success' else float(run.get(name) or 0)


def paired(cells: dict, tasks: list, a: str, b: str, value) -> list[float]:
    return [value(cells[(t, a)]) - value(cells[(t, b)]) for t in tasks if cells.get((t, a)) and cells.get((t, b))]


def mean_of(name):
    return lambda runs: statistics.mean(measure(r, name) for r in runs)


def log_usd(runs: list) -> float:
    return statistics.mean(math.log(max(measure(r, 'usd'), 0.005)) for r in runs)


def fmt(x, digits=3) -> str:
    return '-' if x is None else f'{x:.{digits}f}'


def analyse(rows: list, a: str, b: str) -> tuple[list[str], float | None]:
    cells = {}
    for row in rows:
        cells.setdefault((row['task'], row['condition']), []).append(row)
    tasks = sorted({t for t, _ in cells})
    lines = ['| task | condition | runs | success | ' + ' | '.join(DESCRIBED) + ' | usd |', '|' + '---|' * (len(DESCRIBED) + 5)]
    for t in tasks:
        for c in (a, b):
            runs = cells.get((t, c), [])
            values = [mean_of(m)(runs) if runs else None for m in ['success', *DESCRIBED, 'usd']]
            lines.append(f'| {t} | {c} | {len(runs)} | ' + ' | '.join(fmt(v, 2) for v in values) + ' |')
    success = paired(cells, tasks, a, b, mean_of('success'))
    p = permutation(success)
    lines += ['', f'Primary, success ({a} minus {b}) over {len(success)} tasks: mean '
              f'{fmt(statistics.mean(success) if success else None)}, 95% CI {bootstrap(success)}, permutation p {fmt(p)}']
    failed = paired(cells, tasks, a, b, mean_of('failed_cpu_hours'))
    ratio = paired(cells, tasks, a, b, log_usd)
    ci = bootstrap(ratio)
    lines += [f'Secondary, failed CPU hours: mean difference {fmt(statistics.mean(failed) if failed else None)}, '
              f'95% CI {bootstrap(failed)}',
              f"Secondary, cost: {a}/{b} = {fmt(math.exp(statistics.mean(ratio)) if ratio else None)}, 95% CI "
              f"{tuple(round(math.exp(x), 3) for x in ci) if ci else None}"]
    for c in (a, b):
        whole = [t for t in tasks if cells.get((t, c)) and all(r['success'] for r in cells[(t, c)])]
        lines.append(f'pass^k, {c}: {len(whole)} of {sum(1 for t in tasks if cells.get((t, c)))} tasks passed in every run')
    harm = [t for t in tasks if cells.get((t, a)) and cells.get((t, b))
            and mean_of('success')(cells[(t, a)]) < 0.5 < mean_of('success')(cells[(t, b)])]
    lines.append(f'Harm ({a} failed, {b} passed in most runs): {harm or "none"}')
    with_memory = [r for r in rows if r['condition'] == a]
    lines.append(f"Memory ({a}): shown in {sum(bool(r.get('memory_shown')) for r in with_memory)} of {len(with_memory)} "
                 f"runs, hit in {sum(bool(r.get('memory_hits')) for r in with_memory)}")
    return lines, p


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('phase')
    parser.add_argument('--a', default='frozen')
    parser.add_argument('--b', default='off')
    args = parser.parse_args()
    rows = [yaml.safe_load(p.read_text()) for p in sorted((EXP / 'runs').glob(f'{args.phase}-*/results.yaml'))]
    rows = [r for r in rows if r['condition'] in (args.a, args.b)]
    if not rows:
        raise SystemExit(f'no results for phase {args.phase}')
    sections, ps = [], {}
    for model in sorted({r.get('model') or '?' for r in rows}):
        lines, ps[model] = analyse([r for r in rows if (r.get('model') or '?') == model], args.a, args.b)
        sections.append((model, lines))
    adjusted = holm(ps)
    text = [f'# {args.phase}: {args.a} vs {args.b}', '']
    for model, lines in sections:
        text += [f'## {model}', '', *lines, f'Primary p, Holm-adjusted across {len(ps)} models: {fmt(adjusted.get(model))}', '']
    (EXP / 'plans').mkdir(parents=True, exist_ok=True)
    (EXP / 'plans' / f'{args.phase}-analysis.md').write_text('\n'.join(text) + '\n')
    print('\n'.join(text))


if __name__ == '__main__':
    main()
