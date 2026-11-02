"""Remove production data only after the complete collection passes cloud verification."""
from pathlib import Path
import os
import argparse
import json
import shutil

ROOT = Path(os.environ.get('WALLPAPER_WORK_ROOT', Path(__file__).resolve().parent.parent / 'output'))


def checked_paths(paths, roots=None):
    roots = [Path(r).resolve() for r in (roots or [ROOT])]
    targets = []
    for raw in paths:
        p = Path(raw).absolute()
        resolved = p.resolve()
        if not any(resolved != r and resolved.is_relative_to(r) for r in roots):
            raise ValueError(f'Not a collection work path: {p}')
        # Never follow directory links while recursively deleting a work tree.
        if p.is_dir() and not p.is_symlink():
            for child in p.rglob('*'):
                if child.is_symlink():
                    raise ValueError(f'Symlink inside work directory: {child}')
        if resolved == ROOT.resolve() / 'records':
            raise ValueError('Cannot remove the shared records directory')
        targets.append(p)
    return targets


def cleanup(paths, roots=None):
    targets = checked_paths(paths, roots)
    removed = []
    for p in targets:
        if p.is_symlink() or p.is_file():
            p.unlink()
        elif p.is_dir():
            shutil.rmtree(p)
        else:
            continue
        removed.append(str(p))
    return removed


def finalize(record, verified=False, extra=(), records_root=None):
    """Only verified cloud delivery completes the workflow and permits cleanup."""
    record = Path(record).resolve()
    records_root = Path(records_root or ROOT / 'records').resolve()
    if record.name != 'manifest.json' or record.parent.parent != records_root:
        raise ValueError('Expected <records-root>/<collection-id>/manifest.json')
    state = json.loads(record.read_text(encoding='utf-8'))
    folder = Path(state['collection_folder']).resolve()
    from PIL import Image
    import upload_info
    expected = {r['file'] for r in state['wallpapers'].values()}
    expected.update(state['publishing_images'])
    expected.add(upload_info.FILENAME)
    if {p.name for p in folder.iterdir() if p.name != '.DS_Store'} != expected:
        raise ValueError('Final collection files differ from manifest')
    for name in expected - {upload_info.FILENAME}:
        with Image.open(folder / name) as image:
            image.load()
            spec = next((r for r in state['wallpapers'].values() if r['file'] == name), None)
            size = spec['output_pixels'] if spec else state['preview_pixels']
            if image.size != tuple(size):
                raise ValueError(f'Final dimensions differ from manifest: {name}')
    require_cloud_success(folder)
    preview_dir = folder.parent.parent / '_预览'
    targets = [*state.get('work_paths', []), *extra, record.parent]
    roots = [ROOT, preview_dir, records_root]
    targets = checked_paths(targets, roots)
    # Validate the complete plan before removing anything, including the records themselves.
    for p in targets:
        resolved = p.resolve()
        if resolved == folder or resolved in folder.parents or resolved.is_relative_to(folder):
            raise ValueError(f'Cannot remove final deliverables: {p}')
    if folder == ROOT.resolve() or folder.is_relative_to(ROOT.resolve()):
        raise ValueError('Final delivery must be outside the project work directory')
    removed = cleanup(targets, roots)
    removed.extend(clean_project_output(folder))
    return removed


def require_cloud_success(folder):
    info = Path(folder) / '上传信息.txt'
    text = info.read_text(encoding='utf-8') if info.is_file() else ''
    if '状态：上传成功' not in text.rsplit('【网盘地址】', 1)[-1].splitlines():
        raise ValueError('Workflow incomplete: keep work files until cloud upload and verification succeed')


def clean_project_output(folder):
    """Only clean a completed cloud delivery; unfinished collections retain recovery data."""
    folder = Path(folder).resolve()
    if not folder.is_dir() or not any(folder.iterdir()):
        raise ValueError('Final delivery folder is missing or empty')
    if folder == ROOT.resolve() or folder.is_relative_to(ROOT.resolve()):
        raise ValueError('Final delivery must be outside project output')
    require_cloud_success(folder)
    # Another interrupted collection must keep its recovery data.
    for manifest in (ROOT / 'records').glob('*/manifest.json'):
        other = json.loads(manifest.read_text(encoding='utf-8'))
        try:
            require_cloud_success(Path(other['collection_folder']))
        except (ValueError, OSError):
            return []
    preview_dir = folder.parent.parent / '_预览'
    for target in [ROOT, preview_dir]:
        if target.is_symlink():
            raise ValueError(f'Refusing linked work root: {target}')
    removed = []
    for target in [ROOT, preview_dir]:
        if target.exists():
            shutil.rmtree(target)
            removed.append(str(target))
    project = Path(__file__).resolve().parent.parent
    for base in ['scripts', 'tools', 'tests']:
        for cache in (project / base).rglob('__pycache__'):
            if cache.exists():
                shutil.rmtree(cache)
    return removed


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('paths', nargs='*', help='Additional exact work paths under output or _预览')
    ap.add_argument('--collection', required=True, help='output/records/<id>/manifest.json')
    ap.add_argument('--records-root', type=Path, help='Explicit custom --records-dir used during export')
    ap.add_argument('--verified', action='store_true', help='Compatibility flag; cleanup follows verified cloud delivery')
    args = ap.parse_args()
    for path in finalize(args.collection, args.verified, args.paths, args.records_root):
        print(f'Cleaned: {path}')
