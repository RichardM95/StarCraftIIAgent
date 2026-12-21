"""Build 98370. Byte lengths and relative patches in optimized statement order."""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING

from .bytecode import RETURN_OPS, WIDTH
from . import optimizations
from .lexer import Token
from .jump_conditions import TestLayout, condition_layout, _test

if TYPE_CHECKING:
    from .compiler import ExprNode


@dataclass(frozen=True, slots=True, eq=False)
class Overflow:
    keyword: Token
    offset: int
    after_then: bool = False


@dataclass(frozen=True, slots=True)
class JumpSite:
    file: str
    line: int
    column: int
    keyword: str
    offset: int | None
    reason: str = ""
    token: Token | None = field(default=None, compare=False, repr=False)


@dataclass(frozen=True, slots=True)
class _Join:
    """The opcode at the join decides whether an if/else emits a second jump."""
    keyword: Token
    through_then: int
    else_bytes: int
    # Includes preceding statements and any load before the branch opcode.
    prefix: int | None
    else_sites: int = 0
    shared: int = 0
    # The first scan reaches the jump before the else arm is folded.
    early_return_copy: bool = False
    then_sites: int = 0
    condition: TestLayout | None = None
    inverted: bool = False
    folded: int = 0
    void_alternative: Layout | None = None
    else_guard: _Guard | None = None
    threaded: tuple[int, ...] = ()
    collapse: str = ""
    arm_guards: tuple = ()
    child_outcomes: tuple = ()
    immediate_alternative: Layout | None = None
    then_tail: tuple = ()
    early_thread: bool = False


@dataclass(frozen=True, slots=True)
class _Guard:
    """Inverted if-through-71, still awaiting its surrounding loop's labels."""
    token: Token
    transfer: str
    index: int
    distance: int  # from the conditional opcode to the current end
    width: int
    # Relative to the end of this branch instruction. Later statement
    # appends update one distance. No growing tuple of offsets is copied.
    more: tuple | None = None
    test: TestLayout | None = None
    required_tail: int | None = None
    copy_edges: tuple[int, ...] = ()
    copy_at_end: int | None = None
    # AA27ED can move a raw breakpoint over a jump to the void epilogue.
    shared_breakpoint: int = 0

    def ordered(self):
        stack = [self]
        while stack:
            guard = stack.pop()
            yield guard
            pending = guard.more
            while pending:
                pending, item = pending
                stack.append(replace(item, index=guard.index + item.index,
                                     distance=guard.distance - guard.width + item.distance))


def shift_layout_guards(left: Layout, right: Layout, size: int | None) -> _Guard | None:
    if size is None:
        return None
    if not left.guard:
        return replace(right.guard, index=len(left.sites) + right.guard.index) if right.guard else None
    head = replace(left.guard, distance=left.guard.distance + size - left.encoded_bytes)
    if not right.guard:
        return head
    item = replace(right.guard, index=len(left.sites) + right.guard.index - head.index,
                   distance=right.guard.distance - head.distance + head.width)
    return replace(head, more=(head.more, item))


