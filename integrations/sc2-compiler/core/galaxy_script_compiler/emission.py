"""Build 98370 expression emission before the shared instruction optimizer.

Expression fragments carry the raw operands needed for folding across
argument boundaries. Only terminal statements and stores close a fragment.
"""
from __future__ import annotations

from functools import lru_cache
from typing import TYPE_CHECKING

from .bytecode import WIDTH
from .jump_bounds import EMPTY, UNKNOWN, Layout
from .lexer import TOK_GLOBAL_VAR, TOK_LOCAL_VAR, TOK_NATIVE_FUNC, TOK_USER_FUNC, Token
from .optimizations import Sequence, layout as _optimized_layout

if TYPE_CHECKING:
    from .compiler import ExprNode
    from .typesys import GType


_SINGLE = {op: Layout(size, last_opcode=op, first_opcode=op) for op, size in WIDTH.items()}
IMMEDIATE = _SINGLE[2]
_COMPARE = {236: 60, 237: 60, 243: 61, 244: 61, 245: 54, 246: 57}
_NUMERIC = {231: 44, 232: 46, 233: 48, 234: 37, 235: 42,
            238: 51, 239: 53, 240: 52, 241: 50, 242: 49}
_UNARY = {218: 16, 219: 18, 220: 17}
_SCALARS = ("4", "1", "3", "?", "'")

# Bound repeated reduction of a growing expression. This is a local analysis
# budget, never an editor limit, and does not count sibling statements.
EXPRESSION_BUDGET = 512
_COMPLEX = Layout(reason="expression_complexity")


def expression_layout(raw: Sequence) -> Layout:
    return _optimized_layout(raw) if len(raw) <= EXPRESSION_BUDGET else _COMPLEX


def load_or_store(target: GType, base: int) -> int:
    # Each address class has a triplet of int, byte and managed handle ops.
    return base + (2 if target.is_handle_lowercase() else int(target.size == 1))


def value_layout(expr: ExprNode) -> Layout:
    """Return a scalar load or a previously reduced expression layout."""
    if expr.unresolved_constant:
        return UNKNOWN
    if expr.literal and expr.const_val is not None:
        return IMMEDIATE
    if expr.string_nonempty is not None:
        return _SINGLE[3 if expr.string_nonempty else 1]
    if expr.sym and expr.gtype.strip_const().kind in ("prim", "arrayref", "structref", "funcref"):
        if expr.gtype.is_const_compile_time_primitive():
            # 0xA9E148 loads a numeric const from its symbol's constant slot.
            return IMMEDIATE if expr.has_known_value() else UNKNOWN
        if expr.sym.kind == TOK_LOCAL_VAR:
            return _SINGLE[load_or_store(expr.gtype, 4)]
        if expr.sym.kind == TOK_GLOBAL_VAR:
            return _SINGLE[load_or_store(expr.gtype, 7)]
    return expr.value_layout


def value_raw(expr: ExprNode) -> Sequence | None:
    item = value_layout(expr)
    if item.raw is not None:
        return item.raw
    if item is IMMEDIATE and expr.const_val is not None:
        return ((2, expr.const_val),)
    if item is _SINGLE[1]:
        return ((1, None),)
    if item is _SINGLE[3] and expr.string_offset is not None:
        return ((3, expr.string_offset),)
    if expr.sym and item.last_opcode in (4, 5, 6, 7, 8, 9):
        return ((item.last_opcode, expr.sym.name),)
    return None


