"""Rename a catalog id (and every reference to it) so two data sets **coexist**.

Why: a map's dependency table is ordered, later entries override earlier ones. When
somebody else's mod uses the **same id** as ours (measured: `CActorUnit ZeratulZealot`
defined by both our kit and StarCoop), reordering just decides who gets sacrificed -
one side's model works, the other side's menu/abilities are gone.

**The right move is renaming our id**, so each side keeps its own and neither wins.
"""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path

from devkit import path_sort_key, write_utf8


@dataclass
class Pair:
    """One rename pair."""

    from_id: str
    to_id: str


def replace_id(text, from_id, to_id):
    """Replace `from_id` on **identifier boundaries**: not a `[A-Za-z0-9_]` neighbour.

    That single rule covers three real spellings without touching other ids:

      id="X"                           quotes around it   -> replaced
      AbilCmd="X,Execute"              quote then comma   -> replaced (miss it, the
                                                             command card button vanishes)
      Terms="Abil.X.TargetOn"          periods around it  -> replaced (miss it, the
                                                             actor event never fires)
      DefaultButtonFace="ResearchX"    a letter before it -> kept (that is another id)

    An earlier "replace the whole quoted value" rule missed the first two.

    An empty `from_id` matches nothing (the Rust original would spin forever on it).
    """
    out = []
    count = 0
    at = 0
    length = len(text)
    size = len(from_id)
    while at < length:
        if from_id and at + size <= length and text[at:at + size] == from_id:
            previous_ok = at == 0 or not _ident_char(text[at - 1])
            next_ok = at + size >= length or not _ident_char(text[at + size])
            if previous_ok and next_ok:
                out.append(to_id)
                at += size
                count += 1
                continue
        out.append(text[at])
        at += 1
    return ''.join(out), count


def _ident_char(ch):
    return (ch.isascii() and ch.isalnum()) or ch == '_'


def walk(root):
    """Every regular file under `root` (symlinks skipped), sorted."""
    out = []
    stack = [Path(root)]
    while stack:
        directory = stack.pop()
        try:
            entries = list(os.scandir(directory))
        except OSError:
            continue
        for entry in entries:
            path = Path(entry.path)
            try:
                if entry.is_symlink():
                    continue
                if entry.is_dir(follow_symlinks=False):
                    stack.append(path)
                else:
                    out.append(path)
            except OSError:
                continue
    out.sort(key=path_sort_key)
    return out


def rename(roots, pairs):
    """Replace `from` with `to` across the given trees; returns (files, occurrences).

    Two kinds of files are handled differently:
    - XML / Galaxy / Triggers / Objects: identifier-boundary replacement covers
      `id="from"` as well as references such as `Link="from"` and does not damage
      `"fromBlink"` (the boundary rule is what keeps prefixes safe).
    - Localized .txt: the key is `Kind/Field/from=`; the same rule covers it and
      leaves `fromBlink=` alone.
    """
    files = 0
    hits = 0
    for root in roots:
        for path in walk(root):
            try:
                raw = path.read_bytes()
            except OSError:
                continue
            try:
                text = raw.decode('utf-8')
            except UnicodeDecodeError:
                continue
            out = text
            count = 0
            for pair in pairs:
                out, found = replace_id(out, pair.from_id, pair.to_id)
                count += found
            if count > 0 and out != text:
                write_utf8(path, out)
                files += 1
                hits += count
    return files, hits
