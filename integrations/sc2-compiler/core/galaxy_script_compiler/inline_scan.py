"""Build 98370 candidate scan (A9ED05) and template copying (A9C8B8).

Input is the original, unoptimized instruction stream. Non-instruction
records use minus their kind, loads use signed byte offsets. A function
marker and sentinel delimit the stream and are not part of the body.
"""
from __future__ import annotations

from collections.abc import Iterator, Sequence

Records = Sequence[tuple[int, object]]


def _slot_zero_pair(records: Records, i: int) -> bool:
    # Only an exact store followed by a matching reload of local slot zero
    # may be skipped. Metadata interrupts the three-record match.
    if records[i] != (2, 0) or i + 2 >= len(records):
        return False
    store, offset = records[i+1]
    return store in (28, 29, 30) and offset == 0 and records[i+2] == (store - 24, 0)


def copy_indices(records: Records) -> Iterator[int]:
    """Indices of a qualified template, excluding stores/reloads and return."""
    i = 0
    while i < len(records):
        op = records[i][0]
        if op in (68, 69):
            return
        if _slot_zero_pair(records, i):
            i += 3
        else:
            yield i
            i += 1


def scan_parameters(records: Records, parameter_count: int) -> tuple[int, ...] | None:
    """Return the copied parameter order, or None when substitution is unsafe.

    The caller checks local frame size and call context. A9ED25 continues
    scanning after a return. A9C8C8 stops substitution at the first return.
    """
    if not 0 <= parameter_count <= 32:
        return None
    reads = []
    seen = 0
    copying = True
    i = 0
    while i < len(records):
        op, value = records[i]
        if op in (-7, 19, 20, 21, 28, 29, 30, 106):
            return None
        if op in (68, 69):
            copying = False
        elif op in (4, 5, 6):
            if not isinstance(value, int) or value > -12 or value % 4:
                return None
            index = (-12 - value) // 4
            if index >= parameter_count or seen & (1 << index):
                return None
            seen |= 1 << index
            if copying:
                reads.append(index)
        elif _slot_zero_pair(records, i):
            i += 3
            continue
        i += 1
    return tuple(reads)
