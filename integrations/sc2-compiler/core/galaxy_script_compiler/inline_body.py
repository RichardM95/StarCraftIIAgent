"""Build 98370 direct-call templates (0xA9ECE3, 0xA9C750).

An inline body is copied before instruction folding. A reference to a
parameter is replaced by the *unfolded* instructions of its actual, with
the call's conversion applied. Kind 5 and 6 records fence the copied body.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from . import emission, optimizations
from .jump_bounds import EMPTY, Layout
from .inline_scan import scan_parameters

if TYPE_CHECKING:
    from .compiler import ExprNode, Symbol


_LOAD = (4, 5, 6)
_STORE = (10, 11, 12)
# Never infer a complete expansion from a truncated template or a slice of
# an expression. This is a storage budget, not a Galaxy limit.
_MAX_RECORDS = 256


def append_suffix(prefix: tuple | None, stmt: Layout, tail: tuple | None) -> tuple | None:
    """Keep only proven dead suffixes, until the pre-optimization scan."""
    if stmt.checked:
        # A measured jump establishes K7 even when other records are lost.
        return ((-7, None),)
    if prefix is None or tail is None or stmt.sites or stmt.encoded_bytes is None:
        return None
    raw = () if stmt is EMPTY else stmt.raw
    if raw is None or len(prefix) + len(raw) + len(tail) > _MAX_RECORDS:
        return None
    return prefix + raw + tail


def repeats_slot(left: Layout, right: Layout) -> bool:
    """Check a bounded prefix before it is released by layout sequencing.

    Indexed expressions can load parameters without a simple expression
    read list. A load after a store may be skipped by the slot-zero rule,
    so only compare spans free of such stores.
    """
    if not left.raw or not right.raw:
        return False
    current = set()
    for op, operand in right.raw:
        if op in _STORE:
            return False
        if op in _LOAD and isinstance(operand, str):
            current.add(operand)
    if not current:
        return False
    repeated = False
    for op, operand in left.raw:
        if op in _STORE:
            return False
        if op in _LOAD and operand in current:
            repeated = True
    return repeated


@dataclass(frozen=True, slots=True)
class InlineBody:
    instructions: optimizations.Sequence
    reads: tuple[int, ...]
    eligible: bool = True
    closed_bytes: int | None = None

    @staticmethod
    def parameter_index(symbol: Symbol, count: int) -> int | None:
        # 0xA9C8F5 walks negative byte offsets, not the named symbol list.
        # Unnamed parameters consume the same four bytes as named ones.
        if symbol.offset is None or symbol.offset > -12 or symbol.offset % 4:
            return None
        index = (-12 - symbol.offset) // 4
        return index if index < count else None

    @classmethod
    def capture(cls, symbol: Symbol, body: Layout | None, *, empty: bool, closed: bool,
                parameters: dict[str, Symbol], suffix: tuple = ()) -> InlineBody | None:
        # A constant-false if selects EMPTY before emission (0xA9EEA8).
        # Distinguish it from a measured zero-byte body with marker records.
        if (empty or body is EMPTY) and symbol.gtype.inner.is_void():
            return cls((), ())
        if not body or body.sites or body.encoded_bytes is None:
            return None
        if not body.raw:
            # A long, fully measured void sequence of closed calls has no
            # locals or actuals to substitute. The two copy markers fence
            # all outside folds; retain only its exact width.
            if closed and symbol.gtype.inner.is_void() and not body.no_epilogue:
                return cls((), (), closed_bytes=body.encoded_bytes)
            return None
        raw = body.raw
        if len(raw) + len(suffix) > _MAX_RECORDS:
            return None
        stop = len(raw)
        if not symbol.gtype.inner.is_void():
            if raw[-1][0] != 69:
                return None
            stop -= 1
        # Layout retains the optimized live portion only. Recover any dead
        # records for qualification without adding them to the copied body.
        raw += suffix
        scan = []
        instructions = []
        skip = False
        for i, (op, operand) in enumerate(raw):
            if skip:
                skip = False
                continue
            if op in _LOAD:
                if operand not in parameters:
                    return None
                scan.append((op, parameters[operand].offset))
            elif op in _STORE:
                if operand not in parameters:
                    return None
                # Before folding, a local store is an address immediate
                # followed by 28..30. Only 2(0),store(0),load(0) can vanish.
                # 0xA9ED94..DA7 checks the exact pair; 0xA9C8BA skips it.
                if (parameters[operand].offset != 0 or i + 1 == len(raw)
                        or raw[i + 1] != (op - 6, operand)):
                    return NOT_INLINE
                skip = True
                continue
            elif op in (-7, 19, 20, 21, 28, 29, 30, 106):
                return NOT_INLINE
            elif op in (68, 69) and i < stop:
                return None
            # A9E610 emits 108 even when a constant-false post-test omits
            # the back edge. A9ED25 rejects a K7, not this one-byte marker.
            elif (op not in (-3, -5, -6, 0, 1, 2, 3, 7, 8, 9, 13, 14, 15, 16, 17, 18,
                            70, 101, 108, 109) and not 22 <= op <= 27 and not 31 <= op <= 69):
                return None
            if i < stop:
                instructions.append((op, operand))
            if op in (68, 69):
                scan.append((op, operand))
        reads = scan_parameters(scan, len(symbol.gtype.params))
        if reads is None:
            return NOT_INLINE
        return cls(tuple(instructions), reads)

    def expand(self, symbol: Symbol, args: list[ExprNode]) -> Layout:
        params = symbol.gtype.params
        if len(args) != len(params):
            return Layout(reason="call_parameters")
        # The two markers do not consume code bytes. Keeping them in the raw
        # stream prevents folding an argument into the caller's return/store.
        key = (symbol.defined_file, symbol.name)
        if self.closed_bytes is not None:
            return Layout(self.closed_bytes, first_opcode=-5, last_opcode=-6,
                          tail=((-6, key),))
        output = [(-5, key)]
        indexes = iter(self.reads)
        last_actual = None
        for record in self.instructions:
            if record[0] in _LOAD:
                index = next(indexes)
                last_actual = args[index]
                actual = emission.converted_raw(last_actual, params[index])
                if not actual:
                    return Layout(reason="inline_argument")
                output.extend(actual)
            else:
                if record[0] == 101 and last_actual is not None:
                    # Rebind the optimizer's offset hint for the index load
                    # to the caller's frame. Never reuse a callee offset.
                    value = record[1]
                    bound = value[0] if isinstance(value, tuple) else value
                    if output[-1][0] == 4 and isinstance(output[-1][1], str):
                        local = last_actual.sym
                        if not local or local.offset is None or local.name != output[-1][1]:
                            return Layout(reason="inline_index_slot")
                        bound = (bound, local.name, local.offset)
                    record = (101, bound)
                output.append(record)
                last_actual = None
            if len(output) > _MAX_RECORDS:
                return Layout(reason="inline_expansion_budget")
        output.append((-6, key))
        return optimizations.layout(tuple(output))


NOT_INLINE = InlineBody((), (), eligible=False)