def _convert(expr: ExprNode, expected: str) -> Sequence | None:
    source = expr.gtype.strip_const().mangled
    if expected.startswith("%"):
        # 0xA9CB50 delegates a function reference to the wrapped expression.
        # 0xAA2C61 treats a pending function index differently from a plain 0.
        if source == ".":
            return ((2, 0),)
        if expr.sym and expr.sym.kind == TOK_USER_FUNC:
            return ((2, ("function", expr.sym.name)),)
        if expr.sym and expr.sym.kind == TOK_NATIVE_FUNC:
            index = expr.sym.native_index
            if index is not None:
                return ((-3, expr.sym.name), (2, index))
            return None
        if source.startswith("%"):
            return value_raw(expr)
        return None
    if (source == expected or source in ("1", "4") and expected in ("1", "4")
            or ("h" in (source, expected) and len(expected) == 1
                and "a" <= expected <= "{" and expr.gtype.is_handle_lowercase())):
        return value_raw(expr)
    if source == "." and len(expected) == 1:
        if "a" <= expected <= "{":
            return ((0, None),)
        if "A" <= expected <= "Z":
            return ((2, 0),)
    if expected == "3" and source in ("1", "4"):
        if expr.has_known_value():
            return ((2, ((expr.const_val << 12) + 0x80000000) % 0x100000000 - 0x80000000),)
        raw = value_raw(expr)
        return raw + ((2, 12), (49, None)) if raw else None
    return None


def converted_raw(expr: ExprNode, target: GType) -> Sequence | None:
    base = target.strip_const()
    if base.kind in ("arrayref", "structref") and expr.gtype.strip_const().kind in ("array", "struct"):
        from .addressing import reference_layout
        return reference_layout(expr).raw
    return _convert(expr, base.mangled)


def _concat(expr: ExprNode) -> tuple[Sequence | None, int]:
    # AA4AC0 flattens by node class, bypassing +56 on nested joins.
    if expr.concat_raw is not None:
        return expr.concat_raw
    return value_raw(expr), 1


def value_jump_offsets(seq: Sequence, *, end_targets: list[int] | None = None) -> list[tuple[Token, int]] | None:
    """Resolve forward short-circuit patches in one reverse scan.

    Expressions produce balanced pairs of jump and label records. A label
    resolves to the next non-label record. At 0xAA29F5 a matching 99/100
    redirects to its already resolved destination. Inline markers fence
    that lookup even though they consume no bytes.
    """
    position = 0  # relative to the end of this expression
    labels = []
    edges = []
    following = destination = None
    for op, operand in reversed(seq):
        if op == -7:
            labels.append((operand, position, following, destination))
            continue
        if op >= 0:
            position -= WIDTH[op]
        destination = None
        if op in (99, 100):
            if not labels or not isinstance(operand, Token):
                return None
            label, target, successor, redirect = labels.pop()
            if label is not operand or successor == 71:
                return None
            destination = redirect if successor == op else target
            if destination is None or destination <= position:
                return None
            edges.append((operand, destination - position, destination == 0))
        following = op
    if labels or not edges:
        return None
    edges.reverse()
    if end_targets is not None:
        end_targets.extend(i for i, (_, _, at_end) in enumerate(edges) if at_end)
    return [(token, offset) for token, offset, _ in edges]


def comparison_left_first(left, right) -> bool:
    """A9B3CF and A9C613 rank the converted operands, not the source tokens."""
    if right.is_const_expr:
        return True
    if left.is_const_expr:
        return False
    # +96 of a variable is 1. Conversion wrappers have class 38.
    # ACEC40 tries left-to-right first. Byte to int has a wrapper,
    # int to byte succeeds without inserting one.
    a, b = left.gtype.tag_char(), right.gtype.tag_char()
    return bool(not left.sym or left.sym.kind not in (TOK_LOCAL_VAR, TOK_GLOBAL_VAR)
                or a in ("1", "4") and b == "3"
                or a == "1" and b == "4"
                or right.sym and right.sym.kind in (TOK_LOCAL_VAR, TOK_GLOBAL_VAR)
                and not (b in ("1", "4") and a == "3"))