@dataclass(frozen=True, slots=True)
class Layout:
    # None prevents an unmeasured statement from being counted as zero bytes.
    encoded_bytes: int | None = None
    checked: int = 0
    overflow: Overflow | None = None
    last_opcode: int | None = None
    join: _Join | None = None
    sites: tuple[JumpSite, ...] = ()
    reason: str = ""
    # Patches targeting the very end are sensitive to jump threading.
    end_targets: tuple[int, ...] = ()
    # A 10 immediately before a local load can pre-empt load packing.
    starts_packed_test: bool = False
    first_opcode: int | None = None
    store_local: str = ""
    # Set only when a leading reload has no further consumer-specific fold.
    load_local: str = ""
    reload_pair: int | None = None
    # Raw boundary records and the optimized suffix are intentionally bounded.
    raw: tuple[tuple[int, object], ...] | None = None
    tail: tuple[tuple[int, object], ...] | None = None

    no_epilogue: bool = False
    guard: _Guard | None = None
    leading_raw: tuple = ()
    head: tuple = ()
    transfer_prefix: Layout | None = None
    # The last physical opcode terminates, even though conditional exits
    # can still reach the successor. AA3546 needs this after threading.
    terminal_tail: bool = False
    loop_suffix: tuple = ()
    loop_body_size: int = 0
    entry_sensitive: bool = False
    # A 70 immediately before a void return may move to a matching
    # epilogue suffix. Only a final, adjacent suffix can remove both ops.
    breakpoint_before_return: bool = False
    adjacent_return_edges: tuple[int, ...] = ()

    @property
    def straight_bytes(self) -> int | None:
        return None if self.last_opcode in RETURN_OPS or self.no_epilogue else self.encoded_bytes

    def resolve_join(self, *, void_end: bool) -> Layout:
        if void_end and self.adjacent_return_edges:
            # AA27ED shares the last 70, AA59D0 removes the resulting
            # adjacent 71. Back edges to the loop head do not cross it.
            delta = -WIDTH[70] - WIDTH[68]
            return _shift_crossing(self, self.adjacent_return_edges, delta)
        if self.join and self.guard:
            from .layout_sequence import resolve_adjacent_join
            return resolve_adjacent_join(self, void_end)
        if void_end and self.guard:
            guard = self.guard
            if any(g.transfer != "return" for g in guard.ordered()):
                return _defer_sites(self, {guard.index}, "missing_loop_target")
            if self.encoded_bytes is None or self.last_opcode in (69, 110) or self.no_epilogue:
                return _defer_sites(self, {guard.index}, "return_target")
            if any(g.shared_breakpoint for g in guard.ordered()):
                last = self.tail[-1][0] if self.tail else self.last_opcode
                if last in (None, 70):
                    from .layout_sequence import shared_return
                    if last == 70:
                        completed = shared_return(self)
                        if completed:
                            return completed
                    return _defer_sites(self, set(range(len(self.sites))), "possible_shared_return")
            sites = list(self.sites)
            overflow = self.overflow
            checked = self.checked
            # A threaded else-return can expose a second 71 to the same
            # epilogue. AA2954 copies the return in the final scan.
            extra = WIDTH[68] if any(g.copy_at_end == g.distance for g in guard.ordered()) else 0
            for item in guard.ordered():
                edge = _patch(item.token, item.distance + extra)
                if edge.overflow and self.overflow:
                    return _defer_sites(self, {item.index}, "multiple_return_overflows")
                overflow = overflow or edge.overflow
                checked += 1
                sites[item.index] = edge.sites[0]
            # If the final explicit return was copied to 68, the original
            # epilogue is still live through at least one independent guard.
            result = replace(self, guard=None, checked=checked, overflow=overflow, sites=tuple(sites),
                             last_opcode=None if self.last_opcode == 68 else self.last_opcode)
            # The copy is before the common exit, so the enclosing
            # condition's skip crosses the same extra byte as the guard.
            return _shift_crossing(result, self.end_targets, extra) if extra else result
        if not self.join:
            return self
        if self.join.arm_guards:
            from .layout_sequence import resolve_guarded_arms
            return resolve_guarded_arms(self, void_end)
        if self.join.child_outcomes:
            return self.resolve_child(int(void_end))
        from .arm_layout import resolve_join
        return resolve_join(self, void_end=void_end)

    def resolve_child(self, index: int) -> Layout:
        """Resolve a nested layout for an ordinary, void or immediate successor."""
        child = self.join.child_outcomes[index]
        size = (None if self.join.prefix is None or child.encoded_bytes is None else
                self.join.prefix + child.encoded_bytes)
        sites = self.sites[:-1] + child.sites
        return replace(self, join=None, sites=sites, checked=self.checked + child.checked,
                       encoded_bytes=size, overflow=self.overflow or child.overflow,
                       last_opcode=child.last_opcode, no_epilogue=child.no_epilogue, tail=child.tail,
                       guard=replace(child.guard, index=child.guard.index + len(self.sites) - 1)
                       if child.guard else None,
                       end_targets=tuple(len(self.sites) - 1 + i for i in child.end_targets))

    def then(self, other: Layout) -> Layout:
        if (other.reason == "loop_transfer" and self.straight_bytes and not self.sites and
                len(other.sites) == 1 and other.sites[0].keyword in ("break", "continue")):
            return replace(other, reason="prefixed_transfer", transfer_prefix=self)
        return sequence(self, other)


UNKNOWN = Layout(reason="unknown_statement")
LOOP_TRANSFER = Layout(reason="loop_transfer")
EMPTY = Layout(0)
BREAKPOINT = Layout(WIDTH[70], last_opcode=70, first_opcode=70, raw=((70, None),), tail=((70, None),))


def loop_transfer(keyword: Token) -> Layout:
    if not isinstance(keyword, Token):
        return LOOP_TRANSFER
    return Layout(reason="loop_transfer", sites=_patch(keyword, None, "loop_transfer").sites)


def _patch(keyword: Token, offset: int | None, reason: str = "", *, after_then: bool = False) -> Layout:
    # 0xAA0FFF subtracts the opcode start, not the next instruction.
    site = JumpSite(keyword.file, keyword.line, keyword.col, keyword.text, offset, reason, keyword)
    overflow = Overflow(keyword, offset, after_then) if offset is not None and not -32768 <= offset <= 32767 else None
    return Layout(0, int(offset is not None), overflow, sites=(site,))


def _shift_crossing(layout: Layout, indices: tuple[int, ...], delta: int) -> Layout:
    """Adjust only edges crossing a proven suffix change, in patch order."""
    sites = list(layout.sites)
    for index in indices:
        site = sites[index]
        if site.offset is not None:
            sites[index] = replace(site, offset=site.offset + delta)
    overflow = None
    for site in sites:
        if site.token and site.offset is not None and not -32768 <= site.offset <= 32767:
            prior = layout.overflow
            after = bool(prior and prior.keyword is site.token and prior.after_then)
            overflow = Overflow(site.token, site.offset, after)
            break
    return replace(layout, encoded_bytes=layout.encoded_bytes + delta, sites=tuple(sites),
                   adjacent_return_edges=(), overflow=overflow)


