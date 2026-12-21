"""Build 98370 ordered-record optimizer (comparison path only).

Keep physical adjacency and K7 ownership through rewrites. Values in fused
instructions are in field order, except that a packed array bound retains its
logical value (1..256) until encoding and jump displacements are separate.
"""

from __future__ import annotations

from .bytecode import RETURN_OPS, WIDTH
from .optimizations import _replacement
from .record_stream import RecordStream


# AA41D9, AA40F0, AA420E. Numeric opcodes are the original dispatch keys.
_BRANCH = {5: (93, 92), 54: (82, 83), 55: (77, 76), 60: (85, 84), 61: (80, 81)}
_STORE = {10: 94, 134: 95, 135: 96}
_COMPARE = (86, 87, 90, 91, 88, 89)
_TERMINATORS = RETURN_OPS | {71, 94, 95, 96}
_SIMPLE = frozenset((0, 1, 2, 3, 4, 6, 7, 10, 12, 38, 101, 104, 105, 121, 123, 126))
# AA2D43 et al. Retain the left instruction for these fusions.
_LEFT = frozenset((2, 102, 103, 104, 105, 121, 122, 123, 124, 125, 126, 127, 128,
                   129, 134, 135, *range(136, 144)))


def _prepare(s: RecordStream) -> None:
    """Do not compare provisional byte widths when an input operand is unknown."""
    for i in s.ids():
        if s.kind[i]:
            continue
        op = s.op[i]
        if 71 <= op <= 100:
            if s.kind[s.prev[i]] != 7:
                s.gap("missing_jump_patch", s.source[i])
                return
        elif s.kind[s.prev[i]] == 7:
            s.gap("invalid_jump_patch", s.source[i])
            return
        prefix = 3 if 71 <= op <= 100 else 1
        if WIDTH[op] > prefix and s.arg[i] is None:
            s.gap("missing_instruction_operand", s.source[i])
            return
        # The optimizer reads a signed DWORD for immediates and performs
        # an arithmetic shift on the 24-bit field of op 38.
        if op in (2, 38):
            sign_bit = 1 << (8 * (WIDTH[op] - 1) - 1)
            s.arg[i] = (s.arg[i] + sign_bit) % (2 * sign_bit) - sign_bit


def _same_instruction(s: RecordStream, a: int, b: int) -> bool:
    """AA27ED compares effective bytes. K3/K4/K7 before either side block this."""
    if s.kind[a] or s.kind[b] or s.op[a] != s.op[b]:
        return False
    if s.kind[s.prev[a]] not in (0, 2) or s.kind[s.prev[b]] not in (0, 2):
        return False
    op = s.op[a]
    if WIDTH[op] == 1:
        return True
    x, y = s.arg[a], s.arg[b]
    if x is None or y is None:
        s.gap("shared_tail_operand", s.source[a])
        return False
    if isinstance(x, int) and isinstance(y, int):
        return (x - y) % (1 << (8 * (WIDTH[op] - 1))) == 0
    return x == y


def _patch(s: RecordStream, p: int):
    j = s.next[p]
    target = s.target[p]
    before = after = target
    while s.kind[before] == 2:
        before = s.prev[before]
    while s.kind[after] == 2:
        after = s.next[after]
    op = s.op[j]
    successor = s.next[j]
    if op == 71:
        left = s.prev[p]
        if _same_instruction(s, left, before):
            shared = s.label()
            s.bind(shared, before=before)
            s.redirect(p, shared)
            s.remove(left)
            return p, "share"
        if (s.kind[after] == 0 and s.op[after] in RETURN_OPS
                and s.kind[successor] == 2 and not s.flag[successor]):
            s.op[j], s.arg[j] = s.op[after], s.arg[after]
            s.remove(p)
            return j, "copy_return"

    # AA2A2E advances only one hop. Preserve intermediate label releases.
    if s.kind[after] == 7:
        other = s.op[s.next[after]]
        if (other == 71 or op in (99, 100) and op == other) and s.target[after] != target:
            s.redirect(p, s.target[after])
            return p, "thread"

    if 72 <= op <= 93 and s.kind[successor] == 7:
        hop = s.next[successor]
        if s.op[hop] == 71 and s.next[hop] == target:
            # Move Q's reference to P. Keep the new target alive while Q is removed.
            if target != s.target[successor]:
                s.redirect(p, s.target[successor])
            s.op[j] ^= 1
            s.remove(successor)
            s.remove(hop)
            return p, "invert"
    return None


