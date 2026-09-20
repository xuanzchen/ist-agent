"""Collect a bounded STARfinder archive subset with HTTP ranges and ZIP CRC checks.

Preserve each selected source member. Write a separate, pixel-verified ZYX crop
for numerical integration; never describe that crop as untouched camera data.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import io
import json
import os
from pathlib import Path
import re
import urllib.request
import zipfile


def sha256(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(8 * 1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


class ArchiveRanges(io.RawIOBase):
    def __init__(self, config, etag=None):
        self.url, self.size = config['archive_url'], config['archive_bytes']
        self.etag, self.position, self.transferred = etag, 0, 0

    def seekable(self): return True
    def readable(self): return True
    def tell(self): return self.position

    def seek(self, offset, whence=0):
        self.position = offset if whence == 0 else self.position + offset if whence == 1 else self.size + offset
        if not 0 <= self.position <= self.size: raise ValueError('Invalid archive seek')
        return self.position

    def read(self, size=-1):
        size = self.size - self.position if size < 0 else min(size, self.size - self.position)
        if not size: return b''
        if self.transferred + size > 200_000_000: raise ValueError('Per-member network budget exceeded')
        end = self.position + size - 1
        headers = {'Range': f'bytes={self.position}-{end}'}
        if self.etag: headers['If-Match'] = self.etag
        request = urllib.request.Request(self.url, headers=headers)
        with urllib.request.urlopen(request, timeout=180) as response:
            if response.status != 206: raise ValueError('Server ignored range; full archive download refused')
            if response.headers.get('Content-Range') != f'bytes {self.position}-{end}/{self.size}':
                raise ValueError('Unexpected archive content range')
            tag = response.headers.get('ETag')
            if self.etag and tag != self.etag: raise ValueError('Archive ETag changed')
            self.etag = tag
            data = response.read(size + 1)
        if len(data) != size: raise ValueError('Incomplete archive range')
        self.position += size
        self.transferred += size
        return data


def main():
    if not os.environ.get('SLURM_JOB_ID'): raise RuntimeError('Run collection inside Slurm')
    parser = argparse.ArgumentParser()
    parser.add_argument('--config', default='config/data/starmap-example.json')
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    cfg = json.loads(Path(args.config).read_text())
    output = Path(args.output).resolve()
    output.mkdir()  # Never overwrite source members, partial attempts or receipts.
    receipt = {'status': 'failed', 'job_id': os.environ['SLURM_JOB_ID'], 'config': cfg, 'files': [],
               'archive_md5_verified': False, 'integrity': 'HTTPS record and size; central-directory entry consistency; ZIP member CRC32; local SHA-256; conditional ETag when supplied'}
    try:
        remote = ArchiveRanges(cfg)
        with zipfile.ZipFile(remote) as archive:
            selected = [i for i in archive.infolist() if not i.is_dir() and (
                i.filename in (cfg['member_root'] + 'genes.csv', cfg['member_root'] + 'dataset-info.json') or
                re.fullmatch(re.escape(cfg['member_root']) + rf'round[1-4]/tile_{cfg["source_fov"]}/[^/]+\.(tif|txt|hgsb)', i.filename))]
        if sum(i.compress_size for i in selected) + 10_000_000 > cfg['download_budget_bytes']:
            raise ValueError('Selected archive members exceed download budget')
        if len([i for i in selected if i.filename.endswith('.tif')]) != 17:
            raise ValueError('Expected 16 sequencing stacks and one first-round PI stack')
        receipt['archive_etag'] = remote.etag
        def download(info):
            relative = Path(info.filename).relative_to(cfg['member_root'])
            if '..' in relative.parts or relative.is_absolute(): raise ValueError('Unsafe archive member')
            destination = output / 'source' / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            reader = ArchiveRanges(cfg, remote.etag)
            with zipfile.ZipFile(reader) as archive:
                current = archive.getinfo(info.filename)
                if (current.CRC, current.file_size, current.compress_size, current.header_offset) != (info.CRC, info.file_size, info.compress_size, info.header_offset):
                    raise ValueError('Archive member identity changed between range requests')
                # read() validates the stored CRC before publishing the source member.
                data = archive.read(info.filename)
            with destination.open('xb') as handle: handle.write(data)
            record = {'member': info.filename, 'path': str(destination.relative_to(output)),
                'bytes': len(data), 'sha256': sha256(destination), 'zip_crc32': f'{info.CRC:08x}',
                'range_bytes_transferred': reader.transferred}
            print(json.dumps(record), flush=True)
            return record
        with ThreadPoolExecutor(max_workers=3) as pool:
            for row in pool.map(download, selected): receipt['files'].append(row)
        # NumPy/TIFF computation occurs only in the allocation.
        import numpy as np
        import tifffile
        slices = tuple(slice(*cfg['crop'][axis]) for axis in ('z', 'y', 'x'))
        acquisition = {**cfg, 'source_files': receipt['files'], 'images': [],
            'coordinate_frame': 'ZYX pixels in the selected source TIFF; crop origin retained',
            'physical_calibration': 'unqualified; no scale inferred from tutorial compatibility values'}
        for row in receipt['files']:
            if not row['path'].endswith('.tif'): continue
            path = output / row['path']
            rnd = int(re.search(r'/round(\d+)/', row['member']).group(1))
            channel = int(re.search(r'_ch(\d+)\.tif$', path.name).group(1))
            with tifffile.TiffFile(path) as tif:
                volume = tif.asarray()
                description = tif.pages[0].description
            if volume.shape != (30, 3072, 3072): raise ValueError(f'Unexpected source geometry: {path}: {volume.shape}')
            crop = volume[slices]
            destination = output / 'images' / f'round{rnd}' / f'tile_{cfg["source_fov"]}' / f'image_ch{channel}.tif'
            destination.parent.mkdir(parents=True, exist_ok=True)
            tifffile.imwrite(destination, crop, metadata={'axes':'ZYX'})
            if not np.array_equal(tifffile.imread(destination), crop): raise ValueError('Crop changed pixels')
            acquisition['images'].append({'round':rnd,'channel':channel,'role':'PI' if channel==4 else 'seq',
                'path':str(destination.relative_to(output)), 'sha256':sha256(destination), 'bytes':destination.stat().st_size,
                'source_path':row['path'], 'source_sha256':row['sha256'], 'source_shape':list(volume.shape),
                'shape':list(crop.shape),'dtype':str(crop.dtype),'source_description':description,'pixel_equality':True})
        genes = output / 'source/genes.csv'
        acquisition['gene_list'] = {'path':'source/genes.csv','sha256':sha256(genes),'bytes':genes.stat().st_size}
        (output / 'acquisition.json').write_text(json.dumps(acquisition,indent=2)+'\n')
        receipt.update(status='passed', acquisition_sha256=sha256(output/'acquisition.json'))
    finally:
        (output/'collection-receipt.json').write_text(json.dumps(receipt,indent=2)+'\n')
    print(json.dumps({'status':receipt['status'],'directory':str(output)}),flush=True)


if __name__ == '__main__': main()