def value_jumps(layout: Layout, seq: tuple[tuple[int, object], ...]) -> Layout:
    """Only final optimized value sequences determine their own short-circuit sites."""
    from .emission import value_jump_offsets
    ends: list[int] = []
    offsets = value_jump_offsets(seq, end_targets=ends)
    if not offsets:
        return Layout(reason="unpaired_value_branch")
    sites = []
    overflow = None
    for token, distance in offsets:
        edge = _patch(token, distance)
        sites.extend(edge.sites)
        overflow = overflow or edge.overflow
    return replace(layout, sites=tuple(sites), checked=len(sites), overflow=overflow, end_targets=tuple(ends))


def _defer_threaded(body: Layout) -> Layout:
    """0xAA2A2E may redirect a jump through an unconditional branch."""
    if not body.end_targets:
        return body
    return _defer_sites(body, set(body.end_targets), "jump_threading")


def _defer_sites(body: Layout, tail: set[int], reason: str) -> Layout:
    sites = tuple(replace(site, offset=None, reason=reason) if i in tail else site
                  for i, site in enumerate(body.sites))
    overflow = body.overflow
    if overflow and any((sites[i].file, sites[i].line, sites[i].column) ==
                        (overflow.keyword.file, overflow.keyword.line, overflow.keyword.col) for i in tail):
        overflow = None
    return Layout(checked=sum(s.offset is not None for s in sites), overflow=overflow,
                  sites=sites, reason=reason,
                  end_targets=tuple(i for i in body.end_targets if i not in tail))


def _unknown_branch(keyword: Token, body: Layout, otherwise: Layout | None, reason: str) -> Layout:
    """A missing enclosing width does not erase independent, already measured sites."""
    edge = _patch(keyword, None, reason)
    end_targets = ()
    if keyword.text == "do":
        items = (body, edge)
    elif otherwise:
        items = (edge, _defer_threaded(body), edge, otherwise)
        end_targets = tuple(2 + len(body.sites) + i for i in otherwise.end_targets)
    elif keyword.text in ("while", "for"):
        items = (edge, body, edge)
    else:
        items = (edge, body)
        end_targets = tuple(1 + i for i in body.end_targets)
    return Layout(end_targets=end_targets, checked=sum(item.checked for item in items),
                  overflow=next((item.overflow for item in items if item.overflow), None),
                  sites=tuple(site for item in items for site in item.sites), reason=reason)


def _test_start(test: TestLayout) -> int | None:
    term = test.first or test
    if term.first_opcode is not None:
        return term.first_opcode
    if term.opcode in (92, 93):
        return 5
    if term.load_local:
        return 6 if term.opcode in (74, 75) else 4
    return None


def _guard(keyword: Token, condition: ExprNode, body: Layout, inverted: bool = False) -> Layout | None:
    """0xAA2AC3, 0xAA2B4D cancel an adjacent unconditional jump."""
    test = _test(condition)
    if not test or test.value_sites:
        return None
    if body.last_opcode == 68 and body.encoded_bytes == WIDTH[68] and not body.sites:
        transfer = "return"
    elif (len(body.sites) == 1 and body.reason == "loop_transfer"
          and body.sites[0].keyword in ("break", "continue")):
        transfer = body.sites[0].keyword
    else:
        return None
    # Earlier terms that originally targeted the bare 71 now go straight
    # to its destination. The final test has its branch sense inverted.
    offsets, total, targets = test.jumps(not inverted, 0)
    ops = [row[1] for row in test.prior] + [test.opcode]
    pending = set(targets)
    sites = []
    guard = None
    overflow = None
    for i, (distance, opcode) in enumerate(zip(offsets, ops)):
        if i in pending:
            sites.extend(_patch(keyword, None, "pending_" + transfer).sites)
            item = _Guard(keyword, transfer, i, distance, WIDTH[opcode], test=test)
            if guard is None:
                guard = item
            else:
                item = replace(item, index=i - guard.index, distance=distance - guard.distance + guard.width)
                guard = replace(guard, more=(guard.more, item))
        else:
            edge = _patch(keyword, distance)
            sites.extend(edge.sites)
            overflow = overflow or edge.overflow
    head = test.first or test
    return Layout(total, checked=len(sites) - len(pending), overflow=overflow, sites=tuple(sites),
                  guard=guard, starts_packed_test=86 <= head.opcode <= 91,
                  tail=((test.opcode ^ int(not inverted), None),),
                  first_opcode=_test_start(test), leading_raw=head.leading_raw,
                  load_local=head.load_local, reload_pair=head.reload_pair)


