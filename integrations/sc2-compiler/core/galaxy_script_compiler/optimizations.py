"""Build 98370 straight-line instruction folding and comparison of branch tails."""
from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from .bytecode import WIDTH

if TYPE_CHECKING:
    from .jump_bounds import Layout

Instruction = tuple[int, object]
Sequence = tuple[Instruction, ...]
RAW_LIMIT = 96


_INDIRECT = frozenset((*range(19, 25), *range(28, 34)))
_NO_PACK = _INDIRECT | {106}
_NO_LOCAL_PACK = _NO_PACK | {37, 42}
_PACK = {
    (0, 112): 114, (3, 3): 127, (3, 15): 133, (3, 67): 115,
    (4, 4): 123, (4, 65): 120, (4, 66): 111, (4, 67): 116,
    (6, 67): 117, (7, 66): 112, (126, 67): 119,
}
_PACK_IMMEDIATE = {3: 126, 10: 130, 13: 131, 67: 118, 106: 107}
_BARRIERS = (-3, -5, -6, -7)
_USER_PATCHES = (64, 65, 120)


def _short(value) -> bool:
    return isinstance(value, int) and -32768 <= value <= 32767


def _function_patch(value) -> bool:
    return isinstance(value, tuple) and len(value) == 2 and value[0] == "function"


def _offset(op: int, base, amount: int):
    """An indirect access has a local, global or reference-relative base."""
    slot, delta = base if isinstance(base, tuple) else (base, 0)
    if isinstance(slot, int):
        delta += slot
        slot = None
    if not isinstance(delta, int):
        return None
    delta += amount
    if op in (19, 20, 21, 28, 29, 30):
        valid = _short(delta)
    elif op in (22, 23, 24, 31, 32, 33):
        valid = 0 <= delta <= 0xffffff
    else:
        valid = 0 <= delta <= 255
    if not valid:
        return None
    if slot is None:
        return delta
    return (slot, delta) if delta else slot


# StarCraftIIAgent: skip pairs that can only use the static packing table.
_DYNAMIC = frozenset((-3, 2, 4, 10, 12, 38, 101, 104, 105, 121, 123))


def _replacement(seq: list[Instruction], i: int) -> tuple[int, Sequence] | None:
    op, a = seq[i]
    nxt, b = seq[i+1]
    if op not in _DYNAMIC:
        packed = _PACK.get((op, nxt))
        return (2, ((packed, (a, b)),)) if packed else None
    after = seq[i+2][0] if i+2 < len(seq) else None
    if op == -3 and nxt == 2 and after in (62, 63):
        return 3, ((after + 4, a),)
    if (op in (2, 4) and nxt == 101) or op in (101, 104, 105):
        from .addressing import fold_index
        return fold_index(seq, i)
    # AA2C61: a kind-4 fixup before 2 prevents packing an arbitrary integer.
    if op == 2 and _function_patch(a):
        return (2, ((nxt + 2, a[1]),)) if nxt in (62, 63) else None
    # 0xAA2D17 and 0xAA368A use different exclusions for a third instruction.
    if op == 2 and isinstance(a, int):
        if nxt in (37, 42):
            delta = a if nxt == 37 else -a
            if -0x800000 <= delta < 0x800000:
                return 2, ((38, delta),) if delta else ()
        elif nxt == 38:
            return 2, ((2, ((a + b + 0x80000000) & 0xffffffff) - 0x80000000),)
        elif nxt == 14 and 0 <= a <= 255:
            return 2, ((132, (a, b)),)
        elif nxt in (69, 112) and -128 <= a < 128:
            return 2, ((110, a),) if nxt == 69 else ((113, (a, b)),)
        elif _short(a):
            if nxt == 2 and _short(b) and after not in _NO_PACK:
                return 2, ((121, (a, b)),)
            if nxt == 4 and after != 101:
                return 2, ((125, (a, b)),)
            if nxt in _PACK_IMMEDIATE:
                return 2, ((_PACK_IMMEDIATE[nxt], a if nxt == 106 else (a, b)),)
    if op == 4:
        if nxt == 4 and after == 101:  # AA37BE leaves the index available for 104.
            return None
        if nxt == 2 and _short(b) and after not in _NO_LOCAL_PACK:
            return 2, ((124, (a, b)),)
        if nxt == 38 and _short(b) and after == 10 and a == seq[i+2][1]:
            return 3, ((134, (a, b)),)
    if op == 121:
        if nxt == 2 and _short(b):
            return 2, ((122, (*a, b)),)
        if nxt == 28 and isinstance(b, int):
            # AA32E2 stores the second immediate plus the original offset
            # in the low 16 bits. Keep the ordinary packed-store payload order.
            slot = ((a[1] + b + 32768) & 0xffff) - 32768
            return 2, ((130, (a[0], slot)),)
        if nxt == 37:
            return 2, ((2, a[0] + a[1]),)
    if op == 123 and nxt == 37 and after == 10 and a[0] == seq[i+2][1]:
        return 3, ((135, a),)
    if op in (10, 12) and nxt == op - 6 and a == b:
        return 2, ((128 if op == 10 else 129, a),)
    if op == 38:
        if nxt == 37:
            return 2, ((37, None), (38, a))
        if nxt == 38 and -0x800000 <= a+b < 0x800000:
            return 2, ((38, a+b),) if a+b else ()
    if op in (2, 38) and isinstance(a, int) and (nxt in _INDIRECT or (op == 38 and 19 <= nxt <= 36)):
        slot = _offset(nxt, b, a)
        if slot is not None:
            direct = nxt - (15 if nxt <= 24 else 18)
            return 2, ((direct if op == 2 else nxt, slot),)
    packed = _PACK.get((op, nxt))
    if packed:
        return 2, ((packed, (a, b)),)
    return None


