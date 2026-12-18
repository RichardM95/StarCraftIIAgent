"""Historical trees are review-only. Only reproducible bytecode can be removed."""
import hashlib
import json
import os
from pathlib import Path
import re
import time

from runtime_inventory import guard, linked, measure


def fingerprint(root, path):
    path = guard(path)
    relative = path.relative_to(root)
    if relative.parts[0] not in ('tools', 'skills') or path.parent.name != '__pycache__':
        raise ValueError('outside cache scope')
    match = re.fullmatch(r'(.+)\.cpython-\d+(?:\.opt-[12])?\.pyc', path.name)
    if not match or any(p.startswith('.') for p in relative.parts):
        raise ValueError('unknown bytecode')
    source = guard(path.parent.parent / (match[1] + '.py'))
    stat = path.lstat()
    if not source.is_file() or stat.st_nlink != 1 or not path.is_file():
        raise ValueError('source unavailable or shared file')
    if time.time() - stat.st_mtime < 86400:
        raise ValueError('recent')
    return dict(path=relative.as_posix(), bytes=stat.st_size, modified=stat.st_mtime_ns,
                sha256=hashlib.sha256(path.read_bytes()).hexdigest())


def duplicate_components(root):
    """Compare complete historical trees. Equal bytes alone never authorize removal."""
    groups = {}
    skipped = []

    def error(exc):
        skipped.append(str(exc))

    def walk(folder):
        for base, dirs, files in os.walk(folder, onerror=error):
            for name in list(dirs):
                path = Path(base, name)
                if linked(path.lstat()):
                    dirs.remove(name)
                    skipped.append(str(path))
            yield Path(base), dirs, files

    for name in ('artifacts', 'editor-tests', 'temp'):
        folder = guard(root / name)
        if not folder.is_dir():
            continue
        for base, dirs, _ in walk(folder):
            for leaf in list(dirs):
                path = base / leaf
                if path.suffix.lower() not in ('.sc2map', '.sc2mod'):
                    continue
                dirs.remove(leaf)
                before = len(skipped)
                entries = []
                for parent, children, files in walk(path):
                    for child in children:
                        entries.append(((parent / child).relative_to(path).as_posix(), -1))
                    for filename in files:
                        file = guard(parent / filename)
                        entries.append((file.relative_to(path).as_posix(), file.stat().st_size))
                if entries and before == len(skipped):
                    groups.setdefault(tuple(sorted(entries)), []).append(path)
    matches = []
    for layout, paths in groups.items():
        if len(paths) < 2:
            continue
        seen = {}
        for path in paths:
            hashes = []
            for name, size in layout:
                if size >= 0:
                    digest = hashlib.sha256()
                    with guard(path / name).open('rb') as stream:
                        for block in iter(lambda: stream.read(1048576), b''):
                            digest.update(block)
                    hashes.append(digest.digest())
            prior = seen.setdefault(tuple(hashes), path)
            if prior != path:
                matches.append(dict(path=str(path), identical_to=str(prior), reason='review_references'))
    return dict(trees=sum(map(len, groups.values())), matches=matches, skipped=skipped)


def audit(root, store, compare=False):
    root = guard(root)
    history = []
    for name in ('artifacts', 'editor-tests', 'temp'):
        path = guard(root / name)
        if path.is_dir():
            history.append(dict(path=name, reason='historical_review', **measure(path)))
    rows = []
    skipped = 0
    for name in ('tools', 'skills'):
        for folder, dirs, files in os.walk(guard(root / name)):
            dirs[:] = [n for n in dirs if not n.startswith('.') and
                       not linked((Path(folder) / n).lstat())]
            if Path(folder).name == '__pycache__':
                for filename in files:
                    try:
                        rows.append(fingerprint(root, Path(folder) / filename))
                    except (OSError, ValueError):
                        skipped += 1
    managed = store.review()
    return dict(history=history, comparison=duplicate_components(root) if compare else None,
                candidates=rows, skipped=skipped,
                eligible_bytes=sum(r['bytes'] for r in rows),
                managed_eligible_bytes=managed['eligible_bytes'])


def cleanup(root, manifest, apply):
    root = guard(root)
    rows = json.loads(manifest.read_text(encoding='utf-8-sig'))['candidates']
    accepted, skipped = [], []
    for row in rows:
        path = root / row['path']
        try:
            if fingerprint(root, path) != row or row['path'] in accepted:
                raise ValueError('changed or duplicate')
            if apply:
                path.unlink()
            accepted.append(row['path'])
        except (OSError, ValueError) as error:
            skipped.append(dict(path=str(path), reason=str(error)))
    return dict(applied=apply, accepted=accepted, skipped=skipped)
