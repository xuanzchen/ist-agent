"""Run real-model source annotation on a manifest of native working copies.

Entry: ist processing annotate-suite manifest.json [--resume SUITE_DIRECTORY]
Runs sequentially inside Slurm. Each pipeline retains its own task and trace.
"""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid

from ist_runtime import pipeline

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / 'packages/iST/agents/processing/skills/process-dataset/scripts'))
from source_inventory import sources, revision


def save(path, value):
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value, indent=2) + '\n')
    os.replace(temporary, path)


def validate(workspace, manifest):
    if not isinstance(manifest, dict) or manifest.get('version') != 1 or set(manifest) != {'version', 'pipelines'}:
        raise ValueError('Manifest requires version: 1 and pipelines')
    if not isinstance(manifest['pipelines'], list) or not manifest['pipelines']:
        raise ValueError('Provide at least one native pipeline working copy')
    cases, ids, roots = [], set(), []
    for entry in manifest['pipelines']:
        if not isinstance(entry, dict) or set(entry) - {'id', 'path', 'resume'} or not {'id', 'path'} <= entry.keys():
            raise ValueError('Each pipeline requires id/path and optional resume task directory')
        import re
        if not isinstance(entry['id'], str) or not re.fullmatch('[a-z][a-z0-9_-]{0,63}', entry['id']) or entry['id'] in ids:
            raise ValueError('Pipeline IDs must be unique lowercase file-safe names')
        root = (workspace / entry['path']).resolve(strict=True)
        if not root.is_dir() or root == workspace or not root.is_relative_to(workspace) or root.is_relative_to(workspace / '.ist'):
            raise ValueError('Pipeline copies must be directories inside this workspace, outside .ist')
        if any(root.is_relative_to(other) or other.is_relative_to(root) for other in roots):
            raise ValueError('Pipeline working copies must not overlap')
        task = None
        if entry.get('resume'):
            task = (workspace / entry['resume']).resolve(strict=True)
            if task.parent != workspace / '.ist/tasks':
                raise ValueError('Resume task must belong to this workspace')
            if json.loads((task / 'state.json').read_text())['pipeline'] != str(root):
                raise ValueError('Resume task belongs to a different pipeline')
        cases.append({'id': entry['id'], 'path': str(root), 'task': str(task) if task else None, 'status': 'pending'})
        ids.add(entry['id']); roots.append(root)
    return cases


def tasks_for(workspace, root):
    result = set()
    for path in (workspace / '.ist/tasks').glob('*/state.json'):
        if json.loads(path.read_text()).get('pipeline') == root:
            result.add(str(path.parent))
    return result


def model_usage(task):
    """Aggregate provider-reported usage across this task's retained invocations."""
    host = Path(task) / 'host.json'
    if not host.exists():
        return None
    totals = {key: 0 for key in ('input', 'output', 'cacheRead', 'cacheWrite')}
    turns, peak = 0, 0
    models = set()
    for output in json.loads(host.read_text())['outputs']:
        events = Path(output) / 'events.jsonl'
        if not events.exists():
            continue
        with events.open() as stream:
            for line in stream:
                try:
                    event = json.loads(line)
                except ValueError:
                    continue  # A terminated stream can leave a trailing partial record.
                if event.get('event') != 'assistant_end':
                    continue
                usage = event.get('usage') or {}
                for key in totals:
                    totals[key] += usage.get(key, 0)
                peak = max(peak, sum(usage.get(k, 0) for k in ('input', 'cacheRead', 'cacheWrite')))
                turns += 1
                models.add(str(event.get('provider')) + '/' + str(event.get('model')))
    return {'models': sorted(models), 'assistant_turns': turns, 'tokens': totals, 'peak_input_tokens': peak}