def _prefixed_transfer(keyword: Token, condition: ExprNode, body: Layout, inverted: bool) -> Layout | None:
    """A nonempty arm leaves its break/continue as a separate patch."""
    prefix = body.transfer_prefix
    test = _test(condition)
    if not prefix or not test or test.value_sites or prefix.guard or prefix.no_epilogue:
        return None
    transfer = body.sites[0].keyword
    op = {10: 94, 134: 95, 135: 96}.get(prefix.last_opcode, 71)
    if op == 71 and transfer == "continue":
        # The statement before the loop header may share a suffix with this arm.
        return None
    span = prefix.encoded_bytes + WIDTH[op]
    if op != 71:
        span -= WIDTH[prefix.last_opcode]
    offsets, total, targets = test.jumps(inverted, span)
    edges = _condition_edges(keyword, offsets)
    site = body.sites[0]
    head = test.first or test
    index = len(edges.sites)
    # A plain break may copy a function return. A 94/95/96 cannot.
    adjust = tuple(i - index for i in targets) if op == 71 else ()
    guard = _Guard(site.token, transfer, index, WIDTH[op], WIDTH[op], copy_edges=adjust)
    return Layout(total + span, edges.checked, edges.overflow, sites=edges.sites + (site,),
                  end_targets=targets, guard=guard, starts_packed_test=86 <= head.opcode <= 91,
                  load_local=head.load_local, reload_pair=head.reload_pair, first_opcode=_test_start(test),
                  leading_raw=head.leading_raw)


def _condition_edges(keyword: Token, offsets: tuple[int, ...]) -> Layout:
    if len(offsets) == 1:
        return _patch(keyword, offsets[0])
    sites = []
    overflow = None
    for distance in offsets:
        edge = _patch(keyword, distance)
        sites.extend(edge.sites)
        overflow = overflow or edge.overflow
    return Layout(0, len(sites), overflow, sites=tuple(sites))


def _iterator_opcode(body: Layout, locals_by_name) -> int | None:
    """AA4439 only recognizes an exact adjacent load, native value call,
    same-slot store/reload, and a very particular inverted exit test.
    Return None when a required signed slot is unavailable.
    """
    guard = body.guard
    if (not guard or guard.transfer != "break" or guard.index or not guard.test
            or tuple(op for op, _ in body.head) != (4, 117, 10)):
        return 0
    index = body.head[0][1]
    group, native = body.head[1][1]
    dest = body.head[2][1]
    test = guard.test
    if guard.width != WIDTH[72] or dest != test.load_local:
        return 0
    before = body.encoded_bytes - guard.distance
    loads = WIDTH[4] + WIDTH[117] + WIDTH[128]
    if (native == "PlayerGroupNextPlayer" and index == dest and test.opcode == 87
            and test.immediate == 0 and before == loads + WIDTH[2]):
        return 97
    if native == "UnitGroupUnitFromEnd" and test.opcode == 73 and before == loads:
        slots = [getattr((locals_by_name or {}).get(name), "offset", None) for name in (index, group, dest)]
        if None in slots:
            return None
        if all(-128 <= slot <= 127 for slot in slots):
            return 98
    return 0


def _loop_break_choices(keyword: Token, body: Layout, test: TestLayout | None,
                        locals_by_name, step: Layout) -> Layout:
    """Keep distinct layouts for an ordinary exit and an implicit void return."""
    guards = list(body.guard.ordered())
    guard = guards[-1]
    # A leading iterator exit still reaches the loop end. Keep its own
    # test, changing only the distance over the final copied break.
    if (not guard.copy_edges or guard.transfer != "break" or body.overflow or body.end_targets
            or guard.distance <= guard.width or len(guards) > 2
            or (len(guards) == 2 and (guards[0].copy_edges or guards[0].transfer != "break"
                                      or guards[0].index or guards[0].required_tail is not None))):
        return _unknown_branch(keyword, body, None, "break_successor")
    # A label-free step follows the break. The independent 10/134/135 +
    # back-edge fold is applied inside _pretest_loop for every candidate.
    if body.store_local and (not step.encoded_bytes or step.sites or step.last_opcode != body.last_opcode):
        return _unknown_branch(keyword, body, None, "break_step_layout")
    plain = replace(guard, copy_edges=(), more=None)
    leading = None
    if len(guards) == 2:
        leading = replace(guards[0], more=None)
        relative = replace(plain, index=plain.index - leading.index,
                           distance=plain.distance - leading.distance + leading.width)
        plain = replace(leading, more=(None, relative))
    ordinary = _pretest_loop(keyword, replace(body, guard=plain), test, locals_by_name, step)

    def copied(opcode: int) -> Layout:
        # 0xAA2954 replaces the final 71 with a copy of the exit opcode.
        # Only tests belonging to this transfer cross the original jump.
        sites = list(body.sites)
        delta = WIDTH[opcode] - WIDTH[71]
        for relative in guard.copy_edges:
            i = guard.index + relative
            if sites[i].offset is None:
                return _unknown_branch(keyword, body, None, "break_successor")
            sites[i] = replace(sites[i], offset=sites[i].offset + delta)
        del sites[guard.index]
        first = replace(leading, distance=leading.distance + delta) if leading else None
        shortened = replace(body, encoded_bytes=body.encoded_bytes + delta,
                            guard=first, sites=tuple(sites))
        return _pretest_loop(keyword, shortened, test, locals_by_name, step)

    outcomes = (ordinary, copied(68), copied(110))
    if any(item.overflow or item.encoded_bytes is None for item in outcomes):
        return _unknown_branch(keyword, body, None, "break_successor")
    return Layout(join=_Join(keyword, 0, 0, 0, child_outcomes=outcomes),
                  first_opcode=ordinary.first_opcode, sites=_patch(keyword, None, "break_successor").sites)


