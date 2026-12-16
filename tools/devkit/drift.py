"""Dependency drift report: what our copy changed relative to the **original** dependency.

Why: starting from somebody else's finished mod, it is easy to drop or break things
that are not ours while "changing only a little" - and only notice afterwards. Run
this before shipping; every difference must be explainable line by line.

**The rule**: `lost 0` is a hard requirement; each of the `changed N` needs a reason.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import os
from pathlib import Path

from devkit import DevkitError
from sc2_i18n import tr


@dataclass
class Diff:
    lost: list = field(default_factory=list)
    added: list = field(default_factory=list)
    changed: list = field(default_factory=list)

    def clean(self):
        return not self.lost and not self.added and not self.changed


def collect(root):
    """Map every file under `root` to its path, keyed by a `/`-separated relative name."""
    root = Path(root)
    if not root.is_dir():
        raise DevkitError(tr('Not a directory: {p0}', p0=root))
    out = {}
    stack = [root]
    while stack:
        directory = stack.pop()
        try:
            entries = list(os.scandir(directory))
        except OSError as exc:
            raise DevkitError(tr('Cannot read {p0}', p0=directory)) from exc
        for entry in entries:
            path = Path(entry.path)
            try:
                is_dir = path.is_dir()
            except OSError as exc:  # pragma: no cover - defensive, mirrors fs errors
                raise DevkitError(tr('Cannot read {p0}', p0=path)) from exc
            if is_dir:
                stack.append(path)
            else:
                try:
                    relative = path.relative_to(root)
                except ValueError as exc:
                    raise DevkitError(tr('Unexpected path: {p0}', p0=path)) from exc
                out[str(relative).replace('\\', '/')] = path
    return out


def compare(original, ours):
    """Compare two trees file by file (relative path, size, content)."""
    before = collect(original)
    after = collect(ours)
    lost = []
    added = []
    changed = []
    for key in sorted(before):
        path_before = before[key]
        path_after = after.get(key)
        if path_after is None:
            lost.append(key)
            continue
        size_before = path_before.stat().st_size
        size_after = path_after.stat().st_size
        if size_before != size_after or path_before.read_bytes() != path_after.read_bytes():
            changed.append((key, size_before, size_after))
    for key in sorted(after):
        if key not in before:
            added.append(key)
    return Diff(lost=lost, added=added, changed=changed)