def run(workspace, manifest, destination, *, resume=False):
    cases = validate(workspace, manifest)
    if resume:
        if json.loads((destination / 'manifest.json').read_text()) != manifest:
            raise ValueError('Resume with the original manifest')
        state = json.loads((destination / 'summary.json').read_text())
        if [(c['id'], c['path']) for c in state['pipelines']] != [(c['id'], c['path']) for c in cases]:
            raise ValueError('Suite checkpoint differs from manifest')
    else:
        destination.mkdir(parents=True, exist_ok=False)
        save(destination / 'manifest.json', manifest)
        state = {'version': 3, 'workspace': str(workspace), 'status': 'running', 'pipelines': cases}
    if state['workspace'] != str(workspace):
        raise ValueError('Suite belongs to another workspace')
    save(destination / 'summary.json', state)
    for case in state['pipelines']:
        try:
            if case['status'] == 'completed':
                if pipeline.contract_hash(case['path']) != case['contract_sha256']:
                    raise ValueError('Completed bundle changed; keep this suite and start a new one')
                index = json.loads((Path(case['task']) / 'index.json').read_text())
                excluded = set(index['original_contracts']) | set(case['documents'])
                root = Path(case['path'])
                if sources(root, excluded=excluded) != index['files'] or revision(root) != index['revision']:
                    raise ValueError('Completed pipeline source changed; keep this suite and start a new one')
                continue
            # Discover a task whose host was killed before its final receipt.
            if not case['task'] and 'tasks_before' in case:
                created = tasks_for(workspace, case['path']) - set(case['tasks_before'])
                if len(created) > 1:
                    raise ValueError('Ambiguous interrupted tasks; specify the exact task in a new manifest')
                if created:
                    case['task'] = created.pop()
            command = [str(REPO / 'scripts/ist'), 'processing', 'annotate', case['path'], '--keep-trace']
            if case['task']:
                command += ['--resume', case['task']]
            case.update(status='running', tasks_before=sorted(tasks_for(workspace, case['path'])))
            case['attempt'] = case.get('attempt', 0) + 1
            log = destination / (case['id'] + '-' + str(case['attempt']) + '.log')
            case['log'] = str(log)
            save(destination / 'summary.json', state)
            print(json.dumps({'pipeline': case['id'], 'status': 'running', 'log': str(log)}), flush=True)
            with log.open('x') as stream:
                process = subprocess.run(command, cwd=workspace, stdout=stream, stderr=subprocess.STDOUT)
            created = tasks_for(workspace, case['path']) - set(case['tasks_before'])
            if not case['task'] and len(created) == 1:
                case['task'] = created.pop()
            case['exit_code'] = process.returncode
            if case['task']:
                task_state = json.loads((Path(case['task']) / 'state.json').read_text())
                case.update(status=task_state['status'], rounds=task_state['rounds'], usage=task_state.get('usage'),
                            error=task_state.get('error'), attempts=task_state.get('attempts'),
                            remaining_repairs=task_state.get('repairs'), last_check=task_state.get('last'),
                            inventory_sha256=task_state.get('inventory_sha256'), policy_sha256=task_state.get('policy_sha256'))
                if case['status'] in ('stalled', 'exhausted') and not case['error']:
                    case['error'] = 'Local invocation limit reached' if case['status'] == 'stalled' else 'Task budget exhausted'
            else:
                case.update(status='failed', error='Host failed before creating a task; see log')
            if process.returncode == 0 and case['status'] == 'completed':
                view = pipeline.inspect(Path(case['path']) / 'pipeline.yaml')
                case.update(contract_sha256=view['contract_sha256'], documents=view['document_sha256'],
                            modules=list(view['modules']), validation='unvalidated', error=None,
                            source_revision=view['contract']['source']['revision'],
                            scientific_steps=len(view['contract']['steps']), workflows=len(view['contract']['workflows']),
                            native_tasks=len(view['execution_contract']['tasks']))
            elif case['status'] == 'completed':
                case.update(status='failed', error='Task completed but host failed; inspect its retained receipt')
            elif process.returncode != 0 and case['status'] in ('active', 'running', 'pending'):
                case.update(status='failed', error='Host stopped before updating the task; see log and resume its checkpoint')
            # Policy/auth/transport failures can happen before the helper can
            # update an old task status. Preserve the actual host failure reason.
            host_file = Path(case['task']) / 'host.json' if case['task'] else None
            if host_file and host_file.exists():
                outputs = json.loads(host_file.read_text())['outputs']
                receipt_path = Path(outputs[-1]) / 'receipt.json' if outputs else None
                if receipt_path and receipt_path.exists():
                    receipt = json.loads(receipt_path.read_text())
                    case['receipt'] = str(receipt_path)
                    error = receipt.get('error') or receipt.get('model_error')
                    if process.returncode != 0 and error:
                        case.update(status='failed', error=error)
        except (OSError, ValueError, KeyError) as exc:
            case.update(status='failed', error=str(exc))
        save(destination / 'summary.json', state)
        print(json.dumps({'pipeline': case['id'], 'status': case['status'], 'task': case['task']}), flush=True)
    for case in state['pipelines']:
        if case['task']:
            case['model_usage'] = model_usage(case['task'])
    state['status'] = 'completed' if all(c['status'] == 'completed' for c in state['pipelines']) else 'incomplete'
    save(destination / 'summary.json', state)
    return state


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('manifest', type=Path)
    parser.add_argument('--resume', type=Path)
    args = parser.parse_args()
    if not os.environ.get('SLURM_JOB_ID'):
        parser.error('Use ist processing annotate-suite to allocate Slurm')
    workspace = Path.cwd().resolve()
    directory = args.resume.resolve() if args.resume else workspace / '.ist/annotation-tests' / (
        datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ-') + uuid.uuid4().hex[:8])
    if directory.parent != workspace / '.ist/annotation-tests':
        parser.error('Suite checkpoints belong under this workspace .ist/annotation-tests/')
    # Separate suite lock: child ist invocations own the ordinary session lock.
    import fcntl
    (workspace / '.ist').mkdir(exist_ok=True)
    with (workspace / '.ist/annotation-suite.lock').open('w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        state = run(workspace, json.loads(args.manifest.read_text()), directory, resume=bool(args.resume))
    print(json.dumps({'status': state['status'], 'summary': str(directory / 'summary.json')}))
    raise SystemExit(0 if state['status'] == 'completed' else 1)


if __name__ == '__main__':
    main()