def _last_break(keyword, body, test, locals_by_name, step):
    """A conditional break as the final statement of a pre-test loop.

    AA2A2E sends the skipping edge to the loop head before the usual
    inversion. AA3546 deletes the old back edge. The remaining break
    copies 68/110 or disappears by adjacency in AA59D0.
    """
    g = body.guard
    if (not test or step.encoded_bytes or g.more or g.transfer != "break" or
            g.distance != g.width or g.required_tail is not None or body.overflow or
            g.index != len(body.sites) - 1):
        return None
    if g.copy_edges:
        if set(body.end_targets) != {g.index + rel for rel in g.copy_edges}:
            return None
        targets = body.end_targets
        sites = body.sites[:-1]
        cut = g.width
    elif g.test and not g.test.prior and not body.end_targets:
        targets = (g.index,)
        sites = body.sites[:-1] + _patch(g.token, g.width).sites
        cut = 0
    else:
        return None

    def outcome(extra):
        # Keep the pre-threading offsets relative to the original end.
        # _pretest_loop subtracts the total distance back to the head.
        adjusted = list(sites)
        for i in targets:
            if adjusted[i].offset is None:
                return UNKNOWN
            adjusted[i] = replace(adjusted[i], offset=adjusted[i].offset + extra - cut)
        plain = replace(body, guard=None, sites=tuple(adjusted), checked=len(sites),
                        end_targets=targets, terminal_tail=True,
                        encoded_bytes=body.encoded_bytes + extra - cut)
        return _pretest_loop(keyword, plain, test, locals_by_name, step)

    variants = (outcome(0), outcome(WIDTH[68]), outcome(WIDTH[110]))
    if any(x.encoded_bytes is None for x in variants):
        return None
    return Layout(join=_Join(keyword, 0, 0, 0, child_outcomes=variants),
                  first_opcode=variants[0].first_opcode, sites=_patch(keyword, None, "break_successor").sites)


