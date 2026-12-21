"""Build 98370 lvalues. Keep address generation distinct from consuming a value."""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from . import emission
from .jump_bounds import Layout
from .lexer import TOK_GLOBAL_VAR, TOK_LOCAL_VAR
from .optimizations import Sequence

if TYPE_CHECKING:
    from .compiler import ExprNode
    from .typesys import GType


@dataclass(frozen=True, slots=True)
class Address:
    """Instructions producing the address, and the first indirect read opcode."""
    raw: Sequence
    read: int


def _base(expr: ExprNode) -> Address | None:
    if expr.address is not None:
        return expr.address
    sym = expr.sym
    if sym is None and expr.gtype.strip_const().kind in ("array", "struct"):
        # A9C750 ignores the address flag on a call. AA2525 selects
        # the global load group, with no local-frame relocation.
        raw = emission.value_raw(expr)
        if raw:
            return Address(raw, 22)
    if not sym or sym.is_external or sym.kind not in (TOK_LOCAL_VAR, TOK_GLOBAL_VAR):
        return None
    kind = expr.gtype.strip_const().kind
    if kind in ("arrayref", "structref"):
        # The local contains the reference. 109 checks that reference before use.
        if sym.kind == TOK_LOCAL_VAR:
            return Address(((4, sym.name), (109, None)), 25)
        return None
    if sym.offset is None:
        return None
    return Address(((2, sym.offset),), 19 if sym.kind == TOK_LOCAL_VAR else 22)


def _result(expr: ExprNode, addr: Address | None, reason: str) -> ExprNode:
    if addr and len(addr.raw) > emission.EXPRESSION_BUDGET:
        addr, reason = None, "expression_complexity"
    expr.address = addr
    if addr is None:
        expr.value_layout = Layout(reason=reason)
    else:
        target = expr.gtype.strip_const()
        if target.kind in ("prim", "funcref"):
            op = emission.load_or_store(target, addr.read)
            expr.value_layout = emission.expression_layout(addr.raw + ((op, 0),))
    return expr


def field(base: ExprNode, name: str, result: ExprNode) -> ExprNode:
    """0xA9C380 emits a nonzero field offset as an immediate then an add."""
    shape = base.gtype.strip_const()
    if shape.kind == "structref" and shape.inner is not None:
        shape = shape.inner.strip_const()
    addr = _base(base)
    if addr is None or name not in shape.fields or shape.has_unresolved_size():
        return _result(result, None, "field_address")
    _, offset = shape.fields[name]
    if offset:
        addr = Address(addr.raw + ((2, offset), (37, None)), addr.read)
    return _result(result, addr, "field_address")


def subscript(base: ExprNode, index: ExprNode, result: ExprNode) -> ExprNode:
    """0xA9BB30 evaluates a runtime index before requesting the base address."""
    shape = base.gtype.strip_const()
    if shape.kind == "arrayref" and shape.inner is not None:
        shape = shape.inner.strip_const()
    addr = _base(base)
    bound = shape.array_len
    stride = result.gtype.size
    if (addr is None or not bound or bound < 0 or stride <= 0
            or result.gtype.has_unresolved_size() or index.unresolved_constant):
        return _result(result, None, "array_address")
    if index.has_known_value():
        value = index.const_val
        displacement = value * stride
        if not -0x800000 <= displacement < 0x800000:
            return _result(result, None, "array_displacement")
        # An out-of-range constant still emits a runtime bounds check.
        guard = () if 0 <= value < bound else ((2, value), (101, bound & 0xFFFF))
        raw = guard + addr.raw + ((38, displacement),)
    else:
        raw_index = emission.value_raw(index)
        if not raw_index:
            return _result(result, None, "array_index")
        operand = bound & 0xFFFF
        if 1 <= operand <= 256:
            # An address folded into a local load carries the numeric offset
            # directly. A symbolic load needs the original declaration slot.
            last, payload = (index.value_layout.tail or raw_index)[-1]
            if last == 4 and not isinstance(payload, int):
                if not index.sym or index.sym.offset is None:
                    return _result(result, None, "array_index_slot")
                operand = (operand, payload, index.sym.offset)
        scale = () if stride == 1 else ((2, stride), (44, None))
        raw = raw_index + ((101, operand),) + scale + addr.raw + ((37, None),)
    return _result(result, Address(raw, addr.read), "array_address")


def store_layout(lhs: ExprNode, rhs: ExprNode) -> Layout:
    """0xA9E330 evaluates RHS first. Stores occupy the triplets after reads."""
    addr = lhs.address
    target = lhs.gtype.strip_const()
    if addr is None or target.kind not in ("prim", "funcref"):
        return Layout(reason="indirect_store")
    value = emission.converted_raw(rhs, target)
    if not value:
        return Layout(reason="store_value")
    op = emission.load_or_store(target, addr.read + 9)
    return emission.expression_layout(value + addr.raw + ((op, 0),))


def reference_layout(arg: ExprNode) -> Layout:
    """0xA9C020 and 0xA9DB30 relocate only addresses in the current frame."""
    addr = _base(arg)
    if addr is None:
        return Layout(reason="reference_address")
    extra = ((106, None),) if addr.read == 19 else ()
    return emission.expression_layout(addr.raw + extra)


# 0xACC0FE..0xACC3xx share the ordinary operator constructors. The same left
# expression is used for both the arithmetic result and the destination.
_COMPOUND_ACTIONS = (241, 242, 234, 235, 231, 232, 233, 238, 239, 240)


def compound_layout(action: int, lhs: ExprNode, rhs: ExprNode, result: GType | None) -> Layout:
    if result is None:
        return Layout(reason="compound_type")
    value = type(lhs)(result)
    value.value_layout = emission.binary_layout(_COMPOUND_ACTIONS[action - 171], lhs, rhs, value)
    return emission.assignment_layout(lhs, value)


def fold_index(raw, i: int) -> tuple[int, Sequence] | None:
    """One optimizer rewrite. The caller owns ordering and backtracking."""
    if i + 1 >= len(raw):
        return None
    op, arg = raw[i]
    following, value = raw[i + 1]
    if following == 101:
        bound = value[0] if isinstance(value, tuple) else value
        if op == 2 and isinstance(arg, int) and 0 <= arg < bound:
            return 2, ((2, arg),)
        if op == 4:
            offset = value[2] if isinstance(value, tuple) and value[1] == arg else arg
            if isinstance(offset, int) and -128 <= offset <= 127 and 1 <= bound <= 256:
                return 2, ((104, (offset, bound, 1)),)
    if op in (101, 104) and following == 2 and i + 2 < len(raw) and raw[i + 2][0] == 44:
        if isinstance(value, int) and 2 <= value <= 0xFFFF:
            if op == 101:
                bound = arg[0] if isinstance(arg, tuple) else arg
                return 3, ((102, bound) if value == 4 else (103, (bound, value)),)
            if arg[2] == 1:
                return 3, ((104, (*arg[:2], value)),)
    if op in (104, 105):
        if following == 37:
            if op == 104:
                return 2, ((105, arg),)
            return 2, ((37, None), (105, arg))
        if following in (22, 24, 31, 33):
            base = 136 if op == 104 else 140
            return 2, ((base + (22, 24, 31, 33).index(following), (arg, value)),)
    return None
