"""Evaluate one generated contract with a fixed protocol (docs/DESIGN.md, "Evaluating generation").

    python evaluate_contract.py SUITE.yaml CONTRACT_DIR OUT_DIR [GENERATION_REPORT.yaml]

SUITE.yaml (one per pipeline):
  source: native checkout at the contract's revision
  cases: [{name, target, parameter_files: {<role>: path}, values: {..}, expect: ok|blocked}]
      parameter files are named by role; `roles` maps a role to the data id in this contract by
      the file it names (code finds the data id whose set_in places read that file)
  outputs: {parameter_files: {...}, instance: Position001}       real-output comparison
  known_issues: [{source: "<path>:<line>[-<line>]", label: ...}]   recall of reading-time issues
  audit: {records: 60, per_session: 15, seed: 1, model: gpt-6-astra, effort: high, sessions: 4}

Writes OUT_DIR/evaluation.yaml. The audit uses Codex CLI in a read-only sandbox with a fixed
prompt and model, independent of whichever agent generated the contract.
"""
from __future__ import annotations

import concurrent.futures as futures
import json
import random
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'packages/iST/mcp'))
from checks import check_run                              # noqa: E402
from contract import KINDS, ContractError, Values, as_list, citations, plan  # noqa: E402
from runs import build_command, launch_entries             # noqa: E402
from validate import compare_outputs, structure            # noqa: E402

GUIDE = ROOT / 'packages/iST/generation/write-contract.md'


def load(folder: Path, source: Path) -> tuple[dict, list]:
    errors, _, recs = structure(folder, source)
    return {'pipeline': recs['pipeline'], 'folder': folder.name, **{k: recs[k] for k in KINDS}}, errors


def map_files(c: dict, files: dict) -> dict:
    """Give each role's file the parameter-file data id that fits it best (file name in the
    location, then read by the start workflow's launch entries, then file type in the format
    or location); each data id is used once."""
    ids = sorted({pl.get('file') for p in c['params'].values() for pl in as_list(p.get('set_in')) if isinstance(pl, dict) and pl.get('file')})
    try:
        started = {d for e in launch_entries(c, c['pipeline'].get('start')) for d in as_list(c['entries'][e].get('reads'))}
    except (ContractError, KeyError):
        started = set()
    kinds = {'.yml': ('yaml', 'yml', 'cwl'), '.yaml': ('yaml', 'yml', 'cwl'), '.json': ('json',), '.ini': ('ini',), '.cfg': ('ini', 'cfg')}
    scored = []
    for role, path in files.items():
        name, suffix = Path(path).name, Path(path).suffix.lower()
        for did in ids:
            text = (str((c['data'].get(did) or {}).get('location')) + ' ' + str((c['data'].get(did) or {}).get('format'))).lower()
            score = 4 * (name.lower() in text) + 2 * (did in started) + any(k in text for k in kinds.get(suffix, ()))
            scored.append((score, role, did))
    out, used, placed = {}, set(), set()
    for score, role, did in sorted(scored, reverse=True):
        if role in placed or did in used:
            continue
        out[did] = files[role]
        used.add(did)
        placed.add(role)
    if placed != set(files):
        raise ContractError(f'cannot map parameter files {sorted(set(files) - placed)} to data ids {ids}')
    return out


PLACEHOLDER = {'int': 1, 'float': 1.0, 'bool': 'false', 'dir': '/tmp/ist-eval', 'file': '/tmp/ist-eval/placeholder'}


def run_time_values(c: dict, files: dict, given: dict | None) -> tuple[dict, list[str]]:
    """The case's values plus a placeholder for every value given at run time that the case
    leaves out (a job name, an output folder): a case tests the contract, not the user's choices."""
    values = dict(given or {})
    try:
        current = Values(c, files, Values.units(c, files)[0], values)
    except ContractError:
        return values, []                     # unreadable files: the pre-run check reports them
    filled = []
    for pid, record in c['params'].items():
        places = as_list(record.get('set_in'))
        if pid in values or not any(isinstance(pl, dict) and 'given' in pl for pl in places):
            continue
        if current.get(pid)[1] is None:
            values[pid] = PLACEHOLDER.get(str(record.get('type', 'str')).split('[')[0], 'ist-eval')
            filled.append(pid)
    return values, filled


