"""Measure retained annotation usage and repeated work without model requests."""
from collections import Counter, defaultdict
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import statistics

assert os.environ.get('SLURM_JOB_ID'), 'Run inside Slurm'
repo = Path(__file__).resolve().parents[2]
workspace = repo / '.local/workspaces/autostarfinder-v3-clean-20260920T074758Z'
task = workspace / '.ist/tasks/annotate-auto-starfinder-20260920-529c6052'
root = workspace / 'Auto_starFinder'
host = json.loads((task / 'host.json').read_text())
state = json.loads((task / 'state.json').read_text())
keys = ('input', 'cacheRead', 'cacheWrite', 'output', 'reasoning')
totals = Counter()
contexts = []
stops = Counter()
retries = Counter()
for output in host['outputs']:
    with (Path(output) / 'events.jsonl').open() as stream:
        for line in stream:
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if event.get('event') == 'assistant_end':
                usage = event.get('usage') or {}
                totals.update({key: usage.get(key, 0) for key in keys})
                contexts.append(sum(usage.get(key, 0) for key in keys[:3]))
                stops[event.get('stop_reason')] += 1
            elif event.get('event') == 'auto_retry_start':
                retries['retry_starts'] += 1
                retries['max_attempt'] = max(retries['max_attempt'], event['attempt'])
            elif event.get('event') == 'auto_retry_end':
                retries['succeeded' if event.get('success') else 'failed'] += 1

rounds = {}
for file in sorted((task / 'rounds').glob('*/handoff.json')):
    handoff = json.loads(file.read_text())
    folder = file.parent
    review = json.loads((folder / 'review.json').read_text()) if (folder / 'review.json').exists() else None
    assessment = json.loads((folder / 'assessment.json').read_text()) if (folder / 'assessment.json').exists() else None
    rounds[handoff['round']] = {'unit': handoff['unit'], 'action': handoff['next_action'],
                              'tokens': Counter(), 'model_messages': 0, 'tools': Counter(),
                              'errors': sum(f['severity'] == 'error' for f in review['findings']) if review else None,
                              'warnings': sum(f['severity'] == 'warning' for f in review['findings']) if review else None,
                              'assessment_gaps': len(assessment.get('gaps', [])) if assessment else None,
                              'prompt_bytes': (folder / 'prompt.md').stat().st_size}

sessions = {}
transcript_totals = Counter()
read_paths = Counter()
native_reads = Counter()
native_read_requests = Counter()
tools = Counter()
for role, filename in host['sessions'].items():
    tally = Counter()
    role_tools = Counter()
    types = Counter()
    context_sizes = []
    current_round = None
    with Path(filename).open() as stream:
        for line in stream:
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            types[entry.get('type')] += 1
            message = entry.get('message', {})
            content = message.get('content', [])
            if not isinstance(content, list):
                content = [{'type': 'text', 'text': str(content)}]
            if message.get('role') == 'user':
                prompt = '\n'.join(block.get('text', '') for block in content)
                match = re.search(r'Task: [^\n]+; round: [^\n]+/rounds/(\d+)', prompt)
                if match:
                    current_round = int(match.group(1))
            if message.get('role') == 'assistant':
                usage = message.get('usage') or {}
                component = {key: usage.get(key, 0) for key in keys}
                tally.update(component)
                transcript_totals.update(component)
                context_sizes.append(sum(usage.get(key, 0) for key in keys[:3]))
                if current_round in rounds:
                    rounds[current_round]['tokens'].update(component)
                    rounds[current_round]['model_messages'] += 1
                for block in content:
                    if block.get('type') != 'toolCall':
                        continue
                    name = block.get('name', '')
                    tools[name] += 1
                    role_tools[name] += 1
                    if current_round in rounds:
                        rounds[current_round]['tools'][name] += 1
                    if name == 'read':
                        args = block.get('arguments', {})
                        requested = args.get('path') or args.get('paths') or []
                        requested = requested if isinstance(requested, list) else [requested]
                        for raw_path in requested:
                            if not isinstance(raw_path, str):
                                continue
                            path = Path(raw_path)
                            path = (workspace / path).resolve() if not path.is_absolute() else path.resolve()
                            read_paths[str(path)] += 1
                            if path.is_relative_to(root):
                                native_reads[str(path.relative_to(root))] += 1
                                native_read_requests[json.dumps({**args, 'path': str(path)}, sort_keys=True)] += 1
    sessions[role] = {'tokens': dict(tally), 'model_messages': len(context_sizes),
                      'average_input': statistics.mean(context_sizes) if context_sizes else 0,
                      'peak_input': max(context_sizes, default=0), 'tools': dict(role_tools),
                      'entry_types': dict(types)}

by_unit = {}
for role, session in sessions.items():
    unit = role.split(':')[1] if role.startswith('module:') else 'overview'
    record = by_unit.setdefault(unit, {'tokens': Counter(), 'model_messages': 0, 'tools': 0})
    record['tokens'].update(session['tokens'])
    record['model_messages'] += session['model_messages']
    record['tools'] += sum(session['tools'].values())
for unit, record in by_unit.items():
    record['role_invocations'] = sum(r['unit'] == unit for r in rounds.values())
    record['total_tokens'] = sum(record['tokens'].get(key, 0) for key in keys[:4])

first_rounds = set()
seen = set()
for number, record in sorted(rounds.items()):
    pair = (record['unit'], record['action'])
    if pair not in seen:
        first_rounds.add(number)
        seen.add(pair)
followup_tokens = sum(sum(record['tokens'].get(key, 0) for key in keys[:4])
                      for number, record in rounds.items() if number not in first_rounds)
published_sizes = {name: (root / name).stat().st_size for name in state['publication']['files']}
report = {'checked_at': datetime.now(timezone.utc).isoformat(), 'job_id': os.environ['SLURM_JOB_ID'],
          'tokens': dict(totals), 'total_tokens': sum(totals[key] for key in keys[:4]),
          'assistant_messages': len(contexts), 'average_input_tokens': statistics.mean(contexts),
          'median_input_tokens': statistics.median(contexts), 'peak_input_tokens': max(contexts),
          'stop_reasons': dict(stops), 'retries': dict(retries),
          'transcript_matches_event_totals': transcript_totals == totals,
          'transcript_totals': dict(transcript_totals), 'sessions': sessions,
          'by_unit': by_unit, 'tools': dict(tools), 'first_pass_role_invocations': len(first_rounds),
          'followup_role_invocations': len(rounds) - len(first_rounds), 'followup_tokens': followup_tokens,
          'native_read_calls': sum(native_reads.values()), 'distinct_native_read_paths': len(native_reads),
          'identical_native_read_request_repeats': sum(max(count - 1, 0) for count in native_read_requests.values()),
          'top_native_reads': native_reads.most_common(15), 'top_read_paths': read_paths.most_common(15),
          'published_bytes': sum(published_sizes.values()), 'published_file_bytes': published_sizes,
          'rounds': rounds,
          'limits': {'max_rounds': state['max_rounds'], 'max_attempts': state['max_attempts'],
                     'max_tools': state['max_tools'], 'max_seconds': state['max_seconds']}}
destination = repo / '.local/checks/annotation-cost-audit-20260921T051239Z.json'
with destination.open('x') as stream:
    stream.write(json.dumps(report, indent=2) + '\n')
print(json.dumps({key: value for key, value in report.items()
                  if key not in {'sessions', 'rounds', 'top_read_paths', 'published_file_bytes'}}))
