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
        self.assertAlmostEqual(analyze.sign_test([1, 1, 1, 1, 1, 1]), 2 / 64)
        self.assertAlmostEqual(analyze.permutation_test([1, 1, 1, 1, 1, 1]), 2 / 64)
        self.assertEqual(analyze.sign_test([1, -1]), 1.0)
        self.assertIsNone(analyze.permutation_test([0, 0]))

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
                               'answer {"right": true}, not {unknown}.')
        plan = {'name': 'p', 'tasks': ['tasks.yaml#m-1'], 'conditions': ['source', 'off']}
        self.assertEqual({r['name'] for r in schedule.order(plan, tmp)}, {'p-m-1-source-r1', 'p-m-1-off-r1'})

    def test_no_session_sees_the_contracts_or_memory_as_files(self):
        import run_task
        tmp = Path(tempfile.mkdtemp())
        args = run_task.sandbox(tmp / 'ws', tmp / 'native', [], tmp / 'servers')   # the contract arm's view
        tmpfs = {args[i + 1] for i, a in enumerate(args) if a == '--tmpfs'}
        self.assertTrue({str(run_task.ROOT / 'contracts'), str(run_task.MEMORY)} <= tmpfs)
        self.assertIn(['--bind', str(tmp / 'servers'), '/tmp/ist-mcp'], [args[i:i + 3] for i in range(len(args) - 2)])

    def test_a_no_exec_session_has_no_pipeline_software_and_no_scheduler(self):
        import run_task
        tmp = Path(tempfile.mkdtemp())
        args = run_task.sandbox(tmp / 'ws', tmp / 'native', [], no_exec=True)
        tmpfs = {args[i + 1] for i, a in enumerate(args) if a == '--tmpfs'}
        envs = run_task.ROOT / '.local/envs'
        self.assertIn(str(envs / 'merlin'), tmpfs)
        self.assertNotIn(str(envs / 'magenta'), tmpfs)                 # it runs the agent
        binds = {args[i + 2]: args[i + 1] for i in range(len(args) - 2) if args[i] == '--ro-bind'}   # target: source
        self.assertEqual(binds['/usr/bin/sbatch'], str(run_task.ROOT / 'scripts/no-jobs-here'))
        self.assertNotIn(str(Path.home() / 'anaconda3'), binds)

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
