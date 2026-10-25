"""What changed in a pipeline between two revisions, and which contract records it touches.

    python contract_diff.py CONTRACT_DIR SOURCE_CHECKOUT NEW_REVISION

Code only (git and the contract records), no model. The orchestrator's update mode and the
periodic update check use it. Citations whose lines did not change are moved to their new line
numbers; records whose code changed are listed for the writer.
"""
from __future__ import annotations

import configparser
import re
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'packages/iST/mcp'))
from checks import native_names                          # noqa: E402
from contract import KINDS, as_list, citations          # noqa: E402
from validate import structure                           # noqa: E402

HUNK = re.compile(r'^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@', re.M)
FULL_REGENERATION_SHARE = 0.4          # above this share of affected records, regenerate instead


def git(source: Path, *args: str) -> str:
    result = subprocess.run(['git', '-C', str(source), *args], capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError(f"git {' '.join(args)}: {result.stderr.strip()[:300]}")
    return result.stdout


def changed_files(source: Path, old: str, new: str) -> list[dict]:
    """[{status: M|A|D|R, old: path at old or None, new: path at new or None}]"""
    out = []
    for line in git(source, 'diff', '--name-status', '-M', old, new).splitlines():
        parts = line.split('\t')
        status = parts[0][0]
        if status == 'R':
            out.append({'status': 'R', 'old': parts[1], 'new': parts[2]})
        elif status == 'A':
            out.append({'status': 'A', 'old': None, 'new': parts[1]})
        elif status == 'D':
            out.append({'status': 'D', 'old': parts[1], 'new': None})
        else:
            out.append({'status': 'M', 'old': parts[1], 'new': parts[-1]})
    return out


class LineMap:
    """Old line number -> new line number in one file; None where the line itself changed."""

    def __init__(self, diff_text: str):
        self.hunks = []
        for m in HUNK.finditer(diff_text):
            a, al = int(m.group(1)), int(m.group(2) or 1) if m.group(2) != '0' else 0
            b, bl = int(m.group(3)), int(m.group(4) or 1) if m.group(4) != '0' else 0
            self.hunks.append((a, al, b, bl))

    def __call__(self, line: int) -> int | None:
        delta = 0
        for a, al, b, bl in self.hunks:
            if al == 0:                         # lines inserted after line a
                if line <= a:
                    return line + delta
            elif line < a:
                return line + delta
            elif line < a + al:
                return None
            delta += bl - al
        return line + delta


def diff_of(source: Path, old: str, new: str, change: dict, context: int = 0) -> str:
    paths = [p for p in (change['old'], change['new']) if p]
    return git(source, 'diff', f'-U{context}', '-M', old, new, '--', *dict.fromkeys(paths))


def ini_keys(source: Path, revision: str, path: str) -> dict[str, str]:
    parser = configparser.ConfigParser(interpolation=None, strict=False, inline_comment_prefixes=(';',))
    try:
        parser.read_string(git(source, 'show', f'{revision}:{path}'))
    except (RuntimeError, configparser.Error):
        return {}
    keys = {f'DEFAULT.{k}': v for k, v in parser.defaults().items()}
    for section in parser.sections():
        keys.update({f'{section}.{k}': v for k, v in parser.items(section, raw=True) if k not in parser.defaults()})
    return keys


CODE = ('.sh', '.py', '.m', '.R', '.r', '.cwl', '.nf', '.wdl', '.ipynb', '.ijm', '.bsh')


def call_graph(source: Path, revision: str) -> dict[str, set[str]]:
    """Code file -> code files it names (by file stem of six or more characters, as a word)."""
    files = [f for f in git(source, 'ls-tree', '-r', '--name-only', revision).splitlines() if f.endswith(CODE)]
    stems = {}
    for f in files:
        if len(Path(f).stem) >= 6:
            stems.setdefault(Path(f).stem, []).append(f)
    pattern = re.compile(r'\b(' + '|'.join(sorted(map(re.escape, stems), key=len, reverse=True)) + r')\b') if stems else None
    graph = {}
    for f in files:
        try:
            text = git(source, 'show', f'{revision}:{f}')
        except RuntimeError:
            continue
        named = set(pattern.findall(text)) if pattern else set()
        graph[f] = {g for stem in named for g in stems[stem] if g != f}
    return graph


def reaches(graph: dict[str, set[str]], start: str, depth: int = 2) -> set[str]:
    seen, frontier = set(), {start}
    for _ in range(depth):
        frontier = {g for f in frontier for g in graph.get(f, ())} - seen - {start}
        seen |= frontier
    return seen


def native_keys(record: dict) -> set[str]:
    """The names a parameter's places give it in the native files (see checks.native_names)."""
    keys = set()
    for place in as_list(record.get('set_in')):
        if isinstance(place, dict):
            keys |= native_names(place)
    return {str(k).lower() for k in keys if k}


def impact(contract: Path, source: Path, new: str) -> dict:
    """The update plan for moving `contract` (at its declared revision) to revision `new`."""
    _, _, recs = structure(contract, None)
    old = str((recs['pipeline'].get('source') or {}).get('revision') or '')
    new = git(source, 'rev-parse', new).strip()
    changes = changed_files(source, old, new)
    by_old = {c['old']: c for c in changes if c['old']}
    maps = {c['old']: LineMap(diff_of(source, old, new, c)) for c in changes if c['status'] in 'MR'}

    graph = call_graph(source, old)
    entries_changed, entries_deleted, entries_moved, called = [], [], {}, {}
    for eid, e in recs['entries'].items():
        change = by_old.get(str(e.get('file')))
        if not change:
            via = sorted(f for f in reaches(graph, str(e.get('file'))) if f in by_old)
            if via:
                entries_changed.append(eid)
                called[eid] = via
            continue
        if change['status'] == 'D':
            entries_deleted.append(eid)
        else:
            entries_changed.append(eid)
            if change['status'] == 'R':
                entries_moved[eid] = change['new']

    issues_moved, issues_touched = {}, []
    for iid, issue in recs['issues'].items():
        parts, touched, moved = [], False, False
        for path, a, b in citations(issue.get('source')):
            change = by_old.get(path)
            if a is None or not change:
                parts.append(path if a is None else f'{path}:{a}' + (f'-{b}' if b != a else ''))
                continue
            if change['status'] == 'D':
                touched = True
                break
            na, nb = maps[path](a), maps[path](b)
            if na is None or nb is None or any(maps[path](x) is None for x in range(a, b + 1)):
                touched = True
                break
            parts.append(f"{change['new']}:{na}" + (f'-{nb}' if nb != na else ''))
            moved |= (na, nb, change['new']) != (a, b, path)
        if touched:
            issues_touched.append(iid)
        elif moved:
            issues_moved[iid] = ', '.join(parts)

    # records that name a changed file in their text (called code such as a MATLAB core function)
    stems = {Path(c['old']).stem: c['old'] for c in changes if c['old'] and len(Path(c['old']).stem) >= 6}
    mentions = {}
    for kind in ('entries', 'data', 'params', 'rules'):
        for rid, record in recs[kind].items():
            text = yaml.safe_dump(record)
            hit = sorted({path for stem, path in stems.items() if stem in text and path != record.get('file')})
            if hit:
                mentions[f'{kind}/{rid}'] = hit

    config = {'added': [], 'removed': [], 'changed': []}
    for change in changes:
        path = change['new'] or change['old']
        if not path.lower().endswith(('.ini', '.cfg')):
            continue
        before = ini_keys(source, old, change['old']) if change['old'] else {}
        after = ini_keys(source, new, change['new']) if change['new'] else {}
        config['added'] += sorted(set(after) - set(before))
        config['removed'] += sorted(set(before) - set(after))
        config['changed'] += sorted(k for k in set(before) & set(after) if before[k] != after[k])
    touched_keys = {k.split('.', 1)[1].lower() for k in config['removed'] + config['changed']}
    params_affected = sorted(pid for pid, p in recs['params'].items() if native_keys(p) & touched_keys)

    covered = {str(e.get('file')) for e in recs['entries'].values()}
    new_files = sorted(c['new'] for c in changes if c['status'] == 'A' and c['new'] not in covered
                       and c['new'].endswith(CODE))

    affected = {f'entries/{e}' for e in entries_changed + entries_deleted} | {f'issues/{i}' for i in issues_touched}
    affected |= set(mentions) | {f'params/{p}' for p in params_affected}
    total = sum(len(recs[k]) for k in KINDS)
    return {
        'old': old, 'new': new, 'files': changes,
        'entries': {'changed': sorted(entries_changed), 'deleted': sorted(entries_deleted), 'renamed': entries_moved,
                    'through_called_code': called},
        'issues': {'touched': sorted(issues_touched), 'moved': issues_moved},
        'mentions': mentions, 'config': config, 'params_affected': params_affected, 'new_files': new_files,
        'affected_records': len(affected), 'total_records': total,
        'share': round(len(affected) / total, 3) if total else 0.0,
        'full_regeneration': total > 0 and len(affected) / total > FULL_REGENERATION_SHARE,
    }


def apply_moves(contract: Path, plan: dict, repository: str | None = None):
    """Code's part of an update: moved citations, renamed entry files, the declared revision."""
    for iid, source in plan['issues']['moved'].items():
        path = contract / 'issues' / f'{iid}.yaml'
        record = yaml.safe_load(path.read_text())
        record['source'] = source
        path.write_text(yaml.safe_dump(record, sort_keys=False, allow_unicode=True, width=100))
    for eid, new_file in plan['entries']['renamed'].items():
        path = contract / 'entries' / f'{eid}.yaml'
        record = yaml.safe_load(path.read_text())
        record['file'] = new_file
        path.write_text(yaml.safe_dump(record, sort_keys=False, allow_unicode=True, width=100))
    path = contract / 'pipeline.yaml'
    record = yaml.safe_load(path.read_text())
    record.setdefault('source', {})['revision'] = plan['new']
    if repository:
        record['source']['repository'] = repository
    path.write_text(yaml.safe_dump(record, sort_keys=False, allow_unicode=True, width=100))


def main():
    contract, source, new = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
    plan = impact(contract, source, new)
    print(yaml.safe_dump({k: v for k, v in plan.items() if k != 'files'} |
                         {'files': [f"{c['status']} {c['new'] or c['old']}" for c in plan['files']]},
                         sort_keys=False, width=110))


if __name__ == '__main__':
    main()