def optimize(raw: Sequence) -> Sequence | None:
    """0xAA2690 scans forward, restarting before a rewrite. Never reorder arguments."""
    seq = list(raw)
    for op, operand in seq:
        if op not in WIDTH and op not in _BARRIERS:
            return None
        if op in (2, 38) and not isinstance(operand, int) and not (op == 2 and _function_patch(operand)):
            return None
        if op in (4, 6, 10, 12) and operand in (None, "*"):
            return None
    i = 0
    while i + 1 < len(seq):
        replacement = _replacement(seq, i)
        if replacement is None:
            i += 1
        else:
            n, rows = replacement
            seq[i:i+n] = rows
            i = max(0, i - 5)
    return tuple(seq)


def layout(raw: Sequence) -> Layout:
    from .jump_bounds import EMPTY, Layout
    raw = tuple(raw)
    seq = optimize(raw)
    if seq is None:
        return Layout(reason="unresolved_instruction_fold", raw=raw)
    if not seq:
        return EMPTY
    size = sum(WIDTH[op] for op, _ in seq if op >= 0)
    last, operand = seq[-1]
    local = operand if last in (10, 12) else operand[0] if last in (134, 135) else ""
    first = raw[0][1] if raw[0][0] in (4, 6) else ""
    result = Layout(size, last_opcode=last, first_opcode=raw[0][0],
                    load_local="slot:0" if first == 0 else first,
                    store_local="slot:0" if local == 0 else local, raw=raw, tail=seq[-32:])
    if any(op in (99, 100, -7) for op, _ in seq):
        from .jump_bounds import value_jumps
        return value_jumps(result, seq)
    return result


def combine(left: Layout, right: Layout) -> Layout | None:
    """Re-optimize only the next statement and the preceding store, never the full function."""
    if not right.raw or left.encoded_bytes is None or right.encoded_bytes is None:
        return None
    if left.end_targets or left.join or right.join:
        return None
    # A leading immediate may be an address. 2 + 19/21 produces 4/6, at
    # which point AA26F4 rewinds to the previous store before any consumer.
    if left.last_opcode not in (10, 12, 134, 135) or right.raw[0][0] not in (2, 4, 6):
        return None
    if left.store_local in ("", "*"):
        return None
    store = left.tail[-1] if left.tail else (left.last_opcode, left.store_local)
    boundary = layout((store, *right.raw))
    if boundary.encoded_bytes is None or len(boundary.sites) != len(right.sites):
        return None
    suffix = (left.tail or ())[:-1] + boundary.tail
    raw = left.raw + right.raw if left.raw and len(left.raw) + len(right.raw) <= RAW_LIMIT else None
    return replace(left, encoded_bytes=left.encoded_bytes - WIDTH[left.last_opcode] + boundary.encoded_bytes,
                   last_opcode=boundary.last_opcode, store_local=boundary.store_local, raw=raw,
                   tail=suffix[-32:], sites=left.sites + boundary.sites,
                   end_targets=tuple(len(left.sites) + i for i in boundary.end_targets),
                   checked=left.checked + boundary.checked, overflow=left.overflow or boundary.overflow)


def shared_tail(then: Layout, otherwise: Layout) -> int | None:
    """AA27FB and AA2815 reject a non-instruction or a preceding patch record."""
    for arm in (then, otherwise):
        op = arm.last_opcode
        if op is not None and (op in _USER_PATCHES or op in _BARRIERS or 71 <= op <= 100):
            return 0
    if then.last_opcode != otherwise.last_opcode and None not in (then.last_opcode, otherwise.last_opcode):
        return 0
    if not then.tail or not otherwise.tail:
        return None
    total = 0
    for i in range(1, min(len(then.tail), len(otherwise.tail))+1):
        a, b = then.tail[-i], otherwise.tail[-i]
        op, payload = a
        if op != b[0] or op in _USER_PATCHES or op in _BARRIERS or 71 <= op <= 100:
            return total
        if op == 2 and (_function_patch(payload) or _function_patch(b[1])):
            return total
        if any(len(seq) > i and seq[-i-1][0] in _BARRIERS for seq in (then.tail, otherwise.tail)):
            return total
        if WIDTH[op] > 1 and (payload is None or b[1] is None):
            return None
        # The extra index-slot metadata drives packing, but 101 stores only the limit.
        x = payload[0] if op == 101 and isinstance(payload, tuple) else payload
        y = b[1][0] if op == 101 and isinstance(b[1], tuple) else b[1]
        if x != y:
            return total
        total += WIDTH[op]
    return total if total in (then.encoded_bytes, otherwise.encoded_bytes) else None
