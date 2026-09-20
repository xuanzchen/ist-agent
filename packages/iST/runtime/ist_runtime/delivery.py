"""Publish verified existing artifacts; no numerical work or implicit reruns."""
import html
import hashlib
import csv
import json
import os
from pathlib import Path
import shutil
import uuid

from . import control, sample, workspace


def verify(directory):
    manifest = sample.read(directory / 'manifest.json')
    for item in manifest['artifacts']:
        path = (directory / item['path']).resolve()
        if not path.is_relative_to(directory.resolve()) or control.sha256(path) != item['sha256']:
            raise ValueError('Published artifact changed: ' + item['path'])
    return manifest


def report(manifest):
    escape = lambda value: html.escape(str(value), quote=True)
    links, figures = [], []
    for item in manifest['artifacts']:
        path = escape(item['path'])
        if path.endswith('.png'):
            figures.append(f'<figure><img loading="lazy" src="{path}"><figcaption>{path}</figcaption></figure>')
        elif path.startswith('samples/'):
            links.append(f'<li><a href="{path}">{path}</a></li>')
    def table(headers, rows):
        return '<table><tr>' + ''.join(f'<th>{escape(v)}</th>' for v in headers) + '</tr>' + ''.join(
            '<tr>' + ''.join(f'<td>{escape(v)}</td>' for v in row) + '</tr>' for row in rows) + '</table>'

    selection, validation, qc = (manifest.get(key) or {} for key in ('selection', 'validation', 'qc'))
    roi = manifest.get('scope') == 'single_roi'
    scope = table(['Role', 'FOVs'], [(role.title(), ', '.join(map(str, fovs))) for role, fovs in manifest['split'].items()])
    totals = table(['Measure', 'Result'], [(label, qc.get(key, 'Pending')) for key, label in
        [('fovs', 'Processed FOVs'), ('cells', 'Estimated regions'), ('transcripts', 'Transcript records (genes + controls)'),
         ('count_sum', 'Assigned gene counts'), ('count_conservation', 'Independent molecule recount agrees')]])
    fields = ['fov', 'gene_transcripts', 'cells', 'count_sum', 'gene_assignment_fraction'] if roi else [
        'fov', 'gene_transcripts', 'blank_transcripts', 'cells', 'count_sum', 'normalized_blank_ratio', 'review_flags']
    headers = ['FOV', 'Gene records', 'Estimated regions', 'Assigned counts', 'Assignment fraction'] if roi else [
        'FOV', 'Gene records', 'Blank records', 'Regions', 'Assigned counts', 'Normalized blank ratio', 'Review flags']
    fov_table = table(headers,
                      [[row.get(k, '') for k in fields] for row in manifest.get('fov_qc', [])])
    coordinates = table(['Coordinate property', 'Value'], manifest.get('coordinates', {}).items()) if roi else ''
    registration = ''
    if roi and qc.get('registration'):
        registration = '<h2>Registration diagnostics</h2>' + table(
            ['Round', 'Global shift (z, y, x pixels)', 'Final MIP correlation', 'Review flag'],
            [[r['round'], r['shift_zyx_pixels'], r['final_mip_correlation'], r['review_required']] for r in qc['registration']])
        registration += '<p>Amplicon-image correlation is descriptive; independent fiducial accuracy is not established.</p>'
    comparison = ''
    for name, item in manifest.get('comparisons', {}).items():
        proposal = next((c for c in manifest.get('candidates', []) if c['id'] == name), {})
        comparison += '<h2>' + escape(name) + ' comparison</h2><p>' + escape(proposal.get('reason', 'Optional method comparison')) + '</p>' + table(
            ['Interpretation', 'Regions / groups', 'Assigned gene counts'],
            [('PI-derived territories', item['baseline_qc']['cells'], item['baseline_assigned']),
             ('ClusterMap molecule groups', item['candidate_qc']['cells'], item['candidate_assigned'])])
        comparison += '<p>' + escape(item['criterion']) + '. ' + escape(item['limitation']) + '</p>'
    workflow = 'Native PyStar STARmap PLUS workflow with PI watershed and 2-µm expansion' if roi else 'Native PIPEFISH MERFISH workflow'
    threshold = 'spot_threshold' if roi else 'magnitude_threshold'
    return ('<!doctype html><html lang="en"><meta charset="utf-8"><title>iST analysis report</title>'
            '<style>body{font:16px system-ui;max-width:1100px;margin:3rem auto;padding:0 1rem;line-height:1.6}'
            'table{border-collapse:collapse;width:100%;margin:1rem 0}td,th{border-bottom:1px solid #ddd;padding:.6rem;text-align:left}'
            'img{max-width:100%}figure{margin:2rem 0}a{color:#165baa}</style>'
            f'<h1>iST · {escape(manifest["sample_id"])}</h1>'
            f'<p>{escape(manifest["goal"])}</p>'
            f'<p><strong>Execution: {escape(manifest["execution_status"])}</strong>. '
            f'Scientific status: {escape(manifest["scientific_status"])}.</p>'
            f'<p>{escape(manifest["reason"])}</p>'
            '<h2>Coverage</h2>' + scope + '<p>FOVs excluded from a completed sample: '
            + escape(', '.join(map(str, manifest['excluded_fovs'])) or 'None') + '</p>'
            '<h2>Method and decision</h2><p>' + escape(workflow) + '. Primary configuration: '
            + escape(selection.get('id', 'Pending')) + '; ' + escape(threshold) + ': '
            + escape(selection.get(threshold, 'Pending')) + '.</p><p>'
            + escape(selection.get('reason', 'Calibration or selection is not complete.')) + '</p><p>'
            + escape(validation.get('meaning', 'Validation is not complete.')) + '</p>'
            '<h2>Quantitative quality</h2>' + totals + fov_table + registration + comparison + coordinates +
            '<h2>Data</h2><ul>' + ''.join(links) + '</ul>'
            '<p>CSV tables and H5AD retain native FOV-local pixel coordinates, unassigned molecules '
            'and nuclei-derived territories. They do not provide stitched coordinates or membrane-validated cells.</p>'
            + ('<p>STARmap masks are 3D ZYX volumes. Source coordinates include the crop offset. '
               'ClusterMap tables describe molecule groups, with native group 0 preserved as exported label 1; '
               'exported label 0 is unassigned. Dense deformation fields remain in the recorded native run.</p>' if roi else '') +
            '<h2>Limitations</h2><ul>' + ''.join(f'<li>{escape(v)}</li>' for v in manifest['limitations']) + '</ul>'
            '<h2>Computed diagnostic panels</h2><p>Panels alone do not establish model visual review or biological accuracy.</p>'
            + ''.join(figures) + '<p><a href="manifest.json">Artifact hashes and provenance</a> · '
            '<a href="reproduce/experiment.yaml">Frozen experiment</a> · '
            '<a href="reproduce/sample/sample.json">Inputs, source pins and environment bindings</a></p></html>')


