"""Remove only the completed collection's registered work after cloud verification."""
from pathlib import Path
import os
import argparse
import json
import shutil

import upload_info

ROOT = Path(os.environ.get('WALLPAPER_WORK_ROOT', Path(__file__).resolve().parent.parent / 'output'))


def checked_paths(paths, roots=None):
    roots = [Path(r).resolve() for r in (roots or [ROOT])]
    targets = []
    for raw in paths:
        p = Path(raw).absolute()
        if not any(p.resolve() != r and p.resolve().is_relative_to(r) for r in roots):
            raise ValueError(f'Not a collection work path: {p}')
        if p.resolve() == ROOT.resolve() / 'records':
            raise ValueError('Cannot remove shared records directory')
        if p.is_symlink() or (p.is_dir() and any(c.is_symlink() for c in p.rglob('*'))):
            raise ValueError(f'Linked work path: {p}')
        targets.append(p)
    return targets


def require_cloud_success(folder):
    info = Path(folder) / upload_info.FILENAME
    text = info.read_text(encoding='utf-8') if info.is_file() else ''
    if upload_info.CLOUD_SUCCESS not in text.rsplit(upload_info.CLOUD_HEADER, 1)[-1].splitlines():
        raise ValueError('Workflow incomplete: keep recovery data until cloud verification succeeds')


def validate_delivery(state):
    """Validate all local artifacts before authorizing any deletion."""
    from PIL import Image
    folder = Path(state['collection_folder']).resolve()
    expected = {r['file']: tuple(r['output_pixels']) for r in state['wallpapers'].values()}
    expected.update({name: tuple(state['preview_pixels']) for name in state['publishing_images']})
    if any(Path(name).name != name for name in expected):
        raise ValueError('Manifest contains an invalid delivery filename')
    if {p.name for p in folder.iterdir() if p.name != '.DS_Store'} != {*expected, upload_info.FILENAME}:
        raise ValueError('Final collection files differ from manifest')
    for name, size in expected.items():
        with Image.open(folder / name) as image:
            image.load()
            if image.size != size:
                raise ValueError(f'Final dimensions differ from manifest: {name}')
    require_cloud_success(folder)
    return folder


def finalize(record, verified=False, extra=(), records_root=None):
    """Compatibility flag verified is ignored; successful delivery is always required."""
    record = Path(record).resolve()
    records_root = Path(records_root or ROOT / 'records').resolve()
    if record.name != 'manifest.json' or record.parent.parent != records_root:
        raise ValueError('Expected <records-root>/<collection-id>/manifest.json')
    state = json.loads(record.read_text(encoding='utf-8'))
    folder = validate_delivery(state)
    if folder == ROOT.resolve() or folder.is_relative_to(ROOT.resolve()):
        raise ValueError('Final delivery must be outside project output')
    preview_dir = folder.parent.parent / '_预览'
    roots = [ROOT, preview_dir, records_root]
    targets = checked_paths([*state.get('work_paths', []), *extra, record.parent], roots)
    # A shared draft may still be needed by another unfinished export.
    protected = [folder]
    other_records = {p for root in {records_root, (ROOT / 'records').resolve()} for p in root.glob('*/manifest.json')}
    for other in other_records:
        if other.resolve() != record:
            pending = json.loads(other.read_text(encoding='utf-8'))
            protected.extend(Path(p).resolve() for p in pending.get('work_paths', []))
            protected.append(other.parent.resolve())
            protected.append(Path(pending['collection_folder']).resolve())
    return remove_work(targets, roots, protected)


def remove_work(targets, roots, protected):
    for p in targets:
        path = p.resolve()
        if any(path == keep or path.is_relative_to(keep) or keep.is_relative_to(path) for keep in protected):
            raise ValueError(f'Work path overlaps retained collection data: {p}')
    removed = []
    for p in targets:
        if p.is_file():
            p.unlink()
        elif p.is_dir():
            shutil.rmtree(p)
        else:
            continue
        removed.append(str(p))
    # Remove empty containers only. Unregistered previews never authorize a global sweep.
    for root in roots:
        root = Path(root).resolve()
        parents = {root}
        for p in targets:
            parents.update(a for a in p.parents if a == root or a.is_relative_to(root))
        for parent in sorted(parents, key=lambda p: len(p.parts), reverse=True):
            if parent.is_dir() and not any(parent.iterdir()):
                parent.rmdir()
    return removed


def finish_collection(folder, records_root=None):
    """Find this collection's record for the shared export/retry/batch upload path."""
    folder = Path(folder).resolve()
    require_cloud_success(folder)
    records_root = Path(records_root or ROOT / 'records')
    for record in records_root.glob('*/manifest.json'):
        state = json.loads(record.read_text(encoding='utf-8'))
        if Path(state['collection_folder']).resolve() == folder:
            return finalize(record, records_root=records_root)
    # Already cleaned exports can be re-verified without deleting unrelated work.
    return []


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('paths', nargs='*', help='Additional exact work paths under output or _预览')
    ap.add_argument('--collection', required=True, help='output/records/<id>/manifest.json')
    ap.add_argument('--records-root', type=Path)
    ap.add_argument('--verified', action='store_true', help=argparse.SUPPRESS)
    args = ap.parse_args()
    for path in finalize(args.collection, args.verified, args.paths, args.records_root):
        print(f'Cleaned: {path}')
