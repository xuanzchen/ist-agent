"""Read-only bundle layout statistics; run in an existing Slurm allocation."""
import json
import os
from collections import Counter
from pathlib import Path

import yaml

assert os.environ.get('SLURM_JOB_ID')
repo = Path(__file__).resolve().parents[2]
root = repo / '.local/workspaces/autostarfinder-v3-clean-20260920T074758Z/Auto_starFinder'
paths = [root / 'pipeline.yaml', root / 'execution.yaml', *sorted((root / 'contracts').glob('*.yaml'))]
result = {'slurm_job_id': os.environ['SLURM_JOB_ID'], 'files': [], 'descriptions': [],
          'project_root_definitions': [], 'project_root_by_parent_field': Counter(),
          'text_characters_by_field': Counter(), 'evidence_arrays': 0, 'evidence_entries': 0}

def walk(value, path, key=''):
    if isinstance(value, dict):
        for name, child in value.items():
            if name == 'evidence' and isinstance(child, list):
                result['evidence_arrays'] += 1
                result['evidence_entries'] += len(child)
            if name == 'project_root' and isinstance(child, dict):
                result['project_root_definitions'].append(path + '/' + name)
            walk(child, path + '/' + name, name)
    elif isinstance(value, list):
        for i, child in enumerate(value):
            walk(child, path + '/' + str(i), key)
    elif isinstance(value, str):
        result['text_characters_by_field'][key] += len(value)
        if 'project_root' in value:
            result['project_root_by_parent_field'][key] += value.count('project_root')
        if key == 'description':
            result['descriptions'].append({'path': path, 'characters': len(value)})

for path in paths:
    raw = path.read_text()
    data = yaml.safe_load(raw)
    name = str(path.relative_to(root))
    execution = data.get('execution', {}) if isinstance(data.get('execution'), dict) else data
    record = {'file': name, 'bytes': path.stat().st_size, 'lines': len(raw.splitlines()),
              'top_level': {k: {'type': type(v).__name__, 'count': len(v) if isinstance(v, (dict, list)) else None}
                            for k, v in data.items()},
              'step_ids': [step['id'] for step in data.get('steps', [])],
              'task_ids': [task['id'] for task in execution.get('tasks', [])],
              'location_count': len(execution.get('locations', {})),
              'binding_count': len(execution.get('bindings', [])),
              'project_root_text_occurrences': raw.count('project_root')}
    result['files'].append(record)
    walk(data, name)

descriptions = result.pop('descriptions')
result['description_summary'] = {'count': len(descriptions),
    'characters': sum(d['characters'] for d in descriptions),
    'longest': sorted(descriptions, key=lambda d: d['characters'], reverse=True)[:4]}
result['text_characters_by_field'] = dict(result['text_characters_by_field'].most_common(16))
result['project_root_by_parent_field'] = dict(result['project_root_by_parent_field'].most_common())
destination = repo / '.local/checks/v3-bundle-layout-20260921.json'
with destination.open('x') as stream:
    json.dump(result, stream, indent=2)
    stream.write('\n')
print(json.dumps(result))
