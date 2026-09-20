"""Inspect collected archives and native microscopy pixels on a Slurm node."""

import argparse
from collections import Counter
import csv
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import sys
import tarfile
import xml.etree.ElementTree as ET

import numpy as np
import tifffile


def digest(path):
    with path.open('rb') as handle:
        return hashlib.file_digest(handle, 'sha256').hexdigest()


def save(path, payload):
    with path.open('x', encoding='utf-8') as handle:
        json.dump(payload, handle, indent=2, sort_keys=True)
        handle.write('\n')


def pipefish_mapping(directory):
    """Check the two collected examples against their supplied acquisition map."""
    metadata_files = list(directory.rglob('*_metadata.json'))
    if len(metadata_files) != 1:
        raise ValueError('Expected one PIPEFISH acquisition description')
    metadata_path = metadata_files[0]
    metadata = json.loads(metadata_path.read_text())
    base = metadata_path.parent
    fovs, rounds, channels = (metadata[key] for key in ('fov_count', 'round_count', 'channel_count'))
    expected = set()
    for fov in range(fovs):
        for rnd in range(rounds):
            for channel in range(channels):
                if metadata_path.name == 'iss_metadata.json':
                    expected.add(f'p{fov}_r{rnd}_c{channel}.tif')
                else:
                    expected.add(f'primary_images-fov_{fov:03d}-Z0-H{rnd}-C{channel}.tiff')
            if metadata_path.name == 'iss_metadata.json':
                expected.update({f'p{fov}_r{rnd}_c0_nuclei.tif', f'p{fov}_r{rnd}_c0_anchor.tif'})
        if metadata_path.name == 'merfish_metadata.json':
            expected.add(f'nuclei-fov_{fov:03d}-Z0-H0-C0.tiff')
    observed = {p.name for p in (base / 'raw_images').iterdir() if p.suffix.lower() in {'.tif', '.tiff'}}
    if observed != expected or metadata['zplane_count'] != 1:
        raise ValueError('Images differ from the supplied example acquisition mapping')
    if (base / 'barcode.csv').exists():
        with (base / 'barcode.csv').open(newline='') as handle:
            codes = list(csv.DictReader(handle))
        targets = [row['gene'] for row in codes]
        words = [tuple(int(row[str(i + 1)]) for i in range(rounds)) for row in codes]
        if any(value not in range(1, channels + 1) for word in words for value in word):
            raise ValueError('ISS codeword refers to a nonexistent acquisition channel')
    else:
        codes = json.loads((base / 'codebook.json').read_text())['mappings']
        targets, words = [], []
        for row in codes:
            word = [0] * (rounds * channels)
            for bit in row['codeword']:
                if not (0 <= bit['r'] < rounds and 0 <= bit['c'] < channels and bit['v'] == 1):
                    raise ValueError('MERFISH codeword does not fit the acquisition mapping')
                index = bit['r'] * channels + bit['c']
                if word[index]:
                    raise ValueError('Duplicate MERFISH bit')
                word[index] = 1
            targets.append(row['target'])
            words.append(tuple(word))
    if len(set(targets)) != len(targets) or len(set(words)) != len(words):
        raise ValueError('Duplicate target or codeword')
    distance = min(sum(a != b for a, b in zip(left, right))
                   for i, left in enumerate(words) for right in words[i + 1:])
    return {'fovs': fovs, 'rounds': rounds, 'primary_channels': channels, 'z_planes': 1,
            'primary_images': fovs * rounds * channels, 'auxiliary_images': len(expected) - fovs * rounds * channels,
            'all_expected_image_paths_present': True, 'codebook_targets': len(targets),
            'blank_named_targets': sum(t.lower().startswith('blank') for t in targets),
            'codewords_unique': True, 'minimum_hamming_distance': distance,
            'geometry_status': 'Unqualified: supplied unit voxel sizes and regular FOV placements are pipeline settings'}


