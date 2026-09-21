"""Acceptance must reject incomplete/stale annotation without running the pipeline."""
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import yaml

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / 'packages/iST/runtime'))
sys.path.insert(0, str(REPO / 'packages/iST/agents/processing/skills/process-dataset/scripts'))
import annotation
from ist_runtime import pipeline


class AnnotationTests(unittest.TestCase):
    def setUp(self):
        environment = patch.dict(os.environ, {
            'PYTHONPATH': str(REPO / 'packages/iST/runtime') + os.pathsep + os.environ.get('PYTHONPATH', ''),
            'PATH': str(Path(sys.executable).parent) + os.pathsep + os.environ.get('PATH', ''),
        })
        environment.start()
        self.addCleanup(environment.stop)
        temporary = tempfile.TemporaryDirectory(prefix='ist-annotation-')
        self.addCleanup(temporary.cleanup)
        base = Path(temporary.name)
        self.root, self.work = base / 'native', base / 'attempt'
        native = self.root / '01_upstream_pipeline'
        native.mkdir(parents=True)
        (native / 'generator_upstream_pipeline.py').write_text('''
raise RuntimeError('Native code must never execute during annotation')
STEP_ORDER = ('detect', 'decode')
STEP_SPECS = {
    'detect': StepSpec('run_detect', 'script_detect', 'detect', 'array', 'dt', 'logs', (('threshold', '--threshold'),)),
    'decode': StepSpec('run_decode', 'script_decode', 'decode', 'array', 'dc', 'logs', (('codebook', '--codebook'), ('image_width', '--img_r'), ('image_width', '--img_c'))),
}
''')
        (native / 'batch_config.upstream.ini').write_text('''[DEFAULT]
auto_starfinder = /unavailable/original/location
script_detect = %(auto_starfinder)s/detect.sh
script_decode = %(auto_starfinder)s/decode.sh
''')
        for name in ('detect', 'decode'):
            (native / (name + '.sh')).write_text('#!/bin/sh\nexit 77\n')
        subprocess.run(['git', 'init', '-q', str(self.root)], check=True)
        subprocess.run(['git', '-C', str(self.root), 'add', '.'], check=True)
        subprocess.run(['git', '-C', str(self.root), '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
                        'commit', '-qm', 'Native input'], check=True)
        annotation.initialize(self.root, self.work)
        self.draft = yaml.safe_load((self.work / 'pipeline.yaml').read_text())
        self.execution = yaml.safe_load((self.work / 'execution.yaml').read_text())
        # Legacy engine fixtures are explicit; generic inventory must not infer
        # a contract from AutoStar-specific registry/configuration conventions.
        step, task = self.draft['steps'][0], self.execution['tasks'][0]
        self.draft['steps'] = [{**copy.deepcopy(step), 'id': name,
            'code': ['01_upstream_pipeline/' + name + '.sh']} for name in ('detect', 'decode')]
        self.execution['tasks'] = [{**copy.deepcopy(task), 'id': name, 'steps': [name],
            'code': ['01_upstream_pipeline/' + name + '.sh']} for name in ('detect', 'decode')]
        self.execution['entrypoints'][0]['path'] = '01_upstream_pipeline/generator_upstream_pipeline.py'
        self.execution.update(backend='slurm', slurm={key: 'TODO: describe scheduler' for key in
            ('job_ids', 'arrays', 'dependencies')})
        self.write()

    def complete(self):
        draft = self.draft
        draft.update(assays=['STARmap'], authorship={'kind': 'human', 'authors': ['Test lab']},
                     inputs={'images': {'format': 'TIFF', 'description': 'Test input'}},
                     outputs={'reads': {'format': 'CSV', 'description': 'Test output'}},
                     environment={'requirements': ['shell']})
        draft['history'] = [{'date': '2026-09-18', 'actor': 'processing', 'action': 'annotated',
                             'description': 'Source-only test', 'code_revision': draft['source']['revision'], 'evidence': []}]
        for step in draft['steps']:
            step['algorithms'] = ['Test-only description, not a scientific validation claim']
            step['inputs'] = {'files': {'format': 'test', 'description': 'test-input'}}
            step['outputs'] = {'files': {'format': 'test', 'description': 'test-output'}}
            keys = ['threshold'] if step['id'] == 'detect' else ['codebook', 'image_width']
            step['parameters'] = {name: {'description': {'threshold': 'Normalized test intensity', 'codebook': 'CSV path',
                                     'image_width': 'Test image XY dimension in pixels'}[name]} for name in keys}
            step['evidence'] = [{'path': step['code'][0], 'lines': [1, 2],
                                 'supports': ['algorithms', 'parameters', 'inputs', 'outputs']}]
        draft['workflows'] = [{'id': 'default', 'description': 'Synthetic sequential file flow',
            'inputs': {'images': {'format': 'test', 'description': 'Native files'}},
            'steps': [{'id': 'spots', 'uses': 'detect', 'inputs': {'files': {'input': 'images'}}},
                      {'id': 'reads', 'uses': 'decode', 'inputs': {'files': {'step': 'spots', 'output': 'files'}}}],
            'outputs': {'decoded': {'step': 'reads', 'output': 'files'}},
            'evidence': [{'path': draft['steps'][0]['code'][0], 'lines': [1, 2],
                          'supports': ['steps', 'inputs', 'outputs']}]}]
        execution = self.execution
        execution['entrypoints'][0].update(invocation='python generator_upstream_pipeline.py', workflows=['default'])
        execution['bindings'] = [{'target': {'step': step['id'], 'parameter': name},
            'source': {'kind': 'config', 'file': '01_upstream_pipeline/batch_config.upstream.ini', 'section': 'DEFAULT', 'key': name},
            'task': step['id'], 'argument': ['--img_r', '--img_c'] if name == 'image_width' else '--' + name}
            for step in draft['steps'] for name in step['parameters']]
        for task in execution['tasks']:
            task.update(scope='One synthetic input', mapping='One task invokes one test stage', completion=['Exit status'])
        execution['lifecycle'] = {key: 'Synthetic test, no native execution' for key in execution['lifecycle']}
        execution['slurm'] = {key: 'Synthetic test scheduler semantics' for key in execution['slurm']}
        execution['evidence'] = [{'path': '01_upstream_pipeline/generator_upstream_pipeline.py', 'lines': [2, 7],
                                 'supports': ['entrypoints', 'bindings', 'tasks', 'lifecycle', 'slurm']}]
        self.write()

    def write(self):
        (self.work / 'pipeline.yaml').write_text(yaml.safe_dump(self.draft, sort_keys=False))
        (self.work / 'execution.yaml').write_text(yaml.safe_dump(self.execution, sort_keys=False))

    def codes(self):
        return {g['code'] for g in annotation.assess(self.root, self.work)['gaps']}

    def test_scaffold_cannot_pass_or_touch_destination(self):
        self.assertIn('schema', self.codes())
        self.assertFalse((self.root / 'pipeline.yaml').exists())
        self.assertIsNone(json.loads((self.work / 'index.json').read_text())['native'])
        self.assertEqual(self.draft['steps'][0]['parameters'], {})  # No mechanical INI dump into science.

    def test_missing_stage_binding_and_meaning_cannot_pass(self):
        self.complete()
        self.assertEqual(self.codes(), set())
        full = copy.deepcopy(self.draft)
        self.draft['steps'].pop()
        self.write()
        self.assertIn('execution_reference', self.codes())
        self.draft = full
        self.execution['bindings'][0]['target']['parameter'] = 'missing'
        self.write()
        self.assertIn('execution_reference', self.codes())
        del self.draft['steps'][0]['parameters']['threshold']['description']
        self.write()
        self.assertIn('schema', self.codes())

    def test_invalid_anchor_and_duplicate_yaml_are_rejected(self):
        self.complete()
        self.draft['steps'][0]['evidence'][0]['lines'] = [1, 999]
        self.write()
        self.assertIn('source_anchor', self.codes())
        with (self.work / 'pipeline.yaml').open('a') as stream:
            stream.write('name: duplicate\n')
        self.assertIn('schema', self.codes())

    def test_one_native_key_can_supply_multiple_arguments(self):
        self.complete()
        binding = self.execution['bindings'][2]
        self.assertEqual(binding['argument'], ['--img_r', '--img_c'])
        self.assertEqual(self.codes(), set())
        binding['argument'] = 42
        self.write()
        self.assertIn('schema', self.codes())

    def test_source_or_destination_changes_block_acceptance(self):
        self.complete()
        (self.root / '01_upstream_pipeline/detect.sh').write_text('changed\n')
        (self.root / 'pipeline.yaml').write_text('user work\n')
        self.assertTrue({'source_changed', 'destination_changed'} <= self.codes())
        self.assertEqual((self.root / 'pipeline.yaml').read_text(), 'user work\n')

    def test_exact_review_required_before_pair_publication(self):
        self.complete()
        result = annotation.assess(self.root, self.work)
        review = self.work / 'review.json'
        doc = {'version': 1, 'contract_sha256': '0' * 64, 'covered_steps': ['detect', 'decode'],
               'covered_workflows': ['default'], 'covered_tasks': ['detect', 'decode'], 'findings': []}
        review.write_text(json.dumps(doc))
        with self.assertRaises(ValueError):
            annotation.publish(self.root, self.work, review)
        self.assertFalse((self.root / 'pipeline.yaml').exists())
        doc['contract_sha256'] = result['contract_sha256']
        review.write_text(json.dumps(doc))
        published = annotation.publish(self.root, self.work, review)
        self.assertEqual(published['runtime_status'], 'not_run')
        self.assertEqual(pipeline.contract_hash(self.root), result['contract_sha256'])
        self.assertTrue((self.root / 'execution.yaml').is_file())

    def finding(self, *, severity='error', message='Grounded test correction'):
        return {'code': 'algorithm', 'severity': severity, 'step': 'detect', 'field': '/steps/detect/algorithms',
                'message': message, 'evidence': [{'path': '01_upstream_pipeline/detect.sh', 'lines': [1, 2]}]}

    def write_review(self, next_round, findings=()):
        document = {'version': 1, 'contract_sha256': pipeline.contract_hash(self.work),
                    'covered_steps': ['detect', 'decode'], 'covered_workflows': ['default'],
                    'covered_tasks': ['detect', 'decode'], 'findings': list(findings)}
        (Path(next_round['folder']) / 'review.json').write_text(json.dumps(document))

    def test_strict_schema_rejects_extra_nested_fields_and_wrong_types(self):
        self.complete()
        original = copy.deepcopy(self.draft)
        for mutate in (
            lambda d: d.update(unexpected=True),
            lambda d: d['steps'][0]['inputs']['files'].update(unknown_flag=True),
            lambda d: d['steps'][0].update(execution={'retry': 42}),
            lambda d: d['steps'][0]['parameters']['threshold'].update(units=[]),
        ):
            self.draft = copy.deepcopy(original)
            mutate(self.draft)
            self.write()
            self.assertIn('schema', self.codes())

    def test_local_parameter_names_and_alternative_workflows(self):
        self.complete()
        self.draft['steps'][0]['parameters']['threshold'].update(default=0.2)
        self.draft['steps'][1]['parameters']['threshold'] = {'description': 'Different algorithm: integer distance',
                                                           'default': 3, 'units': 'pixels'}
        alternative = copy.deepcopy(self.draft['workflows'][0])
        alternative.update(id='alternative', description='Second source-supported choice')
        alternative['steps'][1]['parameters'] = {'threshold': 5}
        self.draft['workflows'].append(alternative)
        self.execution['entrypoints'][0]['workflows'].append('alternative')
        self.execution['bindings'].append({'target': {'step': 'decode', 'parameter': 'threshold'},
            'source': {'kind': 'constant', 'file': '01_upstream_pipeline/decode.sh'}, 'task': 'decode'})
        self.write()
        self.assertEqual(self.codes(), set())
        self.assertEqual(self.draft['steps'][0]['parameters']['threshold']['default'], 0.2)

    def test_workflow_wiring_errors_are_batched(self):
        self.complete()
        workflow = self.draft['workflows'][0]
        self.execution['entrypoints'][0]['workflows'].append('missing')
        workflow['steps'][0]['inputs']['files'] = {'step': 'reads', 'output': 'files'}  # forward reference
        workflow['steps'][1]['inputs']['files'] = {'step': 'spots', 'output': 'absent'}
        workflow['steps'][1]['parameters'] = {'typo': 1}
        workflow['outputs']['decoded'] = {'step': 'reads', 'output': 'absent'}
        self.write()
        errors = annotation.check_draft(self.work)['gaps']
        self.assertEqual(len(errors), 5)
        self.assertIn('workflow_reference', self.codes())

    def test_workflow_unknown_ports_steps_and_duplicates(self):
        self.complete()
        original = copy.deepcopy(self.draft)
        for mutation in (
            lambda w: w['steps'][0].update(id='reads'),
            lambda w: w['steps'][0].update(uses='nonexistent'),
            lambda w: w['steps'][0].update(inputs={}),
            lambda w: w['steps'][0]['inputs'].update(typo={'input': 'images'}),
            lambda w: w['steps'][0]['inputs']['files'].update(input='nonexistent'),
        ):
            with self.subTest(mutation=mutation):
                self.draft = copy.deepcopy(original)
                mutation(self.draft['workflows'][0])
                self.write()
                self.assertIn('workflow_reference', self.codes())

    def test_workflow_coverage_and_source_evidence(self):
        self.complete()
        workflow = self.draft['workflows'][0]
        workflow['steps'].pop()
        workflow['outputs']['decoded']['step'] = 'spots'
        workflow['evidence'][0]['lines'] = [1, 999]
        self.write()
        self.assertTrue({'workflow_coverage', 'source_anchor'} <= self.codes())

    def test_light_checks_do_not_claim_full_acceptance(self):
        self.complete()
        with patch.object(annotation, 'sources', side_effect=AssertionError('Light hook must not hash all native files')):
            self.assertEqual(annotation.check_draft(self.work)['gaps'], [])
        self.execution['evidence'][0]['lines'] = [1, 999]
        self.write()
        self.assertEqual(annotation.check_draft(self.work)['gaps'], [])
        self.assertIn('source_anchor', self.codes())

    def test_final_provenance_cannot_depend_on_disposable_rounds(self):
        self.complete()
        self.draft['history'][0]['evidence'] = [str(self.work / 'index.json')]
        self.draft['validation']['evidence'] = ['rounds/003/review.json']
        self.write()
        gaps = [g for g in annotation.assess(self.root, self.work)['gaps'] if g['code'] == 'temporary_evidence']
        self.assertEqual(len(gaps), 2)
        self.assertEqual(annotation.advance(self.root, self.work)['handoff']['next_action'], 'write')

    def test_review_must_cover_workflows(self):
        self.complete()
        step = annotation.advance(self.root, self.work)
        self.write_review(step)
        path = Path(step['folder']) / 'review.json'
        review = json.loads(path.read_text())
        review['covered_workflows'] = ['absent']
        path.write_text(json.dumps(review))
        self.assertEqual(annotation.advance(self.root, self.work)['handoff']['blocking'][0]['code'], 'review_schema')

    def test_check_cli_exit_status_matches_acceptance(self):
        command = [sys.executable, str(Path(annotation.__file__)), 'check', str(self.root), str(self.work)]
        bad = subprocess.run(command, capture_output=True, text=True, timeout=30)
        self.assertEqual(bad.returncode, 1, bad.stderr)
        self.assertTrue(json.loads(bad.stdout)['gaps'])
        self.complete()
        good = subprocess.run(command, capture_output=True, text=True, timeout=30)
        self.assertEqual(good.returncode, 0, good.stderr)
        self.assertEqual(json.loads(good.stdout)['gaps'], [])

    def test_deleted_original_contract_is_not_an_accepted_destination(self):
        (self.root / 'pipeline.yaml').write_text('original contract')
        task = self.work / 'with-original'
        annotation.initialize(self.root, task)
        (self.root / 'pipeline.yaml').unlink()
        self.assertIn('destination_changed', {g['code'] for g in annotation.assess(self.root, task)['gaps']})

    def test_warning_does_not_trigger_another_round(self):
        self.complete()
        step = annotation.advance(self.root, self.work)
        self.assertEqual(step['handoff']['next_action'], 'review')  # no redundant writer
        self.write_review(step, [self.finding(severity='warning')])
        result = annotation.advance(self.root, self.work)  # accepts durable output left by an interrupted invocation
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(result['rounds'], 1)
        self.assertEqual(len(result['warnings']), 1)
        published = self.root / 'pipeline.yaml'
        mtime = published.stat().st_mtime_ns
        again = annotation.advance(self.root, self.work)
        self.assertEqual(again['status'], 'completed')
        self.assertEqual(published.stat().st_mtime_ns, mtime)

    def test_bad_review_retries_review_without_rewriting_contract(self):
        self.complete()
        first = annotation.advance(self.root, self.work)
        self.write_review(first, [self.finding()])
        path = Path(first['folder']) / 'review.json'
        bad = json.loads(path.read_text())
        bad['findings'][0]['source_evidence'] = bad['findings'][0].pop('evidence')
        path.write_text(json.dumps(bad))
        second = annotation.advance(self.root, self.work)
        self.assertEqual(second['handoff']['next_action'], 'review')
        self.assertEqual(second['handoff']['blocking'][0]['code'], 'review_schema')
        self.assertEqual(second['handoff']['contract_sha256'], pipeline.contract_hash(self.work))
        self.assertFalse((self.root / 'pipeline.yaml').exists())

    def test_stall_and_budget_are_checked_before_a_new_round(self):
        for _ in range(3):
            action = annotation.advance(self.root, self.work)
            self.assertEqual(action['status'], 'active')
            annotation.finish_round(self.root, self.work)  # unchanged, still invalid scaffold
        stopped = annotation.advance(self.root, self.work, max_rounds=20)
        self.assertEqual(stopped['status'], 'stalled')
        self.assertEqual(len(list((self.work / 'rounds').iterdir())), 3)

    def test_interrupted_streams_consume_budget_without_claiming_semantic_stall(self):
        for _ in range(4):
            action = annotation.advance(self.root, self.work, max_rounds=4)
            self.assertEqual(action['status'], 'active')
            state = annotation.state_at(self.work)
            state.update(status='interrupted', error='terminated')
            annotation.save(self.work / 'state.json', state, 'state')
            self.assertEqual(annotation.finish_round(self.root, self.work)['stalled_rounds'], 0)
        self.assertEqual(annotation.advance(self.root, self.work)['status'], 'exhausted')

    def test_fixing_distinct_parameter_errors_counts_as_progress(self):
        self.complete()
        params = self.execution['bindings']
        params[1]['argument'] = 42
        params[2]['argument'] = 43
        self.write()
        annotation.advance(self.root, self.work)
        annotation.finish_round(self.root, self.work)
        params[1]['argument'] = '--codebook'
        self.write()
        annotation.advance(self.root, self.work)
        state = annotation.finish_round(self.root, self.work)
        self.assertEqual(state['stalled_rounds'], 0)
        self.assertEqual(len(state['last_blockers']), 1)

    def test_resume_preserves_budget_and_uses_one_task_directory(self):
        first = annotation.advance(self.root, self.work, max_rounds=1)
        self.complete()  # valid work survived an interruption
        stopped = annotation.advance(self.root, self.work)
        self.assertEqual(stopped['status'], 'exhausted')
        self.assertEqual(stopped['rounds'], 1)
        second = annotation.advance(self.root, self.work, max_rounds=2)
        self.assertEqual(second['handoff']['next_action'], 'review')
        self.assertEqual(second['task'], first['task'])
        self.write_review(second)
        self.assertEqual(annotation.advance(self.root, self.work)['status'], 'completed')

    def test_changed_source_or_baseline_blocks_reuse(self):
        self.complete()
        first = annotation.advance(self.root, self.work)
        self.write_review(first, [self.finding()])
        annotation.finish_round(self.root, self.work)
        (Path(first['folder']) / 'pipeline.yaml').write_text('tampered')
        with self.assertRaisesRegex(ValueError, 'baseline artifacts changed'):
            annotation.advance(self.root, self.work)

    def test_source_change_cannot_start_a_model_round(self):
        self.complete()
        (self.root / '01_upstream_pipeline/detect.sh').write_text('changed')
        result = annotation.advance(self.root, self.work)
        self.assertEqual(result['status'], 'blocked')
        self.assertEqual(result['rounds'], 0)

    def test_policy_change_requires_a_new_task(self):
        with patch.object(annotation, 'policy_digest', return_value='0' * 64):
            with self.assertRaisesRegex(ValueError, 'annotation policy changed'):
                annotation.advance(self.root, self.work)

    def test_review_cannot_modify_contract(self):
        self.complete()
        first = annotation.advance(self.root, self.work)
        self.draft['name'] = 'changed by reviewer'
        self.write()
        self.write_review(first)
        self.assertEqual(annotation.advance(self.root, self.work)['status'], 'blocked')
        self.assertFalse((self.root / 'pipeline.yaml').exists())

    def test_publication_interruption_is_reconciled(self):
        self.complete()
        first = annotation.advance(self.root, self.work)
        self.write_review(first)
        annotation.finish_round(self.root, self.work)
        real_save = annotation.save

        def interrupt_after_publication(path, value, kind=None):
            if kind == 'state' and value['status'] == 'completed':
                raise OSError('Interrupted after publication')
            return real_save(path, value, kind)

        with patch.object(annotation, 'save', side_effect=interrupt_after_publication):
            with self.assertRaisesRegex(OSError, 'Interrupted after publication'):
                annotation.advance(self.root, self.work)
        self.assertTrue((self.root / 'pipeline.yaml').exists())
        self.assertEqual(annotation.advance(self.root, self.work)['status'], 'completed')

    def test_scientific_steps_need_not_mirror_native_jobs(self):
        self.complete()
        self.draft['steps'][0]['id'] = 'spot_detection'
        self.draft['steps'].reverse()
        self.draft['workflows'][0]['steps'][0]['uses'] = 'spot_detection'
        self.execution['tasks'][0]['steps'] = ['spot_detection']
        self.execution['bindings'][0]['target']['step'] = 'spot_detection'
        self.write()
        self.assertEqual(self.codes(), set())

    def test_execution_edit_invalidates_review_and_baseline(self):
        self.complete()
        first = annotation.advance(self.root, self.work)
        self.write_review(first)
        annotation.finish_round(self.root, self.work)
        self.execution['tasks'][0]['scope'] = 'Revised scope requiring review'
        self.write()
        with self.assertRaisesRegex(ValueError, 'exact hash of both'):
            annotation.review_findings(self.root, self.work, Path(first['folder']) / 'review.json', pipeline.contract_hash(self.work))
        again = annotation.advance(self.root, self.work)
        self.assertEqual(again['handoff']['next_action'], 'review')
        (Path(first['folder']) / 'execution.yaml').write_text('tampered')
        with self.assertRaisesRegex(ValueError, 'baseline artifacts changed'):
            annotation.advance(self.root, self.work)

    def test_reviewer_execution_edit_or_external_destination_change_blocks(self):
        self.complete()
        first = annotation.advance(self.root, self.work)
        self.write_review(first)
        self.execution['tasks'][0]['scope'] = 'Reviewer edit'
        self.write()
        self.assertEqual(annotation.advance(self.root, self.work)['status'], 'blocked')
        (self.root / 'execution.yaml').write_text('Unrelated user changes')
        self.assertIn('destination_changed', self.codes())

    def test_review_must_cover_execution_tasks(self):
        self.complete()
        first = annotation.advance(self.root, self.work)
        self.write_review(first)
        path = Path(first['folder']) / 'review.json'
        review = json.loads(path.read_text())
        review['covered_tasks'] = ['detect']
        path.write_text(json.dumps(review))
        result = annotation.advance(self.root, self.work)
        self.assertEqual(result['handoff']['next_action'], 'review')
        self.assertEqual(result['handoff']['blocking'][0]['code'], 'review_schema')

    def test_partial_pair_blocks_inspection_and_resumes_without_model(self):
        self.complete()
        first = annotation.advance(self.root, self.work)
        self.write_review(first)
        annotation.finish_round(self.root, self.work)
        replace = annotation.os.replace

        def interrupted(source, destination):
            if Path(destination) == self.root / 'pipeline.yaml':
                raise OSError('Interrupted between documents')
            return replace(source, destination)

        with patch.object(annotation.os, 'replace', side_effect=interrupted):
            with self.assertRaisesRegex(OSError, 'between documents'):
                annotation.advance(self.root, self.work)
        self.assertTrue((self.root / 'execution.yaml').is_file())
        self.assertFalse((self.root / 'pipeline.yaml').exists())
        with self.assertRaisesRegex(ValueError, 'publication is incomplete'):
            pipeline.inspect(self.root)
        with self.assertRaisesRegex(ValueError, 'resume its existing'):
            annotation.initialize(self.root, self.work / 'another-task')
        result = annotation.advance(self.root, self.work)
        self.assertEqual((result['status'], result['rounds']), ('completed', 1))
        self.assertFalse((self.root / pipeline.PUBLISHING).exists())
        self.assertEqual(pipeline.inspect(self.root)['contract_sha256'], pipeline.contract_hash(self.work))

    def test_host_handoff_repairs_and_resume_does_not_call_model(self):
        tsx = REPO / '.local/references/Magenta/node_modules/.bin/tsx'
        if not tsx.exists():
            self.skipTest('Installed Magenta is needed for the task-host integration check')
        self.complete()
        valid = self.work / 'valid.json'
        valid.write_text(json.dumps({'pipeline': self.draft, 'execution': self.execution}))
        driver = self.work / 'host-check.mts'
        module = REPO / 'packages/iST/agents/processing/annotation.mts'
        driver.write_text('''
import {readFile, writeFile, mkdir} from 'node:fs/promises';
import {existsSync} from 'node:fs';
import {join} from 'node:path';
import assert from 'node:assert/strict';
const [modulePath, root, base, validPath, launcherPath] = process.argv.slice(2);
const {annotatePipeline: runAnnotation, cleanupAnnotation, contractHash} = await import(modulePath);
const annotatePipeline = options => runAnnotation({...options, version: 2});
const valid = JSON.parse(await readFile(validPath, 'utf8'));
const output = join(base, '.ist/sessions/session-one'), resumed = join(base, '.ist/sessions/session-two');
await mkdir(output, {recursive: true}); await mkdir(resumed);
let calls = 0, task, afterTool;
const selections = [], messages = [];
const result = await annotatePipeline({root, output, workspace: base,
  sessionFor: async (role, previous) => {
    const path = previous ?? join(output, role + '.jsonl');
    selections.push([role, previous]);
    if (previous) assert(existsSync(previous));
    else await writeFile(path, role);
    return path;
  },
  onToolEnd: handler => { afterTool = handler; },
  feedback: async message => { messages.push(JSON.parse(message)); },
  prompt: async (prompt) => {
    calls++;
    task = JSON.parse(await readFile(join(output, 'task.json'), 'utf8')).task;
    const state = JSON.parse(await readFile(join(task, 'state.json'), 'utf8'));
    const folder = join(task, 'rounds', String(state.rounds).padStart(3, '0'));
    const draft = join(task, 'pipeline.yaml');
    const execution = join(task, 'execution.yaml');
    if (calls === 1) {
      const broken = structuredClone(valid);
      broken.execution.lifecycle.status = 'TODO: describe status';
      broken.pipeline.steps[0].inputs.files.unexpected = true;
      await writeFile(draft, JSON.stringify(broken.pipeline));
      await writeFile(execution, JSON.stringify(broken.execution));
      afterTool(); afterTool();  // unchanged content produces no duplicate feedback
      delete broken.pipeline.steps[0].inputs.files.unexpected;
      await writeFile(draft, JSON.stringify(broken.pipeline));
      afterTool(); afterTool();
    } else if (calls === 2) {
      const input = JSON.parse(await readFile(join(folder, 'handoff.json'), 'utf8'));
      assert(input.blocking.some(x => x.code === 'placeholder'));
      // Execution-only edits must trigger the same deterministic feedback hook.
      await writeFile(execution, JSON.stringify({...valid.execution, unexpected: true}));
      afterTool();
      await writeFile(execution, JSON.stringify(valid.execution));
      afterTool();
    } else if (calls === 4) {
      valid.pipeline.steps[0].algorithms = ['Revised test-only description'];
      await writeFile(draft, JSON.stringify(valid.pipeline));
      afterTool();
    } else if (calls === 3 || calls === 5) {
      await writeFile(join(folder, 'review.json'), JSON.stringify({
        version: 1, contract_sha256: contractHash(task), covered_steps: ['detect', 'decode'], covered_workflows: ['default'],
        covered_tasks: ['detect', 'decode'],
        findings: calls === 3 ? [{code: 'algorithm', severity: 'error', step: 'detect',
          field: '/steps/detect/algorithms', message: 'Synthetic source correction',
          evidence: [{path: '01_upstream_pipeline/detect.sh', lines: [1, 2]}]}] : []}));
    } else throw new Error('Unexpected model turn');
  }});
assert.equal(result.status, 'completed');
assert.equal(result.rounds, 5);
assert.equal(calls, 5);
assert.deepEqual(selections.map(x => x[0]), ['write', 'write', 'review', 'write', 'review']);
assert.equal(selections.filter(x => x[1] === undefined).length, 2); // one independent session per role
assert.equal(selections[1][1], selections[3][1]);
assert.notEqual(selections[1][1], selections[4][1]);
assert.equal(messages.length, 4);
assert(messages[0].total_gaps > 0);
assert.equal(messages[1].total_gaps, 0); // no acceptance claim from the lightweight hook
assert(messages[2].gaps.some(x => x.field.startsWith('/execution.yaml')));
assert.equal(messages[3].total_gaps, 0);
assert.equal(afterTool, undefined);
const reviewHandoff = JSON.parse(await readFile(join(task, 'rounds/005/handoff.json'), 'utf8'));
assert.equal(reviewHandoff.review_scope, 'changes_and_impacts');
assert.equal(reviewHandoff.reviewed_basis.review, 'rounds/003/review.json');
const repeated = await annotatePipeline({root, output: resumed, workspace: base, resume: task,
  sessionFor: async () => {throw new Error('Completed task must not start a session');},
  prompt: async () => {throw new Error('Completed task must not call model');}});
assert.equal(repeated.status, 'completed');
assert.equal(JSON.parse(await readFile(join(resumed, 'task.json'), 'utf8')).task, task);
assert.equal(cleanupAnnotation({root, workspace: base, task, keepTrace: true}), false);
const published = await readFile(join(root, 'execution.yaml'));
await writeFile(join(root, 'execution.yaml'), 'new user changes');
assert.throws(() => cleanupAnnotation({root, workspace: base, task}), /Published contract changed/);
assert(existsSync(task)); assert(existsSync(output));
await writeFile(join(root, 'execution.yaml'), published);
const unrelated = join(base, '.ist/sessions/unrelated');
await mkdir(unrelated);
await writeFile(join(unrelated, 'task.json'), JSON.stringify({task: 'another task'}));
const hostPath = join(task, 'host.json'), host = JSON.parse(await readFile(hostPath, 'utf8'));
await writeFile(hostPath, JSON.stringify({...host, outputs: [...host.outputs, unrelated]}));
assert.throws(() => cleanupAnnotation({root, workspace: base, task}), /ownership mismatch/);
assert(existsSync(output)); // all ownership checks precede any deletion
await writeFile(hostPath, JSON.stringify(host));
assert.equal(cleanupAnnotation({root, workspace: base, task}), true);
assert(!existsSync(task)); assert(!existsSync(output)); assert(!existsSync(resumed));
assert(existsSync(unrelated));
assert.deepEqual(await readFile(join(root, 'execution.yaml')), published);

// An interrupted call retains its artifacts and reuses the writer session on resume.
const needsRepair = structuredClone(valid);
needsRepair.execution.lifecycle.status = 'TODO: describe status';
await writeFile(join(root, 'execution.yaml'), JSON.stringify(needsRepair.execution));
const failedOutput = join(base, '.ist/sessions/interrupted');
await mkdir(failedOutput);
let interruptedTask, writer;
await assert.rejects(annotatePipeline({root, output: failedOutput, workspace: base,
  sessionFor: async (role, previous) => {
    writer = join(failedOutput, 'writer.jsonl'); await writeFile(writer, 'partial session'); return writer;
  },
  prompt: async () => {
    interruptedTask = JSON.parse(await readFile(join(failedOutput, 'task.json'), 'utf8')).task;
    throw new Error('Synthetic interruption');
  }}), /Synthetic interruption/);
assert.equal(cleanupAnnotation({root, workspace: base, task: interruptedTask}), false);
assert(existsSync(failedOutput));
const nextOutput = join(base, '.ist/sessions/interrupted-resume'); await mkdir(nextOutput);
await assert.rejects(annotatePipeline({root, output: nextOutput, workspace: base, resume: interruptedTask,
  sessionFor: async (role, previous) => {assert.equal(previous, writer); return previous;},
  prompt: async () => {throw new Error('Resumed interruption');}}), /Resumed interruption/);

// Recover a transport failure in place: retain completed edits, reuse the writer,
// and accept a fully saved review without paying for a duplicate model invocation.
const automaticOutput = join(base, '.ist/sessions/automatic'); await mkdir(automaticOutput);
const recoveryAttempts = [], roles = [];
let automaticCalls = 0;
const expected = structuredClone(valid);
expected.pipeline.steps[0].unknowns = ['Synthetic saved progress'];
const automatic = await annotatePipeline({root, output: automaticOutput, workspace: base,
  sessionFor: async (role, previous) => {
    roles.push([role, previous]);
    const file = previous ?? join(automaticOutput, role + '.jsonl');
    if (!previous) await writeFile(file, role);
    return file;
  },
  recover: async (error, attempt) => {
    assert.equal(error.message, 'terminated'); recoveryAttempts.push(attempt); return true;
  },
  prompt: async () => {
    automaticCalls++;
    const task = JSON.parse(await readFile(join(automaticOutput, 'task.json'), 'utf8')).task;
    const state = JSON.parse(await readFile(join(task, 'state.json'), 'utf8'));
    const folder = join(task, 'rounds', String(state.rounds).padStart(3, '0'));
    if (automaticCalls === 1) {
      await writeFile(join(task, 'pipeline.yaml'), JSON.stringify(expected.pipeline));
      throw new Error('terminated');
    } else if (automaticCalls === 2) {
      assert.deepEqual(JSON.parse(await readFile(join(task, 'pipeline.yaml'), 'utf8')), expected.pipeline);
      await writeFile(join(task, 'execution.yaml'), JSON.stringify(expected.execution));
    } else if (automaticCalls === 3) {
      await writeFile(join(folder, 'review.json'), JSON.stringify({version: 1,
        contract_sha256: contractHash(task), covered_steps: ['detect', 'decode'], covered_workflows: ['default'],
        covered_tasks: ['detect', 'decode'], findings: []}));
      throw new Error('terminated');
    } else throw new Error('Recovery repeated completed work');
  }});
assert.equal(automatic.status, 'completed', JSON.stringify(automatic));
assert.equal(automatic.rounds, 3);
assert.equal(automaticCalls, 3);
assert.deepEqual(recoveryAttempts, [1, 2]);
assert.deepEqual(roles.map(x => x[0]), ['write', 'write', 'review']);
assert.equal(roles[1][1], join(automaticOutput, 'write.jsonl'));
assert.equal(roles[2][1], undefined);
// The actual launcher must honor that accepted result despite the last stream's
// error, otherwise it would report failure and skip successful-task cleanup.
const launcher = await readFile(launcherPath, 'utf8');
const completion = launcher.slice(launcher.indexOf('    receipt.status = pauseRequested'),
  launcher.indexOf('    if (requireVision'));
assert(completion.includes('receipt.annotation.status'));
const finishReceipt = new Function('receipt', 'pauseRequested', completion + '; return receipt;');
const receipt = finishReceipt({annotation: automatic, model_error: 'terminated',
  model_errors: ['terminated']}, false);
assert.equal(receipt.status, 'completed');
assert.equal(receipt.model_error, undefined);
assert.deepEqual(receipt.model_errors, ['terminated']);
assert.equal(finishReceipt({model_error: 'terminated'}, false).status, 'failed');
assert.equal(finishReceipt({annotation: {status: 'exhausted'}}, false).status, 'exhausted');
assert.equal(finishReceipt({annotation: automatic, limit_reached: 'deadline'}, false).status, 'failed');

// A persistent outage stops after two recoveries; refusal and the total round
// budget can stop sooner. None of these paths publishes an unreviewed draft.
for (const mode of ['outage', 'refused', 'budget', 'source-changed']) {
  const output = join(base, '.ist/sessions/' + mode); await mkdir(output);
  const sourcePath = join(root, '01_upstream_pipeline/detect.sh');
  const sourceBefore = await readFile(sourcePath), contractBefore = contractHash(root);
  let calls = 0, recoveries = 0;
  const run = annotatePipeline({root, output, workspace: base, maxRounds: mode === 'budget' ? 1 : 8,
    sessionFor: async (role, previous) => {
      const path = previous ?? join(output, role + '.jsonl');
      if (!previous) await writeFile(path, role);
      return path;
    },
    recover: async () => { recoveries++; return mode !== 'refused'; },
    prompt: async () => {
      calls++;
      if (mode === 'source-changed') await writeFile(sourcePath, '# Changed while disconnected');
      throw new Error('Synthetic provider failure');
    }});
  if (mode === 'budget' || mode === 'source-changed') {
    const result = await run;
    assert.equal(result.status, mode === 'budget' ? 'exhausted' : 'blocked');
    assert.equal(calls, 1);
  } else {
    await assert.rejects(run, /Synthetic provider failure/);
    assert.equal(calls, mode === 'outage' ? 3 : 1);
    assert.equal(recoveries, mode === 'outage' ? 2 : 1);
  }
  assert.equal(contractHash(root), contractBefore);
  await writeFile(sourcePath, sourceBefore);
}
''')
        result = subprocess.run([str(tsx), str(driver), str(module), str(self.root), str(self.work), str(valid),
                                 str(REPO / 'scripts/run-agent-session.mts')],
                                capture_output=True, text=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


class GenericAnnotationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='ist-generic-')
        self.addCleanup(temporary.cleanup)
        self.root, self.work = Path(temporary.name) / 'native', Path(temporary.name) / 'annotation'
        self.root.mkdir()

    def prepare(self, notebook=False):
        source = "raise RuntimeError('Never import this source')\ndef threshold(image, cutoff=0.5):\n    return image > cutoff\n"
        path = 'analysis.ipynb' if notebook else 'analysis.py'
        if notebook:
            (self.root / path).write_text(json.dumps({'nbformat': 4, 'nbformat_minor': 5, 'metadata': {}, 'cells': [
                {'cell_type': 'markdown', 'metadata': {}, 'source': ['Example']},
                {'cell_type': 'code', 'metadata': {'tags': ['parameters']}, 'source': source.splitlines(keepends=True),
                 'outputs': [], 'execution_count': None}]}))
        else:
            (self.root / path).write_text(source)
        annotation.initialize(self.root, self.work)
        science, execution = (pipeline.load(self.work / name) for name in pipeline.DOCUMENTS)
        artifact = {'format': 'array', 'description': 'Synthetic intensity array', 'axes': 'YX',
                    'constraints': ['Same shape for input and output']}
        science.update(assays=['Synthetic test'], authorship={'kind': 'human', 'authors': ['Test']},
            inputs={'image': artifact}, outputs={'mask': artifact}, environment={'requirements': ['numpy']})
        anchor = {'path': path, 'lines': [2, 3], **({'cell': 1} if notebook else {})}
        science['steps'] = [{'id': 'threshold', 'algorithms': ['Elementwise comparison'], 'code': [path],
            'parameters': {'cutoff': {'description': 'Comparison threshold', 'default': 0.5, 'role': 'scientific'}},
            'inputs': {'image': artifact}, 'outputs': {'mask': artifact}, 'checks': [], 'unknowns': ['No runtime checks'],
            'evidence': [{**anchor, 'supports': ['algorithms', 'parameters', 'inputs', 'outputs']}]}]
        science['workflows'] = [{'id': 'threshold_image', 'description': 'One native function', 'inputs': {'image': artifact},
            'steps': [{'id': 'mask', 'uses': 'threshold', 'inputs': {'image': {'input': 'image'}}}],
            'outputs': {'mask': {'step': 'mask', 'output': 'mask'}},
            'evidence': [{**anchor, 'supports': ['steps', 'inputs', 'outputs']}]}]
        science['history'] = [{'date': '2026-09-19', 'actor': 'Test', 'action': 'annotated',
            'description': 'Synthetic source-only fixture', 'code_revision': None, 'evidence': [path]}]
        execution['entrypoints'] = [{'id': 'entry', 'path': path, 'kind': 'notebook' if notebook else 'function',
            **({} if notebook else {'symbol': 'threshold'}), 'invocation': 'Call threshold(image, cutoff=0.5)',
            'workflows': ['threshold_image']}]
        execution['bindings'] = [{'target': {'step': 'threshold', 'parameter': 'cutoff'}, 'task': 'call',
            'source': {'kind': 'notebook' if notebook else 'python', 'file': path, 'key': 'cutoff',
                       **({'cell': 1} if notebook else {'symbol': 'threshold'})}}]
        execution['tasks'] = [{'id': 'call', 'steps': ['threshold'], 'code': [path], 'scope': 'One array',
                              'mapping': 'One native function call', 'completion': ['Function returns mask']}]
        execution['lifecycle'] = {key: 'No scheduler; synchronous function call' for key in execution['lifecycle']}
        execution['evidence'] = [{**anchor, 'supports': ['entrypoints', 'bindings', 'tasks', 'lifecycle']}]
        self.science, self.execution = science, execution
        self.write()

    def write(self):
        for name, value in zip(pipeline.DOCUMENTS, (self.science, self.execution)):
            (self.work / name).write_text(yaml.safe_dump(value, sort_keys=False))

    def test_no_git_python_function_has_no_ini_or_slurm_requirement(self):
        self.prepare()
        index = json.loads((self.work / 'index.json').read_text())
        self.assertIsNone(index['native'])
        self.assertIsNone(index['revision'])
        self.assertEqual(index['candidates'][0]['symbols'][0]['parameters'], ['image', 'cutoff'])
        self.assertEqual(annotation.assess(self.root, self.work)['gaps'], [])
        inspected = pipeline.inspect(self.work / 'pipeline.yaml', source_root=self.root)
        self.assertFalse(inspected['execution_supported'])

    def test_notebook_cell_inventory_binding_and_source_anchors(self):
        self.prepare(notebook=True)
        index = json.loads((self.work / 'index.json').read_text())
        self.assertEqual(index['candidates'][0]['cells'][0]['index'], 1)
        self.assertEqual(annotation.assess(self.root, self.work)['gaps'], [])
        self.science['steps'][0]['evidence'][0]['cell'] = 0  # markdown is not executable source
        self.write()
        self.assertIn('source_anchor', {g['code'] for g in annotation.assess(self.root, self.work)['gaps']})
        self.execution['bindings'][0]['source']['cell'] = 999
        self.write()
        self.assertTrue(annotation.assess(self.root, self.work)['gaps'])

    def test_cross_document_targets_cycles_and_missing_bindings(self):
        self.prepare()
        self.execution['bindings'][0]['target']['parameter'] = 'typo'
        self.execution['tasks'][0]['depends_on'] = ['call']
        self.execution['entrypoints'][0]['workflows'].append('unknown')
        self.write()
        errors = annotation.check_draft(self.work)['gaps']
        self.assertTrue(any('cycle' in e['message'] for e in errors))
        self.assertTrue(any('Parameter has no source binding' in e['message'] for e in errors))
        self.assertTrue(any('Unknown parameter' in e['message'] for e in errors))
        self.assertTrue(any('Unknown workflow' in e['message'] for e in errors))

    def test_strict_execution_shapes_are_portable(self):
        self.prepare()
        original = copy.deepcopy(self.execution)
        for mutate in (
            lambda e: e.update(slurm={'job_ids': 'none', 'arrays': 'none', 'dependencies': 'none'}),
            lambda e: e['bindings'][0]['target'].update(input='image'),
            lambda e: e['bindings'][0]['target'].pop('step'),
            lambda e: e['entrypoints'][0].pop('symbol'),
            lambda e: e['tasks'][0].update(resources=12),
        ):
            self.execution = copy.deepcopy(original)
            mutate(self.execution)
            self.write()
            self.assertTrue(annotation.check_draft(self.work)['gaps'])


if __name__ == '__main__':
    unittest.main()
