"""Collect function and jump patches in the order the editor links them."""
from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Union

from .inline_body import InlineBody, append_suffix, repeats_slot
from .jump_bounds import Layout, Overflow
from .lexer import TOK_LOCAL_VAR, TOK_NATIVE_FUNC, TOK_USER_FUNC

if TYPE_CHECKING:
    from .compiler import ExprNode, StmtNode, Symbol


Location = tuple[str, int, int]


@dataclass(frozen=True, slots=True, eq=False)
class _UncertainCall:
    """A live call whose argument selection may affect unresolved symbols."""

    callee: Symbol
    references: tuple[tuple[Symbol, Location], ...]


@dataclass(frozen=True, slots=True, eq=False)
class _DeferredJump:
    """Position of a branch whose width or target depends on its successor."""

    keyword: object
    after_then: bool = False


Uses = dict[Union["Symbol", Overflow, _UncertainCall, _DeferredJump], Location]


@dataclass
class _Arguments:
    # Keep each actual separate until we know which parameters get read.
    by_index: dict[int, Uses]


@dataclass
class _Call:
    # 0xA9C7EE chooses between the two paths based on the parent expression.
    arguments: _Arguments
    value: Uses


@dataclass
class _Condition:
    # Requests at +8 (value), +24 (branch) and +16 (discard) can select
    # different operands and even different sets of referenced functions.
    value: Uses
    branch: Uses
    statement: Uses


# Relative to the end of the parser stack just before the reduction.
_TEST_SLOTS = {190: -3, 191: -5, 192: -5, 194: -4, 197: -4, 199: -6}
# The < / <= value slots (0xA9CF60, 0xA9D010) evaluate +40 before +32.
_REVERSED_COMPARISONS = (236, 243)


def _merge(parts: Iterable[Uses]) -> Uses:
    """Consume disjoint child maps in emission order, reusing the first one."""
    merged = {}
    for part in parts:
        if not merged:
            merged = part
        else:
            for symbol, location in part.items():
                merged.setdefault(symbol, location)
    return merged