def binary_layout(action: int, left: ExprNode, right: ExprNode, result: ExprNode, *,
                  token: Token | None = None) -> Layout:
    a, b = left.gtype.strip_const().mangled, right.gtype.strip_const().mangled
    if result.has_known_value() and not (action == 234 and a == b == "s"):
        return IMMEDIATE
    if result.is_const_expr and a in _SCALARS:
        return Layout(reason="unresolved_constant")
    if action in (247, 248):
        # Kind 7 is a patch. Its target must survive parent reductions,
        # including reversed native arguments and inlined function bodies.
        x, y = value_raw(left), value_raw(right)
        if token is None or not x or not y:
            return Layout(reason="short_circuit_value")
        branch = 99 if action == 247 else 100
        return expression_layout(x + ((branch, token),) + y + ((-7, token),))
    if action == 234 and a == b == "s":
        x, m = _concat(left)
        y, n = _concat(right)
        if not x or not y or len(x) + len(y) + 1 > EXPRESSION_BUDGET:
            result.concat_raw = (None, 0)
            return IMMEDIATE if result.has_known_value() else _COMPLEX
        # A9D78E subtracts 3 from AL. Preserve the full leaf count
        # until this expression actually becomes the outermost join.
        count, parts = m + n, x + y
        result.concat_raw = parts, count
        if result.has_known_value():
            return IMMEDIATE
        join = (40, None) if count == 2 else (41, (count - 3) & 255)
        return expression_layout(parts + (join,))
    fixed = "3" in (a, b)
    if action in _COMPARE:
        op = _COMPARE[action]
        # 0xA9C580 / 0xA9D530 put plain constants after computed values
        # and variables. < and <= reverse operands for the > and >= opcodes.
        if action in (236, 243) or (action in (245, 246) and not comparison_left_first(left, right)):
            left, right = right, left
            a, b = b, a
        if action in (245, 246) and a not in _SCALARS:
            # 0xACEC40 converts null to the other operand's type before
            # selecting the scalar, string or managed-handle comparison.
            kind = b if a == "." else a
            if kind.startswith(("%", "@", "$")):
                # 0xA9C613 compares the wrapped indices as unmanaged scalars.
                kind = kind if kind.startswith("%") else "%" + kind
            elif len(kind) != 1 or not ("a" <= kind <= "{" or "A" <= kind <= "Z"):
                return Layout(reason="comparison_type")
            elif kind == "s":
                op += 1
            elif "a" <= kind <= "{":
                op += 2
            x, y = _convert(left, kind), _convert(right, kind)
            if not x or not y:
                return _missing(left if not x else right, "comparison_operand")
            return expression_layout(x + y + ((op, None),))
        if a not in _SCALARS or b not in _SCALARS:
            if a == b == "U" and action in (236, 237, 243, 244):
                return Layout(reason="unit_ordering")
            return Layout(reason="comparison_type")
    elif a == b and (action == 234 and a in ("p", "x") or action == 235 and a == "p"):
        op = 39 if action == 234 else 43
    elif action in _NUMERIC and a in ("1", "4", "3") and b in ("1", "4", "3"):
        op = _NUMERIC[action] + int(fixed and action in (231, 232))
    else:
        return Layout(reason="binary_type")
    x = _convert(left, "3") if fixed else value_raw(left)
    y = _convert(right, "3") if fixed else value_raw(right)
    if not x or not y:
        return _missing(left if not x else right, "binary_operand")
    return expression_layout(x + y + ((op, None),))


def unary_layout(action: int, operand: ExprNode, result: ExprNode) -> Layout:
    if result.has_known_value():
        return IMMEDIATE
    raw = value_raw(operand)
    if not raw or (operand.gtype.strip_const().mangled not in _SCALARS
                   and not (action == 219 and operand.gtype.is_handle_lowercase())):
        return _missing(operand, "unary_operand")
    return expression_layout(raw + ((_UNARY[action], None),))


def _missing(expr: ExprNode, reason: str) -> Layout:
    item = expr.value_layout
    if item.encoded_bytes is None and item.reason and item is not UNKNOWN:
        return item
    return Layout(reason=reason)


def assignment_layout(lhs: ExprNode, rhs: ExprNode) -> Layout:
    if lhs.address is not None:
        from .addressing import store_layout
        return store_layout(lhs, rhs)
    if not lhs.sym or not lhs.is_lvalue:
        return Layout(reason="assignment_address")
    if lhs.sym.kind == TOK_LOCAL_VAR:
        return local_layout(lhs.gtype, rhs, lhs.sym.name)
    if lhs.sym.kind == TOK_GLOBAL_VAR:
        return global_layout(lhs.gtype, rhs, lhs.sym.name, allow_jumps=True)
    return Layout(reason="assignment_address")