def archive_inventory(source, destination):
    destination.mkdir()
    inventory, total = [], 0
    with tarfile.open(source, 'r:gz') as archive:
        for member in archive:
            relative = PurePosixPath(member.name)
            if relative.is_absolute() or '..' in relative.parts:
                raise ValueError('Unsafe archive member path')
            target = destination / relative
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            if not member.isfile():
                raise ValueError('Archive contains a link or special file')
            total += member.size
            if total > 4 * 1024**3:
                raise ValueError('Archive exceeds the 4 GiB unpacked inspection budget')
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.extractfile(member) as incoming, target.open('xb') as outgoing:
                shutil.copyfileobj(incoming, outgoing)
            target.chmod(0o444)
            row = {'path': member.name, 'bytes': member.size, 'sha256': digest(target)}
            if target.suffix.lower() in {'.tif', '.tiff'}:
                with tifffile.TiffFile(target) as image:
                    row['series'] = [{'shape': list(s.shape), 'axes': s.axes,
                                      'dtype': str(s.dtype)} for s in image.series]
                    # Read actual first-plane pixels, leaving the complete source untouched.
                    pixels = image.pages[0].asarray()
                    row['first_plane'] = {'shape': list(pixels.shape), 'min': int(pixels.min()),
                                          'max': int(pixels.max())}
            elif target.suffix.lower() == '.csv' and member.size < 1024**2:
                with target.open(newline='') as handle:
                    rows = csv.reader(handle)
                    row['csv_header'] = next(rows, [])
                    row['csv_rows'] = sum(1 for _ in rows)
            elif target.suffix.lower() == '.json' and member.size < 1024**2:
                content = json.loads(target.read_text())
                row['json_keys'] = sorted(content) if isinstance(content, dict) else None
            inventory.append(row)
    counts = Counter(tuple(s['shape']) for row in inventory for s in row.get('series', []))
    return {'status': 'passed', 'files': len(inventory), 'unpacked_bytes': total,
            'tiff_files': sum('series' in row for row in inventory),
            'tiff_shapes': {str(key): value for key, value in counts.items()},
            'pipefish_mapping': pipefish_mapping(destination),
            'inventory': inventory}