def _unreachable(s: RecordStream, p: int):
    """AA3546 stops at ordinary labels, not flagged loop heads."""
    q = s.next[p]
    deleted = False
    while True:
        k = s.kind[q]
        if k == 2 and s.flag[q]:
            q = s.next[q]
        elif k == 0 or 3 <= k <= 7:
            following = s.next[q]
            # A K7 release can remove an earlier, flagged K2, not its paired K0.
            s.remove(q)
            deleted = True
            q = following
        else:
            return (p, "unreachable") if deleted else None


def _fuse_branch(s: RecordStream, p: int, patch: int):
    j = s.next[patch]
    head, jump = s.op[p], s.op[j]
    arg = s.arg[p]
    if jump == 71 and head in _STORE:
        new = _STORE[head]
    elif jump in (72, 73) and head in _BRANCH:
        new = _BRANCH[head][jump - 72]
    elif 80 <= jump <= 85 and head == 124:
        new = _COMPARE[jump - 80]
    else:
        return None
    s.op[j], s.arg[j] = new, arg
    s.remove(p)
    return patch, "branch"


def _constant_branch(s: RecordStream, p: int, comparison: int):
    op, cmp = s.op[p], s.op[comparison]
    if cmp not in ((55, 58) if op == 3 else (55, 56, 58, 59)):
        return None
    q = s.next[comparison]
    meta = q if s.kind[q] == 6 else 0
    patch = s.next[q] if meta else q
    j = s.next[patch]
    if s.kind[patch] != 7 or s.op[j] not in (72, 73):
        return None
    opposite = (cmp in (55, 56)) != (s.op[j] == 73)
    s.op[j] = (78 if op == 3 else 74) + opposite
    s.arg[j] = s.arg[p] if op == 3 else None
    s.remove(p)
    s.remove(comparison)
    if meta:
        s.move_before(meta, s.next[j])
    return (j if meta else patch), "constant_branch"


def _iterator(s: RecordStream, p: int):
    """AA455C and AA4683 inspect an exact physical window and native ordinal."""
    ids = [p]
    for op in (4, 117, 128):
        q = s.next[ids[-1]]
        if s.kind[q] or s.op[q] != op:
            return None
        ids.append(q)
    x = s.arg[ids[1]]
    native, y = s.arg[ids[2]]
    z = s.arg[ids[3]]
    q = s.next[ids[-1]]
    if native == 1871 and x == z and not s.kind[q] and s.op[q] == 2 and s.arg[q] == 0:
        ids.append(q)
        q = s.next[q]
        old, new, arg = 80, 97, (x, y)
    elif native == 2669 and all(-128 <= slot <= 127 for slot in (x, y, z)):
        old, new, arg = 72, 98, (z, y, x)
    else:
        return None
    j = s.next[q]
    if s.kind[q] != 7 or s.op[j] != old:
        return None
    s.op[j], s.arg[j] = new, arg
    for i in ids:
        s.remove(i)
    return q, "iterator"


