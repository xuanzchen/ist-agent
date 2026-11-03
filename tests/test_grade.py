"""The benchmark's grader: answer rules, the answer keys of the task files, and the output checks."""
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'experiments/benchmark'))
import grade    # noqa: E402

TASK_FILES = sorted((ROOT / 'experiments/benchmark/tasks').glob('*.yaml'))


class Grade(unittest.TestCase):
    def test_rules(self):
        self.assertEqual(grade.judge({'equals': False}, False), 1)
        self.assertEqual(grade.judge({'equals': False}, 0), 0)           # a number is not a boolean
        self.assertEqual(grade.judge({'equals': 0.108}, 0.108), 1)
        self.assertEqual(grade.judge({'set': ['A', 'b']}, ['B', 'a ']), 1)
        self.assertEqual(grade.judge({'set': ['A', 'b']}, ['a']), 0)
        self.assertAlmostEqual(grade.judge({'each': ['a', 'b', 'c']}, ['c', 'a', 'x']), 2 / 3)
        self.assertEqual(grade.judge({'matches': ['submi', 'log']}, 'Logs go where it was submitted'), 1)
        self.assertEqual(grade.judge({'matches': ['submi']}, None), 0)
        self.assertEqual(grade.judge({'any': ['x', 'done']}, 'a .done file'), 1)
        self.assertAlmostEqual(grade.judge({'fields': {'a': {'equals': 1}, 'b': {'equals': 2}}}, {'a': 1, 'b': 3}), 0.5)

    def test_answer_is_the_first_json_object_of_the_reply(self):
        self.assertEqual(grade.parse_answer('DONE\nHere it is: {"key": "samples", "n": {"x": 1}} and {"other": 2}'),
                         {'key': 'samples', 'n': {'x': 1}})
        self.assertIsNone(grade.parse_answer('no json {here'))

    def test_every_answer_key_passes_its_own_rules(self):
        for path in TASK_FILES:
            for task in grade.load_tasks(path).values():
                if task.get('grade'):
                    with self.subTest(task=task['id']):
                        self.assertEqual(grade.grade_answer(task['grade'], task['answer'])['score'], 1)

    def test_a_wrong_answer_loses_points(self):
        tasks = grade.load_tasks(ROOT / 'experiments/benchmark/tasks/merlin.yaml')
        wrong = {**tasks['merlin-L1-03']['answer'], 'flip_horizontal': False}
        self.assertEqual(grade.grade_answer(tasks['merlin-L1-03']['grade'], wrong)['score'], 0.8)
        self.assertEqual(grade.grade_answer(tasks['merlin-L1-03']['grade'], None)['score'], 0)

    def test_answers_that_only_echo_the_words_lose_points(self):
        tasks = {**grade.load_tasks(ROOT / 'experiments/benchmark/tasks/merlin.yaml'),
                 **grade.load_tasks(ROOT / 'experiments/benchmark/tasks/auto_starfinder.yaml')}
        wrong = {'merlin-L1-06': {'rule': "names starting with 'Blank', case-sensitive"},
                 'merlin-L1-04': {'all_finished': False, 'check': "snakemake's exit status"},
                 'asf-L1-02': {'allowed': False, 'what_happens': 'the generator raises no error'}}
        for tid, answer in wrong.items():
            with self.subTest(task=tid):
                self.assertLess(grade.grade_answer(tasks[tid]['grade'], answer)['score'], 1)

    def test_answer_from_the_last_session(self):
        ws = Path(tempfile.mkdtemp())
        for n, text in enumerate(['{"all_finished": true}', 'DONE {"all_finished": false, "check": "every .done"}']):
            (ws / f'.ist/sessions/processing-{n}').mkdir(parents=True)
            (ws / f'.ist/sessions/processing-{n}/answer.md').write_text(text)
            os.utime(ws / f'.ist/sessions/processing-{n}/answer.md', (n, n))
        task = grade.load_tasks(ROOT / 'experiments/benchmark/tasks/merlin.yaml')['merlin-L1-04']
        self.assertTrue(grade.grade(task, ws)['passed'])

    def test_an_answer_followed_by_a_report_without_it_still_counts(self):
        ws = Path(tempfile.mkdtemp())
        task = grade.load_tasks(ROOT / 'experiments/benchmark/tasks/merlin.yaml')['merlin-L3-03']
        replies = [json.dumps(task['answer']), 'DONE Nothing was rerun. Corrected microscope: ' +
                   json.dumps(task['answer']['microscope'])]
        for n, text in enumerate(replies):
            (ws / f'.ist/sessions/processing-{n}').mkdir(parents=True)
            (ws / f'.ist/sessions/processing-{n}/answer.md').write_text(text)
            os.utime(ws / f'.ist/sessions/processing-{n}/answer.md', (n, n))
        check = grade.grade(task, ws)['checks'][0]
        self.assertEqual((check['ok'], check['in_last_reply']), (True, False))

    def test_spots_agree_with_labels_swapped(self):
        ws = Path(tempfile.mkdtemp())
        ref = ws.parent / f'{ws.name}-ref.csv'
        ref.write_text('x,y,z,Gene\n1,1,1,A_ntRNA\n2,2,1,A_rbRNA\n3,3,1,B_ntRNA\n4,4,1,B_ntRNA\n')
        (ws / 'out').mkdir()
        (ws / 'out/goodPoints.csv').write_text('x,y,z,intensity,channel,Gene\n1,1,1,9,1,A_rbRNA\n2,2,1,9,1,A_ntRNA\n'
                                               '3,3,1,9,1,B_rbRNA\n9,9,1,9,1,B_rbRNA\n')
        check = {'kind': 'spots_agree', 'ours': '**/goodPoints.csv', 'reference': str(ref), 'min_r': 0.99, 'min_matched': 0.7}
        straight = grade.grade({'checks': [check]}, ws)['checks'][0]
        swapped = grade.grade({'checks': [{**check, 'swap': ['_ntRNA', '_rbRNA']}]}, ws)['checks'][0]
        self.assertFalse(straight['ok'])
        self.assertEqual((swapped['ok'], swapped['matched'], swapped['r']), (True, 0.75, 1.0))

    def test_authors_agree_after_the_shift_and_only_with_the_same_barcode(self):
        ws = Path(tempfile.mkdtemp())
        ref = ws.parent / f'{ws.name}-authors.csv'
        ref.write_text('barcode_id,global_x,global_y,global_z,fov\n1,10,10,0,0\n2,20,20,0,0\n2,30,30,0,0\n3,40.2,40,0,1\n')
        (ws / 'analysis/ds/ExportBarcodes').mkdir(parents=True)
        (ws / 'analysis/ds/ExportBarcodes/barcodes.csv').write_text(
            'barcode_id,global_x,global_y,cell_index\n1,5.3,5,-1\n2,15,15,-1\n2,35,35,-1\n3,50,50,-1\n')
        check = {'kind': 'authors_agree', 'ours': '**/ExportBarcodes/barcodes.csv', 'reference': str(ref),
                 'shift': [5, 5], 'min_r': 0.9, 'min_matched': 0.5}
        found = grade.grade({'checks': [check]}, ws)['checks'][0]
        self.assertEqual((found['ok'], found['r'], found['matched'], found['authors_matched']), (True, 1.0, 0.5, 0.5))
        unshifted = grade.grade({'checks': [{**check, 'shift': [0, 0]}]}, ws)['checks'][0]
        self.assertEqual((unshifted['ok'], unshifted['matched']), (False, 0.0))
        self.assertFalse(grade.grade({'checks': [{**check, 'min_authors_matched': 0.6}]}, ws)['checks'][0]['ok'])

    def test_tasks_done_and_unchanged(self):
        base = Path(tempfile.mkdtemp())
        ref, ws = base / 'ref/ds', base / 'ws'
        for folder, names in ((ref, ['Decode/tasks/Decode_0.done', 'ExportBarcodes/tasks/ExportBarcodes.done']),
                              (ws / 'analysis/ds', ['Decode/tasks/Decode_0.done', 'Decode/out.h5'])):
            for name in names:
                (folder / name).parent.mkdir(parents=True, exist_ok=True)
                (folder / name).write_text('x')
        (ws / 'analysis/ds/ExportBarcodes').mkdir()
        check = {'kind': 'tasks_done', 'ours': '**/ExportBarcodes', 'reference': str(ref)}
        self.assertEqual(grade.grade({'checks': [check]}, ws)['checks'][0]['score'], 0.5)
        keep = {'kind': 'unchanged', 'paths': ['analysis/*/Decode/*']}
        self.assertFalse(grade.grade({'checks': [keep]}, ws)['checks'][0]['ok'])          # no snapshot yet
        files = {str(p.relative_to(ws)): p.stat().st_mtime for p in ws.rglob('*') if p.is_file()}
        (base / 'ws.seeded.json').write_text(json.dumps(files))
        self.assertTrue(grade.grade({'checks': [keep]}, ws)['checks'][0]['ok'])
        time.sleep(0.01)
        (ws / 'analysis/ds/Decode/out.h5').write_text('rewritten')
        self.assertEqual(grade.grade({'checks': [keep]}, ws)['checks'][0]['changed'], ['analysis/ds/Decode/out.h5'])
        self.assertTrue(grade.grade({'checks': [{**keep, 'ignore': ['*/out.h5']}]}, ws)['checks'][0]['ok'])


if __name__ == '__main__':
    unittest.main()
