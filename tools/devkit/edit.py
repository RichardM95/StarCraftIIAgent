"""Exact text splicing: touch only the requested ranges, keep everything else byte-identical.

No DOM round trip: writing back through a DOM reorders indentation and attributes,
and this project cares about Editor round-trip safety. Same approach as the
repository's `repair_duplicate_trigger_ids.py`.
"""
from __future__ import annotations

from devkit import DevkitError
from sc2_i18n import tr


def splice(text, edits):
    """Replace `(start, end, new)` ranges in `text` and return the new text.

    Ranges must be ascending and **non-overlapping** (each start >= the previous
    end); out-of-range, mid-character or descending/overlapping ranges raise
    instead of silently shifting. An empty `edits` returns the text unchanged.

    Offsets are character offsets here; the Rust original used byte offsets, so
    every index inside the string is a valid boundary by construction and only
    the bounds and ordering rules apply.
    """
    if not edits:
        return text
    length = len(text)
    prev_end = 0
    for number, (start, end, _new) in enumerate(edits, 1):
        if start < 0 or start > end or end > length:
            raise DevkitError(tr('Range {p0} is out of bounds: {p1}..{p2}, the text has {p3} '
                                 'characters', p0=number, p1=start, p2=end, p3=length))
        if number > 1 and start < prev_end:
            raise DevkitError(tr('Range {p0} overlaps or precedes the previous range: '
                                 'start {p1} < previous end {p2}',
                                 p0=number, p1=start, p2=prev_end))
        prev_end = end

    out = []
    at = 0
    for start, end, new in edits:
        out.append(text[at:start])
        out.append(new)
        at = end
    out.append(text[at:])
    return ''.join(out)
