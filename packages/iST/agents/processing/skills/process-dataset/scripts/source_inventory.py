"""Text inventory for arbitrary native repositories; never execute target code."""
import ast
import json
import os
from pathlib import Path
import subprocess

from ist_runtime import bundle, pipeline
from ist_runtime.control import sha256

IGNORED = {'.git', '.ist', '.local', '.venv', 'venv', '__pycache__', 'node_modules'}
SOURCE_SUFFIXES = {'.py', '.ipynb', '.sh', '.bash', '.bsh', '.m', '.R', '.r', '.cwl', '.nf',
                   '.jl', '.js', '.ts', '.mts', '.smk', '.ijm', '.cpp', '.c', '.h'}
CONFIG_SUFFIXES = {'.ini', '.toml', '.yaml', '.yml', '.json', '.cfg', '.xml'}


def revision(root):
    if not (root / '.git').exists():
        return None
    result = subprocess.run(['git', '-C', str(root), 'rev-parse', '--verify', 'HEAD'],
                            capture_output=True, text=True, timeout=30)
    return result.stdout.strip() if result.returncode == 0 else None


def sources(root, *, excluded=None):
    root = Path(root).resolve()
    if (root / '.git').exists():
        names = subprocess.check_output(['git', '-C', str(root), 'ls-files', '-z', '--cached', '--others',
                                         '--exclude-standard'], timeout=30).decode().split('\0')
    else:
        names = []
        for directory, dirs, files in os.walk(root):
            dirs[:] = [name for name in dirs if name not in IGNORED]
            names.extend(str((Path(directory) / name).relative_to(root)) for name in files)
    excluded = set(bundle.members(root) if excluded is None else excluded)
    result = {}
    for name in sorted(set(names) - {'', *excluded, pipeline.PUBLISHING}):
        path = Path(name)
        if any(p.startswith('.annotation-') or p in IGNORED for p in path.parts):
            continue
        file = bundle.local_file(root, name, exists=False)
        if file.is_file():
            result[name] = sha256(file)
    return result


def python_facts(source):
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError) as exc:
        return {'parse_status': 'unresolved', 'symbols': [], 'calls': [],
                'unresolved': [{'line': getattr(exc, 'lineno', None), 'reason': str(exc)}]}
    found, calls = [], []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args = node.args.posonlyargs + node.args.args + node.args.kwonlyargs
            found.append({'name': node.name, 'parameters': [a.arg for a in args],
                          'lines': [node.lineno, node.end_lineno]})
        elif isinstance(node, ast.Call):
            calls.append({'expression': ast.unparse(node.func), 'lines': [node.lineno, node.end_lineno],
                          'resolution': 'requires_source_review'})
    return {'parse_status': 'parsed', 'symbols': found, 'calls': calls, 'unresolved': []}


def symbols(source):
    return python_facts(source)['symbols']


def inventory(root):
    root = Path(root).resolve()
    files, candidates = sources(root), []
    for name in files:
        path = root / name
        if path.suffix not in SOURCE_SUFFIXES | CONFIG_SUFFIXES and path.name not in {'Snakefile', 'Makefile'}:
            continue
        item = {'path': name, 'kind': 'config' if path.suffix in CONFIG_SUFFIXES else 'source',
                'parse_status': 'text_only', 'unresolved': []}
        try:
            text = path.read_text()
            item['lines'] = len(text.splitlines())
            if path.suffix == '.py':
                item.update(kind='python', **python_facts(text))
            elif path.suffix == '.ipynb':
                notebook = json.loads(text)
                item.update(kind='notebook', parse_status='parsed', cells=[
                    {'index': i, 'tags': cell.get('metadata', {}).get('tags', []),
                     **python_facts(''.join(cell.get('source', [])))}
                    for i, cell in enumerate(notebook.get('cells', [])) if cell.get('cell_type') == 'code'])
                if any(c['parse_status'] == 'unresolved' for c in item['cells']):
                    item['parse_status'] = 'unresolved'
        except (UnicodeError, ValueError, TypeError, AttributeError) as exc:
            item.update(parse_status='unresolved', unresolved=[{'reason': str(exc)}])
        candidates.append(item)
    return {'version': 3, 'revision': revision(root), 'files': files, 'candidates': candidates,
            'native': None}  # Compatibility key only; no native detection occurs.
