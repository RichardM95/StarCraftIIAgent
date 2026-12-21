"""Opt-in Build 98370 comparison backend, from actual LALR actions to records.

The parser still performs all its normal semantic checks. Capture operands at
reduction time, before child values leave the stack. No widths, offsets of
jumps or optimized fragments from the legacy layout model feed this pass.
"""
from __future__ import annotations

from dataclasses import dataclass

from .addressing import _COMPOUND_ACTIONS
from .compiler import ExprNode, GalaxyCompiler, StmtNode, Symbol, _Compilation
from .emission import _COMPARE, _NUMERIC, _UNARY, comparison_left_first, load_or_store
from .inline_scan import copy_indices, scan_parameters
from .lexer import TOK_GLOBAL_VAR, TOK_LOCAL_VAR, TOK_NATIVE_FUNC, TOK_USER_FUNC, Token
from .record_stream import Location, RecordLimit, RecordStream
from .source_text import HOST_SOURCE_LIMIT, prepare_source, source_size
from .typesys import GType


class _Gap(Exception):
    """Abort the comparison rather than joining a partially emitted chain."""
    selection = False


# Host limits for this offline inspection pass, not Galaxy language limits.
CAPTURE_LIMIT = 1_000_000
RECORD_LIMIT = 2_000_000


@dataclass(slots=True)
class _Expr:
    """Only operands needed after the semantic stack has consumed a value."""

    action: int
    gtype: GType
    children: tuple[_Expr, ...]
    loc: Location
    field: str = ""
    sym: Symbol | None = None
    is_const_expr: bool = False
    const_val: int | None = None
    fixed_val: int | None = None
    invalid_constant: bool = False
    string_nonempty: bool | None = None
    string_offset: int | None = None
    operator: Location | None = None
    evaluator_value: int | None = None

    @property
    def type(self) -> GType:
        return self.gtype.strip_const()

    def condition_constant(self) -> int | None:
        # ACDBB0 tests the source type pointer before stripping const.
        if self.const_val is not None and self.gtype.mangled == "3":
            return self.const_val >> 12
        return self.evaluator_value

    def constant_as(self, target: GType) -> int | None:
        return self.fixed_val if target.tag_char() == "3" else self.const_val


@dataclass(slots=True)
class _Statement:
    action: int
    origin: Location
    items: tuple


