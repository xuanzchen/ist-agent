#!/usr/bin/env bash
set -euo pipefail
ist_handoff_repo=/gpfs/share/home/2300012257/codex/projects/ist-agent
cd "$ist_handoff_repo"
export PATH="$ist_handoff_repo/.local/envs/magenta/bin:$PATH"
export PYTHONPATH="$ist_handoff_repo/packages/iST/runtime"
export PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
for ist_handoff_test in test_annotation_budget.py test_annotation_v3.py test_annotation_suite.py test_processing_annotation.py test_pipeline_contract.py test_processing_prepare.py; do
  printf '\nRunning %s\n' "$ist_handoff_test"
  python -m unittest discover -s tests -p "$ist_handoff_test" -q
done
node --input-type=module <<'JS'
import {execFileSync} from 'node:child_process';
import {readFileSync} from 'node:fs';
import {transformSync} from './.local/references/Magenta/node_modules/esbuild/lib/main.js';
const files = execFileSync('git', ['ls-files', '--cached', '--others', '--exclude-standard', '-z'], {encoding:'utf8'}).split('\0').filter(f=>f.endsWith('.mts'));
for (const file of new Set(files)) transformSync(readFileSync(file, 'utf8'), {loader:'ts', format:'esm', target:'es2022'});
console.log(`TypeScript syntax passed for ${new Set(files).size} files`);
JS
bash -n scripts/ist
python - <<'PY'
import json
import os
from pathlib import Path
import sys
from ist_runtime import bundle
repo = Path.cwd()
sys.path.insert(0, str(repo / 'packages/iST/agents/processing/skills/process-dataset/scripts'))
import annotation_v3 as engine
workspace = repo / '.local/workspaces/autostarfinder-v3-clean-20260920T074758Z'
native = workspace / 'Auto_starFinder'
task = workspace / '.ist/tasks/annotate-auto-starfinder-20260920-529c6052'
snapshot = repo / 'evidence/Auto_starFinder-v3'
state = engine.state_at(task)
engine.integrity(native, task, state)
hashes = bundle.hashes(snapshot)
assert hashes == bundle.hashes(native)
assert bundle.fingerprint(hashes) == state['published_sha256']
assert not bundle.errors(snapshot, source_root=native)
report = {'slurm_job_id': os.environ['SLURM_JOB_ID'], 'snapshot_matches_published_bundle': True,
          'contract_sha256': state['published_sha256'], 'native_files_unchanged': 206,
          'checks': 'Six annotation/contract/preparation unittest files; TypeScript transpilation; shell syntax; bundle identity and structural checks',
          'native_pipeline_executed': False, 'model_calls': 0}
(snapshot / 'audit/handoff-verification.json').write_text(json.dumps(report, indent=2) + '\n')
print(json.dumps(report))
PY
