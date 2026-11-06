"""Scripts of the memory experiment: run order, statistics and frozen memory (no cluster, no model)."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'experiments/memory'))
import analyze    # noqa: E402
import schedule   # noqa: E402


class MemoryExperiment(unittest.TestCase):
    def test_conditions_run_back_to_back_in_shuffled_blocks(self):
        tmp = Path(tempfile.mkdtemp())
        for name in ('a', 'b', 'c'):
            (tmp / f'{name}.yaml').write_text(yaml.safe_dump({'id': name}))
        plan = {'name': 'test', 'tasks': ['a.yaml', 'b.yaml', 'c.yaml'], 'conditions': ['frozen', 'off'],
                'memory': 'mem', 'repeats': 3, 'seed': 7}
        runs = schedule.order(plan, tmp)
        self.assertEqual(len(runs), 18)
        for first, second in zip(runs[::2], runs[1::2]):              # each block: one task and repeat, both conditions
            self.assertEqual((first['task'], first['repeat']), (second['task'], second['repeat']))
            self.assertEqual({first['condition'], second['condition']}, {'frozen', 'off'})
        self.assertIsNone(next(r for r in runs if r['condition'] == 'off')['memory'])
        self.assertEqual(runs, schedule.order(plan, tmp))                # the seed fixes the order
        learn = schedule.order({**plan, 'conditions': ['learn'], 'repeats': 1, 'memory': 'per-run'}, tmp)
        self.assertEqual([Path(r['task']).stem for r in learn], ['a', 'b', 'c'])   # accumulation keeps its order
        self.assertNotEqual(learn[0]['memory'], learn[1]['memory'])

    def test_tests(self):
        self.assertAlmostEqual(analyze.permutation([1, 1, 1, 1, 1, 1]), 2 / 64)
        self.assertEqual(analyze.permutation([1, -1]), 1.0)
        self.assertIsNone(analyze.permutation([0, 0]))
        low, high = analyze.bootstrap([0.0, 0.5, 1.0, 1.0])
        self.assertTrue(0 <= low < 0.625 < high <= 1)
        self.assertEqual(analyze.holm({'x': 0.01, 'y': 0.04, 'z': None}), {'x': 0.02, 'y': 0.04})

    def test_analysis_per_model_with_harm_and_pass_k(self):
        def run(task, condition, success, usd=1.0):
            return {'task': task, 'condition': condition, 'success': success, 'usd': usd, 'model': 'm',
                    'failed_cpu_hours': 0 if success else 2, 'memory_shown': ['e'] if condition == 'frozen' else []}
        rows = [run('t1', 'frozen', True, 0.5), run('t1', 'off', False), run('t2', 'frozen', False), run('t2', 'off', True),
                run('t3', 'frozen', True), run('t3', 'off', True)]
        text = '\n'.join(analyze.analyse(rows, 'frozen', 'off')[0])
        self.assertIn('over 3 tasks: mean 0.000', text)
        self.assertIn("Harm (frozen failed, off passed in most runs): ['t2']", text)
        self.assertIn('pass^k, frozen: 2 of 3 tasks', text)
        self.assertIn('shown in 3 of 3 runs', text)

    def test_frozen_memory_is_read_only_with_a_manifest(self):
        tmp = Path(tempfile.mkdtemp())
        learned = tmp / 'learned'
        learned.mkdir()
        (learned / 'toy.yaml').write_text(yaml.safe_dump({'experience': [{'id': 'one'}, {'id': 'two'}]}))
        name = f'test-{os.getpid()}-{tmp.name}'
        target = ROOT / '.local/experiments/memory' / f'frozen-{name}'
        try:
            subprocess.run([sys.executable, str(ROOT / 'experiments/memory/freeze.py'), str(learned), name], check=True,
                           capture_output=True)
            manifest = yaml.safe_load((target / 'manifest.yaml').read_text())
            self.assertEqual(manifest['entries'], {'toy': ['one', 'two']})
            self.assertFalse(os.access(target / 'toy.yaml', os.W_OK))
        finally:
            subprocess.run(['chmod', '-R', 'u+w', str(target)])
            subprocess.run(['rm', '-rf', str(target)])

    def test_checks_compare_with_the_lab(self):
        import run_task
        tmp = Path(tempfile.mkdtemp())
        lab, ws = tmp / 'lab', tmp / 'ws'
        (lab / 'reg/Position001/log').mkdir(parents=True)
        (lab / 'report.tsv').write_text('position\traw_gene\tgene_symbol\tsuffix\nPosition001\tA_ntRNA\tA\tntRNA\n'
                                        'Position001\tA_rbRNA\tA\trbRNA\nPosition002\tB_ntRNA\tB\tntRNA\nPosition009\tC\tC\t\n')
        (lab / 'reg/DAPI').mkdir()
        (lab / 'reg/DAPI/Position001.tif').write_bytes(b'image')
        (lab / 'reg/Position001/log/shift.txt').write_text('moving_round: IF\nShifted by 5  7  1\n')
        (ws / 'S1/02_registration001/00_gene_counts').mkdir(parents=True)
        (ws / 'S1/02_registration001/00_gene_counts/S1_gene_counts.csv').write_text('gene_symbol,gene_counts\nA,2\nB,1\n')
        (ws / 'S1/02_registration001/aligned/DAPI').mkdir(parents=True)
        (ws / 'S1/02_registration001/aligned/DAPI/Position001.tif').write_bytes(b'image')
        (ws / 'S1/02_registration001/Position001/log').mkdir(parents=True)
        (ws / 'S1/02_registration001/Position001/log/shift.txt').write_text('Shifted by 5  7  1\n')
        task = {'sample': 'S1', 'fovs': ['Position001', 'Position002'], 'checks': [
            {'kind': 'gene_counts', 'ours': '**/{sample}/02_registration*/*/*_gene_counts.csv',
             'reference': str(lab / 'report.tsv')},
            {'kind': 'identical_files', 'channel': ['DAPI'], 'ours': '**/{sample}/02_registration*/*/{channel}/{fov}.tif',
             'reference': str(lab / 'reg/{channel}/{fov}.tif')},
            {'kind': 'same_lines', 'starting': 'Shifted by', 'ours': '**/{sample}/02_registration*/{fov}/log/*.txt',
             'reference': str(lab / 'reg/{fov}/log/shift.txt')}]}
        results = {c['check']: c['ok'] for c in run_task.grade(task, ws)['checks']}
        self.assertEqual(results, {'gene counts': True, 'identical files DAPI Position001': True,
                                   'identical files DAPI Position002': False, 'same lines Position001': True,
                                   'same lines Position002': False})
        (ws / 'S1/02_registration001/00_gene_counts/S1_gene_counts.csv').write_text('gene_symbol,gene_counts\nA,2\n')
        self.assertFalse(run_task.grade(task, ws)['checks'][0]['ok'])          # a skipped field of view shows

    def test_sandbox_hides_the_home_but_shows_conda_read_only(self):
        import run_task
        home = Path(tempfile.mkdtemp())
        for name in ('anaconda3', '01_project', '.codex/sessions'):
            (home / name).mkdir(parents=True)
        saved = os.environ['HOME']
        os.environ['HOME'] = str(home)
        try:
            args = run_task.sandbox(home / 'ws', home / 'native', [])
        finally:
            os.environ['HOME'] = saved
        triples = [args[i:i + 3] for i in range(len(args) - 2)]
        conda = str(home / 'anaconda3')
        self.assertLess(triples.index(['--tmpfs', str(home), '--tmpfs']), triples.index(['--ro-bind', conda, conda]))
        self.assertFalse([a for a in args if a.startswith(str(home / '01_project')) or a.startswith(str(home / '.codex'))])

    def test_seed_is_copied_with_its_times_and_listed(self):
        import run_task
        tmp = Path(tempfile.mkdtemp())
        (tmp / 'seed/analysis/Decode').mkdir(parents=True)
        (tmp / 'seed/analysis/Decode/out.h5').write_text('x')
        os.utime(tmp / 'seed/analysis/Decode/out.h5', (1000, 1000))
        (tmp / 'data').mkdir()
        (tmp / 'data/raw.dax').write_text('raw')
        (tmp / 'seed/data').symlink_to(tmp / 'data')
        run_task.seed_workspace({'seed': str(tmp / 'seed')}, tmp / 'runs/seeded-t')
        self.assertEqual(json.loads((tmp / 'runs/seeded-t.seeded.json').read_text()), {'analysis/Decode/out.h5': 1000})
        self.assertTrue((tmp / 'runs/seeded-t/data').is_symlink())

    def test_sessions_and_their_jobs_share_the_run_home(self):
        import run_task
        home = Path(tempfile.mkdtemp())
        (home / 'anaconda3').mkdir()
        (home / '01_project').mkdir()
        saved = os.environ['HOME']
        os.environ['HOME'] = str(home)
        try:
            args = run_task.sandbox(home / 'ws', home / 'native', [])
        finally:
            os.environ['HOME'] = saved
        own = home / 'ws/.ist/home'
        self.assertIn(['--setenv', 'HOME', str(own)], [args[i:i + 3] for i in range(len(args) - 2)])
        self.assertEqual((own / 'anaconda3').resolve(), home / 'anaconda3')
        self.assertFalse((own / '01_project').exists())
        # a tool's login shell, given HOME alone, sends sbatch through the job record
        shell = subprocess.run(['env', '-i', f'HOME={own}', 'PATH=/usr/bin:/bin', '/bin/bash', '-lc',
                                'echo "$PATH"; echo "$IST_JOB_RECORD"'], capture_output=True, text=True).stdout.split('\n')
        self.assertTrue(shell[0].startswith(f"{home / 'ws/.ist/bin'}:"))
        self.assertEqual(shell[1], str(home / 'ws/.ist/jobs.tsv'))

    def test_benchmark_task_by_id_and_its_request(self):
        import run_task
        tmp = Path(tempfile.mkdtemp())
        (tmp / 'tasks.yaml').write_text(yaml.safe_dump({
            'pipeline': 'merlin', 'data': {'authors': 'ref/barcodes.csv'}, 'common': {'data_folder': 'liver'},
            'tasks': [{'id': 'm-1', 'request': 'In {workspace}, read {data}/inputs and {authors}; answer '
                                               '{"right": true}, not {unknown}.'}]}))
        task = run_task.load_task(Path(f"{tmp / 'tasks.yaml'}#m-1"))
        self.assertEqual((task['pipeline'], task['data_folder']), ('merlin', 'liver'))
        text = run_task.request_of(task, Path('/ws'), Path('/native'), None)
        self.assertEqual(text, f"In /ws, read {run_task.EXP / 'data/liver'}/inputs and {run_task.ROOT / 'ref/barcodes.csv'}; "
                               'answer {"right": true}, not {unknown}.\n\n' + run_task.FINISH + '\n')
        plan = {'name': 'p', 'tasks': ['tasks.yaml#m-1'], 'conditions': ['source', 'off']}
        self.assertEqual({r['name'] for r in schedule.order(plan, tmp)}, {'p-m-1-source-r1', 'p-m-1-off-r1'})
        self.assertEqual(run_task.run_record(run_task.RUNS / 'seeded-m-1'), run_task.RUNS / 'seeded-m-1.run.yaml')

    def test_costs_count_submissions_failures_in_logs_and_the_sessions_own_work(self):
        import run_task
        ws = Path(tempfile.mkdtemp())
        (ws / '.ist').mkdir()
        (ws / '.ist/jobs.tsv').write_text('1\t-\t0\t-\t/ws\n2\t-\t1\t-\t/ws\n3\t5001\t0\t-\t/ws\n4\t5002\t0\t-\t/ws\n')
        (ws / 'logs').mkdir()                    # sbatch --help, a refused call, and two jobs Slurm saw complete
        (ws / 'logs/run-5001.log').write_text('Error in rule Warp:\nExiting because a job execution failed. Look above\n')
        (ws / 'logs/run-5002.log').write_text('Snakefile generated\n25 of 25 steps (100%) done\n')
        rows = [{'job': '5001', 'state': 'COMPLETED', 'cpu_seconds': 3600}, {'job': '5002', 'state': 'COMPLETED', 'cpu_seconds': 7200}]
        saved = run_task.grade, run_task.sacct
        run_task.grade, run_task.sacct = (lambda task, w: {'passed': True, 'score': 1, 'checks': []}), (lambda *a: rows)
        try:
            result = run_task.collect(ws, {'id': 't', 'pipeline': 'merlin'}, 'off', None, 0, 0, session_cpu=1800)
        finally:
            run_task.grade, run_task.sacct = saved
        self.assertEqual((result['submissions'], result['failed_submissions']), (3, 1))
        self.assertEqual((result['failed_jobs'], result['failed_cpu_hours']), (1, 1.0))
        self.assertEqual((result['cpu_hours'], result['session_cpu_hours']), (3.5, 0.5))

    def test_memory_shown_in_the_overview_and_hit_on_a_record_or_a_check(self):
        import run_task
        ws, memory = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp())
        (memory / 'merlin.yaml').write_text(yaml.safe_dump(
            {'experience': [{'id': 'merlinenv-home'}, {'id': 'env'}, {'id': 'recorded-in-this-run'}]}))
        events = [('ist_read_contract', {'pipeline': 'merlin'}, 'run_experience: merlinenv-home: ...'),
                  ('ist_check_run', {}, 'problems: none, environment ok'),
                  ('ist_read_contract', {'pipeline': 'merlin', 'id': 'params/x'}, 'run_experience: [{id: env}]'),
                  ('ist_check_run', {}, 'run_experience: [{id: recorded-in-this-run}]')]
        (ws / '.ist/sessions/processing-1').mkdir(parents=True)
        (ws / '.ist/sessions/processing-1/events.jsonl').write_text('\n'.join(
            json.dumps(e) for n, (tool, args, text) in enumerate(events) for e in (
                {'type': 'tool_execution_start', 'toolCallId': n, 'toolName': tool, 'args': args},
                {'type': 'tool_execution_end', 'toolCallId': n, 'toolName': tool, 'result': {'content': [{'text': text}]}})))
        saved = run_task.grade, run_task.sacct
        run_task.grade, run_task.sacct = (lambda task, w: {'passed': True, 'score': 1, 'checks': []}), (lambda *a: [])
        try:
            result = run_task.collect(ws, {'id': 't', 'pipeline': 'merlin'}, 'frozen', memory, 2, 0)
        finally:
            run_task.grade, run_task.sacct = saved
        self.assertEqual((result['memory_shown'], result['memory_hits']), (['env', 'merlinenv-home'], ['env']))

    def test_a_sequence_keeps_its_order_and_each_repeat_its_own_memory(self):
        tmp = Path(tempfile.mkdtemp())
        plan = {'name': 's', 'tasks': ['t.yaml#a', 't.yaml#b', 't.yaml#c'], 'conditions': ['learn', 'off'], 'repeats': 2,
                'sequence': True, 'memory': '.local/experiments/memory/s-r{repeat}'}
        runs = schedule.order(plan, tmp)
        learn = [r for r in runs if r['condition'] == 'learn']
        self.assertEqual([r['name'] for r in learn], [f's-{t}-learn-r{n}' for n in (1, 2) for t in 'abc'])
        self.assertEqual({r['memory'] for r in learn if r['repeat'] == 2}, {str(schedule.ROOT / '.local/experiments/memory/s-r2')})
        self.assertEqual({r['memory'] for r in runs if r['condition'] == 'off'}, {None})
        self.assertEqual([r['task'][-1] for r in runs], [t for _ in (1, 2) for t in 'abc' for _ in (0, 1)])
        tests = ['t.yaml#' + t for t in 'defghijk']           # the test requests: after the sequence, each repeat its own order
        runs = schedule.order({**plan, 'then': tests, 'repeats': 3}, tmp)
        per_repeat = [[r['task'][-1] for r in runs if r['repeat'] == n and r['condition'] == 'learn'] for n in (1, 2, 3)]
        self.assertTrue(all(p[:3] == list('abc') and sorted(p[3:]) == list('defghijk') for p in per_repeat), per_repeat)
        self.assertGreater(len({tuple(p[3:]) for p in per_repeat}), 1)

    def test_a_seeded_run_waits_while_another_chain_holds_its_path(self):
        import threading
        import run_task
        tmp = Path(tempfile.mkdtemp())
        (tmp / 'seed').mkdir()
        (tmp / 'seed/state.txt').write_text('x')
        held = tmp / 'runs/seeded-t'
        held.mkdir(parents=True)                               # another chain's run of the same task
        threading.Timer(0.3, lambda: held.rename(tmp / 'runs/done')).start()
        saved = run_task.ROOT
        run_task.ROOT = tmp
        try:
            run_task.seed_when_free({'id': 't', 'seed': 'seed'}, held, poll=0.1, limit=5)
        finally:
            run_task.ROOT = saved
        self.assertEqual((held / 'state.txt').read_text(), 'x')
        held.rename(tmp / 'runs/mine')
        (tmp / 'runs/seeded-t').mkdir()
        with self.assertRaises(SystemExit):
            run_task.seed_when_free({'id': 't', 'seed': str(tmp / 'seed')}, tmp / 'runs/seeded-t', poll=0.1, limit=0.3)

    def test_a_seeded_run_stops_waiting_when_the_holder_died_without_freeing_the_path(self):
        import run_task
        from unittest import mock
        tmp = Path(tempfile.mkdtemp())
        held = tmp / 'runs/seeded-t'
        held.mkdir(parents=True)
        run_task.run_record(held).write_text(yaml.safe_dump({'name': 'other', 'slurm_job': '123'}))
        with mock.patch.object(run_task, 'job_ended', return_value=True) as ended, self.assertRaises(SystemExit) as stop:
            run_task.seed_when_free({'id': 't', 'seed': 'seed'}, held, poll=0.1, limit=60)
        ended.assert_called_once_with('123')
        self.assertIn('ended without freeing it', str(stop.exception))
        with mock.patch.object(run_task, 'job_ended', return_value=False), self.assertRaises(SystemExit) as stop:
            run_task.seed_when_free({'id': 't', 'seed': 'seed'}, held, poll=0.1, limit=0.3)
        self.assertIn('stayed in use', str(stop.exception))

    def test_sessions_see_only_the_jobs_of_their_workspace(self):
        import run_task
        tmp = Path(tempfile.mkdtemp())
        ws = tmp / 'ws'
        run_task.own_jobs_only(ws)
        (ws / '.ist/jobs.tsv').write_text('1\t111\t0\t-\t/x\n2\t-\t0\t-\t/x\n')        # 111: recorded, finished
        (tmp / 'scheduler').mkdir()
        fakes = {'squeue': f'[[ $* == *"%F|%Z"* ]] && printf "333|{ws}/native\\n444|{tmp}/ws2\\n" && exit',
                 'sacct': f'[[ $* == *WorkDir* ]] && printf "666_1|{ws}\\n777|/elsewhere\\n" && exit',
                 'scancel': ''}
        for name, body in fakes.items():
            (tmp / 'scheduler' / name).write_text(f'#!/bin/bash\n{body}\necho "{name} $*"\n')
            (tmp / 'scheduler' / name).chmod(0o755)
        env = {**os.environ, 'PATH': f"{ws / '.ist/bin'}:{tmp / 'scheduler'}:{os.environ['PATH']}",
               'IST_JOB_RECORD': str(ws / '.ist/jobs.tsv')}

        def run(*args):
            done = subprocess.run(args, env=env, capture_output=True, text=True)
            return done.stdout.strip(), done.returncode

        self.assertEqual(run('squeue', '-o', '%i'), ('squeue -o %i --jobs=333', 0))     # not 444, a sibling folder
        self.assertEqual(run('squeue', '-j', '444'), ('squeue --name=no-job-of-this-workspace', 0))
        self.assertEqual(run('sacct', '-X', '-j', '666_1,777'), ('sacct -X --jobs=666_1', 0))
        self.assertEqual(run('sacct'), ('sacct --jobs=111,333,666', 0))
        self.assertEqual(run('scancel', '-u', 'me'), ('scancel -u me 333', 0))
        self.assertEqual(run('scancel', '111'), ('scancel 111', 0))
        self.assertEqual(run('scancel', '333', '444'), ('', 1))
        env.pop('IST_JOB_RECORD')
        self.assertEqual(run('squeue', '-j', '444'), ('squeue -j 444', 0))

    def test_no_session_sees_the_contracts_or_memory_as_files(self):
        import run_task
        tmp = Path(tempfile.mkdtemp())
        args = run_task.sandbox(tmp / 'ws', tmp / 'native', [], tmp / 'servers')   # the contract arm's view
        tmpfs = {args[i + 1] for i, a in enumerate(args) if a == '--tmpfs'}
        self.assertTrue({str(run_task.ROOT / 'contracts'), str(run_task.MEMORY)} <= tmpfs)
        self.assertIn(['--bind', str(tmp / 'servers'), '/tmp/ist-mcp'], [args[i:i + 3] for i in range(len(args) - 2)])

    def test_a_run_waits_for_the_proxy_before_it_starts(self):
        import threading
        import run_task
        tmp = Path(tempfile.mkdtemp())
        state = tmp / 'code'
        state.write_text('000')                                    # the forward is down
        probe = ['bash', '-c', f'cat {state}']
        threading.Timer(0.3, lambda: state.write_text('401')).start()
        self.assertGreater(run_task.wait_for_egress(probe, poll=0.1, limit=5), 0)
        self.assertEqual(run_task.wait_for_egress(probe, poll=0.1, limit=5), 0)
        with self.assertRaises(SystemExit):
            run_task.wait_for_egress(['bash', '-c', 'exit 1'], poll=0.1, limit=0.3)   # no answer at all

    def test_a_graded_auto_starfinder_run_loses_only_its_registered_images(self):
        import run_task
        tmp = Path(tempfile.mkdtemp())
        ws, fov = tmp / 'ws', tmp / 'ws/project_root/GBM012/02_registration001_GBM012_ref1/Position068'
        fov.mkdir(parents=True)
        doomed = ['Position068_local_registered_round_1_channel_2.tif', 'Position068_global_registered_round3channel-merged.tif',
                  'localRegistered_image.mat', 'globalRegistered_image.mat', 'local_registeredImages_t1_2.mat',
                  'registeredImages_t1_2.mat']
        kept = ['goodPoints_max3d_0.2_tri.csv', 'global_rawSpots_Scores_max3d_0.2_tri.csv', 'Position068_round1.tif']
        for name in doomed + kept:
            (fov / name).write_text('xx')
        (tmp / 'outside').mkdir()
        (tmp / 'outside/globalRegistered_image.mat').write_text('lab')
        (fov / 'linked').symlink_to(tmp / 'outside', target_is_directory=True)     # links are not followed
        (ws / '.ist').mkdir()
        (ws / '.ist/globalRegistered_image.mat').write_text('trace')
        self.assertEqual(run_task.prune(ws, 'merlin'), 0)
        self.assertEqual(run_task.prune(ws, 'auto_starfinder'), 2 * len(doomed))
        self.assertEqual(sorted(p.name for p in fov.iterdir()), sorted(kept + ['linked']))
        self.assertTrue((tmp / 'outside/globalRegistered_image.mat').exists())
        self.assertTrue((ws / '.ist/globalRegistered_image.mat').exists())

    def test_the_schedulers_commands_by_full_path_go_through_the_workspace_wrappers(self):
        import run_task
        from unittest import mock
        tmp = Path(tempfile.mkdtemp())
        (tmp / 'usr').mkdir()
        for name in run_task.SLURM_WRAPPERS:
            (tmp / 'usr' / name).write_text('#!/bin/bash\n')
            (tmp / 'usr' / name).chmod(0o755)
        with mock.patch.dict(os.environ, {'PATH': f"{tmp / 'usr'}:{os.environ['PATH']}"}):
            args = run_task.sandbox(tmp / 'ws', tmp / 'native', [])
        triples = [args[i:i + 3] for i in range(len(args) - 2)]
        for name, wrapper in run_task.SLURM_WRAPPERS.items():
            self.assertIn(['--ro-bind', str(tmp / 'usr' / name), f'/tmp/ist-slurm/{name}'], triples)
            self.assertIn(['--ro-bind', str(run_task.ROOT / wrapper), str(tmp / 'usr' / name)], triples)
        self.assertIn(['--setenv', 'IST_SLURM_BIN', '/tmp/ist-slurm'], triples)

    def test_the_contract_tools_relay_to_servers_outside_the_sandbox(self):
        import run_task
        tmp = Path(tempfile.mkdtemp())
        (tmp / 'ws/.ist').mkdir(parents=True)
        with run_task.contract_servers(tmp / 'ws', None) as servers:
            self.assertTrue((servers / 'read.sock').is_socket() and (servers / 'run.sock').is_socket())
        self.assertFalse(servers.exists())

    def test_proxy_address_comes_from_the_site_settings(self):
        import run_task
        site = Path(tempfile.mkdtemp()) / 'site.json'
        site.write_text('{"agent": {"egress_host": "10.0.0.1", "egress_port": "4242"}}')
        saved = {k: os.environ.pop(k, None) for k in ('IST_AGENT_SITE_FILE', 'IST_EGRESS_HOST', 'IST_EGRESS_PORT')}
        try:
            os.environ['IST_AGENT_SITE_FILE'] = str(site)
            self.assertEqual(run_task.egress(), {'IST_EGRESS_HOST': '10.0.0.1', 'IST_EGRESS_PORT': '4242'})
            os.environ['IST_EGRESS_HOST'] = '10.0.0.2'                  # the environment overrides the file
            self.assertEqual(run_task.egress()['IST_EGRESS_HOST'], '10.0.0.2')
        finally:
            for key, value in saved.items():
                os.environ.pop(key, None)
                if value is not None:
                    os.environ[key] = value


if __name__ == '__main__':
    unittest.main()