class RecordCapture:
    """One consumer per parse. Errors retire this path, never the parser."""

    # The parser forwards only producers and consumers of captured nodes.
    # A grammar alias preserves object identity and requires no new event.
    # Definition 104 needs frame metadata before scope teardown.
    actions = frozenset((15, 88, 89, 90, 139, 142, 143, 157, 158, 159, 162,
                         *range(167, 182), 185, 190, 191, 192, 194, 197, 199,
                         216, *range(218, 249), 250))

    def __init__(self, *, trace=False, capture_limit=None, record_limit=None):
        self.limit = CAPTURE_LIMIT if capture_limit is None else capture_limit
        self.record_limit = RECORD_LIMIT if record_limit is None else record_limit
        self.trace = trace
        stream = RecordStream(max_records=self.record_limit, trace=trace)
        self._emitter = (_TraceEmitter if trace else _Emitter)(stream)
        self.domains = self._emitter.domains
        self._fixed = None
        self._gap = None
        self.uncertain_selection = False
        self._finished = False
        self.expressions: dict[int, tuple[ExprNode, int, tuple[_Expr, ...], Location, str]] = {}
        self.sequences: dict[int, list[_Statement]] = {}
        self.initializers: list[_Statement] = []
        self.functions = 0
        self.captured = 0
        self.origin = None
        self.needs_control_chain = False
        self._has_transfer = False
        self._has_join = False
        self._controls = 0

    @property
    def interruption(self) -> tuple[str, Location | None] | None:
        """The first failed emission request, if capture has already stopped."""
        return self._gap

    def fresh(self) -> RecordCapture:
        """Retire a provisional parse when late constant binding requires a replay."""
        if self._finished:
            raise ValueError("capture already retired")
        self.cancel()
        return RecordCapture(trace=self.trace, capture_limit=self.limit, record_limit=self.record_limit)

    def cancel(self) -> None:
        """Release provisional state immediately if the host rejects an input."""
        self._finished = True
        self._release()

    def _reserve(self):
        if self.captured >= self.limit:
            raise _Gap("capture_budget")
        self.captured += 1

    def _expr(self, obj: ExprNode) -> _Expr:
        # Token spans and deferred constant errors are filled *after* _reduce.
        # Freeze on consumption so we do not retain the parser's entire graph
        # of layout summaries, reads, tokens and intermediate expression nodes.
        pending = self.expressions.pop(id(obj), None)
        if pending is None or pending[0] is not obj:
            raise _Gap("uncaptured_expression")
        _, action, children, origin, field = pending
        token = obj.first_token
        loc = (token.file, token.line, token.col) if token else origin
        value = obj.const_val if obj.has_known_value() else None
        fixed = obj.constant_as(self._fixed) if value is not None else None
        invalid = bool(obj.unresolved_constant or obj.constant_errors)
        # Snapshot +32 separately from a value load. Later declarations
        # may overwrite the shared symbol slot before the next function.
        evaluated = obj.evaluator_value() if obj.object_slot is not None and not invalid else value
        return _Expr(action, obj.gtype, children, loc, field, obj.sym,
                     obj.is_const_expr or evaluated is not None, value, fixed, invalid,
                     obj.string_nonempty, obj.string_offset, origin if action in (247, 248) else None,
                     evaluated)

    def _body(self, obj) -> list[_Statement]:
        if obj is None:
            return []
        if isinstance(obj, ExprNode):
            self._reserve()
            return [_Statement(162, self.origin, (self._expr(obj),))]
        if id(obj) not in self.sequences:
            raise _Gap("uncaptured_statement")
        return self.sequences.pop(id(obj))

    def _release(self):
        self.expressions.clear()
        self.sequences.clear()
        self.initializers.clear()
        self._emitter = None

    def _abort(self, exc):
        if isinstance(exc, MemoryError):
            reason = "capture_resources"
        elif isinstance(exc, RecursionError):
            reason = "expression_depth"
        else:
            reason = str(exc)
        self._gap = (reason, self._emitter.origin or self.origin)
        action, _ = self._emitter.statement
        self.uncertain_selection = (190 <= action <= 199 or isinstance(exc, _Gap) and exc.selection)
        self._release()

    def definition(self, unit, vs):
        self.needs_control_chain |= ((self._controls > 0 and self._has_transfer)
                                     or (self._controls > 1 and self._has_join))
        self._has_transfer = False
        self._has_join = False
        self._controls = 0
        if self._emitter is None:
            return
        self.origin = unit.lexer.current_loc()
        try:
            self._reserve()
            self._emitter.function(vs[-6], self._body(vs[-3]), unit.local_mem_bytes,
                                   unit._body_start or self.origin, self.origin)
            self.functions += 1
            self._emitter.origin = None
        except (_Gap, RecordLimit, RecursionError, MemoryError) as exc:
            self._abort(exc)

    def reduced(self, unit, c, n, vs, obj):
        # Keep tracking eligibility even after a budget abort. Falling back
        # then could silently certify a jump to the wrong return label.
        if c in (167, 168, 181):
            self._has_transfer = True
        elif 190 <= c <= 199:
            # A single-arm if (190) only skips its body. An else arm or
            # loop contributes its own jump that can be threaded.
            self._has_join |= c != 190
            self._controls += 1
        if self._emitter is None:
            return
        self.origin = unit.lexer.current_loc()
        if self._fixed is None:
            self._fixed = unit.ts.prim("3")
        try:
            self._reduced(unit, c, n, vs, obj)
        except (_Gap, RecursionError, MemoryError) as exc:
            self._abort(exc)

    def _reduced(self, unit, c, n, vs, obj):
        origin = self.origin
        if c == 15:
            # Array lengths have already been incorporated into the type.
            self.expressions.pop(id(vs[-2]), None)
        elif c in (88, 89, 90):
            sym = vs[-4]
            if c == 90:
                self._reserve()
                rhs = _Expr(228, unit.ts.prim("."), (), origin)
            else:
                rhs = self._expr(vs[-2]) if vs[-2] is not None else None
            if rhs and not sym.gtype.is_const_compile_time_primitive():
                self._reserve()
                self.initializers.append(_Statement(143, origin, (sym, rhs)))
        elif isinstance(obj, ExprNode):
            if c == 185:
                operands = [vs[-4], *(vs[-2] or [])]
            elif c == 216:
                operands = [vs[-4], vs[-2]]
            elif c in (218, 219, 220):
                operands = [vs[-1]]
            elif 231 <= c <= 248:
                operands = [vs[-3], vs[-1]]
            elif c == 250:
                operands = [vs[-4]]
            else:
                operands = []
            self._reserve()
            if c in (247, 248) and isinstance(vs[-2], Token):
                token = vs[-2]
                origin = token.file, token.line, token.col
            self.expressions[id(obj)] = (obj, c, tuple(map(self._expr, operands)),
                                         origin, vs[-1].name if c == 250 else "")
        elif isinstance(obj, StmtNode):
            if c in (139, 142, 157, 158, 159):
                chain = self._body(vs[-2])
                right = self._body(vs[-1])
                if c == 158 and right:
                    # ACBCC0 wraps a nonempty nested block in a list node.
                    # A9EE90's single-return shortcut tests that exact shape.
                    self._reserve()
                    chain.append(_Statement(c, origin, (right,)))
                else:
                    chain.extend(right)
                self.sequences[id(obj)] = chain
            else:
                def statement(*items):
                    self._reserve()
                    token = vs[-n]
                    start = (token.file, token.line, token.col) if isinstance(token, Token) else origin
                    self.sequences[id(obj)] = [_Statement(c, start, items)]
                if c == 143:
                    statement(unit.locals[vs[-4].name], self._expr(vs[-2]) if vs[-2] is not None else None)
                elif c == 162:
                    statement(self._expr(vs[-2]))
                elif c in (167, 168, 169):
                    statement()
                elif 170 <= c <= 180:
                    statement(self._expr(vs[-3]), self._expr(vs[-1]))
                elif c == 181:
                    statement(self._expr(vs[-1]) if vs[-1] is not None else None)
                elif c == 190:
                    statement(self._expr(vs[-3]), self._body(vs[-1]), [])
                elif c in (191, 192):
                    statement(self._expr(vs[-5]), self._body(vs[-3]), self._body(vs[-1]))
                elif c == 194:
                    statement([], self._expr(vs[-4]), [], self._body(vs[-1]))
                elif c == 197:
                    statement([], self._expr(vs[-4]), [], self._body(vs[-7]))
                elif c == 199:
                    statement(self._body(vs[-8]), self._expr(vs[-6]) if vs[-6] is not None else None,
                              self._body(vs[-4]), self._body(vs[-1]))
                else:
                    raise _Gap(f"statement_action_{c}")

    def finish(self, unit: _Compilation, *, frontend_ok: bool | None = None) -> RecordStream:
        """Consume exactly once. An incomplete unit never exposes a raw prefix."""
        if self._finished or unit._capture is not self:
            raise ValueError("capture is retired or belongs to another compilation")
        self._finished = True
        try:
            if unit._input["issues"] or any(row["issues"] for row in unit._loaded_includes):
                gap = ("input_integrity", None)
            elif frontend_ok is False or (frontend_ok is None and unit.errors):
                gap = ("frontend_error", None)
            elif (unit._missing_includes or unit._stubbed_includes or unit._incomplete_mod_graph
                  or unit._inferred_externs or not unit.engine_natives):
                gap = ("incomplete_input", None)
            elif self._gap:
                gap = self._gap
            elif self.expressions or self.sequences or self.functions != len(unit._function_layouts):
                gap = ("incomplete_capture", self.origin)
            else:
                try:
                    self._emitter.initialize(self.initializers)
                    stream = self._emitter.s
                    stream.max_records = None
                    # Both consumers (snapshot and optimizer) validate the
                    # entire chain before reading or modifying any records.
                    return stream
                except (_Gap, RecordLimit, RecursionError, MemoryError) as exc:
                    self._abort(exc)
                    gap = self._gap
                except ValueError:
                    gap = ("invalid_raw_chain", self._emitter.origin or self.origin)
            stream = RecordStream()
            stream.gap(*gap)
            return stream
        finally:
            self._release()


