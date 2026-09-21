"""Exercise modular annotation through publication without executing native code."""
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
import annotation_v3 as engine
import source_inventory
from ist_runtime import bundle, pipeline


class Fixture:
    def __init__(self, base, kind='python', count=3, **budgets):
        self.root, self.work = base / 'native', base / 'task'
        self.root.mkdir()
        self.specs, self.docs = [], {}
        artifact = {'format': 'array', 'description': 'Synthetic intensity array', 'axes': 'YX', 'units': 'counts'}
        for i in range(count):
            mid = chr(ord('a') + i)
            suffix = {'python': '.py', 'notebook': '.ipynb', 'mixed': '.m' if i == 0 else '.sh'}[kind]
            name = mid + suffix
            source = "raise RuntimeError('Must never execute native source')\ndef scale(image, gain=2):\n    return image * gain\n"
            anchor = {'path': name, 'lines': [2, 3]}
            if kind == 'notebook':
                source = json.dumps({'cells': [{'cell_type': 'code', 'source': source.splitlines(True), 'metadata': {}}]})
                anchor['cell'] = 0
            elif kind == 'mixed':
                source = 'function y = scale(x, gain)\ngain = 2;\ny = x * gain;\n' if i == 0 else '#!/bin/sh\n# execute MATLAB scale\nexit 77\n'
            (self.root / name).write_text(source)
            self.specs.append({'id': mid, 'description': 'Scale intensity', 'sources': [name], 'depends_on': ['a'] if mid == 'b' else []})
            step = {'id': mid + '_scale', 'algorithms': ['Multiply intensity by gain'], 'code': [name],
                'parameters': {'gain': {'description': 'Intensity multiplier', 'default': 2, 'role': 'scientific'}},
                'inputs': {'image': artifact}, 'outputs': {'image': artifact}, 'checks': [], 'unknowns': [],
                'evidence': [{**anchor, 'supports': ['algorithms', 'parameters', 'inputs', 'outputs']}]}
            location = {'file': name, 'lines': [2, 3], **({'cell': 0} if kind == 'notebook' else {})}
            self.docs[mid] = {'version': 1, 'id': mid, 'steps': [step], 'execution': {
                'locations': {}, 'bindings': [{'target': {'step': step['id'], 'parameter': 'gain'}, 'source': location}],
                'tasks': [{'id': mid + '_call', 'steps': [step['id']], 'code': [name], 'scope': 'One image',
                          'mapping': 'Native scale call', 'completion': ['Function returns']}]},
                'evidence': [anchor], 'unknowns': []}
        engine.initialize(self.root, self.work, **budgets)
        self.scope = {'version': 3, 'modules': self.specs, 'shared_sources': [], 'notes': 'Synthetic independent fixture modules',
            'coverage': [{'path': m['sources'][0], 'status': 'included', 'modules': [m['id']], 'reason': 'Scientific implementation'} for m in self.specs]}
        science, execution = (pipeline.load(self.work / n) for n in bundle.ROOTS)
        science.update(assays=['Synthetic fixture'], authorship={'kind': 'human', 'authors': ['Test fixture']},
            inputs={'image': artifact}, outputs={'image': artifact}, environment={'requirements': ['Native interpreter']},
            history=[{'date': '2026-09-20', 'actor': 'Test', 'action': 'annotated', 'description': 'Source only',
                      'code_revision': None, 'evidence': [self.specs[0]['sources'][0]]}])
        nodes = [{'id': m['id'], 'uses': m['id'] + '_scale', 'inputs': {'image': {'input': 'image'} if i == 0 else
            {'step': self.specs[i-1]['id'], 'output': 'image'}}} for i, m in enumerate(self.specs)]
        anchor = self.docs['a']['evidence'][0]
        science['workflows'] = [{'id': 'all', 'description': 'Synthetic sequential scaling', 'inputs': {'image': artifact},
            'steps': nodes, 'outputs': {'image': {'step': self.specs[-1]['id'], 'output': 'image'}},
            'evidence': [{**anchor, 'supports': ['steps', 'inputs', 'outputs']}]}]
        execution.update(backend='matlab' if kind == 'mixed' else 'local',
            entrypoints=[{'id': 'call', 'path': anchor['path'], 'kind': 'notebook' if kind == 'notebook' else 'cli',
                         'invocation': 'Native invocation requires input image', 'workflows': ['all']}],
            lifecycle={key: 'Synchronous native call; no scheduler' for key in execution['lifecycle']}, evidence=[anchor])
        self.science, self.execution = science, execution

    def stage(self):
        engine.save(self.work / 'scope.json', self.scope)
        for mid, doc in self.docs.items():
            engine.write_yaml(engine.module_path(self.work, mid), doc)
        engine.write_yaml(self.work / 'pipeline.yaml', self.science)
        engine.write_yaml(self.work / 'execution.yaml', self.execution)
        engine.sync_index(self.work)

    def respond(self, nxt, findings=()):
        handoff, folder = nxt['handoff'], Path(nxt['folder'])
        action, unit = handoff['next_action'], handoff['unit']
        if action == 'scope':
            engine.save(self.work / 'scope.json', self.scope)
        elif action == 'write':
            engine.write_yaml(engine.module_path(self.work, unit), self.docs[unit])
        elif action == 'integrate':
            current = pipeline.load(self.work / 'pipeline.yaml')
            engine.write_yaml(self.work / 'pipeline.yaml', {**self.science, 'modules': current['modules'], 'coverage': current['coverage']})
            engine.write_yaml(self.work / 'execution.yaml', self.execution)
        elif action == 'review':
            engine.save(folder / 'review.json', {'version': 3, 'scope': unit, 'basis_sha256': handoff['basis_sha256'],
                'covered_sources': sorted({p for m in self.specs for p in m['sources']} | set(self.scope['shared_sources'])),
                'covered_modules': [m['id'] for m in self.specs] if unit == 'overview' else [unit], 'findings': list(findings)})
            return
        engine.save(folder / 'result.json', {'version': 3, 'status': 'ready', 'summary': 'Source-grounded fixture', 'scope_requests': []})

    def run(self):
        actions = []
        for _ in range(30):
            nxt = engine.advance(self.root, self.work)
            if nxt['status'] != 'active':
                return nxt, actions
            actions.append((nxt['handoff']['next_action'], nxt['handoff']['unit']))
            self.respond(nxt)
        raise AssertionError('Coordinator did not terminate')


