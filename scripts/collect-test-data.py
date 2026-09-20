"""Fetch an explicit public fixture list on Slurm; preserve bytes and receipts."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import sys
import urllib.request


def identity(path):
    sha, md5 = hashlib.sha256(), hashlib.md5()
    with path.open('rb') as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b''):
            sha.update(block)
            md5.update(block)
    return {'bytes': path.stat().st_size, 'sha256': sha.hexdigest(), 'md5': md5.hexdigest()}


def write_new(path, payload):
    with path.open('x', encoding='utf-8') as handle:
        json.dump(payload, handle, indent=2, sort_keys=True)
        handle.write('\n')


def collect(entry, root, attempt):
    relative = PurePosixPath(entry['collection']) / PurePosixPath(entry['path'])
    result = {'collection': entry['collection'], 'path': relative.as_posix(), 'url': entry['url']}
    try:
        if relative.is_absolute() or '..' in relative.parts:
            raise ValueError('Unsafe relative destination')
        target = (root / relative).resolve()
        if not target.is_relative_to(root) or target == root:
            raise ValueError('Destination escapes data root')
        target.parent.mkdir(parents=True, exist_ok=True)
        sidecar = target.with_name(target.name + '.download.json')
        if target.exists():
            previous = json.loads(sidecar.read_text())
            observed = identity(target)
            if previous['url'] != entry['url'] or previous['sha256'] != observed['sha256']:
                raise ValueError('Existing source differs from its download receipt')
            if observed['bytes'] != entry['bytes'] or (entry.get('md5') and observed['md5'] != entry['md5']):
                raise ValueError('Existing source differs from the requested identity')
            return {**result, **observed, 'status': 'verified_existing'}
        partial = target.with_name(target.name + f'.{attempt}.partial')
        request = urllib.request.Request(entry['url'], headers={
            'User-Agent': 'ist-agent-test-data/0.1', 'Accept-Encoding': 'identity'})
        sha, md5, count = hashlib.sha256(), hashlib.md5(), 0
        with urllib.request.urlopen(request, timeout=90) as response, partial.open('xb') as output:
            if response.status != 200:
                raise ValueError(f'Unexpected HTTP status {response.status}')
            declared = response.headers.get('Content-Length')
            if declared is not None and int(declared) != entry['bytes']:
                raise ValueError('Provider Content-Length differs from catalog')
            for block in iter(lambda: response.read(1024 * 1024), b''):
                count += len(block)
                if count > entry['bytes']:
                    raise ValueError('Download exceeds declared byte budget')
                sha.update(block)
                md5.update(block)
                output.write(block)
            response_info = {'etag': response.headers.get('ETag'), 'last_modified': response.headers.get('Last-Modified')}
        observed = {'bytes': count, 'sha256': sha.hexdigest(), 'md5': md5.hexdigest()}
        if count != entry['bytes'] or (entry.get('md5') and observed['md5'] != entry['md5']):
            raise ValueError('Downloaded content fails expected size or provider MD5')
        # Exclusive hard-link publication cannot overwrite a concurrent result.
        partial.chmod(0o444)
        os.link(partial, target)
        partial.unlink()
        result = {**result, **observed, **response_info, 'status': 'downloaded',
                  'provider_checksum_verified': bool(entry.get('md5')),
                  'retrieved_at': datetime.now(timezone.utc).isoformat()}
        write_new(sidecar, result)
        return result
    except Exception as exc:
        return {**result, 'status': 'failed', 'error': f'{type(exc).__name__}: {exc}'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest', type=Path, default=Path('config/data/test-data.json'))
    parser.add_argument('--data-root', type=Path, default=Path('data/raw-tests'))
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--collection', action='append')
    args = parser.parse_args()
    if not os.environ.get('SLURM_JOB_ID'):
        parser.error('Run downloads on a scheduler-allocated compute node')
    manifest_bytes = args.manifest.read_bytes()
    script_sha256 = identity(Path(__file__))['sha256']
    manifest = json.loads(manifest_bytes)
    if manifest['manifest_version'] != 1:
        raise ValueError('Unsupported fixture catalog')
    known = {row['id'] for row in manifest['collections']}
    if args.collection and not set(args.collection) <= known:
        raise ValueError('Unknown collection selection')
    entries = [row for row in manifest['files'] if not args.collection or row['collection'] in args.collection]
    if not entries or any(type(row['bytes']) is not int or row['bytes'] <= 0 for row in entries):
        raise ValueError('Every selected file needs a positive exact byte count')
    if len({(row['collection'], row['path']) for row in entries}) != len(entries):
        raise ValueError('Duplicate destination')
    if any(row['collection'] not in known or not row['url'].startswith('https://') for row in entries):
        raise ValueError('Unknown collection or non-HTTPS URL')
    total = sum(row['bytes'] for row in entries)
    if total > manifest['max_download_bytes']:
        raise ValueError('Selected downloads exceed the catalog budget')
    root = args.data_root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    output = args.output.resolve()
    if output.is_relative_to(root) or root.is_relative_to(output):
        raise ValueError('Execution records need a separate output tree')
    output.mkdir(parents=True, exist_ok=False)
    with (output / 'manifest.json').open('xb') as handle:
        handle.write(manifest_bytes)
    attempt = os.environ['SLURM_JOB_ID']
    results = []
    with ThreadPoolExecutor(max_workers=3) as executor:
        for result in executor.map(lambda row: collect(row, root, attempt), entries):
            results.append(result)
            print(json.dumps(result), flush=True)
    receipt = {'receipt_version': 1, 'job_id': attempt,
               'collection_script_sha256': script_sha256, 'python': sys.version,
               'manifest_sha256': hashlib.sha256(manifest_bytes).hexdigest(),
               'downloaded_or_verified_bytes': sum(row.get('bytes', 0) for row in results),
               'scientific_status': 'not_evaluated', 'files': results,
               'status': 'passed' if all(row['status'] != 'failed' for row in results) else 'incomplete'}
    write_new(output / 'receipt.json', receipt)
    return 0 if receipt['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
