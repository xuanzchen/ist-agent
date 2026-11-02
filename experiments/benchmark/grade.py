"""Grade one benchmark task: the session's answer against its key, the run's outputs against references.

    python experiments/benchmark/grade.py TASKS.yaml TASK_ID WORKSPACE

TASKS.yaml is a benchmark task file; its `common` is the base of every task. A task is graded by
- `grade`: a rule per field of the JSON answer in the newest answer.md that gives every graded field
  (else the newest; `in_last_reply` tells whether the run's last reply gave it). A rule holds one
  or more of: equals V; set [..] (the same items, in any order); each [..] (the share of the items
  the answer lists); matches [regex, ..] (all found, ignoring case, in the value or its JSON);
  any [regex, ..] (one found); fields {key: rule} (the mean over the keys of a JSON object).
  Strings compare ignoring case and surrounding space; a field scores the product of its rules.
- `fovs` with `output` and `reference`: each field of view's decoded spots equal the reference.
- `checks`, each of a kind in CHECKS. Patterns take {sample}, {fov} and {channel}; `ours` is a glob
  inside the workspace (the newest match counts), `reference` a path, relative ones from the repo.
Every check scores 0 to 1. The task's score is their mean; it passes when every check passes.
"""
from __future__ import annotations

import csv
import filecmp
import json
import math
import re
import sys
from collections import Counter
from fnmatch import fnmatch
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


class Fill(dict):
    def __missing__(self, key):
        return '{' + key + '}'


def fill(pattern: str, task: dict, **values) -> str:
    return str(pattern).format_map(Fill({'sample': task.get('sample', '{sample}'), **values}))


def reference(path: str) -> Path:
    return Path(path) if Path(path).is_absolute() else ROOT / path


def newest(workspace: Path, pattern: str) -> Path | None:
    found = [p for p in workspace.glob(pattern) if '.ist' not in p.relative_to(workspace).parts]
    return max(found, key=lambda p: p.stat().st_mtime) if found else None


def result(label: str, score: float, **details) -> dict:
    return {'check': label, 'ok': score >= 1, 'score': round(score, 3), **details}


# ---------------- answers ----------------
def answer_of(workspace: Path, keys) -> tuple[dict | None, bool]:
    """The answer: the first JSON object of the newest session reply whose object holds every graded
    key, else of the newest reply; and whether that reply is the last one (a run that gave its answer
    and then ended on a report without it, such as a later DONE turn, keeps the answer)."""
    replies = sorted(workspace.glob('.ist/sessions/processing-*/answer.md'), key=lambda p: p.stat().st_mtime)
    answers = [parse_answer(p.read_text()) for p in replies]
    full = [i for i, a in enumerate(answers) if a is not None and set(keys) <= set(a)]
    chosen = full[-1] if full else len(answers) - 1
    return (answers[chosen], chosen == len(answers) - 1) if answers else (None, False)


def parse_answer(text: str) -> dict | None:
    decoder = json.JSONDecoder()
    for start in (m.start() for m in re.finditer(r'\{', text)):
        try:
            value, _ = decoder.raw_decode(text[start:])
        except ValueError:
            continue
        if isinstance(value, dict):
            return value
    return None


def norm(value):
    if isinstance(value, bool):
        return ('bool', value)
    if isinstance(value, (int, float)):
        return ('number', float(value))
    if isinstance(value, str):
        return ('text', value.strip().lower())
    if isinstance(value, list):
        return ('list', tuple(norm(v) for v in value))
    if isinstance(value, dict):
        return ('object', tuple(sorted((str(k), norm(v)) for k, v in value.items())))
    return ('other', repr(value))


def judge(rule: dict, value) -> float:
    """The score, 0 to 1, of one answer value under a rule (see the module's doc)."""
    text = value if isinstance(value, str) else json.dumps(value)
    items = {norm(v) for v in value} if isinstance(value, list) else set()
    scores = []
    if 'equals' in rule:
        scores.append(float(norm(value) == norm(rule['equals'])))
    if 'set' in rule:
        scores.append(float(isinstance(value, list) and items == {norm(v) for v in rule['set']}))
    if 'each' in rule:
        scores.append(sum(norm(v) in items for v in rule['each']) / len(rule['each']))
    if 'matches' in rule:
        scores.append(float(value is not None and all(re.search(p, text, re.I) for p in rule['matches'])))
    if 'any' in rule:
        scores.append(float(value is not None and any(re.search(p, text, re.I) for p in rule['any'])))
    if 'fields' in rule:
        sub = value if isinstance(value, dict) else {}
        scores.append(sum(judge(r, sub.get(k)) for k, r in rule['fields'].items()) / len(rule['fields']))
    return math.prod(scores) if scores else 0.0