def _pretest_loop(keyword: Token, body: Layout, test: TestLayout | None, locals_by_name=None,
                  step: Layout = EMPTY) -> Layout:
    """While/for and unconditional back edges. test=None means no exit test."""
    size = body.encoded_bytes
    assert size is not None
    if body.guard and body.guard.distance == body.guard.width:
        choices = _last_break(keyword, body, test, locals_by_name, step)
        if choices:
            return choices
    if body.guard and any(g.copy_edges for g in body.guard.ordered()):
        return _loop_break_choices(keyword, body, test, locals_by_name, step)
    # 0xAA420E, 0xAA4347 and 0xAA4306 combine a store and a back edge.
    store = body.last_opcode if body.store_local else None
    # AA2A2E removes the end label after a trailing conditional arm. Its
    # physical store then becomes adjacent to the pending back edge. The
    # redirected exits retain their original PCs, before the store fold.
    exposed_store = bool(body.end_targets and body.tail and not body.terminal_tail
                         and body.tail[-1][0] in (10, 134, 135))
    if exposed_store:
        store = body.tail[-1][0]
    op = {10: 94, 134: 95, 135: 96}.get(store, 71)
    folded = WIDTH[store] if op != 71 else 0
    # AA2A2E redirects every exit over the trailing 71. Once the
    # successor labels lose their last reference, AA3546 can delete the
    # outer back edge after the terminating instruction of the inner arm.
    prune = bool(body.terminal_tail and body.end_targets and op == 71)
    back_width = 0 if prune else WIDTH[op]
    span = size - folded + back_width
    if test:
        offsets, prefix, targets = test.jumps(False, span)
        forward = _condition_edges(keyword, offsets)
    else:
        forward, prefix, targets = EMPTY, 0, ()
    iterator = _iterator_opcode(body, locals_by_name) if not test else 0
    if iterator is None:
        return _unknown_branch(keyword, body, None, "iterator_local_slot")
    # 0xAA44B4 and 0xAA45FB consume 108 as well. The new exit
    # branch starts exactly at the loop label.
    saved = (WIDTH[108] + size - body.guard.distance + body.guard.width - WIDTH[iterator]
             if iterator else 0)
    header = WIDTH[108] + prefix - saved
    before_back = header + size - folded
    width = before_back + back_width
    back = EMPTY if prune else _patch(keyword, -before_back)
    sites = list(body.sites)
    resolved = body.checked
    # The label after a trailing nested if is immediately followed by 71.
    # AA2A2E bypasses it and targets the head, so position minus old span
    # gives the new (negative) displacement. Never reuse the forward estimate.
    if body.end_targets:
        if op != 71 and not exposed_store:
            return _unknown_branch(keyword, _defer_threaded(body), None, "jump_threading")
        for index in body.end_targets:
            site = sites[index]
            if site.offset is not None:
                sites[index] = replace(site, offset=site.offset - header - size)
    deferred_return = None
    if body.guard:
        destinations = list(targets)
        for guard in body.guard.ordered():
            if (guard.distance <= guard.width or
                    (guard.required_tail is not None and guard.distance - guard.width != guard.required_tail)):
                return _unknown_branch(keyword, body, None, "adjacent_loop_exit")
            if guard.transfer == "return":
                # The target lies outside this loop. Keep the patch until
                # the enclosing function knows the full suffix length.
                index = forward.checked + guard.index
                item = replace(guard, index=index, distance=guard.distance - folded + back_width, more=None)
                if deferred_return is None:
                    deferred_return = item
                else:
                    item = replace(item, index=index - deferred_return.index,
                                   distance=item.distance - deferred_return.distance + deferred_return.width)
                    deferred_return = replace(deferred_return, more=(deferred_return.more, item))
                continue
            if guard.transfer == "break":
                offset = width if iterator and not guard.index else guard.distance - folded + back_width
                destinations.append(forward.checked + guard.index)
            elif step.encoded_bytes:
                # 0xA9E830 places the continue label at the step, even if
                # its last store and the loop back edge later fuse.
                offset = guard.distance - step.encoded_bytes
                if offset <= guard.width:
                    return _unknown_branch(keyword, body, None, "adjacent_step")
            else:
                offset = guard.distance - size - header
            sites[guard.index] = _patch(guard.token, offset).sites[0]
            resolved += 1
        targets = tuple(destinations)
    # Only after threading is the first failing patch known. Reuse the
    # original identity where possible for mixed linker diagnostics.
    overflow = None
    for index, site in enumerate(sites):
        if site.offset is not None and not -32768 <= site.offset <= 32767:
            if body.overflow and (body.overflow.keyword.file, body.overflow.keyword.line,
                                  body.overflow.keyword.col, body.overflow.offset) == (
                    site.file, site.line, site.column, site.offset):
                overflow = body.overflow
            else:
                source = site.token or Token(0, None, site.keyword, site.file, site.line, site.column)
                overflow = Overflow(source, site.offset)
            break
    return Layout(width, resolved + forward.checked + back.checked, forward.overflow or overflow or back.overflow,
                  op, sites=forward.sites + tuple(sites) + back.sites,
                  end_targets=targets, first_opcode=iterator or 108, tail=((op, None),),
                  no_epilogue=not targets and not deferred_return, guard=deferred_return,
                  terminal_tail=True,
                  breakpoint_before_return=prune and body.breakpoint_before_return,
                  loop_body_size=size,
                  loop_suffix=(body.tail or ()) if (not prune and (test or not body.sites) and not body.guard and
                                                   not body.end_targets and op == 71 and not overflow) else ())


