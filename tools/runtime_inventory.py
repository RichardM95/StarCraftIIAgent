"""Read-only accounting for historical and managed SC2 workspace trees."""
from __future__ import annotations

import json
import os
from pathlib import Path
import stat

from sc2_paths import load_project_config, project_data_dir


def linked(info):
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, 'st_file_attributes', 0) & 0x400)


def guard(path):
    path = Path(os.path.abspath(path))
    for part in (path, *path.parents):
        try:
            info = part.lstat()
        except FileNotFoundError:
            continue
        if linked(info):
            raise ValueError(f'Linked path: {part}')
    return path


def classify(path):
    names = {x.casefold() for x in path.parts}
    if names & {'changes', 'backups', 'backup', '_codex_backups', '.git', 'publish',
                'docs', 'recovery', '.workspace-recovery', 'art', 'reports', 'reference'}:
        return 'protected'
    if path.name in ('galaxy-builds', 'galaxy-runtime', 'reference-checks', 'planning') or \
            path.name.startswith('integration-tests-'):
        return 'rebuildable-review'
    return 'unknown-review'


def measure(path):
    """Logical bytes. Exclude links and report incomplete traversal explicitly."""
    stack = [path]
    size = files = skipped = links = 0
    while stack:
        node = stack.pop()
        try:
            with os.scandir(node) as entries:
                for entry in entries:
                    try:
                        info = entry.stat(follow_symlinks=False)
                        if linked(info):
                            links += 1
                        elif stat.S_ISDIR(info.st_mode):
                            stack.append(entry.path)
                        elif stat.S_ISREG(info.st_mode):
                            size += info.st_size
                            files += 1
                    except OSError:
                        skipped += 1
        except OSError:
            skipped += 1
    return dict(bytes=size, files=files, skipped=skipped, skipped_links=links)


def inventory(workspace, managed):
    """Never infer ownership from directory names or from a project registry."""
    data = project_data_dir(workspace, load_project_config(workspace))
    sibling = workspace.with_name(workspace.name + '-data') / 'projects'
    roots = [workspace / name for name in ('.runtime', 'artifacts', 'editor-tests')]
    if data:
        roots.append(data / 'runtime')
    roots.append(sibling)
    rows, errors = [], []
    parents = {parent for path in managed for parent in path.parents}

    def visit(folder, root, source=None):
        try:
            guard(folder)
            if not folder.is_dir():
                return
            for path in folder.iterdir():
                info = path.lstat()
                if linked(info):
                    errors.append(str(path))
                    continue
                relative = path.relative_to(root)
                if path in managed:
                    kind = 'managed'
                elif root == sibling and len(relative.parts) == 1 and path.is_dir():
                    registry = path / 'runtime/integrations/sc2/projects.json'
                    origin = None
                    try:
                        if guard(registry).is_file():
                            origin = json.loads(registry.read_text('utf8')).get(path.name, {}).get('source')
                    except (ValueError, OSError, AttributeError):
                        errors.append(str(registry))
                    visit(path, root, origin)
                    continue
                elif path in parents or (path.name in ('integrations', 'sc2') and path.is_dir()
                                         and len(relative.parts) <= 5):
                    visit(path, root, source)
                    continue
                elif (root == sibling and len(relative.parts) == 2 and path.name == 'runtime') or (
                        root == workspace / '.runtime' and relative.parts[0] == 'projects' and len(relative.parts) <= 3):
                    visit(path, root, source)
                    continue
                else:
                    kind = classify(relative.parent if relative.parent.name in ('galaxy-runtime','galaxy-builds') else relative)
                counts = measure(path) if stat.S_ISDIR(info.st_mode) else dict(bytes=info.st_size, files=1, skipped=0)
                if counts['skipped']:
                    errors.append(str(path))
                rows.append(dict(root=str(root), path=str(path), source=source, category=kind, **counts))
        except (OSError, ValueError) as exc:
            errors.append(str(exc))

    for root in roots:
        visit(root, root)
    def total(key, value):
        return sum(r['bytes'] for r in rows if r[key] == value)
    return dict(logical_bytes=sum(r['bytes'] for r in rows),
                by_root={str(root): total('root', str(root)) for root in roots},
                by_category={k: total('category', k) for k in sorted({r['category'] for r in rows})},
                incomplete=errors, skipped_links=sum(r.get('skipped_links', 0) for r in rows),
                historical_auto_delete_bytes=0,
                rows=sorted(rows, key=lambda r: -r['bytes']))
