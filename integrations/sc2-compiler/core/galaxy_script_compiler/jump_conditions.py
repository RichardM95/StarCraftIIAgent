"""Build 98370 condition-slot emission for branch layout."""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from .bytecode import WIDTH
from .lexer import TOK_GLOBAL_VAR, TOK_LOCAL_VAR

if TYPE_CHECKING:
    from .compiler import ExprNode
    from .jump_bounds import JumpSite, Overflow


# A short circuit can target a later test or either truth exit.
_TRUE, _FALSE = -1, -2


@dataclass(frozen=True, slots=True)
class TestLayout:
    """Prefix before the test, and its opcode when branching on false."""
    prefix: int
    opcode: int
    # Keep a flat list of the tests before the final one. Each row gives
    # the prefix length, branch opcode, and target index or truth exit.
    first: TestLayout | None = None
    load_local: str = ""
    reload_pair: int | None = None
    first_opcode: int | None = None
    prior: tuple[tuple[int, int, int], ...] = ()
    value_sites: tuple[JumpSite, ...] = ()
    value_overflow: Overflow | None = None
    leading_raw: tuple[tuple[int, object], ...] = ()
    immediate: int | None = None
    # A literal-decided child can disappear at an enclosing condition.
    # It is never a measured standalone jump.
    resolved: bool | None = None

    def post_jumps(self, body_size: int) -> tuple[tuple[int, ...], int]:
        """A true do/while test reaches the loop header before the body."""
        offsets, total, true_targets = self.jumps(True, 0)
        distances = list(offsets)
        for i in true_targets:
            distances[i] -= total + body_size
        return tuple(distances), total

    def jumps(self, inverted: bool, body_size: int) -> tuple[tuple[int, ...], int, tuple[int, ...]]:
        """Resolve condition branches relative to each branch instruction."""
        skip = _TRUE if inverted else _FALSE
        rows = self.prior + ((self.prefix, self.opcode, skip),)
        starts = []
        total = 0
        for prefix, op, _ in rows:
            starts.append(total)
            total += prefix + WIDTH[op]
        offsets = []
        ends = []
        for i, (prefix, _, target) in enumerate(rows):
            if target == skip:
                ends.append(i)
                destination = total + body_size
            else:
                destination = total if target < 0 else starts[target]
            offsets.append(destination - starts[i] - prefix)
        return tuple(offsets), total, tuple(ends)


def _load(expr: ExprNode) -> int | None:
    sym = expr.sym
    if not sym or expr.gtype.mangled not in ("?", "1", "3", "4"):
        return None
    if sym.kind == TOK_LOCAL_VAR:
        return 5 if expr.gtype.size == 1 else 4
    if sym.kind == TOK_GLOBAL_VAR:
        return 8 if expr.gtype.size == 1 else 7
    return None


# Direct call opcodes with a result. 0xA9AE10 appends a separate branch
# for an unmanaged scalar. 0xAA38F5's kind-4 patch does not consume space.
_VALUE_CALLS = frozenset((63, 65, 67, 115, 116, 117, 118, 119, 120))
_SCALAR_TESTS = _VALUE_CALLS | {4, 6, 7, 8, 9, 16, 17, *range(19, 28), *range(37, 54),
                                136, 137, 140, 141}


def _test(expr: ExprNode) -> TestLayout | None:
    if expr.has_known_value() or expr.unresolved_constant:
        return None
    load = _load(expr)
    if load:
        if load == 5:
            return TestLayout(0, 93, first_opcode=5)
        return TestLayout(WIDTH[load], 72, load_local=expr.sym.name if load == 4 else "",
                          first_opcode=load, leading_raw=((load, expr.sym.name),))
    if expr.condition_layout:
        return expr.condition_layout if expr.condition_layout.resolved is None else None
    value = expr.value_layout
    base = expr.gtype.strip_const()
    if base.kind == "prim" and value.encoded_bytes:
        # Kind 6 ends an inline body. 0xAA4003 et al. require an adjacent
        # kind-7 jump patch. Only the special string/handle pairs at
        # 0xAA3CB3 and 0xAA3E30 can match across this barrier.
        if value.last_opcode == -6 and value.tail and len(value.tail) >= 3:
            operand, compare = value.tail[-3][0], value.tail[-2][0]
            if (operand in (0, 1) and compare in (55, 56, 58, 59)
                    or operand == 3 and compare in (55, 58)):
                op = (78 if operand == 3 else 74) + int(compare in (55, 56))
                return TestLayout(value.encoded_bytes - WIDTH[operand] - WIDTH[compare], op,
                                  first_opcode=value.first_opcode, value_sites=value.sites,
                                  value_overflow=value.overflow)
        if value.last_opcode in _SCALAR_TESTS or value.last_opcode == -6:
            return TestLayout(value.encoded_bytes, 74 if base.is_handle_lowercase() else 72,
                              first_opcode=value.first_opcode, value_sites=value.sites, value_overflow=value.overflow,
                              leading_raw=() if value.sites else value.raw or ())
        if value.last_opcode == 5:
            return TestLayout(value.encoded_bytes - WIDTH[5], 93, first_opcode=value.first_opcode,
                              value_sites=value.sites, value_overflow=value.overflow)
    if base.kind == "prim" and expr.sym and expr.sym.kind in (TOK_LOCAL_VAR, TOK_GLOBAL_VAR):
        if base.is_handle_lowercase():
            local = expr.sym.kind == TOK_LOCAL_VAR
            return TestLayout(WIDTH[6 if local else 9], 74, load_local=expr.sym.name if local else "",
                              first_opcode=6 if local else 9)
        if len(base.mangled) == 1 and base.mangled.isupper():
            local = expr.sym.kind == TOK_LOCAL_VAR
            return TestLayout(WIDTH[4 if local else 7], 72, load_local=expr.sym.name if local else "",
                              first_opcode=4 if local else 7)
    return None


