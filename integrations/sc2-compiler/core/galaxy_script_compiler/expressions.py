"""Galaxy 98370 expression semantics. Folding records errors for a later value request."""
from __future__ import annotations

import operator
from dataclasses import dataclass
from typing import Callable, Optional

from . import addressing, jump_bounds
from .lexer import Token
from .symbols import Symbol
from .typesys import GType, TypeSystem


@dataclass(slots=True)
class ExprNode:
    gtype: GType
    is_lvalue: bool = False
    is_const_expr: bool = False
    const_val: Optional[int] = None
    sym: Optional[Symbol] = None
    # The editor allows constant operator nodes as dimensions, including comparisons.
    # Individual literal and variable nodes can impose a narrower type restriction.
    allows_array_dimension: bool = True
    unresolved_constant: bool = False
    constant_errors: tuple[str, ...] = ()
    literal: bool = False
    string_nonempty: bool | None = None
    string_value: str | None = None
    string_offset: int | None = None
    concat_raw: tuple | None = None
    object_slot: int | None = None
    # Only materialized when AC9930 has changed a previously bound constant.
    parse_view: ExprNode | None = None
    blockers: dict | None = None
    address: addressing.Address | None = None
    statement_layout: jump_bounds.Layout = jump_bounds.UNKNOWN
    discard_barrier: bool = False
    value_layout: jump_bounds.Layout = jump_bounds.UNKNOWN
    condition_layout: jump_bounds.TestLayout | None = None
    branch_truth: bool | None = None
    first_token: Token | None = None
    last_token: Token | None = None

    inline_reads: tuple[Symbol, ...] | None = None
    statement_reads: tuple[Symbol, ...] | None = None

    def source_range(self) -> dict | None:
        """Report a half-open source range only when both endpoints are known."""
        first, last = self.first_token, self.last_token
        if not first or not last or first.file != last.file:
            return None
        count = last.text.count("\n")
        return {"file": first.file, "line": first.line, "column": first.col,
                "end_line": last.line + count,
                "end_column": len(last.text.rsplit("\n", 1)[-1]) + (1 if count else last.col)}

    def constant_as(self, target: GType) -> Optional[int]:
        value = self.const_val
        if value is not None and target.tag_char() == "3" and self.gtype.tag_char() in ("1", "4"):
            return _signed_int32(value << 12)
        return value

    def has_known_value(self) -> bool:
        """Never optimize using a provisional value from an unresolved name."""
        return self.is_const_expr and not self.unresolved_constant and not self.constant_errors and self.const_val is not None

    def evaluator_value(self) -> Optional[int]:
        """Value obtained by +32 when +72 succeeds, before error propagation."""
        return self.object_slot if self.object_slot is not None else self.const_val

    def constant_condition(self) -> Optional[bool]:
        if self.object_slot is not None:
            return bool(self.object_slot)
        if not self.has_known_value():
            return None
        # ACDA40 inserts a conversion node before A9EE90 selects an arm.
        # ACDBB0 compares the original type pointer with fixed, not #fixed.
        return (self.const_val >> 12 if self.gtype.mangled == "3" else self.const_val) != 0

    def loop_test(self) -> Optional[bool]:
        # A9AD80 tests +56. Operator slots AC9870 forward it to +72, while
        # AC9880 excludes const bool variables. Literal booleans use A9B2E0.
        if self.branch_truth is not None:
            return self.branch_truth
        if not self.allows_array_dimension and (self.sym or self.gtype.mangled == "3"):
            return None
        return self.constant_condition()


def discard_pair(left: ExprNode, right: ExprNode) -> jump_bounds.Layout:
    """Actions 216 and 231..246 request +16 from the left child, then the right."""
    first, second = left.statement_layout, right.statement_layout
    if first is jump_bounds.EMPTY:
        return second
    if second is jump_bounds.EMPTY:
        return first
    return first.then(second)


def _signed_int32(value: int) -> int:
    return (value + 0x80000000) % 0x100000000 - 0x80000000


