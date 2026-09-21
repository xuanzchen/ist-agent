import argparse
import json
import os
from pathlib import Path
import runpy
import sys

from . import control


def main():
    parser = argparse.ArgumentParser(description='iST package local execution tools')
    commands = parser.add_subparsers(dest='subcommand', required=True)
    commands.add_parser('inspect').add_argument('--run-id')
    commands.choices['inspect'].add_argument('--pipeline-path')
    commands.choices['inspect'].add_argument('--native-config')
    commands.choices['inspect'].add_argument('--generated-script')
    commands.choices['inspect'].add_argument('--resources', action='store_true')
    selectors = commands.choices['inspect'].add_mutually_exclusive_group()
    for selector in ('module', 'step', 'workflow', 'task'):
        selectors.add_argument('--' + selector)
    submit = commands.add_parser('submit')
    submit.add_argument('--run-id')
    submit.add_argument('--fov', type=int)
    submit.add_argument('--magnitude-threshold', type=float)
    submit.add_argument('--spot-threshold', type=float)
    submit.add_argument('--parent-run-id')
    submit.add_argument('--stage', choices=['analysis', 'segmentation', 'diagnostics', 'sample', 'delivery'], default='analysis')
    submit.add_argument('--method', choices=['clustermap'])
    submit.add_argument('--parameters', type=json.loads)
    submit.add_argument('--sample-action', choices=['create', 'restart', 'advance', 'candidate', 'select'])
    for name in ('dataset-root', 'codebook-path', 'goal'):
        submit.add_argument('--' + name)
    submit.add_argument('--selection')
    submit.add_argument('--reason')
    for name in ('inspect', 'submit'):
        commands.choices[name].add_argument('--route', choices=['merfish-pipefish', 'starmap-pystar'])
    for action in ('status', 'collect'):
        commands.add_parser(action).add_argument('--run-id')
    commands.choices['status'].add_argument('--wait-seconds', type=int, default=20)
    compare = commands.add_parser('compare')
    compare.add_argument('--baseline')
    compare.add_argument('--candidate')
    compare.add_argument('--run-id')
    args = vars(parser.parse_args())
    if not os.environ.get('SLURM_JOB_ID'):
        parser.error('Run the local Magenta host/tools in a Slurm allocation')
    action = args.pop('subcommand')
    try:
        if action == 'inspect':
            pipeline_path = args.pop('pipeline_path')
            native_config, generated_script = args.pop('native_config'), args.pop('generated_script')
            resources = args.pop('resources')
            selection = {key: args.pop(key) for key in ('module', 'step', 'workflow', 'task')}
            if any(v is not None for v in selection.values()) and not pipeline_path:
                raise ValueError('Contract selectors require pipeline_path')
            if native_config or generated_script or resources:
                helpers = runpy.run_path(str(Path(__file__).resolve().parents[2] /
                    'agents/processing/skills/process-dataset/scripts/inspect_autostarfinder.py'))
            if resources:
                if any((pipeline_path, native_config, generated_script, args.get('run_id'), args.get('route'))):
                    raise ValueError('Use resources alone to inspect this allocation and workspace')
                print(json.dumps(helpers['resources'](os.environ.get('IST_WORKSPACE', os.getcwd())), sort_keys=True))
                return 0
            if bool(native_config) != bool(generated_script) or (native_config and not pipeline_path):
                raise ValueError('Task inspection requires pipeline_path, native_config and generated_script')
            if pipeline_path:
                if args.get('run_id') or args.get('route'):
                    raise ValueError('Inspect a native pipeline or an example run/route, not both')
                from . import pipeline
                result = pipeline.inspect(pipeline_path, **selection)
                if native_config:
                    result['native_tasks'] = helpers['inspect'](result['pipeline_directory'], native_config, generated_script)
                print(json.dumps(result, sort_keys=True))
                return 0
        site = control.site_config(args.pop('route', None))
        from . import sample
        workspace_mode = bool(os.environ.get('IST_WORKSPACE'))
        if workspace_mode:
            from . import workspace
            creating = action == 'submit' and args['stage'] == 'sample' and args['sample_action'] in ('create', 'restart')
            if action != 'inspect' and not creating and not (action == 'compare' and args['baseline']):
                args['run_id'] = workspace.active_run(args['run_id'], writing=action == 'submit')
        control.enforce_agent_role(action, args, site)
        sample_exists = args.get('run_id') and (control.run_directory(site, args['run_id']) / 'sample.json').exists()
        if action == 'submit':
            sample_action, selection, reason = (args.pop(k) for k in ('sample_action', 'selection', 'reason'))
            inputs = {k: args.pop(k) for k in ('dataset_root', 'codebook_path', 'goal')}
            if workspace_mode and args['stage'] not in ('sample', 'delivery'):
                raise ValueError('Workspace execution uses stage=sample; child jobs and budgets are coordinated automatically')
            if any(v is not None for v in inputs.values()) and not (workspace_mode and args['stage'] == 'sample' and sample_action in ('create', 'restart')):
                raise ValueError('Input paths and goal apply to workspace sample creation only')
            if args['stage'] == 'delivery':
                if not workspace_mode or any(v is not None for k, v in args.items() if k not in ('stage', 'run_id')) or any(v is not None for v in (sample_action, selection, reason)):
                    raise ValueError('Delivery requires a workspace and only an optional run_id')
                from . import delivery
                result = delivery.publish(site, args['run_id'])
            elif args['stage'] == 'sample':
                if any(args[k] is not None for k in ('fov', 'spot_threshold', 'parent_run_id')):
                    raise ValueError('Sample runs inherit FOVs and method bindings; omit per-FOV arguments')
                if sample_action in ('create', 'restart'):
                    if args['magnitude_threshold'] is not None or args['method'] is not None or selection is not None or reason is not None:
                        raise ValueError('Create first; propose/select after calibration')
                    if workspace_mode:
                        if args['run_id'] is not None:
                            raise ValueError('Workspace sample IDs are automatic; omit run_id when creating')
                        site, args['run_id'], args['parameters'] = workspace.prepare(
                            site, **inputs, options=args['parameters'], restart=sample_action == 'restart')
                    elif sample_action == 'restart':
                        raise ValueError('Restart is a workspace action; use a new run_id in development mode')
                    result = sample.create(site, args['run_id'], args['parameters'])
                else:
                    if args['parameters'] is not None and sample_action != 'candidate':
                        raise ValueError('Parameters apply to sample creation or candidate assessment')
                    result = sample.advance(site, args['run_id'], action=sample_action or 'advance',
                                            magnitude_threshold=args['magnitude_threshold'], selection=selection,
                                            reason=reason, assessment=args['parameters'], method=args['method'])
            else:
                if sample_exists or any(v is not None for v in (sample_action, selection, reason)):
                    raise ValueError('Sample operations require stage=sample')
                result = control.submit(site, **args)
        elif action == 'inspect':
            result = ((sample.status if sample_exists else control.status)(site, args['run_id']) if args['run_id']
                      else workspace.inspect(site) if workspace_mode else control.acquisition(site))
            if not args['run_id'] and not workspace_mode and site.get('route', 'merfish-pipefish') == 'merfish-pipefish':
                result['sample_workflow'] = {'stage': 'sample', 'options': sample.DEFAULTS,
                                             'sequence': ['survey', 'calibration', 'choose', 'validation', 'release', 'production', 'export']}
        elif action == 'compare':
            if args['run_id']:
                if args['baseline'] or args['candidate']:
                    raise ValueError('Use a sample run_id or a baseline/candidate pair')
                result = sample.compare(site, args['run_id'])
            else:
                if not args['baseline'] or not args['candidate']:
                    raise ValueError('Specify both baseline and candidate')
                result = control.compare(site, args['baseline'], args['candidate'])
        else:
            result = getattr(sample if sample_exists else control, action)(site, **args)
            if action == 'collect' and not sample_exists:
                request = json.loads((Path(result['run_directory']) / 'request.json').read_text())
                if request['intent'].get('stage') == 'diagnostics':
                    from . import diagnostics
                    result = diagnostics.collect(site, args['run_id'])
        if action == 'inspect' and not args['run_id'] and site.get('route') == 'starmap-pystar':
            from .segmentation import method_contract
            result['segmentation'] = {'method': method_contract(),
                                      'configured': bool(site.get('methods', {}).get('clustermap'))}
        print(json.dumps(result, sort_keys=True))
    except Exception as exc:
        print(json.dumps({'status': 'error', 'error': f'{type(exc).__name__}: {exc}'}))
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