def _negate(test: TestLayout | None) -> TestLayout | None:
    if test is None:
        return None
    exits = {_TRUE: _FALSE, _FALSE: _TRUE}
    prior = tuple((size, op, exits.get(dest, dest)) for size, op, dest in test.prior)
    return replace(test, opcode=test.opcode ^ 1, prior=prior)


def _known_exit(expr: ExprNode) -> bool | None:
    if expr.condition_layout and expr.condition_layout.resolved is not None:
        return expr.condition_layout.resolved
    return expr.constant_condition()


def _fixed_test(expr: ExprNode, target) -> TestLayout | None:
    """ACEC40 wraps an integral operand before the comparison's zero shortcut."""
    from .emission import converted_raw, expression_layout
    raw = converted_raw(expr, target)
    if not raw:
        return None
    # +24 (A9AE10) still requests the conversion's +8 (A9DC00). Its
    # left shift can fuse the first local load and 12 into opcode 124.
    value = expression_layout(raw)
    if value.encoded_bytes is None:
        return None
    return TestLayout(value.encoded_bytes, 72, first_opcode=raw[0][0],
                      value_sites=value.sites, value_overflow=value.overflow,
                      leading_raw=() if value.sites else raw)


def condition_layout(action: int, left: ExprNode, right: ExprNode | None = None) -> TestLayout | None:
    """Condition slots in 98370 are separate from ordinary value emitters."""
    if action == 219:  # 0xA9B850 flips the branch sense before dispatch.
        return _negate(_test(left))
    if right is None:
        return None
    if action in (247, 248):
        first, second = _test(left), _test(right)
        # 0xA9AD80 emits nothing or 71 for a known condition. In a generated
        # range loop with a constant step only one comparison survives the
        # unreachable-code and adjacent-jump passes (0xAA3546, 0xAA2B4D).
        lhs, rhs = _known_exit(left), _known_exit(right)
        bypass_truth = action == 248
        if lhs is not None:
            if lhs != bypass_truth:
                return second
            if second and not second.first and not second.value_sites:
                return TestLayout(0, 71, resolved=lhs)
            return None
        if rhs is not None and rhs != bypass_truth and first and not first.first:
            return first
        if (not first or not second or first.value_sites or second.value_sites
                or len(first.prior) + len(second.prior) >= 63):
            return None
        # 0xA9B630 / 0xA9B740. Resolve the exit that enters the RHS now.
        # The other exit can still be rebound by an enclosing expression.
        enter, bypass = (_TRUE, _FALSE) if action == 247 else (_FALSE, _TRUE)
        split = len(first.prior) + 1
        prior = [(n, op, split if target == enter else target) for n, op, target in first.prior]
        prior.append((first.prefix, first.opcode, bypass))
        prior.extend((n, op, target if target < 0 else split + target) for n, op, target in second.prior)
        return TestLayout(second.prefix, second.opcode, first.first or first,
                          first_opcode=first.first_opcode, prior=tuple(prior))
    if action in (245, 246):
        # A9AE70 and A9B860 use +72/+32, including const object slots
        # that still load from memory under a normal value request.
        from .linker import LinkRecords
        selected = LinkRecords.comparison_test(left, right)
        if selected:
            operand, nonzero = selected
            known = right if operand is left else left
            promoted = known.gtype.tag_char() == "3" and operand.gtype.tag_char() in ("1", "4")
            test = _fixed_test(operand, known.gtype) if promoted else _test(operand)
            return _negate(test) if (action == 245) != nonzero else test
    if left.has_known_value():
        left, right = right, left
        action = {236: 237, 237: 236, 243: 244, 244: 243}.get(action, action)
    if action not in (236, 237, 243, 244, 245, 246):
        return None
    if left.gtype.strip_const().mangled != "4" or right.gtype.strip_const().mangled != "4":
        return _comparison(action, left, right)
    # 0xAA4021, 0xAA4097, 0xAA3FE6 fuse 54/60/61 with 72/73.
    opcode = {236: 81, 237: 85, 243: 84, 244: 80, 245: 82, 246: 83}[action]
    lhs, rhs = _load(left), _load(right)
    if rhs in (4, 7) and lhs in (4, 7):
        if lhs == rhs == 4:
            return TestLayout(WIDTH[123], opcode, load_local=left.sym.name, reload_pair=123, first_opcode=4)
        return TestLayout(WIDTH[lhs] + WIDTH[rhs], opcode, first_opcode=lhs,
                          leading_raw=((lhs, left.sym.name), (rhs, right.sym.name)))
    if not right.has_known_value():
        return _comparison(action, left, right)
    if lhs == 4 and -32768 <= right.const_val <= 32767:
        # 0xAA3882 produces 124, then 0xAA40F0 folds it into 86..91.
        packed = {80: 86, 81: 87, 82: 90, 83: 91, 84: 88, 85: 89}
        return TestLayout(0, packed[opcode], load_local=left.sym.name, reload_pair=124,
                          first_opcode=4, immediate=right.const_val)
    if lhs in (4, 7):
        return TestLayout(WIDTH[lhs] + WIDTH[2], opcode, first_opcode=lhs,
                          leading_raw=((lhs, left.sym.name), (2, right.const_val)))
    return _comparison(action, left, right)