def _fold_arithmetic(op: str, a: int, b: int, fixed_operands: bool) -> Optional[int]:
    if op == "%":
        # The native signed abs(divisor) guard also returns zero for INT_MIN.
        if b == 0 or b == -0x80000000:
            return 0
        remainder = abs(a) % abs(b)
        return -remainder if a < 0 else remainder
    if op == "/":
        if b == 0:
            return None
        numerator = a << 12 if fixed_operands else a
        magnitude = abs(numerator) // abs(b)
        value = -magnitude if (a < 0) != (b < 0) else magnitude
    elif op == "*":
        value = a * b
        if fixed_operands:
            value >>= 12
    elif op == "+":
        value = a + b
    else:
        value = a - b
    return _signed_int32(value)


_CONSTANT_COMPARISONS = {
    236: operator.lt, 237: operator.gt, 243: operator.le, 244: operator.ge,
    245: operator.eq, 246: operator.ne,
}


def array_dimension(expr: ExprNode, report: Callable[..., None]) -> int | None:
    """Action 15 checks a dimension, then the array constructor evaluates it again."""
    expr = expr.parse_view or expr
    value = expr.const_val
    pending = expr.unresolved_constant and expr.allows_array_dimension
    allowed = expr.is_const_expr and expr.allows_array_dimension
    deferred = expr.constant_errors if allowed else ()
    if deferred and value is None:
        value = 0
    if not pending and (not allowed or value is None):
        report("e_expectedConstExpr")
    for error in deferred:
        report(error)
    if value is not None and value <= 0:
        report("e_illegalArraySize", detail=f"size={value}")
    for error in deferred:
        report(error)
    return 1 if value is None and not pending else value


def unary(c: int, e: ExprNode, report: Callable[..., None]) -> ExprNode:
    result = _unary_value(c, e, report)
    if c != 217 and e.parse_view:
        result.parse_view = _unary_value(c, e.parse_view, lambda *a, **k: None)
        result.parse_view.constant_errors = e.parse_view.constant_errors
    return result


def _unary_value(c: int, e: ExprNode, report: Callable[..., None]) -> ExprNode:
    if c == 217:
        # Unary '+' (int, fixed, byte)
        if e.gtype.kind != "any" and e.gtype.strip_const().mangled not in ("1", "3", "4"):
            report("e_typeMismatch", detail=f"unary + on {e.gtype.pretty()}")
        # 0xACC8B8 checks the operand, then reuses its original node.
        return e

    if c == 218:
        # Unary '-' (int or fixed only)
        if e.gtype.kind != "any" and e.gtype.strip_const().mangled not in ("3", "4"):
            report("e_typeMismatch", detail=f"unary - on {e.gtype.pretty()}")
        cv = _signed_int32(-e.const_val) if e.const_val is not None else None
        return ExprNode(e.gtype, is_const_expr=e.is_const_expr, const_val=cv,
                        unresolved_constant=e.unresolved_constant)

    if c == 219:
        # The editor preserves the operand type (including const) and folds to 0 or 1.
        bt = e.gtype.strip_const()
        if bt.kind != "any" and bt.mangled not in ("?", "1", "'", "3", "4") and not bt.is_handle_lowercase():
            report("e_noImplicitCast", detail=f"unary ! on {e.gtype.pretty()}")
        value = e.evaluator_value()
        cv = int(not value) if value is not None else None
        return ExprNode(e.gtype, is_const_expr=e.is_const_expr or cv is not None, const_val=cv,
                        unresolved_constant=e.unresolved_constant)

    if c == 220:
        # Unary '~' (byte, char, int)
        if e.gtype.kind != "any" and e.gtype.strip_const().mangled not in ("1", "'", "4"):
            report("e_noImplicitCast", detail=f"unary ~ on {e.gtype.pretty()}")
        cv = (~e.const_val) if e.const_val is not None else None
        return ExprNode(e.gtype, is_const_expr=e.is_const_expr, const_val=cv,
                        unresolved_constant=e.unresolved_constant)
    raise ValueError(f"unknown unary action {c}")