class LinkRecords:
    """Keep parser values with outstanding prototypes or a measured overflow.

    A reference belongs to its expression or statement until the enclosing
    branch is known. Keys are semantic stack slots, not source line numbers.
    Each scope keeps its own first use of a symbol, including file-private ones.
    """

    def __init__(self):
        self.pending: dict[int, Uses | _Arguments | _Call | _Condition] = {}
        self._inline: dict[Symbol, tuple[int, ...]] = {}
        self._templates: dict[Symbol, InlineBody] = {}
        self._prefix_reads: dict[Symbol, tuple[int, ...]] = {}
        # Preserve the defining body's layout gap by symbol identity.
        # A different function's control flow cannot explain this call.
        self._definitions: dict[Symbol, str] = {}
        self._ordinary: set[Symbol] = set()
        self.uncertain_count = 0
        self.uncertain_reasons: set[str] = set()
        self.uncertain_sites: list[dict] = []
        self._initializers: Uses = {}
        self._bodies: Uses = {}

    def use(self, slot: int, symbol: Symbol, location: Location) -> None:
        # The function-name leaf has an empty statement slot (AC9B70).
        # A call still consumes its callee as a value, even if discarded.
        value = {symbol: location}
        self.pending[slot] = _Condition(value, value, {})

    def discard(self, slot: int) -> None:
        self.pending.pop(slot, None)

    def jump(self, slot: int, overflow: Overflow) -> None:
        # A patch already inserted during branch reduction retains its position.
        records = self.pending.setdefault(slot, {})
        assert isinstance(records, dict)
        token = overflow.keyword
        records.setdefault(overflow, (token.file, token.line, token.col))

    def _guard_positions(self, slot: int, layout: Layout | None) -> None:
        # A guard's destination becomes known at loop/function close. Keep
        # the original patch position relative to subsequent unresolved calls.
        if layout and layout.guard:
            records = self.pending.setdefault(slot, {})
            for guard in layout.guard.ordered():
                token = guard.token
                records[_DeferredJump(token)] = (token.file, token.line, token.col)

    @staticmethod
    def sequence_reads(left: tuple[Symbol, ...] | None,
                       right: tuple[Symbol, ...] | None) -> tuple[Symbol, ...] | None:
        """Unknowns propagate. More than 32 reads cannot pass the mask test."""
        if left is None or right is None or len(left) + len(right) > 32:
            return None
        return left + right

    @staticmethod
    def sequence_suffix(before: StmtNode, after: StmtNode) -> tuple | None:
        """Preserve records lost by early dead-code trimming for eligibility only."""
        if before.flow.falls_through:
            return None if before.has_unreachable else after.inline_suffix
        return append_suffix(before.inline_suffix, after.layout, after.inline_suffix)

    @staticmethod
    def returns_condition(condition: ExprNode, then: object, otherwise: object) -> bool:
        # A9EF79 looks for two *direct* single returns, before optimization.
        return (getattr(then, "direct_return_value", None) == 1
                and getattr(otherwise, "direct_return_value", None) == 0
                and condition.gtype.could_have_scalar_size())

    @staticmethod
    def branch_barrier(condition: ExprNode, then: object, otherwise: object = None) -> bool:
        """0xA9F109 branches before 0xA9ED25 inspects patches, even if folded later."""
        if condition.has_known_value() or condition.unresolved_constant:
            return False
        if then is None and otherwise is None:
            return condition.discard_barrier
        return not LinkRecords.returns_condition(condition, then, otherwise)

    @staticmethod
    def repeated_load(before: StmtNode, after: StmtNode) -> bool:
        """Detect a barrier in a straight sequence, even after an unknown prefix."""
        # 0xA9ED25 scans the original instructions before 0xAA3546
        # deletes dead code. Even a read after a return can rule out inlining.
        reads = after.inline_reads
        if reads is None or (reads and before.inline_reads is None):
            if repeats_slot(before.layout, after.layout):
                return True
        if not reads:
            return False
        previous = before.inline_reads or ()
        for i, symbol in enumerate(reads):
            # 0xA9EDA5: an immediate reload of the first local may disappear
            # with its store. A later distinct load still disqualifies it.
            if symbol.offset is not None and symbol.offset >= 0:
                if i or (before.layout.encoded_bytes is not None
                         and before.layout.store_local != symbol.name):
                    return True
            elif symbol in previous or symbol in reads[:i]:
                return True
        return False

    @staticmethod
    def comparison_test(left: ExprNode, right: ExprNode) -> tuple[ExprNode, bool] | None:
        """A9AE70/A9B860 forward a zero or bool-one comparison to +24."""
        for known, other in ((left, right), (right, left)):
            if "s" in (known.gtype.tag_char(), other.gtype.tag_char()):
                continue
            if known.has_known_value() or known.object_slot is not None:
                value = (known.constant_as(other.gtype) if other.gtype.tag_char() == "3"
                         else known.evaluator_value())
                if value == 0 or (value == 1 and other.gtype.tag_char() == "?"):
                    return other, bool(value)
        return None

    @staticmethod
    def branch_exit(action: int, left: ExprNode, right: ExprNode) -> bool | None:
        """A fixed branch exit does not imply that evaluating it is free."""
        if action in (245, 246):
            test = LinkRecords.comparison_test(left, right)
            if test is None:
                return None
            operand, expected = test
            truth = operand.loop_test()
            return None if truth is None else (truth == expected) == (action == 245)
        bypass = action == 248
        lhs, rhs = left.loop_test(), right.loop_test()
        if lhs is bypass or rhs is bypass:
            return bypass
        return rhs if lhs is not None else None

    def track_reads(self, action: int, stack: list[object], result: ExprNode) -> None:
        """Collect at most 32 ordered parameter loads before folding instructions."""
        if result.has_known_value() or 223 <= action <= 230:
            result.inline_reads = ()
            return
        if action in (221, 222):
            if result.sym:
                result.inline_reads = (result.sym,) if result.sym.kind == TOK_LOCAL_VAR else ()
            return
        if 217 <= action <= 220:
            result.inline_reads = getattr(stack[-1], "inline_reads", None)
            return
        # ACEDB1 can retain the const left type on a dynamic expression.
        # Its load order still follows the corresponding scalar operation.
        if (231 <= action <= 244 and result.gtype.strip_const().mangled in ("4", "3", "1", "?", "'")
                or action == 234 and result.gtype.mangled == "s"):
            # 0xA9D80B/22, 0xA9D239/50, etc. Arithmetic emits left then right.
            # Equality can reorder reads by node kind; leave that unclassified.
            left = getattr(stack[-3], "inline_reads", None)
            right = getattr(stack[-1], "inline_reads", None)
            if action in _REVERSED_COMPARISONS:
                left, right = right, left
            result.inline_reads = self.sequence_reads(left, right)
            return
        if action == 185:
            target = getattr(stack[-4], "sym", None)
            args = stack[-2]
            if not target:
                return
            if args is None:
                args = ()
            elif not isinstance(args, list):
                return
            if target.kind == TOK_NATIVE_FUNC and len(args) <= 1:
                result.statement_reads = result.inline_reads = args[0].inline_reads if args else ()
                return
            ordinary = target.kind == TOK_NATIVE_FUNC or self.ordinary_call(
                target, in_function=True, discard=False)
            if ordinary or (target.kind == TOK_USER_FUNC and not result.gtype.is_void()):
                result.statement_reads = self._actual_reads(args, reversed(range(len(args))))
            if ordinary:
                result.inline_reads = result.statement_reads
            elif target in self._inline:
                result.inline_reads = self._actual_reads(args, self._inline[target])
                if result.gtype.is_void():
                    result.statement_reads = result.inline_reads

    @staticmethod
    def _actual_reads(args: Sequence[ExprNode], order: Iterable[int]) -> tuple[Symbol, ...] | None:
        reads = ()
        for index in order:
            if index >= len(args) or args[index].inline_reads is None:
                return None
            reads += args[index].inline_reads
            if len(reads) > 32:
                return None
        return reads

    def define(self, symbol: Symbol, *, empty: bool, returned: ExprNode | None,
               statement_reads: tuple[Symbol, ...] | None = None,
               local_bytes: int = 0, has_jumps: bool = False,
               inline_barrier: bool = False,
               unreachable: bool = False,
               inline_suffix: tuple | None = (),
               layout: Layout | None = None,
               locals_by_name: dict[str, Symbol]) -> None:
        """Mirror the parameter offset mask at 0xA9EDAC for simple bodies."""
        fn = symbol.gtype
        if not fn or not fn.inner or fn.params is None or symbol.kind != TOK_USER_FUNC:
            return
        self._definitions[symbol] = layout.reason if layout is not None else ""
        # 0xA9ECF4 checks rounded-up local words and parameter bytes.
        # A proven jump patch (kind 7) stops the scan at 0xA9ED25.
        if (local_bytes > 4 or len(fn.params) > 32 or has_jumps or inline_barrier
                or (fn.inner.is_void() and layout and layout.last_opcode == 68)):
            self._ordinary.add(symbol)
            return
        if unreachable and fn.inner.is_void():
            return
        closed = not fn.params and not local_bytes and statement_reads == ()
        template = InlineBody.capture(symbol, layout, empty=empty, closed=closed,
                                      parameters=locals_by_name, suffix=inline_suffix or ())
        if template:
            if not template.eligible:
                self._ordinary.add(symbol)
            elif unreachable and not inline_suffix:
                # We know the complete copy prefix but not whether a dead
                # statement vetoes it. A formal read by the prefix must be
                # evaluated on either path, so retain these definite edges.
                self._prefix_reads[symbol] = template.reads
            else:
                self._templates[symbol] = template
                self._inline[symbol] = template.reads
            return
        if local_bytes or unreachable:
            return
        reads = statement_reads
        if not fn.inner.is_void():
            reads = returned.inline_reads if returned else None
        if reads is None:
            return
        if len(set(reads)) != len(reads):
            self._ordinary.add(symbol)
        elif not reads:
            self._inline[symbol] = ()
        else:
            indexes = tuple(InlineBody.parameter_index(param, len(fn.params)) for param in reads)
            if None not in indexes:
                self._inline[symbol] = indexes

    def ordinary_call(self, symbol: Symbol | None, *, in_function: bool, discard: bool) -> bool:
        """0xAA574D initializes the inline flag to zero until body emission ends."""
        if symbol is None or symbol.kind != TOK_USER_FUNC or symbol.is_external:
            return False
        # Global initializers precede every function definition. 0xA9C7EE
        # checks void vs. statement context before substituting the body.
        return (not in_function or symbol not in self._definitions or symbol in self._ordinary
                or (discard and not symbol.gtype.inner.is_void()))

    def call_layouts(self, target: ExprNode, args: list[ExprNode], call: ExprNode, *,
                     in_function: bool) -> None:
        """Select the call path only after the declaration identity is known."""
        from . import emission
        callee = target.sym
        if self.ordinary_call(callee, in_function=in_function, discard=True):
            call.statement_layout = emission.user_call_layout(target, args, discard=True)
        if self.ordinary_call(callee, in_function=in_function, discard=False):
            if call.gtype.is_void():
                return
            call.value_layout = emission.user_call_layout(target, args, discard=False)
            return
        template = self._templates.get(callee)
        if template is not None:
            expanded = template.expand(callee, args)
        else:
            expanded = Layout(reason="inline_body" if callee in self._inline else "inline_eligibility")
        if call.gtype.is_void():
            call.statement_layout = expanded
        else:
            call.value_layout = expanded

    def _take(self, slot: int, *, statement: bool = False, branch: bool = False) -> Uses:
        item = self.pending.pop(slot, None)
        if isinstance(item, _Condition):
            if statement:
                return item.statement
            return item.branch if branch else item.value
        if isinstance(item, _Call):
            if not statement:
                return item.value
            item = item.arguments
        if isinstance(item, _Arguments):
            return _merge(reversed(item.by_index.values()))
        return item if item is not None else {}

    def _expression(self, slot: int) -> _Condition:
        child = self.pending.pop(slot, None)
        if isinstance(child, _Condition):
            return child
        if isinstance(child, _Call):
            return _Condition(child.value, child.value, _merge(reversed(child.arguments.by_index.values())))
        uses = child if isinstance(child, dict) else {}
        return _Condition(uses, uses, uses)

    def _condition(self, action: int, start: int, stack: list[object]) -> None:
        """Preserve the three emission requests until the parent selects one."""
        end = len(stack)
        if 217 <= action <= 220 or action == 250:
            slot = start if action == 250 else end - 1
            if slot in self.pending:
                operand = self._expression(slot)
                # Unary '+' reuses the node. '!' inverts its branch request.
                if action not in (217, 219):
                    operand.branch = operand.value
                self.pending[start] = operand
            return
        right_slot = end - 2 if action == 216 else end - 1
        left = self.pending.get(start)
        right = self.pending.get(right_slot)
        if left is None and right is None:
            return
        if action not in (247, 248):
            # 216 and 231..246 discard both children in source order. A9BB30
            # computes a dynamic index before the base for both a value and
            # a test. '<' / '<=' reverse only when requesting a value.
            if not isinstance(left, (_Condition, _Call)) and not isinstance(right, (_Condition, _Call)):
                lv, rv = self._take(start), self._take(right_slot)
                if (action == 216 or action in _REVERSED_COMPARISONS) and lv and rv:
                    forward = _merge((lv.copy(), rv))
                    value = _merge((rv, lv))
                    self.pending[start] = _Condition(value, value if action == 216 else forward, forward)
                else:
                    self.pending[start] = _merge((lv, rv))
                return
            lhs, rhs = self._expression(start), self._expression(right_slot)
            statement = _merge((lhs.statement.copy(), rhs.statement))
            if action == 216:
                value = _merge((rhs.value, lhs.value))
                self.pending[start] = _Condition(value, value, statement)
                return
            if action in (245, 246):
                test = self.comparison_test(stack[start], stack[right_slot])
                if test is not None:
                    forward = lhs.branch if test[0] is stack[start] else rhs.branch
                    self.pending[start] = _Condition(_merge((lhs.value.copy(), rhs.value)), forward, statement)
                    return
            forward = _merge((lhs.value.copy(), rhs.value))
            value = _merge((rhs.value, lhs.value)) if action in _REVERSED_COMPARISONS else forward
            self.pending[start] = _Condition(value, forward, statement)
            return
        # A9B630/A9B740 test the left operand first, and skip the right on
        # a decisive literal. A9F1D0/A9F280 also discard the right's value
        # when both if arms are empty. A9D0C0/A9D170 keep both value uses.
        lhs = stack[start]
        skip = hasattr(lhs, "loop_test") and lhs.loop_test() is (action == 248)
        # Reuse the prefix when all three streams still agree. Long runs
        # of ordinary calls should not copy their accumulated links per term.
        if not skip and not isinstance(right, (_Condition, _Call)) and not isinstance(left, _Condition):
            self.pending[start] = _merge((self._take(start), self._take(right_slot)))
            return
        lhs, rhs = self._expression(start), self._expression(right_slot)
        branch = lhs.branch.copy() if skip else _merge((lhs.branch.copy(), rhs.branch))
        statement = branch if skip else _merge((lhs.branch.copy(), rhs.statement))
        self.pending[start] = _Condition(_merge((lhs.value, rhs.value)), branch, statement)

    def _call(self, start: int, callee: Symbol | None) -> None:
        args = self.pending.get(start + 2)
        if not isinstance(args, _Arguments):
            # The target of a chained call is itself used as a value.
            if isinstance(self.pending.get(start), (_Call, _Condition)):
                self.pending[start] = self._take(start)
            return
        # 0xA9C750 normally emits the argument chain last-to-first, then the
        # callee. Inlining replaces each parameter load with only its actual.
        if callee is not None and callee in self._inline:
            self.discard(start + 2)
            # Do not merge the selected maps in place. A discarded non-void
            # call can still use the ordinary (right-to-left) argument order.
            chosen = {}
            for index in self._inline[callee]:
                for key, location in args.by_index.get(index, {}).items():
                    chosen.setdefault(key, location)
            if callee.gtype and callee.gtype.inner and callee.gtype.inner.is_void():
                if chosen:
                    self.pending[start] = chosen
                return
            self.pending[start] = _Call(args, chosen)
        else:
            # Only a previously defined user function can be inlined.
            # Carry uncertainty through the same dead-code and argument
            # selection as a real patch. Later definitions resolve it too.
            if (callee in self._definitions and callee not in self._ordinary
                    and 0 < len(callee.gtype.params or ()) <= 32):
                self.discard(start + 2)
                prefix = self._prefix_reads.get(callee, ())
                marked = self._take(start)
                candidates = []
                for index, records in reversed(args.by_index.items()):
                    for key, location in records.items():
                        if index in prefix or isinstance(key, (_UncertainCall, _DeferredJump, Overflow)):
                            marked.setdefault(key, location)
                        else:
                            candidates.append((key, location))
                if candidates:
                    # Keep a conditional edge distinct from a proven direct
                    # use of the same symbol, even when the latter comes later.
                    marked[_UncertainCall(callee, tuple(candidates))] = candidates[0][1]
                if callee.gtype.inner.is_void():
                    self.pending[start] = marked
                else:
                    self.pending[start] = _Call(args, marked)
                return
            self.pending[start] = _merge((self._take(start + 2), self._take(start)))

    def reduce(self, action: int, start: int, stack: list[object], *,
               in_function: bool, result: object = None) -> None:
        """Replace the reduced slots with their ordered references, or finish a root."""
        end = len(stack)
        if action in (188, 189):
            uses = self._take(end - 1)
            if uses:
                previous = stack[start]
                index = len(previous) if action == 189 and isinstance(previous, list) else 0
                args = self.pending.setdefault(start, _Arguments({}))
                assert isinstance(args, _Arguments)
                args.by_index[index] = uses
            return
        if action == 185:
            # Global initializers precede every function definition.
            self._call(start, getattr(stack[start], "sym", None) if in_function else None)
            return
        if action == 214:
            # Parentheses do not decide whether the result is used.
            child = self.pending.pop(start + 1, None)
            if child:
                self.pending[start] = child
            return
        if 216 <= action <= 220 or 231 <= action <= 248 or action == 250:
            self._condition(action, start, stack)
            return
        if action in (139, 142, 157, 158, 159) and start not in self.pending and end - 1 in self.pending:
            # When the prefix contained no symbols the parser skipped the
            # reference collector. Materialize its guards just once.
            self._guard_positions(start, getattr(stack[start], "layout", None))
        discarded: tuple[int, ...] = ()
        slots: Iterable[int]
        if action == 170:
            # 0xA9E330 evaluates the assigned value before its destination.
            slots = reversed(range(start, end))
        elif action == 199:
            # 0xA9E830: for (init; test; step) body emits body before step.
            slots = (start + 2, start + 4, end - 1, end - 4)
            discarded = (start + 2, end - 4)
        else:
            slots = range(start, end)

        # 0xA9EE90 emits the condition as a statement when both arms are empty.
        if action == 162:
            discarded = (start,)
        elif action == 190 and stack[-1] is None:
            discarded = (end - 3,)
        elif action in (191, 192) and stack[-1] is None and stack[-3] is None:
            discarded = (end - 5,)
        test = end + _TEST_SLOTS.get(action, 0)
        if action in (191, 192) and self.returns_condition(stack[test], stack[-3], stack[-1]):
            # 0xA9F00B emits the boolean as a value for this return pair.
            test = end
        if action in _TEST_SLOTS:
            layout = getattr(result, "layout", None)
            overflow = layout.overflow if layout else None
            if action == 190 and layout and layout.guard and layout.guard.token is stack[start]:
                self._guard_positions(end - 1, layout)
            # Forward tests precede the body. A missing call in the loop's
            # initializer or test must still precede that jump. Negative
            # offsets originate at the back edge, after the loop body.
            if overflow and overflow.keyword is stack[start] and overflow.offset > 0:
                slot = end - 3 if overflow.after_then else test
                self.pending[slot] = self._take(slot, branch=True)
                self.jump(slot, overflow)
            if layout and layout.join and layout.join.keyword is stack[start]:
                # 0xAA2954 can replace the second jump with a return. Let
                # the final layout decide which patches still exist.
                token = layout.join.keyword
                for slot in (test, end - 3):
                    records = self._take(slot, branch=True)
                    records[_DeferredJump(token, slot != test)] = (token.file, token.line, token.col)
                    self.pending[slot] = records
        merged = _merge(self._take(slot, statement=slot in discarded,
                                   branch=slot == test and slot not in discarded)
                        for slot in slots if slot in self.pending)
        if not merged:
            return
        if action in (88, 89, 90, 104):
            root = self._bodies if action == 104 else self._initializers
            for symbol, location in merged.items():
                root.setdefault(symbol, location)
        else:
            self.pending[start] = merged

    def unresolved(self, first_jump: Overflow | None) -> Uses:
        # 0xA94760 and 0xA94850 emit all global initializers before functions.
        # A definition parsed later satisfies all earlier uses of that symbol.
        missing = {}
        self.uncertain_count = 0
        self.uncertain_reasons.clear()
        self.uncertain_sites = []
        for batch in (self._initializers, self._bodies):
            for target, location in batch.items():
                if isinstance(target, _DeferredJump):
                    if (first_jump and target.keyword is first_jump.keyword
                            and first_jump.after_then == target.after_then):
                        missing.setdefault(first_jump, location)
                elif isinstance(target, _UncertainCall):
                    unresolved = [(s, loc) for s, loc in target.references if not s.has_body]
                    if unresolved:
                        self.uncertain_count += 1
                        self.uncertain_reasons.add(self._definitions[target.callee])
                        for symbol, (file, line, column) in unresolved:
                            self.uncertain_sites.append(dict(callee=target.callee.name, name=symbol.name,
                                                             file=file, line=line, column=column,
                                                             reason="inline_argument_selection"))
                elif isinstance(target, Overflow):
                    # The enclosing layout may have discarded an inner estimate.
                    if first_jump and target.keyword is first_jump.keyword and target.after_then == first_jump.after_then:
                        # A preceding store can unpack a comparison. Its token
                        # keeps the link position even if its distance changes.
                        missing.setdefault(first_jump, location)
                elif not target.has_body:
                    missing.setdefault(target, location)
        return missing
