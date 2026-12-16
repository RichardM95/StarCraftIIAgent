"""Scan a directory tree for GameData catalog rows.

Deliberately **content based, not file-name based**: third-party mods ship
`CUnit` rows in files such as `commanders/commanderzeratul_zealot.xml` while
the root element is still `<Catalog>`. So every `*.xml` is parsed and its root
element inspected.
"""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
from xml.parsers import expat

from devkit import DevkitError, path_sort_key
from sc2_i18n import tr


@dataclass
class Entry:
    """One catalog row: its type, its id and the file it lives in."""

    kind: str
    id: str
    file: Path


class _Stop(Exception):
    """Internal: abort the expat parse once the answer is already known."""


def xml_files(root):
    """Recursively collect every .xml file (symlinks are not followed), sorted."""
    out = []
    stack = [Path(root)]
    while stack:
        directory = stack.pop()
        try:
            entries = list(os.scandir(directory))
        except OSError:
            continue
        for entry in entries:
            try:
                if entry.is_symlink():
                    continue
                if entry.is_dir(follow_symlinks=False):
                    stack.append(Path(entry.path))
                elif Path(entry.name).suffix.lower() == '.xml':
                    out.append(Path(entry.path))
            except OSError:
                continue
    out.sort(key=path_sort_key)
    return out


def entries_in(file):
    """Top-level catalog rows of one GameData XML. Non-`<Catalog>` roots yield []."""
    file = Path(file)
    try:
        data = file.read_bytes()
    except OSError as exc:
        raise DevkitError(tr('Cannot read {p0}', p0=file)) from exc

    out = []
    parser = expat.ParserCreate()  # no namespace separator: element names stay raw
    state = {'depth': 0}

    def start(name, attrs):
        depth = state['depth']
        state['depth'] = depth + 1
        if depth == 0:
            # A root other than Catalog is not GameData (Triggers starts with TriggerData).
            if name != 'Catalog':
                raise _Stop
        elif depth == 1:
            ident = attrs.get('id')
            if ident is not None:
                out.append(Entry(kind=name, id=ident, file=file))

    def end(name):
        if state['depth'] == 0:
            raise _Stop
        state['depth'] -= 1

    parser.StartElementHandler = start
    parser.EndElementHandler = end
    try:
        parser.Parse(data, True)
    except _Stop:
        pass
    except expat.ExpatError as exc:
        raise DevkitError(tr('Failed to parse {p0}', p0=file)) from exc
    return out


def scan(root):
    """Scan a whole tree and return every catalog row it contains."""
    everything = []
    for file in xml_files(root):
        everything.extend(entries_in(file))
    return everything