_BINARY = _NUMERIC | _COMPARE


_KEYWORDS = {167: "break", 168: "continue", 181: "return", 190: "if", 191: "if",
             192: "if", 194: "while", 197: "do", 199: "for"}


class _Emitter:
    def __init__(self, stream: RecordStream):
        self.s = stream
        self.domains: dict[str, int] = {}
        self.templates: dict[tuple[str, int], list[tuple[int, object]]] = {}
        self.return_label = 0
        self.return_type: GType | None = None
        self.origin: Location | None = None
        self.statement = (0, None)
        self.initializer = None

    def key(self, sym: Symbol) -> tuple[str, int]:
        # Distinguish domains using source identity, not an arbitrary hash of the name.
        domain = self.domains.setdefault(sym.defined_file, len(self.domains)) if sym.is_static else -1
        return sym.name, domain

    def initialize(self, initializers):
        # AA0D60 emits globals, then 68, then the definitions. Functions
        # are materialized as soon as their body leaves the stack. Emit
        # globals without their templates and splice at the sentinel.
        self.templates.clear()
        last = self.s.prev[0]
        self.s.context = (0, "initializer")
        for stmt in initializers:
            self.initializer = stmt.items[0].name
            self.block((stmt,))
        self.s.emit(68, source=self.origin)
        self.s.prepend_suffix(self.s.next[last])

    def function(self, sym, body, local_bytes, origin, end):
        self.s.context = (104, "definition")
        self.origin = origin
        s = self.s
        key = self.key(sym)
        start = s.mark(1, key, origin)
        self.return_type = sym.gtype.inner
        self.return_label = s.label(source=end) if self.return_type.is_void() else 0
        self.block(body)
        # Later inline calls copy original instructions, never statement
        # trees. Reclaim each root before growing the rest of the stream.
        body.clear()
        if self.return_label:
            s.bind(self.return_label)
        s.emit(68, source=end)
        if local_bytes <= 4 and len(sym.gtype.params or ()) <= 32:
            chain = []
            i = s.next[start]
            while i:
                if s.kind[i] == 7:
                    break
                chain.append((-s.kind[i] or s.op[i], s.arg[i]))
                i = s.next[i]
            else:
                if scan_parameters(chain, len(sym.gtype.params or ())) is not None:
                    self.templates[key] = chain

    def block(self, body, leave=0, repeat=0):
        parent = self.statement
        for stmt in body:
            self.statement = (stmt.action, stmt.origin)
            self._statement(stmt, leave, repeat)
        self.statement = parent

    def _jump(self, op, label, source):
        patch = self.s.jump(op, label, source=source)
        action, location = self.statement
        if op in (99, 100):
            self.s.keywords[patch] = "&&" if op == 99 else "||"
            self.s.keyword_sources[patch] = source
        else:
            self.s.keywords[patch] = _KEYWORDS.get(action, "expression")
            self.s.keyword_sources[patch] = location or source
        if self.initializer is not None:
            self.s.global_names[patch] = self.initializer
        return patch

    def _statement(self, stmt, leave, repeat):
        s = self.s
        c, loc, parts = stmt.action, stmt.origin, stmt.items
        self.origin = loc
        if c == 143:
            sym, rhs = parts
            if rhs and not sym.gtype.is_const_compile_time_primitive():
                self.value(rhs, sym.gtype)
                self.slot(sym, True, loc)
                s.emit(load_or_store(sym.gtype, 31 if sym.kind == TOK_GLOBAL_VAR else 28), 0, loc)
        elif c == 158:
            self.block(parts[0], leave, repeat)
        elif c == 162:
            self.call(parts[0], discard=True)
        elif c == 169:
            s.emit(70, source=loc)
        elif c in (167, 168):
            self._jump(71, leave if c == 167 else repeat, source=loc)
        elif 170 <= c <= 180:
            lhs, rhs = parts
            if c == 170:
                self.value(rhs, lhs.type)
            else:
                self.binary(_COMPOUND_ACTIONS[c - 171], lhs, rhs, loc)
            region = self.address(lhs)
            s.emit(load_or_store(lhs.type, 28 + region * 3), 0, loc)
        elif c == 181:
            if parts[0]:
                self.value(parts[0], self.return_type)
                s.emit(69, source=loc)
            else:
                self._jump(71, self.return_label, source=loc)
        elif 190 <= c <= 192:
            cond, yes, no = parts
            # A9EE90 tries +72/+32 before dispatching the empty-arm +16
            # request. Only reached nodes request this evaluation.
            if cond.invalid_constant:
                self.origin = cond.loc
                raise _Gap("constant_recovery")
            selected = cond.condition_constant()
            if selected is not None:
                self.block(yes if selected else no, leave, repeat)
            elif not yes and not no:
                self.discard(cond)
            elif (len(yes) == len(no) == 1
                  and yes[0].action == no[0].action == 181
                  and yes[0].items[0] and no[0].items[0]
                  and yes[0].items[0].constant_as(self.return_type) == 1
                  and no[0].items[0].constant_as(self.return_type) == 0):
                # A9EFAD checks both list predecessors and +72/+32 of
                # each converted return value (int 1 becomes fixed 4096).
                self.condition_value(cond)
                s.emit(69, source=loc)
            else:
                alternate = s.label(source=loc)
                self.condition_branch(cond, not yes, alternate)
                self.block(yes or no, leave, repeat)
                patch = self._jump(71, 0, source=loc) if yes and no else 0
                if s.refs[alternate]:
                    s.bind(alternate)
                if patch:
                    self.block(no, leave, repeat)
                    s.redirect(patch, s.bind(s.label(source=loc)))
        else:
            init, cond, step, loop = parts
            self.block(init, leave, repeat)
            head = s.bind(s.label(1, loc))
            exit_label = s.label(source=loc)
            cont = head if c == 194 else s.label(source=loc)
            s.emit(108, source=loc)
            if c != 197 and cond:
                self.condition_branch(cond, False, exit_label)
            self.block(loop, exit_label, cont)
            if cont != head and s.refs[cont]:
                s.bind(cont)
            self.block(step, exit_label, cont)
            if c == 197:
                self.condition_branch(cond, True, head)
            else:
                self._jump(71, head, source=loc)
            if s.refs[exit_label]:
                s.bind(exit_label)

    def condition_value(self, expr: _Expr):
        """ACDA40 wraps non-bool control predicates before A9EE90."""
        self.value(expr)
        if expr.gtype.mangled == "3":
            self.s.emit(2, 12, expr.loc)
            self.s.emit(50, source=expr.loc)
        elif expr.type.is_handle_lowercase():
            self.s.emit(0, source=expr.loc)
            self.s.emit(59, source=expr.loc)

    def condition_branch(self, expr: _Expr, truth: bool, label: int):
        if expr.type.tag_char() == "?":
            self.branch(expr, truth, label)
            return
        # ACDB70 forwards +56. Fixed literals and const fixed variables
        # require actual value conversion even if +72 can select an if arm.
        value = expr.condition_constant()
        if value is not None and expr.action != 225 and not (
                expr.action in (221, 222) and expr.type.tag_char() not in ("1", "4", "'")):
            if bool(value) == truth:
                self._jump(71, label, source=expr.loc)
        else:
            self.condition_value(expr)
            self._jump(72 + int(truth), label, source=expr.loc)

    def discard(self, expr: _Expr):
        """A9EE90 dispatches +16 when both statement pointers are null.

        This test precedes optimization. A nonempty arm emitting no actual
        instructions (e.g. a nested constant-false if) still requests a branch.
        """
        work = [expr]
        while work:
            item = work.pop()
            self.origin = item.loc
            c = item.action
            if c == 185:
                self.call(item, discard=True)
            elif c in (247, 248):
                # A9F1D0 / A9F280: the left test can skip the right effect.
                left, right = item.children
                bypass = self.s.label(source=item.loc)
                self.branch(left, c == 248, bypass)
                self.discard(right)
                if self.s.refs[bypass]:
                    self.s.bind(bypass)
            elif c in (216, 218, 219, 220, 250) or 231 <= c <= 246:
                # Statement order is left-to-right even for comparisons
                # which reverse operands when their value is requested.
                work.extend(reversed(item.children))
            elif not 221 <= c <= 230:
                raise _Gap(f"discarded_condition_{c}")

    def branch(self, expr: _Expr, truth: bool, label: int):
        c = expr.action
        # AC9870 delegates arithmetic/comparison +56 to the +72 predicate.
        # Bool literals have a false +56 but A9B2E0 reaches the same decision.
        # AC9880 excludes bool variables from +56. Unlike the +72 test
        # for if-selection, their +24 path emits the value and a branch.
        variable_bool = c in (221, 222) and expr.type.tag_char() == "?"
        if expr.const_val is not None and not variable_bool:
            if bool(expr.const_val) == truth:
                self._jump(71, label, source=expr.loc)
        elif c in (247, 248):
            left, right = expr.children
            same = truth == (c == 248)
            bypass = label if same else self.s.label(source=expr.loc)
            self.branch(left, c == 248, bypass)
            self.branch(right, truth, label)
            if not same and self.s.refs[bypass]:
                self.s.bind(bypass)
        elif c == 219:
            self.branch(expr.children[0], not truth, label)
        elif c in _COMPARE:
            self.compare_branch(expr, truth, label)
        else:
            self.value(expr)
            self._jump((74 if expr.type.is_handle_lowercase() else 72) + int(truth), label, source=expr.loc)

    def compare_branch(self, expr: _Expr, truth: bool, label: int):
        """The conditional virtual slot may invert the test to keep operand order."""
        c = expr.action
        left, right = expr.children
        if c in (245, 246):
            # A9AE70 / A9B860 compare against zero or bool one without a comparison.
            for known, other in ((left, right), (right, left)):
                if "s" in (known.type.tag_char(), other.type.tag_char()):
                    # ACEC40 has already converted a null operand to string.
                    continue
                value = known.fixed_val if other.type.tag_char() == "3" else known.evaluator_value
                if value == 0:
                    inverted = truth ^ (c == 245)
                    if known.type.tag_char() == "3" and other.type.tag_char() in ("1", "4"):
                        # A9AE10 on the wrapped operand still invokes A9DC00.
                        self.value(other, known.type)
                        self._jump(72 + int(inverted), label, source=other.loc)
                    else:
                        self.branch(other, inverted, label)
                    return
                if value == 1 and other.type.tag_char() == "?":
                    self.branch(other, truth ^ (c == 246), label)
                    return
            self.binary(245, left, right, expr.loc)
            truth ^= c == 246
        else:
            left_first = comparison_left_first(left, right)
            if not left_first:
                left, right = right, left
            invert = left_first == (c in (236, 243))
            truth ^= invert
            fixed = next((e.type for e in (left, right) if e.type.tag_char() == "3"), None)
            # ACEBA0 applies the same null conversion as ACEC40 before
            # A9B330 chooses the evaluation order for the branch.
            self.value(left, right.type if left.action == 228 else fixed)
            self.value(right, left.type if right.action == 228 else fixed)
            self.s.emit(60 + int((c in (243, 244)) ^ invert), source=expr.loc)
        self._jump(72 + int(truth), label, source=expr.loc)

    def slot(self, sym: Symbol, address: bool, loc: Location) -> int:
        if sym.offset is None or sym.kind not in (TOK_LOCAL_VAR, TOK_GLOBAL_VAR):
            raise _Gap("unbound_slot")
        region = int(sym.kind == TOK_GLOBAL_VAR)
        self.s.emit(2 if address else load_or_store(sym.gtype.strip_const(), 4 + region*3), sym.offset, loc)
        return region

    def address(self, expr: _Expr) -> int:
        if expr.action in (221, 222):
            return self.slot(expr.sym, True, expr.loc)
        if expr.action == 185 and expr.type.kind in ("struct", "array"):
            # A9C44D (member), A9C020/A9DB30 (reference conversion)
            # request +8 with the address bit. A9C750 ignores the bit.
            # AA2525 maps kind 34 to the global group, without opcode 106.
            self.call(expr, discard=False)
            return 1
        if expr.action not in (216, 250):
            raise _Gap("indirect_address")
        base = expr.children[0]
        reference = base.type.kind in ("arrayref", "structref")
        layout = base.type.inner if reference else base.type
        s, loc = self.s, expr.loc

        def emit_base():
            if reference:
                self.value(base)
                s.emit(109, source=loc)
                return 2
            return self.address(base)

        if expr.action == 250:
            region = emit_base()
            offset = layout.fields[expr.field][1]
            if offset:
                s.emit(2, offset, loc)
                s.emit(37, source=loc)
        else:
            idx = expr.children[1]
            bound, stride = layout.array_len, expr.type.size
            if bound is None or stride <= 0:
                raise _Gap("array_shape")
            known = idx.const_val is not None
            if not known or not 0 <= idx.const_val < bound:
                self._selection_value(idx)
                s.emit(101, bound & 65535, loc)
            if known:
                region = emit_base()
                s.emit(38, ((idx.const_val * stride + 0x800000) & 0xffffff) - 0x800000, loc)
            else:
                if stride != 1:
                    s.emit(2, stride, loc)
                    s.emit(44, source=loc)
                region = emit_base()
                s.emit(37, source=loc)
        return region

    def _selection_value(self, expr: _Expr, expected: GType | None = None):
        """Retain whether an interrupted value could affect operand selection."""
        try:
            self.value(expr, expected)
        except _Gap as exc:
            exc.selection = True
            raise

    def value(self, expr: _Expr, expected: GType | None = None):
        s, loc, c = self.s, expr.loc, expr.action
        self.origin = loc
        gtype = expr.type
        target = expected.strip_const() if expected else gtype
        if expr.invalid_constant:
            raise _Gap("constant_recovery")
        if target.kind in ("structref", "arrayref") and gtype.kind in ("array", "struct"):
            if self.address(expr) == 0:
                s.emit(106, source=loc)
            return
        if c == 228:
            if target.is_handle_lowercase():
                s.emit(0, source=loc)
            else:
                s.emit(2, 0, loc)
        elif c == 229:
            if expr.string_nonempty is None:
                raise _Gap("string_pool")
            s.emit(3 if expr.string_nonempty else 1, expr.string_offset if expr.string_nonempty else None, loc)
        elif expr.const_val is not None:
            s.emit(2, expr.constant_as(target), loc)
            return
        elif c in (221, 222):
            self.slot(expr.sym, False, loc)
        elif c == 230:
            sym = expr.sym
            if sym.kind == TOK_NATIVE_FUNC and sym.native_index is not None:
                s.mark(3, sym.native_index, loc)
                s.emit(2, sym.native_index, loc)
            elif sym.kind == TOK_USER_FUNC:
                s.mark(4, self.key(sym), loc)
                s.emit(2, 0, loc)
            else:
                raise _Gap("unknown_function")
        elif c in (216, 250):
            region = self.address(expr)
            s.emit(load_or_store(gtype, 19 + 3*region), 0, loc)
        elif c == 185:
            self.call(expr, discard=False)
        elif c in (218, 219, 220):
            self.value(expr.children[0])
            s.emit(_UNARY[c], source=loc)
        elif c in (247, 248):
            left, right = expr.children
            self._selection_value(left)
            label = s.label(source=loc)
            self._jump(99 if c == 247 else 100, label, source=expr.operator or loc)
            self._selection_value(right)
            s.bind(label)
        elif c in _BINARY:
            self.binary(c, *expr.children, loc)
        else:
            raise _Gap(f"expression_action_{c}")
        if target.tag_char() == "3" and gtype.tag_char() in ("1", "4"):
            s.emit(2, 12, loc)
            s.emit(49, source=loc)

    def binary(self, c: int, left: _Expr, right: _Expr, loc: Location):
        fixed = next((e.type for e in (left, right) if e.type.tag_char() == "3"), None)
        op = _BINARY[c]
        if c == 234 and left.type.tag_char() in ("p", "x"):
            op = 39
        elif c == 235 and left.type.tag_char() == "p":
            op = 43
        if c == 234 and left.type.tag_char() == "s":
            # AA4AC0: one join for the flattened concatenation tree.
            parts = [right, left]
            count = 0
            while parts:
                child = parts.pop()
                if child.action == 234:
                    parts.extend(reversed(child.children))
                else:
                    self.value(child, left.type)
                    count += 1
            self.s.emit(40 if count == 2 else 41, None if count == 2 else (count - 3) & 255, loc)
            return
        if fixed and op in (44, 46):
            op += 1
        if c in (236, 243):
            left, right = right, left
        if c in (245, 246):
            if left.type.is_handle_lowercase() or right.type.is_handle_lowercase():
                op += 1 if "s" in (left.type.tag_char(), right.type.tag_char()) else 2
            if not comparison_left_first(left, right):
                left, right = right, left
        self.value(left, right.type if left.action == 228 else fixed)
        self.value(right, left.type if right.action == 228 else fixed)
        self.s.emit(op, source=loc)

    def call(self, expr: _Expr, discard: bool):
        fn, *args = expr.children
        formals = fn.type.params or ()
        if len(formals) != len(args):
            raise _Gap("call_signature")
        sym = fn.sym
        if sym and sym.kind == TOK_USER_FUNC and expr.type.is_void() == discard:
            key = self.key(sym)
            chain = self.templates.get(key)
            if chain is not None:
                self.s.mark(5, key, expr.loc)
                for i in copy_indices(chain):
                    op, operand = chain[i]
                    if op in (4, 5, 6):
                        k = (-12-operand) >> 2
                        if not 0 <= k < len(args):
                            raise _Gap("inline_slot")
                        self._selection_value(args[k], formals[k])
                    elif op == -2:
                        self.s.bind(self.s.label(source=expr.loc))
                    elif op < 0:
                        self.s.mark(-op, operand, expr.loc)
                    else:
                        self.s.emit(op, operand, expr.loc)
                self.s.mark(6, source=expr.loc)
                return
        for i in reversed(range(len(args))):
            self.value(args[i], formals[i])
        self.value(fn)
        self.s.emit(62 if discard else 63, source=expr.loc)