def branch(keyword: Token, condition: ExprNode | None, body: Layout, *,
           inverted: bool = False, otherwise: Layout | None = None, step: Layout = EMPTY,
           locals_by_name=None, empty_arm: bool = False) -> Layout:
    """0xA9EE90, 0xA9F470, 0xA9E610 and 0xA9E830. Constant ifs are selected by the caller."""
    if not isinstance(keyword, Token):
        return UNKNOWN
    if body.entry_sensitive or (otherwise and otherwise.entry_sensitive):
        if body.entry_sensitive:
            body = _defer_sites(body, set(range(len(body.sites))), "loop_predecessor")
        if otherwise and otherwise.entry_sensitive:
            otherwise = _defer_sites(otherwise, set(range(len(otherwise.sites))), "loop_predecessor")
        return _unknown_branch(keyword, body, otherwise, "loop_predecessor")
    loop = keyword.text != "if"
    back_test = keyword.text == "do"
    test = True if condition is None else condition.loop_test()
    if empty_arm and not loop and condition is not None:
        # 0xA9EEF7 invokes the statement slot. A bare variable has no
        # side effects, but a call must still evaluate its arguments.
        from .lexer import TOK_LOCAL_VAR, TOK_GLOBAL_VAR
        if condition.sym and condition.sym.kind in (TOK_LOCAL_VAR, TOK_GLOBAL_VAR):
            return EMPTY
        # A9F1D0/A9F280 request a branch on the left and discard the
        # right. A fixed branch exit can still evaluate the left operand.
        # Leave that effect and its patches to the whole-unit record path.
        raw = condition.value_layout.raw
        if (condition.discard_barrier and condition.statement_layout is UNKNOWN
                and (condition.branch_truth is not None or (
                    raw and len(raw) == 4 and raw[0][0] in (5, 8) and raw[2][0] in (5, 8)
                    and raw[1][0] in (99, 100) and raw[3][0] == -7 and raw[1][1] is raw[3][1]))):
            return Layout(reason="empty_short_circuit_statement")
        return condition.statement_layout
    if (otherwise and body.last_opcode == 68 and body.encoded_bytes == WIDTH[68]
            and not body.sites and condition is not None and otherwise.straight_bytes
            and not otherwise.end_targets and not otherwise.guard):
        # AA3546 removes the unreachable jump after the void return.
        # The next scan can invert the test and eliminate the return jump.
        guarded = _guard(keyword, condition, body, inverted)
        if guarded:
            return guarded.then(otherwise)
    if loop and test is False and not back_test:
        # The unreachable body (including all its patches) is deleted.
        return Layout(reason="constant_loop_exit")
    if not loop and condition is not None and otherwise is None and body.transfer_prefix:
        measured = _prefixed_transfer(keyword, condition, body, inverted)
        if measured:
            return measured
    if (not loop and condition is not None and otherwise is None
            and (body.reason == "loop_transfer" or body.last_opcode == 68)):
        guarded = _guard(keyword, condition, body, inverted)
        if guarded:
            return guarded
    if (not loop and condition is not None and otherwise and otherwise.reason == "loop_transfer"
            and len(otherwise.sites) == 1 and otherwise.sites[0].keyword == "break"
            and body.straight_bytes and not body.sites and not body.store_local):
        # At the loop tail the false edge threads through the break, and
        # the then jump redirects straight to the loop head. AA3546 deletes
        # the now unreachable original break and old back edge.
        guarded = _guard(keyword, condition, otherwise, not inverted)
        if guarded and guarded.guard and not guarded.guard.more:
            exit_guard = replace(guarded.guard, required_tail=body.encoded_bytes, test=None)
            return replace(guarded, guard=exit_guard).then(body)
    if otherwise and (body.guard or otherwise.guard):
        from .layout_sequence import guarded_alternative
        return guarded_alternative(keyword, condition, body, otherwise, inverted)
    if loop and body.guard and back_test:
        return _unknown_branch(keyword, body, otherwise, "unresolved_loop_target")
    body = body.then(step)
    if body.join and not loop and otherwise and condition is not None:
        from .nested_arms import final_chain
        chain = final_chain(keyword, condition, body, otherwise, inverted)
        if chain is not None:
            return chain
    if body.join and (otherwise or (loop and not back_test)):
        # On the first visit a pending jump to an outer 71 is threaded
        # before the else-side instructions can fold and share a suffix.
        pending = body.join
        if (pending.early_return_copy or pending.early_thread) and not pending.folded:
            body = replace(body, join=replace(pending, shared=0))
        head = body.head
        body = replace(body.resolve_join(void_end=False), head=head)
    elif body.join and not loop and condition is not None:
        # A lone arm and its last nested if/else share a continuation.
        # Compute the two possible lengths once rather than exploring all
        # combinations again at every level of nesting.
        variants = []
        for at_return in (False, True):
            child = body.resolve_join(void_end=at_return)
            if child.encoded_bytes is None or (at_return and child.guard):
                return _unknown_branch(keyword, body, None, "nested_arm_join")
            outer = branch(keyword, condition, child, inverted=inverted)
            if outer.encoded_bytes is None or (at_return and outer.guard):
                return _unknown_branch(keyword, body, None, "nested_arm_join")
            variants.append(outer)
        from .arm_layout import before_immediate_return
        immediate = before_immediate_return(body)
        if immediate and immediate.encoded_bytes is not None and not immediate.guard:
            outer = branch(keyword, condition, immediate, inverted=inverted)
            if outer.encoded_bytes is not None and not outer.guard:
                variants.append(outer)
        ordinary = variants[0]
        return replace(ordinary, encoded_bytes=None, checked=0, overflow=None, end_targets=(), guard=None,
                       sites=_patch(keyword, None, "unknown_join").sites,
                       join=_Join(keyword, 0, 0, 0, child_outcomes=tuple(variants)))
    size = body.straight_bytes
    # A value return is opcode 69 or 110, not a jump to the void epilogue.
    if not loop and body.last_opcode in (69, 110):
        size = body.encoded_bytes
    if (not loop and otherwise is None and body.no_epilogue and body.last_opcode == 71
            and body.terminal_tail and not body.end_targets and not body.guard):
        # A loop's back edge terminates the true arm. The false edge still
        # owns a live continuation, so AA3546 cannot delete the successor.
        size = body.encoded_bytes
    if not loop and otherwise is None and body.last_opcode == 68 and (body.encoded_bytes or 0) > WIDTH[68]:
        # A nonempty prefix prevents inversion. The trailing jump to the
        # void return has an ordinary label after it, so AA2954 copies 68.
        size = body.encoded_bytes
    if loop and not back_test and body.end_targets and (not size or test is False):
        body = _defer_threaded(body)
        size = None
    if back_test and body.store_local:
        return _unknown_branch(keyword, body, otherwise, "store_before_branch")
    if (keyword.text == "while" and test is None and body.last_opcode in (69, 110)
            and body.encoded_bytes and not body.sites):
        # A9F52C emits the header *before* the test. AA3546 removes
        # the unreachable patch and 71 *after* a value-returning body.
        # The false edge still reaches whatever follows the loop.
        condition_test = _test(condition)
        if condition_test and not condition_test.value_sites:
            offsets, total, targets = condition_test.jumps(False, body.encoded_bytes)
            edges = _condition_edges(keyword, offsets)
            return Layout(WIDTH[108] + total + body.encoded_bytes, edges.checked, edges.overflow,
                          sites=edges.sites, first_opcode=108, end_targets=targets, tail=body.tail,
                          terminal_tail=True)
    if not size:
        return _unknown_branch(keyword, body, otherwise, body.reason or "empty_or_terminating_body")
    # AC9870 forwards an operator's +56 to its constant predicate.
    # A known exit alone (e.g. side_effect() || true) cannot suppress
    # evaluation. Only fold a proven constant with a known loop test.
    constant_test = (loop and condition is not None and not condition.sym
                     and condition.has_known_value() and test is not None)
    if condition is None or condition.literal or constant_test:
        if loop and test is True:
            # 0xAA3546 deletes unreachable opcodes after 71, including the
            # final void return if there is no exit label referenced by a break.
            return _pretest_loop(keyword, body, None, locals_by_name, step)
        if back_test and test is False and constant_test and not body.sites:
            # A9E610 still emits the loop marker, then exactly one body.
            header = ((108, None),)
            return Layout(WIDTH[108], first_opcode=108, last_opcode=108, raw=header, tail=header).then(body)
        return _unknown_branch(keyword, body, otherwise, "literal_condition")
    condition_test = _test(condition)
    if not condition_test:
        if loop and not back_test:
            body = _defer_threaded(body)
        return _unknown_branch(keyword, body, otherwise, "condition_encoding")
    prefix = condition_test.prefix
    head = condition_test.first or condition_test
    packed_test = not loop and 86 <= head.opcode <= 91
    opcode = condition_test.opcode ^ int(inverted or back_test)
    jump = WIDTH[opcode]
    if condition_test.value_sites and (loop or otherwise):
        return _unknown_branch(keyword, body, otherwise, "value_patch_in_condition")
    if otherwise is not None:
        from .arm_layout import two_arms
        return two_arms(keyword, condition_test, body, otherwise, inverted)
    if not loop:
        offsets, total, targets = condition_test.jumps(inverted, size)
        edge = _condition_edges(keyword, offsets)
        value_sites = condition_test.value_sites
        lead = len(value_sites)
        tail = body.tail
        if not tail and body.last_opcode == 68:
            tail = ((71, None),)
        if tail and len(tail) < 32 and sum(WIDTH[op] for op, _ in tail if op >= 0) == size:
            # A common tail cannot extend into the preceding branch patch.
            tail = ((opcode, None), *tail)
        guard = body.guard
        if guard:
            guard = replace(guard, index=lead + edge.checked + guard.index)
            # AA2954 can replace a nested break's 71 with the loop's exit
            # instruction. Every enclosing skip across that break changes
            # too. Earlier short-circuit edges to the true arm do not.
            if guard.copy_edges:
                crossing = tuple(lead + i - guard.index for i in targets)
                guard = replace(guard, copy_edges=crossing + guard.copy_edges)
        return Layout(total + size, lead + edge.checked + body.checked,
                      condition_test.value_overflow or edge.overflow or body.overflow,
                      sites=value_sites + edge.sites + body.sites,
                      end_targets=tuple(lead + i for i in targets) +
                                  tuple(lead + i + edge.checked for i in body.end_targets),
                      starts_packed_test=packed_test, first_opcode=_test_start(condition_test), leading_raw=getattr(head, "leading_raw", ()),
                      load_local=head.load_local, reload_pair=head.reload_pair,
                      terminal_tail=body.terminal_tail or body.last_opcode in RETURN_OPS,
                      breakpoint_before_return=body.breakpoint_before_return,
                      guard=guard, tail=tail)
    if back_test:
        before_test = WIDTH[108] + size
        offsets, test_size = condition_test.post_jumps(before_test)
        back = _condition_edges(keyword, offsets)
        return Layout(before_test + test_size, body.checked + back.checked, body.overflow or back.overflow,
                      opcode, sites=body.sites + back.sites, first_opcode=108)
    return _pretest_loop(keyword, body, condition_test, locals_by_name, step)


# Sequence assembly uses the immutable records and helpers above.
from .layout_sequence import sequence