def native_inspection(source, label, destination, jar, selected_series):
    prefix = ['java', '-Djava.awt.headless=true', '-Xmx2g', '-cp', str(jar)]
    metadata_command = prefix + ['loci.formats.tools.ImageInfo', '-no-upgrade',
                                '-novalid', '-nopix', '-omexml-only', str(source)]
    with (destination / f'{label}.metadata.log').open('x') as log:
        subprocess.run(metadata_command, stdout=log, stderr=subprocess.STDOUT,
                       check=True, timeout=180)
    raw = (destination / f'{label}.metadata.log').read_text()
    start = raw.find('<?xml')
    if start < 0:
        start = raw.find('<OME ')
    end = raw.rfind('</OME>')
    if start < 0 or end < start:
        raise ValueError('Bio-Formats did not produce OME-XML')
    xml = raw[start:end + len('</OME>')]
    with (destination / f'{label}.ome.xml').open('x') as handle:
        handle.write(xml)
    document = ET.fromstring(xml)
    images = document.findall('{*}Image')
    series = []
    for image in images:
        pixels = image.find('{*}Pixels')
        series.append({'name': image.get('Name'), 'pixels': dict(pixels.attrib),
                       'channels': [dict(c.attrib) for c in pixels.findall('{*}Channel')]})
    first = series[selected_series]['pixels']
    width, height = min(64, int(first['SizeX'])), min(64, int(first['SizeY']))
    output = destination / f'{label}.crop.ome.tif'
    conversion_command = prefix + ['loci.formats.tools.ImageConverter', '-no-upgrade',
        '-nooverwrite', '-series', str(selected_series), '-channel', '0', '-z', '0', '-timepoint', '0',
        '-crop', f'0,0,{width},{height}', str(source), str(output)]
    with (destination / f'{label}.conversion.log').open('x') as log:
        subprocess.run(conversion_command, stdout=log, stderr=subprocess.STDOUT,
                       check=True, timeout=180)
    crop = tifffile.imread(output)
    if crop.size == 0:
        raise ValueError('Empty pixel read')
    return {'status': 'passed', 'series': series, 'metadata_command': metadata_command,
            'pixel_command': conversion_command,
            'selected_series': selected_series,
            'pixel_scope': f'Series {selected_series}, channel 0, z 0, time 0, upper-left crop only',
            'crop': {'shape': list(crop.shape), 'dtype': str(crop.dtype),
                     'min': int(crop.min()), 'max': int(crop.max()),
                     'file_sha256': digest(output)}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--download-receipt', type=Path, required=True)
    parser.add_argument('--data-root', type=Path, default=Path('data/raw-tests'))
    parser.add_argument('--bioformats-jar', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--collection', action='append')
    parser.add_argument('--native-series', action='append', default=[], metavar='COLLECTION=INDEX')
    args = parser.parse_args()
    if not os.environ.get('SLURM_JOB_ID'):
        parser.error('Run inspection inside a Slurm allocation')
    root, output = args.data_root.resolve(), args.output.resolve()
    if output.is_relative_to(root) or root.is_relative_to(output):
        raise ValueError('Inspection outputs must be separate from raw inputs')
    download = json.loads(args.download_receipt.read_text())
    if download['status'] != 'passed':
        raise ValueError('Collection must pass before its complete inspection')
    known = {row['collection'] for row in download['files']}
    if args.collection and not set(args.collection) <= known:
        raise ValueError('Unknown collection selection')
    selected_series = {}
    for selection in args.native_series:
        name, index = selection.split('=', 1)
        if name not in known or int(index) < 0:
            raise ValueError('Invalid native series selection')
        selected_series[name] = int(index)
    output.mkdir(parents=True, exist_ok=False)
    before = {}
    for row in download['files']:
        path = (root / row['path']).resolve()
        if not path.is_relative_to(root):
            raise ValueError('Receipt path escapes input root')
        before[row['path']] = digest(path)
        if before[row['path']] != row['sha256']:
            raise ValueError('Input differs from download receipt')
    results = {}
    jar = args.bioformats_jar.resolve()
    for row in download['files']:
        if args.collection and row['collection'] not in args.collection:
            continue
        path = root / row['path']
        label = row['collection']
        try:
            if path.name.endswith('.tar.gz'):
                results[label] = archive_inventory(path, output / label)
            elif path.suffix.lower() in {'.lif', '.oir', '.oib', '.nd2', '.czi', '.vsi', '.tif'}:
                if path.name.endswith('.ome.tif'):
                    label += '-provider-ometiff'
                results[label] = native_inspection(path, label, output, jar,
                                                   selected_series.get(row['collection'], 0))
            else:
                continue
        except Exception as exc:
            results[label] = {'status': 'failed', 'error': f'{type(exc).__name__}: {exc}'}
        print(json.dumps({'collection': label, 'status': results[label]['status']}), flush=True)
    comparison = 'not_available'
    left, right = output / 'olympus-oir.crop.ome.tif', output / 'olympus-oir-provider-ometiff.crop.ome.tif'
    if left.exists() and right.exists():
        comparison = 'equal' if np.array_equal(tifffile.imread(left), tifffile.imread(right)) else 'different'
    unchanged = all(digest(root / name) == sha for name, sha in before.items())
    receipt = {'receipt_version': 1, 'job_id': os.environ['SLURM_JOB_ID'],
        'download_receipt_sha256': digest(args.download_receipt),
        'inspection_script_sha256': digest(Path(__file__)),
        'bioformats_jar_sha256': digest(jar), 'python': sys.version,
        'numpy': np.__version__, 'tifffile': tifffile.__version__,
        'java': subprocess.run(['java', '-version'], capture_output=True, text=True).stderr,
        'raw_inputs_unchanged': unchanged, 'oir_provider_crop_comparison': comparison,
        'results': results, 'scientific_status': 'not_evaluated',
        'status': 'passed' if unchanged and comparison != 'different' and
        all(r['status'] == 'passed' for r in results.values()) else 'incomplete'}
    save(output / 'receipt.json', receipt)
    return 0 if receipt['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
