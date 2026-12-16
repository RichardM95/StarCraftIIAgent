"""Dependency closure resolution and conflict detection.

Why this is needed: a map's dependency table is **ordered**, later entries override
earlier ones. Adding a seemingly unrelated mod pulls in a whole dependency chain,
and some mod in it redefines an id our own mod depends on - not a single file
changed, yet the unit model/abilities/menus did.

**Static file comparison cannot see this**: it is not a content difference, it is
list order plus the inheritance chain. This module flattens the whole closure and
lists how many times each id is defined and who wins.
"""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path

from devkit import DevkitError
from devkit import catalog, map as sc2map
from sc2_i18n import tr


@dataclass
class Node:
    """One dependency in the closure."""

    dep: str
    root: Path


def path_of(dep):
    """Extract the path after `file:` from a dependency string."""
    at = dep.find('file:')
    if at < 0:
        return None
    return dep[at + 5:].strip('"').replace('\\', '/')


def _locate(name, search):
    """Find which directory in the search roots this dependency maps to (case-insensitive)."""
    for base in search:
        base = Path(base)
        direct = base / name
        if direct.is_dir():
            return direct
        current = base
        ok = True
        for segment in name.split('/'):
            found = None
            try:
                entries = list(os.scandir(current))
            except OSError:
                entries = []
            for entry in entries:
                if entry.name.lower() == segment.lower():
                    found = Path(entry.path)
                    break
            if found is None:
                ok = False
                break
            current = found
        if ok and current.is_dir():
            return current
    return None


def closure(start, search):
    """Expand the dependency closure, **keeping priority order** (earlier is lower).

    Returns (nodes, missing).
    """
    seen = []
    out = []
    missing = []
    queue = [Path(start)]
    while queue:
        directory = queue.pop()
        hdr = next((directory / name for name in ('DocumentHeader', 'documentheader')
                    if (directory / name).is_file()), None)
        if hdr is None:
            continue
        try:
            deps = sc2map.read_dependencies(hdr.read_bytes())
        except OSError as exc:
            raise DevkitError(tr('Cannot read {p0}', p0=hdr)) from exc
        for dep in deps:
            if dep in seen:
                continue
            seen.append(dep)
            path = path_of(dep)
            root = _locate(path, search) if path is not None else None
            if root is not None:
                out.append(Node(dep=dep, root=root))
                queue.append(root)
            else:
                missing.append(dep)
    return out, missing


def owners(nodes):
    """Which closure nodes define each (table, id), in appearance order (last wins)."""
    out = {}
    for index, node in enumerate(nodes):
        for file in catalog.xml_files(node.root):
            for entry in catalog.entries_in(file):
                out.setdefault((entry.kind, entry.id), []).append(index)
    return out