class V3Tests(unittest.TestCase):
    def fixture(self, **kwargs):
        tmp = tempfile.TemporaryDirectory(prefix='ist-v3-')
        self.addCleanup(tmp.cleanup)
        return Fixture(Path(tmp.name), **kwargs)

    def test_multi_pipeline_source_only_acceptance(self):
        for kind in ('python', 'notebook', 'mixed'):
            with self.subTest(kind=kind):
                f = self.fixture(kind=kind)
                original = source_inventory.sources(f.root)
                result, actions = f.run()
                self.assertEqual(result['status'], 'completed', result)
                self.assertEqual(len(actions), 9)
                self.assertEqual(source_inventory.sources(f.root), original)
                view = pipeline.inspect(f.root / 'pipeline.yaml')
                self.assertEqual(len(view['document_sha256']), 5)
                self.assertEqual(view['contract']['validation']['status'], 'unvalidated')
                self.assertFalse(view['execution_supported'])
                self.assertEqual(engine.advance(f.root, f.work)['status'], 'completed')

    def test_selective_read_and_root_task_follow_dependencies(self):
        f = self.fixture(); f.stage()
        engine.module_path(f.work, 'c').write_text('broken: [')
        view = pipeline.inspect(f.work / 'pipeline.yaml', source_root=f.root, module='b')
        self.assertEqual(set(view['modules']), {'a', 'b'})
        self.assertFalse(view['complete_bundle'])
        self.assertTrue(bundle.errors(f.work))
        execution = pipeline.load(f.work / 'execution.yaml')
        execution['tasks'].append({'id': 'root_call', 'steps': ['b_scale'], 'code': ['b.py'],
            'scope': 'One image', 'mapping': 'Calls b', 'completion': [], 'depends_on': ['a_call']})
        engine.write_yaml(f.work / 'execution.yaml', execution)
        view = bundle.read(f.work, task='root_call')
        self.assertEqual(set(view['modules']), {'a', 'b'})
        self.assertEqual(bundle.errors(f.work, source_root=f.root, view=view), [])

    def test_manifest_paths_hashes_and_dependency_cycles(self):
        f = self.fixture(); f.stage()
        original = pipeline.contract_hash(f.work)
        (f.work / 'contracts/unindexed.yaml').write_text('Native file unrelated to this bundle')
        self.assertEqual(pipeline.contract_hash(f.work), original)
        doc = copy.deepcopy(f.docs['a']); doc['steps'][0]['algorithms'].append('Extra reviewed detail')
        engine.write_yaml(engine.module_path(f.work, 'a'), doc)
        self.assertNotEqual(pipeline.contract_hash(f.work), original)
        science = pipeline.load(f.work / 'pipeline.yaml')
        science['modules'][0]['depends_on'] = ['b']
        engine.write_yaml(f.work / 'pipeline.yaml', science)
        self.assertIn('Cyclic', str(bundle.errors(f.work)))
        science['modules'][0]['path'] = '../escape.yaml'
        engine.write_yaml(f.work / 'pipeline.yaml', science)
        with self.assertRaises(ValueError):
            pipeline.document_hashes(f.work)

    def test_interface_mismatch_and_module_binding_errors(self):
        f = self.fixture(); f.stage()
        doc = copy.deepcopy(f.docs['b']); doc['steps'][0]['inputs']['image']['axes'] = 'ZYX'
        engine.write_yaml(engine.module_path(f.work, 'b'), doc)
        self.assertIn('differs in axes', str(bundle.errors(f.work)))
        doc['execution']['bindings'] = []
        engine.write_yaml(engine.module_path(f.work, 'b'), doc)
        self.assertIn('no module source binding', str(engine.module_errors(f.root, f.work, 'b')))
        nxt = engine.advance(f.root, f.work)
        # a is reviewed first; b's error remains assigned to b's writer.
        f.respond(nxt)
        nxt = engine.advance(f.root, f.work)
        self.assertEqual((nxt['handoff']['next_action'], nxt['handoff']['unit']), ('write', 'b'))

    def test_interface_changes_invalidate_dependents_only(self):
        f = self.fixture(); f.stage(); state = engine.state_at(f.work)
        before = {mid: engine.review_key(f.work, state, mid) for mid in f.docs}
        doc = copy.deepcopy(f.docs['a']); doc['steps'][0]['algorithms'].append('Detailed description')
        engine.write_yaml(engine.module_path(f.work, 'a'), doc)
        self.assertEqual(engine.review_key(f.work, state, 'b'), before['b'])
        doc['steps'][0]['outputs']['image']['units'] = 'normalized intensity'
        engine.write_yaml(engine.module_path(f.work, 'a'), doc)
        self.assertNotEqual(engine.review_key(f.work, state, 'b'), before['b'])
        self.assertEqual(engine.review_key(f.work, state, 'c'), before['c'])

    def test_cross_module_review_repair_returns_to_original_reviewer(self):
        f = self.fixture(); f.stage()
        first = engine.advance(f.root, f.work)
        finding = {'target': 'c', 'code': 'algorithm', 'severity': 'error', 'field': '/steps',
                   'message': 'Correct c from source', 'evidence': f.docs['c']['evidence']}
        f.respond(first, [finding])
        nxt = engine.advance(f.root, f.work)
        self.assertEqual((nxt['handoff']['next_action'], nxt['handoff']['unit']), ('write', 'c'))
        f.respond(nxt)
        nxt = engine.advance(f.root, f.work)
        self.assertEqual((nxt['handoff']['next_action'], nxt['handoff']['unit']), ('review', 'a'))

    def test_scope_finding_is_routed_to_scope_and_survives_index_rebuild(self):
        f = self.fixture(); f.stage()
        nxt = engine.advance(f.root, f.work)
        finding = {'target': 'overview', 'code': 'scope-description', 'severity': 'error',
            'field': 'modules[a].description', 'message': 'Correct the source responsibility', 'evidence': f.docs['a']['evidence']}
        f.respond(nxt, [finding])
        nxt = engine.advance(f.root, f.work)
        self.assertEqual(nxt['handoff']['next_action'], 'scope')
        f.scope['modules'][0]['description'] = 'Source-corrected intensity scaling'
        f.respond(nxt)
        nxt = engine.advance(f.root, f.work)
        self.assertEqual((nxt['handoff']['next_action'], nxt['handoff']['unit']), ('review', 'a'))
        f.respond(nxt)
        result, _ = f.run()
        self.assertEqual(result['status'], 'completed', result)
        self.assertEqual(pipeline.load(f.root / 'pipeline.yaml')['modules'][0]['description'], f.scope['modules'][0]['description'])

    def test_integrator_cannot_silently_edit_a_derived_module_index(self):
        f = self.fixture(); f.stage()
        execution = pipeline.load(f.work / 'execution.yaml')
        execution['lifecycle']['status'] = 'TODO: inspect status'
        engine.write_yaml(f.work / 'execution.yaml', execution)
        for _ in range(3):
            nxt = engine.advance(f.root, f.work); f.respond(nxt)
        nxt = engine.advance(f.root, f.work)
        self.assertEqual(nxt['handoff']['next_action'], 'integrate')
        f.respond(nxt)
        science = pipeline.load(f.work / 'pipeline.yaml')
        science['modules'][0]['description'] = 'Silently changed generated metadata'
        engine.write_yaml(f.work / 'pipeline.yaml', science)
        state = engine.finish_round(f.root, f.work)
        self.assertIn('code-maintained', str(state['last']['gaps']))
        nxt = engine.advance(f.root, f.work)
        self.assertEqual(nxt['handoff']['next_action'], 'integrate')
        self.assertIn('needs_scope', str(nxt['handoff']['blocking']))

    def test_partial_publication_is_guarded_and_recovers_without_model(self):
        f = self.fixture(); f.stage()
        for _ in range(4):
            nxt = engine.advance(f.root, f.work); f.respond(nxt)
        replace = engine.os.replace
        def interrupt(src, dst):
            if Path(dst) == f.root / 'execution.yaml':
                raise OSError('simulated publication interruption')
            return replace(src, dst)
        with patch.object(engine.os, 'replace', side_effect=interrupt):
            result = engine.advance(f.root, f.work)
        self.assertEqual(result['status'], 'blocked')
        self.assertTrue((f.root / pipeline.PUBLISHING).exists())
        with self.assertRaises(ValueError):
            pipeline.inspect(f.root / 'pipeline.yaml')
        # A durable publication intent is recoverable even after an I/O error.
        result = engine.advance(f.root, f.work)
        self.assertEqual(result['status'], 'completed', result)
        self.assertEqual(result['rounds'], 4)
        self.assertEqual(bundle.hashes(f.root), bundle.hashes(f.work))

    def test_overview_can_route_interface_correction_to_module_owner(self):
        f = self.fixture(); f.stage()
        doc = copy.deepcopy(f.docs['b']); doc['steps'][0]['inputs']['image']['axes'] = 'ZYX'
        engine.write_yaml(engine.module_path(f.work, 'b'), doc)
        for _ in range(3):
            nxt = engine.advance(f.root, f.work); f.respond(nxt)
        nxt = engine.advance(f.root, f.work)
        self.assertEqual(nxt['handoff']['next_action'], 'integrate')
        engine.save(Path(nxt['folder']) / 'result.json', {'version': 3, 'status': 'needs_repair',
            'summary': 'b axes mismatch', 'scope_requests': [], 'repair_requests': [{
                'target': 'b', 'code': 'interface', 'severity': 'error', 'field': '/steps/b_scale/inputs/image',
                'message': 'Source preserves YX axes', 'evidence': f.docs['b']['evidence']}]})
        nxt = engine.advance(f.root, f.work)
        self.assertEqual((nxt['handoff']['next_action'], nxt['handoff']['unit']), ('write', 'b'))
        f.respond(nxt)
        result, _ = f.run()
        self.assertEqual(result['status'], 'completed', result)

    def test_scope_coverage_invalid_result_and_budget_survive_resume(self):
        f = self.fixture(max_rounds=2)
        nxt = engine.advance(f.root, f.work)
        engine.save(f.work / 'scope.json', f.scope)
        # Valid scope does not replace the required writer result.
        nxt = engine.advance(f.root, f.work)
        self.assertEqual(nxt['handoff']['next_action'], 'scope')
        f.respond(nxt)
        self.assertEqual(engine.advance(f.root, f.work)['status'], 'exhausted')
        self.assertEqual(engine.advance(f.root, f.work, max_rounds=4)['handoff']['unit'], 'a')
        f.scope['coverage'].pop(); engine.save(f.work / 'scope.json', f.scope)
        self.assertIn('Unaccounted', str(engine.scope_errors(f.work)))

    def test_source_and_ownership_changes_block(self):
        for mode in ('native', 'unassigned'):
            f = self.fixture(); nxt = engine.advance(f.root, f.work); f.respond(nxt)
            path = f.root / 'a.py' if mode == 'native' else f.work / 'execution.yaml'
            path.write_text(path.read_text() + '\n# unexpected change\n')
            self.assertEqual(engine.advance(f.root, f.work)['status'], 'blocked')

    def test_review_tampering_staleness_and_local_budget(self):
        f = self.fixture(max_attempts=2); f.stage()
        nxt = engine.advance(f.root, f.work); f.respond(nxt)
        path = Path(nxt['folder']) / 'review.json'
        doc = json.loads(path.read_text()); doc['basis_sha256'] = '0' * 64; engine.save(path, doc)
        nxt = engine.advance(f.root, f.work)
        self.assertEqual(nxt['handoff']['next_action'], 'review')
        self.assertTrue(nxt['handoff']['blocking'])
        self.assertEqual(engine.advance(f.root, f.work)['status'], 'stalled')
        g = self.fixture(); g.stage(); nxt = engine.advance(g.root, g.work); g.respond(nxt)
        engine.finish_round(g.root, g.work)
        path = Path(nxt['folder']) / 'review.json'; path.write_text(path.read_text() + '\n')
        self.assertIn('modified', engine.advance(g.root, g.work)['reason'])

    def test_cumulative_usage_and_policy_identity(self):
        f = self.fixture(max_tools=2)
        engine.charge(f.work, 1, 0.5); engine.charge(f.work, 1, 0.5)
        stopped = engine.advance(f.root, f.work)
        self.assertEqual(stopped['status'], 'exhausted')
        self.assertEqual(stopped['usage'], {'tools': 2, 'seconds': 1.0})
        with patch.object(engine, 'policy_digest', return_value='changed'):
            with self.assertRaisesRegex(ValueError, 'policy changed'):
                engine.advance(f.root, f.work)

    def test_small_pipeline_can_publish_inline_without_module_sessions(self):
        f = self.fixture(count=1)
        f.science['steps'] = f.docs['a']['steps']
        f.execution.update(f.docs['a']['execution'])
        f.specs = []
        f.scope.update(modules=[], shared_sources=['a.py'])
        f.scope['coverage'][0]['modules'] = []
        result, actions = f.run()
        self.assertEqual(result['status'], 'completed', result)
        self.assertEqual(actions, [('scope', 'overview'), ('integrate', 'overview'), ('review', 'overview')])
        self.assertEqual(len(result['documents']), 2)

    def test_shared_location_review_identity_is_scoped_to_references(self):
        f = self.fixture(); f.stage()
        doc = copy.deepcopy(f.docs['a']); location = doc['execution']['bindings'][0]['source']
        doc['execution']['bindings'][0]['source'] = 'shared_gain'
        engine.write_yaml(engine.module_path(f.work, 'a'), doc)
        execution = pipeline.load(f.work / 'execution.yaml')
        execution['locations']['shared_gain'] = location
        engine.write_yaml(f.work / 'execution.yaml', execution)
        state = engine.state_at(f.work); before = engine.review_key(f.work, state, 'a')
        execution['locations']['unrelated'] = {**location, 'description': 'Other parameter'}
        engine.write_yaml(f.work / 'execution.yaml', execution)
        self.assertEqual(engine.review_key(f.work, state, 'a'), before)
        execution['locations']['shared_gain']['lines'] = [2, 2]
        engine.write_yaml(f.work / 'execution.yaml', execution)
        self.assertNotEqual(engine.review_key(f.work, state, 'a'), before)

    def test_binding_task_must_execute_the_target_scientific_step(self):
        f = self.fixture(); f.stage()
        doc = copy.deepcopy(f.docs['a'])
        doc['execution']['bindings'][0]['task'] = 'a_call'
        doc['execution']['tasks'][0]['steps'] = []
        engine.write_yaml(engine.module_path(f.work, 'a'), doc)
        self.assertIn('Task does not execute the target step', str(engine.module_errors(f.root, f.work, 'a')))
        self.assertIn('Task does not execute the target step', str(bundle.errors(f.work)))

    def test_scope_requests_preserve_budget_and_return_to_overview(self):
        f = self.fixture()
        nxt = engine.advance(f.root, f.work); f.respond(nxt)
        nxt = engine.advance(f.root, f.work)
        engine.save(Path(nxt['folder']) / 'result.json', {'version': 3, 'status': 'needs_scope',
            'summary': 'Clarify ownership', 'scope_requests': [{'message': 'Clarify shared implementation', 'evidence': f.docs['a']['evidence']}]})
        nxt = engine.advance(f.root, f.work)
        self.assertEqual(nxt['handoff']['next_action'], 'scope')
        self.assertEqual(nxt['handoff']['round'], 3)
        f.scope['notes'] = 'Confirmed implementation ownership'; f.respond(nxt)
        result, _ = f.run()
        self.assertEqual(result['status'], 'completed', result)
        self.assertEqual(result['rounds'], 11)

    def test_parse_failure_is_explicit_and_no_native_registry_dependency(self):
        f = self.fixture()
        (f.root / 'broken.py').write_text('def broken(:\n')
        data = source_inventory.inventory(f.root)
        self.assertIsNone(data['native'])
        row = next(c for c in data['candidates'] if c['path'] == 'broken.py')
        self.assertEqual(row['parse_status'], 'unresolved')
        self.assertTrue(row['unresolved'])
        self.assertNotIn('inspect_autostarfinder', Path(source_inventory.__file__).read_text())

    def test_production_typescript_host_sessions_feedback_and_cleanup(self):
        f = self.fixture(count=2)
        base = f.root.parent
        driver = base / 'driver.mts'
        payload = base / 'fixtures.json'
        payload.write_text(json.dumps({'scope': f.scope, 'docs': f.docs, 'science': f.science, 'execution': f.execution}))
        driver.write_text(r'''
import {readFileSync, writeFileSync, mkdirSync, existsSync} from 'node:fs';
import {join} from 'node:path';
import assert from 'node:assert/strict';
const [modulePath, base] = process.argv.slice(2);
const {annotatePipeline, cleanupAnnotation} = await import(modulePath);
const fixture = JSON.parse(readFileSync(join(base, 'fixtures.json'), 'utf8'));
const output = join(base, '.ist/sessions/host'); mkdirSync(output, {recursive: true});
let hook, task; const roles = [], messages = [];
const result = await annotatePipeline({root: join(base, 'native'), workspace: base, output,
  sessionFor: async (role, previous) => { roles.push(role); return previous ?? join(output, role + '.jsonl'); },
  onToolEnd: fn => { hook = fn; }, feedback: async message => { messages.push(JSON.parse(message)); },
  prompt: async prompt => {
    task = JSON.parse(readFileSync(join(output, 'task.json'), 'utf8')).task;
    const state = JSON.parse(readFileSync(join(task, 'state.json'), 'utf8'));
    const folder = join(task, state.pending.folder);
    const h = JSON.parse(readFileSync(join(folder, 'handoff.json'), 'utf8'));
    assert(prompt.includes('v3')); assert(prompt.includes(h.unit));
    const save = (name, doc) => writeFileSync(join(task, name), JSON.stringify(doc));
    if (h.next_action === 'scope') save('scope.json', fixture.scope);
    else if (h.next_action === 'write') save('contracts/' + h.unit + '.yaml', fixture.docs[h.unit]);
    else if (h.next_action === 'integrate') {
      // JSON is valid YAML; index and coverage are reproducible from the scope.
      const modules = fixture.scope.modules.map(m => ({id:m.id, path:'contracts/'+m.id+'.yaml',
        description:m.description, depends_on:m.depends_on,
        steps:fixture.docs[m.id].steps.map(s=>s.id), tasks:fixture.docs[m.id].execution.tasks.map(t=>t.id)}));
      save('pipeline.yaml', {...fixture.science, modules, coverage:fixture.scope.coverage});
      save('execution.yaml', fixture.execution);
    }
    if (h.next_action === 'review') save(state.pending.folder + '/review.json', {
      version:3, scope:h.unit, basis_sha256:h.basis_sha256, covered_sources:fixture.scope.modules.flatMap(m=>m.sources),
      covered_modules:h.unit === 'overview' ? fixture.scope.modules.map(m=>m.id) : [h.unit], findings:[]});
    else save(state.pending.folder + '/result.json', {version:3,status:'ready',summary:'Source facts',scope_requests:[]});
    hook?.(); hook?.();
  }});
assert.equal(result.status, 'completed'); assert.equal(result.rounds, 7);
assert.equal(result.usage.tools, 14); assert(messages.length > 0);
assert.equal(new Set(roles).size, 6); assert.equal(roles[0], roles[5]);
assert(roles.includes('module:a:write') && roles.includes('module:a:review'));
assert(cleanupAnnotation({root:join(base,'native'), workspace:base, task}));
assert(!existsSync(task)); assert(existsSync(join(base, 'native/contracts/b.yaml')));
''')
        env = {**os.environ, 'PYTHONPATH': str(REPO / 'packages/iST/runtime'),
               'PATH': str(Path(sys.executable).parent) + os.pathsep + os.environ['PATH']}
        result = subprocess.run([str(REPO / '.local/references/Magenta/node_modules/.bin/tsx'), str(driver),
            str(REPO / 'packages/iST/agents/processing/annotation.mts'), str(base)],
            env=env, capture_output=True, text=True, timeout=240)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == '__main__':
    unittest.main()