def grade_answer(rules: dict, answer: dict | None) -> dict:
    fields = {k: round(judge(r, (answer or {}).get(k)), 3) for k, r in rules.items()}
    return result('answer', sum(fields.values()) / len(fields), fields=fields, answer=answer)


# ---------------- outputs ----------------
def decoded_spots(task: dict, workspace: Path) -> list[dict]:
    out = []
    for fov in task['fovs']:
        ref = reference(fill(task['reference'], task, fov=fov))
        ours = newest(workspace, fill(task['output'], task, fov=fov))
        same = bool(ours) and ref.is_file() and filecmp.cmp(ours, ref, shallow=False)
        out.append(result(f'decoded spots {fov}', float(same), ours=str(ours) if ours else None))
    return out


def counts_in_report(report: Path, fovs: set[str] | None) -> Counter:
    """Gene counts of the given positions from the lab's gene_normalization_report.tsv, which
    lists every counted spot (position, raw label, gene symbol, suffix)."""
    counts = Counter()
    with report.open() as rows:
        next(rows)
        for row in rows:
            position, _, symbol = row.rstrip('\n').split('\t')[:3]
            if fovs is None or position in fovs:
                counts[symbol] += 1
    return counts


def gene_counts(check: dict, task: dict, workspace: Path) -> list[dict]:
    """{ours, reference}: our gene count table equals the lab's counts of these fields of view,
    taken from its normalization report."""
    ours = newest(workspace, fill(check['ours'], task))
    lab = counts_in_report(reference(fill(check['reference'], task)), set(task['fovs']))
    mine = {}
    if ours:
        with ours.open() as table:
            mine = {r['gene_symbol']: int(r['gene_counts']) for r in csv.DictReader(table)}
    differ = sorted(g for g in set(lab) | set(mine) if lab.get(g, 0) != mine.get(g, 0))
    return [result('gene counts', float(bool(lab) and bool(ours) and not differ), ours=str(ours) if ours else None,
                   genes=len(lab), spots=sum(lab.values()), differing_genes=len(differ), examples=differ[:5])]


def per_file(check: dict, task: dict, workspace: Path, compare) -> list[dict]:
    """One result per field of view and `channel` the patterns name; compare(ours, ref) -> (score, details)."""
    patterns = str(check['ours']) + str(check['reference'])
    out = []
    for fov in task['fovs'] if '{fov}' in patterns else [None]:
        for channel in check.get('channel') or [None]:
            values = {k: v for k, v in (('fov', fov), ('channel', channel)) if v}
            ours = newest(workspace, fill(check['ours'], task, **values))
            ref = reference(fill(check['reference'], task, **values))
            label = ' '.join(x for x in (check['kind'].replace('_', ' '), channel, fov) if x)
            if not ours or not ref.exists():
                out.append(result(label, 0.0, ours=str(ours) if ours else None, reference_found=ref.exists()))
            else:
                score, details = compare(ours, ref)
                out.append(result(label, score, ours=str(ours), **details))
    return out


def identical_files(check, task, workspace):
    """{ours, reference}: byte for byte the same."""
    return per_file(check, task, workspace, lambda o, r: (float(filecmp.cmp(o, r, shallow=False)), {}))


def same_lines(check, task, workspace):
    """{ours, reference, starting}: the lines starting so are the same."""
    def compare(ours, ref):
        lines = [[x.strip() for x in p.read_text(errors='replace').splitlines() if x.strip().startswith(check['starting'])]
                 for p in (ours, ref)]
        return float(bool(lines[1]) and lines[0] == lines[1]), {'lines': lines[0][:3], 'reference_lines': lines[1][:3]}
    return per_file(check, task, workspace, compare)


