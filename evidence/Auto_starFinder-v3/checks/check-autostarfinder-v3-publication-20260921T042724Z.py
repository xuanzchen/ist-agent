"""Audit the published Auto_starFinder annotation without native execution."""
from collections import Counter
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys

assert os.environ.get('SLURM_JOB_ID'), 'Run inside Slurm'
repo = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(repo / 'packages/iST/runtime'))
sys.path.insert(0, str(repo / 'packages/iST/agents/processing/skills/process-dataset/scripts'))
import annotation_v3 as engine
from ist_runtime import pipeline

workspace = repo / '.local/workspaces/autostarfinder-v3-clean-20260920T074758Z'
task = workspace / '.ist/tasks/annotate-auto-starfinder-20260920-529c6052'
state = engine.state_at(task)
root = Path(state['pipeline'])
assert state['status'] == 'completed' and state['pending'] is None
engine.integrity(root, task, state)
assert not (root / pipeline.PUBLISHING).exists()
assert not engine.check(root, task)['gaps']
view = pipeline.inspect(root / 'pipeline.yaml')
assert view['complete_bundle']
assert view['contract_sha256'] == state['published_sha256']
assert view['document_sha256'] == state['publication']['files']
assert view['contract']['validation']['status'] == 'unvalidated'
assert view['execution_contract']['validation']['status'] == 'unvalidated'
assert not view['execution_supported']
reviews = {}
for owner in [*view['modules'], 'overview']:
    review = engine.cached_review(root, task, state, owner)
    assert review is not None, owner
    counts = Counter(f['severity'] for f in review['findings'])
    assert counts['error'] == 0, owner
    reviews[owner] = {'path': state['reviews'][owner]['path'], 'counts': dict(counts),
                     'findings': review['findings']}
index = json.loads((task / 'index.json').read_text())
report = {'checked_at': datetime.now(timezone.utc).isoformat(), 'job_id': os.environ['SLURM_JOB_ID'],
          'publication_verified': True, 'task': str(task), 'pipeline': str(root),
          'source_revision': index['revision'], 'native_files_unchanged': len(index['files']),
          'policy_sha256': state['policy_sha256'], 'contract_sha256': view['contract_sha256'],
          'documents': view['document_sha256'], 'modules': list(view['modules']),
          'scientific_steps': len(view['contract']['steps']), 'workflows': len(view['contract']['workflows']),
          'native_tasks_described': len(view['execution_contract']['tasks']),
          'rounds': state['rounds'], 'usage': state['usage'], 'reviews': reviews,
          'blocking_errors': 0, 'warnings': sum(r['counts'].get('warning', 0) for r in reviews.values()),
          'validation': 'unvalidated', 'runtime_status': 'not_run', 'execution_supported': False}
destination = repo / '.local/checks/autostarfinder-v3-publication-20260921T042724Z.json'
with destination.open('x') as stream:
    stream.write(json.dumps(report, indent=2) + '\n')
print(json.dumps({key: value for key, value in report.items() if key not in {'reviews', 'documents'}}))