def global_layout(target: GType, value: ExprNode, name: str = "*", *, allow_jumps: bool = False) -> Layout:
    raw = converted_raw(value, target)
    if not raw or target.strip_const().kind not in ("prim", "funcref"):
        return _missing(value, "global_store")
    result = expression_layout(raw + ((load_or_store(target, 13), name),))
    return Layout(reason="global_jumps") if result.sites and not allow_jumps else result


def _word_copy(value: ExprNode, expected: str) -> bool:
    t = value.gtype.strip_const()
    return (t.kind in ("struct", "array") and t.mangled == expected
            and 0 < t.size <= 4 and not t.has_unresolved_size())


def local_layout(target: GType, value: ExprNode | None, name: str = "*") -> Layout:
    if value is None or target.is_const_compile_time_primitive() and value.has_known_value():
        return EMPTY
    raw = converted_raw(value, target)
    if not raw or target.strip_const().kind not in ("prim", "arrayref", "structref", "funcref"):
        return _missing(value, "word_copy" if _word_copy(value, target.strip_const().mangled) else "local_store")
    return expression_layout(raw + ((load_or_store(target, 10), name),))


def call_layout(target: ExprNode, args: list[ExprNode], *, discard: bool) -> Layout:
    if target.gtype.strip_const().kind == "funcref":
        return _call_reference(target, args, discard)
    if not target.sym or target.sym.kind != TOK_NATIVE_FUNC:
        return Layout(reason="indirect_call")
    return _direct_call(target, args, 66 if discard else 67)


def user_call_layout(target: ExprNode, args: list[ExprNode], *, discard: bool) -> Layout:
    """The caller is responsible for deciding whether the body is inlined."""
    if not target.sym or target.sym.kind != TOK_USER_FUNC:
        return Layout(reason="indirect_call")
    return _direct_call(target, args, 64 if discard else 65)


@lru_cache(maxsize=512)
def _simple_call(name: str, call: int, operand: tuple[int, object] | None) -> Layout:
    # Frequent repeated calls to the same literal or local in large scripts.
    raw = ((call, name),)
    return expression_layout((operand,) + raw if operand else raw)


def _call_reference(target: ExprNode, args: list[ExprNode], discard: bool) -> Layout:
    """A variable callee is evaluated after its arguments, before 62/63."""
    params = target.gtype.strip_const().params
    callee = value_raw(target)
    if not callee or params is None or len(args) != len(params):
        return Layout(reason="indirect_call")
    call = 62 if discard else 63
    return _with_arguments(args, params, callee + ((call, None),))


def _direct_call(target: ExprNode, args: list[ExprNode], call: int) -> Layout:
    """0xA9C750 emits arguments last to first, then 0xAA309F folds the call."""
    params = target.gtype.params
    if params is None or len(args) != len(params):
        return Layout(reason="call_parameters")
    name = target.sym.name
    if not args:
        return _simple_call(name, call, None)
    if len(args) == 1:
        arg = args[0]
        raw = converted_raw(arg, params[0])
        if not raw:
            return _missing(arg, "argument_conversion")
        if len(raw) == 1 and raw[0][0] in range(10):
            return _simple_call(name, call, raw[0])
        return expression_layout(raw + ((call, name),))
    return _with_arguments(args, params, ((call, name),))


def _with_arguments(args: list[ExprNode], params: list[GType], suffix: Sequence) -> Layout:
    operands = []
    for index in reversed(range(len(args))):
        arg = args[index]
        raw = converted_raw(arg, params[index])
        if not raw:
            return _missing(arg, "argument_conversion")
        operands.extend(raw)
        if len(operands) >= EXPRESSION_BUDGET:
            return _COMPLEX
    operands.extend(suffix)
    return expression_layout(tuple(operands))


def return_layout(value: ExprNode | None, expected: str) -> Layout:
    if value is None:
        return _SINGLE[68] if expected == "-" else UNKNOWN
    raw = _convert(value, expected)
    if raw:
        return expression_layout(raw + ((69, None),))
    return _missing(value, "word_return" if _word_copy(value, expected) else "return_conversion")