def rows_within(check, task, workspace):
    """{ours, reference, tolerance}: the number of rows differs by at most this share."""
    def compare(ours, ref):
        n, m = (sum(1 for _ in p.open(errors='replace')) - 1 for p in (ours, ref))
        return float(m > 0 and abs(n - m) <= check['tolerance'] * m), {'rows': n, 'reference_rows': m}
    return per_file(check, task, workspace, compare)


def spots(path: Path, swap: list[str] | None = None) -> list[tuple]:
    """(x, y, z, gene) of a decoded spot table; swap [a, b] exchanges the gene suffixes a and b."""
    out = []
    with path.open() as table:
        for row in csv.DictReader(table):
            gene = row['Gene']
            if swap:
                a, b = swap
                gene = gene[:-len(a)] + b if gene.endswith(a) else gene[:-len(b)] + a if gene.endswith(b) else gene
            out.append((int(float(row['x'])), int(float(row['y'])), int(float(row['z'])), gene))
    return out


def pearson(a: list[float], b: list[float]) -> float:
    ma, mb = sum(a) / len(a), sum(b) / len(b)
    cov = sum((x - ma) * (y - mb) for x, y in zip(a, b))
    var = math.sqrt(sum((x - ma) ** 2 for x in a) * sum((y - mb) ** 2 for y in b))
    return cov / var if var else 0.0


def spots_agree(check, task, workspace):
    """{ours, reference, min_r, min_matched, swap?}: per-gene counts correlate at least min_r, and at
    least min_matched of the reference spots have a spot of ours with the same gene at their voxel."""
    def compare(ours, ref):
        mine, theirs = spots(ours, check.get('swap')), spots(ref)
        a, b = Counter(s[3] for s in mine), Counter(s[3] for s in theirs)
        genes = sorted(set(a) | set(b))
        r = pearson([a[g] for g in genes], [b[g] for g in genes])
        placed = set(mine)
        matched = sum(s in placed for s in theirs) / len(theirs) if theirs else 0.0
        ok = r >= check['min_r'] and matched >= check['min_matched']
        return float(ok), {'spots': len(mine), 'reference_spots': len(theirs), 'r': round(r, 4), 'matched': round(matched, 4)}
    return per_file(check, task, workspace, compare)


def barcodes(path: Path, dx: float = 0.0, dy: float = 0.0) -> list[tuple]:
    """(barcode id, x, y) of a MERlin barcode table in microns, moved by (dx, dy)."""
    with path.open() as table:
        return [(int(float(r['barcode_id'])), float(r['global_x']) + dx, float(r['global_y']) + dy)
                for r in csv.DictReader(table)]


def agreement(ours: Path, authors: Path, shift) -> dict:
    """Our exported barcodes against the authors' for the same fields of view: per-barcode counts
    (Pearson r), and the share of our spots, and of theirs, with a spot of the same barcode within
    1 um of it, our coordinates moved by `shift` onto the authors' origin."""
    mine, theirs = barcodes(ours, *shift), barcodes(authors)
    def grid(spots):
        cells = {}
        for b, x, y in spots:
            cells.setdefault((b, math.floor(x), math.floor(y)), []).append((x, y))
        return cells
    def share(spots, cells):
        near = sum(any((x - u) ** 2 + (y - v) ** 2 <= 1 for i in (-1, 0, 1) for j in (-1, 0, 1)
                       for u, v in cells.get((b, math.floor(x) + i, math.floor(y) + j), ())) for b, x, y in spots)
        return near / len(spots) if spots else 0.0
    a, b = Counter(s[0] for s in mine), Counter(s[0] for s in theirs)
    ids = sorted(set(a) | set(b))
    return {'spots': len(mine), 'authors_spots': len(theirs), 'r': round(pearson([a[i] for i in ids], [b[i] for i in ids]), 4),
            'matched': round(share(mine, grid(theirs)), 4), 'authors_matched': round(share(theirs, grid(mine)), 4)}