def _straight(s: RecordStream, p: int, q: int):
    """Share the existing single arithmetic fold, not its segment scheduler."""
    op, nxt = s.op[p], s.op[q]
    predecessor = s.prev[p]
    if op == 2:
        user = s.kind[predecessor] == 4
        if nxt in (62, 63):
            s.op[q] = nxt + (2 if user else 4)
            s.arg[q] = s.arg[p] & 0xffff
            if s.kind[predecessor] == 3:
                s.remove(predecessor)
            s.remove(p)
            return q, "call"
        if user:
            return None
    if nxt == 65:
        return None  # K4 must precede a user call.
    third = s.next[q]
    window = [(op, s.arg[p]), (nxt, s.arg[q])]
    if s.kind[third] == 0:
        window.append((s.op[third], s.arg[third]))
    # 104 accepts even an explicit stride of one (AA3A5F).
    if (op == 104 and nxt == 2 and s.arg[p][2] == 1 and s.arg[q] == 1
            and not s.kind[third] and s.op[third] == 44):
        s.remove(q)
        s.remove(third)
        return p, "index_unit_stride"
    replacement = _replacement(window, 0)
    if replacement is None:
        return None
    count, output = replacement
    if not output:
        s.remove(q)
        s.remove(p)
        return third, "cancel"
    if len(output) == 2:
        (s.op[p], s.arg[p]), (s.op[q], s.arg[q]) = output
        return p, "exchange"
    new, arg = output[0]
    # The straight-line helper represents paired operands in input order.
    # The ordered model uses the actual field order for comparison and fixups.
    if new in (111, 112, 115, 116, 117, 118, 130, 131, 132, 133):
        arg = (arg[1], arg[0])
    elif new == 114:
        arg = s.arg[q]
    elif new == 113:
        arg = (*s.arg[q], s.arg[p])
    elif new == 119:
        arg = (s.arg[q], *s.arg[p])
    elif 136 <= new <= 143:
        arg = (*s.arg[p], s.arg[q])
    keep = p if new in _LEFT or op == 121 or nxt == 101 else q
    s.op[keep], s.arg[keep] = new, arg
    if count == 3:
        s.remove(third)
    s.remove(q if keep == p else p)
    return keep, "fold"


def _rewrite(s: RecordStream, p: int):
    k = s.kind[p]
    if k == 2 and s.refs[p] == 0:
        q = s.next[p]
        s.remove(p)
        return q, "dead_label"
    if k == 7:
        return _patch(s, p)
    if k != 0:
        return None
    op = s.op[p]
    if op in _TERMINATORS:
        return _unreachable(s, p)
    if op == 108:
        return _iterator(s, p)
    q = s.next[p]
    if s.kind[q] == 7:
        return _fuse_branch(s, p, q)
    if op == 4 and s.kind[q] == 4:
        j = s.next[q]
        if not s.kind[j] and s.op[j] == 65:
            s.op[j], s.arg[j] = 120, (s.arg[j], s.arg[p])
            s.remove(p)
            return q, "user_load"
    if not s.kind[q] and op in _SIMPLE:
        if op in (0, 1, 3) and s.op[q] in (55, 56, 58, 59):
            return _constant_branch(s, p, q)
        return _straight(s, p, q)
    return None


def optimize(stream: RecordStream, *, trace: list[dict] | None = None, check_raw=None) -> int:
    """Mutate an unoptimized stream and return successful rewrite count."""
    s = stream
    if s.gaps:
        return 0
    s.validate()
    if check_raw is not None:
        check_raw(s)
        if s.gaps:
            return 0
    _prepare(s)
    if s.gaps:
        return 0
    visits = 0
    cursor = 0
    changes = 0
    # Comparison-only safety bound. A gap never becomes a layout estimate.
    limit = 16 * len(s.kind) + 1024
    while True:
        p = s.next[cursor]
        if not p:
            visits += 1
            if visits == 2:
                break
            cursor = p
            continue
        if trace is not None:
            old_op, old_target = s.op[p], s.target[p]
            refs_before = s.refs[old_target]
            prev, nxt = s.prev[p], s.next[p]
        result = _rewrite(s, p)
        if result is None:
            cursor = p
            continue
        cursor, rule = result
        changes += 1
        if trace is not None:
            new_target = s.target[cursor]
            trace.append(dict(rule=rule, pass_number=visits + 1, record=p, opcode=old_op,
                              previous=prev, successor=nxt, cursor=cursor, old_target=old_target,
                              old_refs_before=refs_before, old_refs_after=s.refs[old_target],
                              target=new_target, refs=s.refs[new_target], source=s.source[p]))
        if changes > limit:
            s.gap("optimizer_rewrite_budget", s.source[cursor])
            break
        # AA26F4 first backs up one physical record, then up to five K0s.
        cursor = s.prev[cursor]
        for _ in range(5):
            if not cursor:
                break
            cursor = s.prev[cursor]
            while cursor and s.kind[cursor]:
                cursor = s.prev[cursor]
    s.validate()
    return changes