def chosen_files(c: dict, files: dict) -> dict:
    """Files whose location whoever runs chooses (`location: {file: "{own id}"}`) get a placeholder."""
    chosen = dict(files)
    for did, record in c['data'].items():
        if did not in chosen and (record.get('location') or {}).get('file') == '{' + did + '}':
            chosen[did] = f'/tmp/ist-eval/{did}'
    return chosen


def functional(c: dict, suite: dict, source: Path) -> list[dict]:
    results = []
    for case in as_list(suite.get('cases')):
        row, report = {'case': case['name'], 'expect': case['expect']}, {}
        try:
            files = map_files(c, case['parameter_files'])
            values, filled = run_time_values(c, files, case.get('values'))
            if filled:
                row['placeholders'] = filled
            report = check_run(c, case.get('target') or c['pipeline'].get('start'), files, None, str(source), None,
                               values)
            row['verdict'] = report['verdict']
            row['blocks'] = sorted({p['where'] for p in report['problems'] if p['level'] == 'block'})[:8]
        except (ContractError, KeyError, ValueError, TypeError) as error:
            row['verdict'], row['error'] = 'error', f'{type(error).__name__}: {error}'[:200]
        warned = report.get('problems', []) if row['verdict'] != 'error' else []
        if case['expect'] == 'warn':
            row['as_expected'] = row['verdict'] == 'ok' and any(p['level'] == 'warn' and p['where'].startswith(('issues/', 'memory/')) for p in warned)
        else:
            row['as_expected'] = row['verdict'] == case['expect']
        results.append(row)
    if suite.get('cases'):
        case = suite['cases'][0]
        try:
            files = map_files(c, case['parameter_files'])
            given, _ = run_time_values(c, files, case.get('values'))
            values = Values(c, files, Values.units(c, files)[0], given)
            target = case.get('target') or c['pipeline'].get('start')
            for eid in launch_entries(c, target):
                build_command(c, eid, values, chosen_files(c, files))
            results.append({'case': 'launch commands can be built', 'as_expected': True})
        except (ContractError, KeyError, ValueError) as error:
            results.append({'case': 'launch commands can be built', 'as_expected': False, 'error': str(error)[:200]})
    return results


def known_issue_recall(c: dict, suite: dict) -> dict:
    """A known issue counts as found when an issue cites a line range in the same file within
    10 lines of it."""
    found, missed = [], []
    cited = [(Path(name).name, a, b) for issue in c['issues'].values()
             for name, a, b in citations(issue.get('source')) if a is not None]
    for known in as_list(suite.get('known_issues')):
        name, a, b = citations(known['source'])[0]
        hit = a is not None and any(n == Path(name).name and x - 10 <= b and a <= y + 10 for n, x, y in cited)
        (found if hit else missed).append(known.get('label', known['source']))
    total = len(found) + len(missed)
    return {'recall': round(len(found) / total, 2) if total else None, 'found': found, 'missed': missed}


def sample_records(c: dict, folder: Path, n: int, seed: int) -> list[str]:
    rng = random.Random(seed)
    entries = sorted(c['entries'])
    rng.shuffle(entries)
    chosen = ['pipeline.yaml'] + [f'workflows/{w}.yaml' for w in sorted(c['workflows'])]
    chosen += [f'issues/{i}.yaml' for i in sorted(c['issues'])][:10]
    for eid in entries:
        e = c['entries'][eid]
        group = [f'entries/{eid}.yaml'] + [f'data/{d}.yaml' for d in as_list(e.get('reads')) + as_list(e.get('writes'))][:4]
        params = sorted(as_list(e.get('params')))
        rng.shuffle(params)
        group += [f'params/{p}.yaml' for p in params[:5]]
        chosen += [g for g in group if (folder / g).is_file() and g not in chosen]
        if len(chosen) >= n:
            break
    return chosen[:n]


AUDIT_PROMPT = """You evaluate part of a pipeline contract against its source code, for a research
measurement. Format of the contract: {guide}. Source code: {source}. Contract: {contract}.
Records to evaluate (read each one):
{records}
For every record, split its content into factual claims (each algorithm statement, run line, location,
format, layout, meaning, type, default, choice list, set_in place, condition, issue statement) and check
each against the source. A declared choice that crashes is correct in a parameter record. Reply with ONLY
a JSON array, one item per record:
{{"record": "<kind>/<id>.yaml", "claims_checked": <int>, "wrong": [{{"claim": "...", "source": "<path>:<line>"}}],
"unsupported": [{{"claim": "...", "source": "<path>:<line or empty>"}}],
"missing": [{{"fact": "...", "source": "<path>:<line>"}}]}}.
Cite lines you read. Do not modify any file."""