def publish(site, run_id):
    home = workspace.root()
    releases = home / '.ist/releases'
    with control.run_lock(home / '.ist'):
        releases.mkdir(exist_ok=True)
        pointer = home / 'results'
        previous = None
        if pointer.exists() or pointer.is_symlink():
            if not pointer.is_symlink() or not pointer.resolve().is_relative_to(releases.resolve()):
                raise ValueError('results is user-owned; move it before publishing an iST delivery')
            previous = verify(pointer.resolve())
        directory, manifest, stored = sample.bindings(site, run_id)
        if Path(stored['runs_root']).resolve() != Path(site['runs_root']).resolve():
            raise ValueError('Sample belongs to another workspace')
        status = sample.status(site, run_id)
        roi = manifest.get('scope') == 'single_roi'
        complete = status['phase'] == 'complete'
        if complete:
            status = sample.collect(site, run_id)
        sources = {}

        def add(source, target, expected=None):
            source = Path(source)
            digest = control.sha256(source)
            if expected is not None and digest != expected:
                raise ValueError('Delivery source changed: ' + str(source))
            sources[target] = (source, digest)

        add(directory / 'experiment.yaml', 'reproduce/experiment.yaml')
        add(Path(__file__), 'reproduce/delivery.py')
        for path in sorted(directory.glob('*.json')):
            add(path, 'reproduce/sample/' + path.name)
        for name, digest in manifest['sources'].items():
            add(directory / 'code' / name, 'reproduce/sample/code/' + name, digest)
        runs = []
        comparisons = status.get('comparisons', {})
        for rid, state in sorted(status['runs'].items()):
            child = control.run_directory(stored, rid)
            request = sample.read(child / 'request.json')
            add(child / 'request.json', f'reproduce/runs/{rid}/request.json')
            for name, digest in request['intent']['worker_sources'].items():
                add(child / 'code' / name, f'reproduce/runs/{rid}/code/{name}', digest)
            verified = state['workflow_state'] == 'passed'
            if (child / 'receipt.json').exists():
                receipt = sample.read(child / 'receipt.json')
                add(child / 'receipt.json', f'reproduce/runs/{rid}/receipt.json')
                if verified:
                    control.collect(stored, rid)
                    for item in receipt['outputs']:
                        source = child / item['path']
                        # Keep actual data formats. Large native intermediates remain in .ist/runs.
                        if complete and rid == status['deliverables_run'] and item['path'].startswith('outputs/') and source.name != 'report.html':
                            add(source, f'samples/{run_id}/' + source.name, item['sha256'])
                        elif complete and any(item_.get('candidate') == rid for item_ in comparisons.values()) and item['path'].startswith('outputs/'):
                            # Keep the native CSV schema; the method directory and report specify group semantics.
                            add(source, f'samples/{run_id}/methods/clustermap/' + source.name, item['sha256'])
                        elif source.name in ('pystar-config.json', 'input-verification.json', 'codebook-verification.json', 'registration.json', 'environment.txt'):
                            add(source, f'reproduce/runs/{rid}/' + item['path'], item['sha256'])
                        elif source.suffix == '.png' or source.name in ('qc.json', 'survey.json', 'fov-survey.csv', 'diagnostics.json', 'decoder-report.json'):
                            add(source, f'samples/{run_id}/qc/{rid}/' + item['path'], item['sha256'])
            runs.append({'run_id': rid, 'execution': state['workflow_state'], 'artifacts_verified': verified})
        if complete:
            required = ('transcripts.csv', 'cells.csv', 'counts.h5ad', 'qc.json', 'nuclei.tif', 'cells.tif') if roi else (
                'transcripts.csv', 'cells.csv', 'counts.h5ad', 'fov-qc.csv', 'qc.json', 'configuration.json')
            for name in required:
                if f'samples/{run_id}/{name}' not in sources:
                    raise ValueError('Missing required sample output: ' + name)
        import yaml
        spec = yaml.safe_load((directory / 'experiment.yaml').read_text())
        split = status.get('split', {})
        selected = status.get('selection', {}).get('id')
        accepted = [r['run_id'] for r in runs if r['artifacts_verified'] and
                    any(r['run_id'] == sample.task(manifest, selected, f)['run_id'] for f in manifest['inputs']['fovs'])] if complete and selected else []
        excluded = [f for f in manifest['inputs']['fovs'] if not selected or sample.task(manifest, selected, f)['run_id'] not in accepted]
        publication = {'version': 1, 'sample_id': run_id, 'goal': spec['goal'],
            'assay': spec['assay'], 'scope': manifest.get('scope', 'multi_fov_example'),
            'execution_status': 'complete' if complete else status['phase'],
            'scientific_status': status.get('scientific_status', 'review_required'),
            'reason': status.get('reason', 'Technical outputs require scientific review.' if complete else 'Analysis is not complete; this is a diagnostic snapshot.'),
            'split': split, 'selection': status.get('selection'), 'validation': status.get('validation'),
            'qc': status.get('qc'), 'accepted_runs': accepted, 'excluded_fovs': excluded,
            'runs': runs, 'limitations': status['limitations'],
            'reproduction': 'Frozen intent, worker code, input hashes, native source pins and environment records. Raw data and installed environments are referenced, not bundled.',
            'artifacts': [{'path': target, 'sha256': digest} for target, (_, digest) in sorted(sources.items())]}
        publication['comparisons'] = comparisons
        publication['candidates'] = status.get('candidates', [])
        publication['coordinates'] = dict(spec.get('coordinates', {}))
        publication['fov_qc'] = []
        if complete and roi:
            checked = sample.read(sources[f'reproduce/runs/{status["deliverables_run"]}/input-verification.json'][0])
            publication['coordinates'].update(spacing_nm_zyx=checked['spacing_nm_zyx'], scale_status=checked['scale_status'])
            publication['qc'] = {**status['qc'], 'fovs': 1,
                'transcripts': status['qc']['gene_transcripts'] + status['qc']['background_transcripts']}
            publication['fov_qc'] = [{'fov': 1, **status['qc']}]
        elif complete:
            with sources[f'samples/{run_id}/fov-qc.csv'][0].open() as handle:
                publication['fov_qc'] = list(csv.DictReader(handle))
        page = report(publication)
        publication['artifacts'].append({'path': 'report.html', 'sha256': hashlib.sha256(page.encode()).hexdigest()})
        revision = releases / (run_id + '-' + workspace.identity(publication)[:16])
        if revision.exists():
            if verify(revision) != publication:
                raise ValueError('Published manifest changed')
        else:
            temporary = releases / ('.building-' + uuid.uuid4().hex)
            temporary.mkdir()
            try:
                for target, (source, digest) in sources.items():
                    output = temporary / target
                    output.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(source, output)
                    if control.sha256(output) != digest:
                        raise ValueError('Artifact changed during publication: ' + target)
                (temporary / 'report.html').write_text(page)
                control.write_new(temporary / 'manifest.json', publication)
                verify(temporary)
                temporary.rename(revision)
            finally:
                if temporary.exists():
                    shutil.rmtree(temporary)
        publish_current = complete or not previous or previous['execution_status'] != 'complete'
        if publish_current:
            link = home / ('.ist-results-' + uuid.uuid4().hex)
            try:
                link.symlink_to(os.path.relpath(revision, home), target_is_directory=True)
                link.replace(pointer)
            finally:
                link.unlink(missing_ok=True)
        published = pointer if publish_current else revision
        prefix = f'samples/{run_id}/'
        outputs = {target[len(prefix):]: str(published / target) for target in sources
                   if target.startswith(prefix) and not target[len(prefix):].startswith('qc/') and not target.endswith('.png')} if complete else {}
        return {'sample_id': run_id, 'execution_status': publication['execution_status'],
                'scientific_status': publication['scientific_status'], 'published_current': publish_current,
                'report': str(published / 'report.html'), 'manifest': str(published / 'manifest.json'), 'outputs': outputs,
                'revision': str(revision), 'current_results': str(pointer)}