def _traced(method, request):
    def tracked(self, node, *args, **kwargs):
        saved = self.s.context
        self.s.context = (node.action, request)
        try:
            return method(self, node, *args, **kwargs)
        finally:
            self.s.context = saved
    return tracked


class _TraceEmitter(_Emitter):
    """Install request tracing only when explicitly collecting evidence."""
    _statement = _traced(_Emitter._statement, "statement")
    value = _traced(_Emitter.value, "value")
    address = _traced(_Emitter.address, "address")
    branch = _traced(_Emitter.branch, "branch")
    condition_branch = _traced(_Emitter.condition_branch, "condition_branch")
    condition_value = _traced(_Emitter.condition_value, "condition_value")
    discard = _traced(_Emitter.discard, "discard")
    call = _traced(_Emitter.call, "call")


def emit_records(source: str, filename: str = "<inline.galaxy>",
                 config: GalaxyCompiler | None = None, trace: bool = False) -> RecordStream:
    """Reparse frozen input for comparison only. The compiler uses RecordCapture directly."""
    if source_size(source) > HOST_SOURCE_LIMIT:
        stream = RecordStream()
        stream.gap("source_too_large")
        return stream
    capture = RecordCapture(trace=trace)
    config = config or GalaxyCompiler(strict_includes=True, allow_unknown_externs=False)
    unit = _Compilation(config, capture=capture)
    text, unit._input = prepare_source(source)
    try:
        unit = unit._parse_unit(filename, text)
    except RecursionError:
        stream = RecordStream()
        stream.gap("expression_depth", capture.origin)
        return stream
    return unit._capture.finish(unit)