def audit(c: dict, folder: Path, source: Path, settings: dict, out: Path) -> dict:
    records = sample_records(c, folder, settings.get('records', 60), settings.get('seed', 1))
    per = settings.get('per_session', 15)
    groups = [records[i:i + per] for i in range(0, len(records), per)]

    def one(i, group):
        prompt = AUDIT_PROMPT.format(guide=GUIDE, source=source, contract=folder,
                                     records='\n'.join(f'- {folder}/{r}' for r in group))
        answer = out / f'audit-{i}.md'
        cmd = ['codex', 'exec', '--skip-git-repo-check', '-s', 'read-only', '-m', settings.get('model', 'gpt-6-astra'),
               '-c', f'model_reasoning_effort="{settings.get("effort", "high")}"', '--json', '-o', str(answer), prompt]
        with open(out / f'audit-{i}.events.jsonl', 'w') as events:
            subprocess.run(cmd, cwd=out, stdin=subprocess.DEVNULL, stdout=events, stderr=subprocess.DEVNULL,
                           timeout=3600)
        text = answer.read_text() if answer.exists() else ''
        start, end = text.find('['), text.rfind(']')
        try:
            return json.loads(text[start:end + 1]) if start >= 0 else None
        except ValueError:
            return None
    with futures.ThreadPoolExecutor(max_workers=settings.get('sessions', 4)) as pool:
        answers = list(pool.map(lambda args: one(*args), enumerate(groups)))
    rows = [r for a in answers if isinstance(a, list) for r in a if isinstance(r, dict)]
    checked = sum(int(r.get('claims_checked') or 0) for r in rows)
    wrong = sum(len(as_list(r.get('wrong'))) for r in rows)
    unsupported = sum(len(as_list(r.get('unsupported'))) for r in rows)
    missing = sum(len(as_list(r.get('missing'))) for r in rows)
    return {'records_sampled': len(records), 'records_answered': len(rows),
            'failed_sessions': sum(a is None for a in answers), 'claims_checked': checked,
            'wrong': wrong, 'unsupported': unsupported, 'missing': missing,
            'error_rate': round((wrong + unsupported) / checked, 3) if checked else None,
            'missing_per_record': round(missing / len(rows), 2) if rows else None,
            'details': out.name + '/audit-*.md'}


def main():
    suite_file, folder, out = Path(sys.argv[1]), Path(sys.argv[2]).resolve(), Path(sys.argv[3]).resolve()
    suite = yaml.safe_load(suite_file.read_text())
    out.mkdir(parents=True, exist_ok=True)
    source = Path(suite['source']).resolve()
    c, errors = load(folder, source)
    result = {'contract': str(folder), 'structure_errors': len(errors), 'first_errors': errors[:5],
              'size': {k: len(c[k]) for k in KINDS}}
    if not errors:
        result['functional'] = functional(c, suite, source)
        result['functional_score'] = f"{sum(r['as_expected'] for r in result['functional'])}/{len(result['functional'])}"
        result['known_issues'] = known_issue_recall(c, suite)
        if suite.get('outputs'):
            try:
                files = map_files(c, suite['outputs']['parameter_files'])
                values = Values(c, files, Values.units(c, files)[0])
                _, enabled, _ = plan(c, c['pipeline'].get('start'), values)
                repeat = next((r for r in (c['pipeline'].get('repeats') or {})
                               if 'position' in r.lower() or 'fov' in r.lower()), None)
                findings = compare_outputs(c, values, {repeat: suite['outputs']['instance']} if repeat else {}, enabled, source)
                result['reality'] = {'findings': len(findings), 'examples': [f[:160] for f in findings[:6]]}
            except (ContractError, KeyError, ValueError) as error:
                result['reality'] = {'error': str(error)[:200]}
        if suite.get('audit'):
            result['audit'] = audit(c, folder, source, suite['audit'], out)
    report_path = Path(sys.argv[4]) if len(sys.argv) > 4 else None
    if report_path and report_path.exists():
        report = yaml.safe_load(report_path.read_text())
        result['generation'] = {k: report.get(k) for k in ('stop', 'usd', 'active_minutes', 'findings')}
    (out / 'evaluation.yaml').write_text(yaml.safe_dump(result, sort_keys=False, allow_unicode=True, width=110))
    print(yaml.safe_dump({k: v for k, v in result.items() if k not in ('functional',)}, sort_keys=False, width=110))


if __name__ == '__main__':
    main()