def binary(c: int, lhs: ExprNode, rhs: ExprNode, ts: TypeSystem, report: Callable[..., None],
           max_errors: int) -> ExprNode:
    """Both ordinary and compound operations defer evaluation errors in native order."""
    result = _binary_value(c, lhs, rhs, ts, report)
    if lhs.parse_view or rhs.parse_view:
        result.parse_view = binary(c, lhs.parse_view or lhs, rhs.parse_view or rhs, ts,
                                   lambda *a, **k: None, max_errors)
    if result.is_const_expr and (lhs.constant_errors or rhs.constant_errors):
        if (c == 247 and not lhs.const_val) or (c == 248 and lhs.const_val):
            result.constant_errors = lhs.constant_errors
        else:
            first, second = (lhs, rhs) if c in (241, 242, 247, 248) else (rhs, lhs)
            result.constant_errors = (first.constant_errors + second.constant_errors
                                      + result.constant_errors)[:max_errors + 1]
    return result


def _binary_value(c: int, lhs: ExprNode, rhs: ExprNode, ts: TypeSystem, report: Callable[..., None]) -> ExprNode:
    """Actions 231–248 type-check both operands, including skipped short-circuit operands."""
    constant = lhs.is_const_expr and rhs.is_const_expr
    pending = constant and (lhs.unresolved_constant or rhs.unresolved_constant)
    known = constant and lhs.const_val is not None and rhs.const_val is not None
    if constant and not known and (c in (234, 235) or c in _CONSTANT_COMPARISONS):
        # AC9820 checks +72 on both operands. Ordered and equality tests
        # both read +32, including a const object's AC99F0 binding.
        # Its ordinary value load still uses storage, not this slot.
        av, bv = lhs.evaluator_value(), rhs.evaluator_value()
        known = av is not None and bv is not None
    else:
        av, bv = lhs.const_val, rhs.const_val
    value = None
    if 231 <= c <= 235:
        op = "*/%+-"[c - 231]
        result, err = ts.check_arith_op(op, lhs.gtype, rhs.gtype)
        if not err and known and result:
            fixed = result.tag_char() == "3"
            a, b = (lhs.constant_as(result), rhs.constant_as(result)) if fixed else (av, bv)
            if op == "/" and (b == 0 or (not fixed and a == -0x80000000 and b == -1)):
                error = "e_divByZero" if b == 0 else "e_numericOverflow"
                return ExprNode(result, is_const_expr=True, const_val=0, constant_errors=(error,))
            value = _fold_arithmetic(op, a, b, fixed)
    elif c in _CONSTANT_COMPARISONS:
        op = {245: "==", 246: "!="}.get(c, "rel")
        check = ts.check_eq_op if c in (245, 246) else ts.check_rel_op
        _, err = check(lhs.gtype, rhs.gtype)
        result = ts.prim("?")
        if not err and known:
            target = rhs.gtype if rhs.gtype.tag_char() == "3" else lhs.gtype
            a, b = (lhs.constant_as(target), rhs.constant_as(target)) if target.tag_char() == "3" else (av, bv)
            value = int(_CONSTANT_COMPARISONS[c](a, b))
    elif 238 <= c <= 240:
        op = "bitop"
        result, err = ts.check_bitwise_op(lhs.gtype, rhs.gtype)
        if not err and known and result and result.tag_char() in ("1", "4"):
            a, b = lhs.const_val, rhs.const_val
            value = (a & b) if c == 238 else ((a ^ b) if c == 239 else (a | b))
    elif c in (241, 242):
        op = "shift"
        result, err = ts.check_shift_op(lhs.gtype, rhs.gtype)
        if not err and known and result and result.tag_char() in ("1", "4"):
            shift = rhs.const_val & 31
            value = lhs.const_val >> shift if c == 241 else _signed_int32(lhs.const_val << shift)
    elif c in (247, 248):
        op = "&&/||"
        _, err = ts.check_logical_op(lhs.gtype, rhs.gtype)
        result = ts.prim("?")
        if not err and known:
            a, b = lhs.const_val, rhs.const_val
            value = int(bool(a and b) if c == 247 else bool(a or b))
    else:
        raise ValueError(f"unknown binary action {c}")
    if err:
        report(err, detail=f"{lhs.gtype.pretty()} {op} {rhs.gtype.pretty()}")
        if c in (231, 232, 233, 234, 235, 238, 239, 240, 241, 242):
            result = lhs.gtype
    return ExprNode(result or lhs.gtype, is_const_expr=known or pending, const_val=value,
                    unresolved_constant=pending)