def _comparison(action: int, left: ExprNode, right: ExprNode) -> TestLayout | None:
    """Compare operands in the order used by the condition vtable slot."""
    from .emission import comparison_left_first, converted_raw, expression_layout
    if left.has_known_value() or left.unresolved_constant or right.unresolved_constant:
        return None
    # In the branch slot a computed value precedes a simple variable.
    if not comparison_left_first(left, right):
        left, right = right, left
        action = {236: 237, 237: 236, 243: 244, 244: 243}.get(action, action)
    a, b = left.gtype.strip_const(), right.gtype.strip_const()
    if a.kind != "prim" or b.kind != "prim":
        return None
    if a.mangled == b.mangled or b.mangled == "." and a.is_nullable():
        target = a
    elif a.is_handle_lowercase() and b.is_handle_lowercase() and "h" in (a.mangled, b.mangled):
        target = a if a.mangled == "h" else b
    elif a.mangled in ("1", "3", "4") and b.mangled in ("1", "3", "4"):
        target = a if a.mangled == "3" else b
    else:
        return None
    x, y = converted_raw(left, target), converted_raw(right, target)
    if not x or not y:
        return None
    layout = expression_layout(x + y)
    size = layout.encoded_bytes
    if not layout.tail or size is None:
        return None
    last = layout.last_opcode

    def branch(prefix, opcode, **kw):
        raw = ()
        if not layout.sites:
            if size == prefix:
                raw = x + y
            elif (len(y) == 1 and last in (0, 1, 3) and last == y[0][0]
                  and prefix == size - WIDTH[last]):
                raw = x
            if len(raw) == 1 and raw[0][0] in (4, 6):
                kw["load_local"] = raw[0][1]
        # For a single packed pair the former address is a local load by
        # the time 0xAA26F4 backs up and considers the preceding store.
        first = 4 if kw.get("reload_pair") == 124 else layout.first_opcode
        return TestLayout(prefix, opcode, first_opcode=first,
                          value_sites=layout.sites, value_overflow=layout.overflow,
                          leading_raw=raw, **kw)

    # ACEBA0 has already wrapped null as the other operand's type.
    # Ordered comparisons still emit 60/61 and a scalar branch even
    # for managed handles. Only equality selects 55/56 or 58/59.
    if action in (245, 246) and target.is_handle_lowercase():
        # 0xAA3C40 folds an empty string and 0xAA3DFB a pool address.
        if target.mangled == "s":
            if last in (0, 1):
                return branch(size - WIDTH[last], 75 if action == 245 else 74)
            if last == 3:
                return branch(size - WIDTH[3], 79 if action == 245 else 78)
            return branch(size, 77 if action == 245 else 76)
        # Managed non-string equality uses 56 then a separate scalar test.
        return branch(size + WIDTH[56], 72 if action == 245 else 73)
    op = {236: 81, 237: 85, 243: 84, 244: 80, 245: 82, 246: 83}[action]
    if last == 124:
        # The leading local load can result from 2 + 19. Use opcode 124's
        # actual slot, including the first local (byte offset zero).
        name = ""
        if len(layout.tail) == 1 and size == WIDTH[124]:
            slot = layout.tail[0][1][0]
            name = "slot:0" if slot == 0 else slot
        packed = {80: 86, 81: 87, 82: 90, 83: 91, 84: 88, 85: 89}
        return branch(size - WIDTH[124], packed[op], load_local=name, reload_pair=124 if name else None,
                      immediate=layout.tail[-1][1][1])
    return branch(size, op)
