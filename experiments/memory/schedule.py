"""Submit a phase of the memory experiment as a chain of Slurm jobs, one run at a time.

    python experiments/memory/schedule.py PLAN.yaml [--submit]

PLAN.yaml:
  name: phase name (prefix of run names)
  tasks: [task files, relative to the plan, or FILE#ID for a task of a benchmark task file]
  conditions: [learn] | [frozen, off] | [source, off]
  memory: folder of the learned or frozen memory, where {repeat} stands for the repeat's number (each
          repeat learns its own, or is tested with the memory its own repeat learned); `per-run`
          gives every run its own, empty folder
  sequence: true keeps the tasks in the given order within each repeat, also with several conditions
  then: with sequence, tasks that follow `tasks` in every repeat, in an order of their own per repeat
        (the memory test's test requests after its learning sequence)
  repeats: runs per task and condition (default 1)
  seed: order seed (default 1)
  hours: limit per run (default 12)
  model: the sessions' model id (default: the site settings')

With one condition, or with `sequence`, the tasks run in the given order, repeat after repeat
(accumulation keeps its sequence). Every (task, repeat) is a block whose conditions run back to back
in random order, so the conditions meet the same cluster load; without `sequence` the blocks are
shuffled too. Each job starts after the previous one ends, whatever its outcome. The order is written
to .local/experiments/plans/.
"""
from __future__ import annotations

import argparse
import random
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
EXP = ROOT / '.local/experiments'
PYTHON = ROOT / '.local/envs/mcp/bin/python'
WAIT_HOURS = 24           # run_task.py's: a run may first wait 12 h for the proxy and 12 h for its seeded path


def task_id(task: str) -> str:
    file, _, tid = task.partition('#')               # FILE#ID: a task of a benchmark task file
    return tid or yaml.safe_load(Path(file).read_text()).get('id', Path(file).stem)


def resolved(specs: list[str], base: Path) -> list[str]:
    out = []
    for spec in specs:
        file, _, tid = spec.partition('#')
        out.append(str((base / file).resolve()) + (f'#{tid}' if tid else ''))
    return out


def order(plan: dict, base: Path) -> list[dict]:
    tasks, then = resolved(plan['tasks'], base), resolved(plan.get('then') or [], base)
    conditions, repeats = plan['conditions'], int(plan.get('repeats', 1))
    rng = random.Random(plan.get('seed', 1))
    runs = []
    if len(conditions) == 1 or plan.get('sequence'):
        blocks = [rng.sample([(t, c, r) for c in conditions], len(conditions))
                  for r in range(1, repeats + 1) for t in tasks + rng.sample(then, len(then))]
    else:
        blocks = []
        for t in tasks:
            for r in range(1, repeats + 1):
                block = [(t, c, r) for c in conditions]
                rng.shuffle(block)
                blocks.append(block)
        rng.shuffle(blocks)
    for block in blocks:
        for task, condition, repeat in block:
            name = f"{plan['name']}-{task_id(task)}-{condition}-r{repeat}"
            memory = None if condition in ('off', 'source') else (
                EXP / 'memory' / name if plan.get('memory') == 'per-run'
                else (ROOT / str(plan['memory']).replace('{repeat}', str(repeat))).resolve())
            runs.append({'name': name, 'task': str(task), 'condition': condition, 'repeat': repeat,
                         'memory': str(memory) if memory else None})
    return runs


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('plan', type=Path)
    parser.add_argument('--submit', action='store_true')
    parser.add_argument('--after', metavar='JOB', help='start the first run after this job ends (another chain)')
    parser.add_argument('--repeat', type=int, metavar='N',
                        help="submit only repeat N, in the plan's order, as a chain of its own (repeats run side by side)")
    args = parser.parse_args()
    plan = yaml.safe_load(args.plan.read_text())
    runs = [r for r in order(plan, args.plan.parent) if args.repeat in (None, r['repeat'])]
    taken = [r['name'] for r in runs if (EXP / 'runs' / r['name']).exists()]
    if taken:
        sys.exit(f'run folders exist already: {taken[:5]}; rename the phase')
    (EXP / 'plans').mkdir(parents=True, exist_ok=True)
    previous = args.after
    for run in runs:
        command = [str(PYTHON), str(ROOT / 'experiments/memory/run_task.py'), run['task'], '--name', run['name'],
                   '--condition', run['condition'], '--hours', str(plan.get('hours', 12))]
        if run['memory']:
            command += ['--memory', run['memory']]
        if plan.get('model'):
            command += ['--model', plan['model']]
        run['command'] = ' '.join(command)
        if args.submit:
            sbatch = ['sbatch', '--parsable', '-J', run['name'][:60], '-p', 'C64M256G', '-c', '2', '--mem=7G',
                      f"--time={int(plan.get('hours', 12)) + 2 + WAIT_HOURS}:00:00",
                      '-o', str(EXP / 'runs' / f"{run['name']}.slurm.log"), '--wrap', run['command']]
            if previous:
                sbatch.insert(2, f'--dependency=afterany:{previous}')
            result = subprocess.run(sbatch, capture_output=True, text=True, check=True)
            previous = run['job'] = result.stdout.strip().split(';')[0]
    chain = f"{plan['name']}-r{args.repeat}" if args.repeat else plan['name']
    (EXP / 'plans' / f'{chain}-order.yaml').write_text(yaml.safe_dump(runs, sort_keys=False, width=120))
    for run in runs:
        print(run.get('job', '-'), run['name'], run['memory'] or '')


if __name__ == '__main__':
    main()