def authors_agree(check, task, workspace):
    """{ours, reference, shift, min_r, min_matched, min_authors_matched?}: our exported barcodes agree
    with the authors' own (their barcodes.csv cut to these fields of view): per-barcode counts
    correlate at least min_r and at least min_matched of our spots have one of theirs with the same
    barcode within 1 um, once `shift` [dx, dy] (the authors' origin, in um) is added to our global
    coordinates; min_authors_matched bounds the share of theirs matched so, which falls when a field
    of view is missing. The bounds come from seeded and unseeded runs of our own; a wrong
    orientation, data organization or position falls far below them."""
    def compare(ours, ref):
        found = agreement(ours, ref, check['shift'])
        ok = (found['r'] >= check['min_r'] and found['matched'] >= check['min_matched']
              and found['authors_matched'] >= check.get('min_authors_matched', 0))
        return float(ok), found
    return per_file(check, task, workspace, compare)


def tasks_done(check, task, workspace):
    """{ours, reference}: every MERlin task (and fragment) done in the reference analysis folder is
    done in ours, which is the parent of the newest folder matching `ours` (e.g. **/ExportBarcodes)."""
    found = newest(workspace, fill(check['ours'], task))
    ref = reference(fill(check['reference'], task))
    expected = {str(p.relative_to(ref)) for p in ref.glob('*/tasks/*.done')}
    done = {str(p.relative_to(found.parent)) for p in found.parent.glob('*/tasks/*.done')} if found else set()
    missing = sorted(expected - done)
    return [result('tasks done', (len(expected) - len(missing)) / len(expected) if expected else 0.0,
                   analysis=str(found.parent) if found else None, expected=len(expected), missing=missing[:5])]


def unchanged(check, task, workspace):
    """{paths, ignore?}: the files matching these globs when the workspace was seeded, listed with
    their modification times in <workspace>.seeded.json beside it, are neither rewritten nor removed;
    `ignore` globs leave out bookkeeping a pipeline rewrites without redoing the work."""
    snapshot = workspace.parent / f'{workspace.name}.seeded.json'
    if not snapshot.is_file():
        return [result('earlier outputs unchanged', 0.0, note=f'no snapshot {snapshot.name}')]
    before = {k: v for k, v in json.loads(snapshot.read_text()).items()
              if any(fnmatch(k, p) for p in check['paths']) and not any(fnmatch(k, p) for p in check.get('ignore') or [])}
    changed = sorted(k for k, t in before.items() if not (workspace / k).exists() or (workspace / k).stat().st_mtime != t)
    return [result('earlier outputs unchanged', float(bool(before) and not changed), files=len(before), changed=changed[:5])]


CHECKS = {'gene_counts': gene_counts, 'identical_files': identical_files, 'same_lines': same_lines,
          'rows_within': rows_within, 'spots_agree': spots_agree, 'authors_agree': authors_agree,
          'tasks_done': tasks_done, 'unchanged': unchanged}


def grade(task: dict, workspace: Path) -> dict:
    workspace = Path(workspace).resolve()
    checks = []
    if task.get('fovs') and task.get('output') and task.get('reference'):
        checks += decoded_spots(task, workspace)
    for check in task.get('checks') or []:
        checks += CHECKS[check['kind']](check, task, workspace)
    if task.get('grade'):
        answer, last = answer_of(workspace, task['grade'])
        checks.append({**grade_answer(task['grade'], answer), 'in_last_reply': last})
    score = sum(c['score'] for c in checks) / len(checks) if checks else 0.0
    return {'task': task.get('id'), 'score': round(score, 3), 'passed': bool(checks) and all(c['ok'] for c in checks),
            'checks': checks}


def load_tasks(path: Path) -> dict[str, dict]:
    """The tasks of a benchmark task file by id, each over the file's `common` and with its pipeline."""
    doc = yaml.safe_load(Path(path).read_text())
    return {t['id']: {**(doc.get('common') or {}), 'pipeline': doc['pipeline'], **t} for t in doc['tasks']}


def main():
    if len(sys.argv) != 4:
        sys.exit(__doc__.split('\n\n')[1])
    task = load_tasks(Path(sys.argv[1]))[sys.argv[2]]
    print(yaml.safe_dump(grade(task, Path(sys.argv[3])), sort_keys=False, allow_unicode=True, width=110))


if __name__ == '__main__':
    main()
