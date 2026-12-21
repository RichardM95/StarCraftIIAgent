"""Build 98370 two-arm branches and join-target selection."""
from __future__ import annotations

from dataclasses import replace

from . import optimizations
from .bytecode import WIDTH
from .jump_bounds import Layout, _Join, _condition_edges, _patch, _test_start, _unknown_branch
from .jump_conditions import TestLayout
from .lexer import Token


def two_arms(keyword: Token, condition_test: TestLayout, body: Layout,
             otherwise: Layout, inverted: bool) -> Layout:
    size = body.encoded_bytes if body.last_opcode in (69, 110) else body.straight_bytes
    if not size:
        return _unknown_branch(keyword, body, otherwise, "empty_or_terminating_body")
    head = condition_test.first or condition_test
    start = dict(starts_packed_test=86 <= head.opcode <= 91,
                 first_opcode=_test_start(condition_test), load_local=head.load_local,
                 reload_pair=head.reload_pair, leading_raw=getattr(head, "leading_raw", ()))
    jump = WIDTH[condition_test.opcode ^ int(inverted)]
    if otherwise.join and otherwise.join.else_guard:
        return _unknown_branch(keyword, body, otherwise, "nested_return_target")
    if otherwise.last_opcode == 68 and otherwise.encoded_bytes == 1 and not otherwise.sites:
        from .nested_arms import guard_else_return
        return guard_else_return(keyword, condition_test, body, otherwise, inverted, start)
    if body.last_opcode in (69, 110) and (otherwise.encoded_bytes or otherwise.join) and not otherwise.no_epilogue:
        # The unconditional jump after a value return is unreachable.
        # The else label is still referenced by the condition.
        offsets, total, _ = condition_test.jumps(inverted, size)
        edge = _condition_edges(keyword, offsets)
        inner = otherwise.join
        if inner and inner.prefix is not None:
            inner = replace(inner, prefix=total + size + inner.prefix)
        return Layout(None if inner else total + size + otherwise.encoded_bytes,
                      edge.checked + body.checked + otherwise.checked,
                      edge.overflow or body.overflow or otherwise.overflow,
                      otherwise.last_opcode, sites=edge.sites + body.sites + otherwise.sites,
                      end_targets=tuple(len(offsets) + len(body.sites) + i for i in otherwise.end_targets),
                      store_local=otherwise.store_local, tail=otherwise.tail, join=inner,
                      terminal_tail=otherwise.terminal_tail, **start)
    if otherwise.last_opcode in (69, 110) and otherwise.encoded_bytes and not otherwise.sites:
        # Only the else path returns. The then branch reaches the continuation,
        # so the complete if/else is not a function terminator.
        otherwise = replace(otherwise, last_opcode=None, terminal_tail=True)
    alternative = immediate_alternative = None
    if otherwise.join:
        # The last else owns the same continuation as its enclosing else-if.
        # Collapse each nested pair once per continuation, without a recursive
        # walk over all combinations and without assuming a void epilogue.
        alternative = otherwise.resolve_join(void_end=True)
        immediate_alternative = before_immediate_return(otherwise)
        otherwise = otherwise.resolve_join(void_end=False)
        if alternative.straight_bytes is None or alternative.overflow:
            return _unknown_branch(keyword, body, otherwise, "nested_arm_join")
    if body.end_targets:
        from .nested_arms import threaded_then
        return threaded_then(keyword, condition_test, body, otherwise, inverted, alternative, start)
    if not otherwise.straight_bytes or otherwise.overflow or body.overflow:
        return _unknown_branch(keyword, body, otherwise, "unresolved_arm_tails")
    # 0xAA420E, 0xAA4347 and 0xAA4306 run before the patch can be
    # copied from a return or moved over a common suffix. A fused jump
    # starts at the former store, not after the former store.
    fused = {10: 94, 134: 95, 135: 96}.get(body.last_opcode)
    if fused is not None and alternative is None:
        span = size - WIDTH[body.last_opcode] + WIDTH[fused]
        offsets, total, _ = condition_test.jumps(inverted, span)
        edge = _condition_edges(keyword, offsets)
        across = _patch(keyword, WIDTH[fused] + otherwise.encoded_bytes, after_then=True)
        target = len(offsets) + len(body.sites)
        return Layout(total + span + otherwise.encoded_bytes,
                      edge.checked + body.checked + across.checked + otherwise.checked,
                      edge.overflow or across.overflow, otherwise.last_opcode,
                      sites=edge.sites + body.sites + across.sites + otherwise.sites,
                      end_targets=(target, *(target + 1 + i for i in otherwise.end_targets)), tail=otherwise.tail,
                      **start)
    # 0xAA283B moves the join label backwards over equal instructions.
    # The remaining jump targets the shared code, not the function exit.
    shared = 0 if fused else optimizations.shared_tail(body, otherwise)
    if shared is None:
        return _unknown_branch(keyword, body, otherwise, "unresolved_arm_tails")
    if shared and body.sites:
        # AA29F5 can redirect a test when moving the entire code after its
        # target. Require at least one untouched instruction in this suffix.
        straight = 0
        for op, _ in reversed(body.tail or ()):
            if op < 0 or 71 <= op <= 100:
                break
            straight += WIDTH[op]
        # A pending return still points to the function epilogue. It cannot
        # enter the moved suffix. Its displacement is adjusted separately
        # by resolve_guarded_arms once the join has been resolved.
        anchored_guard = (body.sites[-1].reason == "pending_return" and
                          any(71 <= op <= 100 for op, _ in body.tail or ()))
        if shared > straight or (shared == straight and not anchored_guard):
            return _unknown_branch(keyword, body, otherwise, "shared_test_target")
    collapse = "then" if shared == size else "else" if shared == otherwise.encoded_bytes else ""
    if collapse == "then" and len(condition_test.prior) > 1:
        # Keep trees with multiple potential entries conservative until
        # the ordering of all patch and label removals has been checked.
        if any(target == (-2 if inverted else -1) for _, _, target in condition_test.prior):
            return _unknown_branch(keyword, body, otherwise, "label_at_shared_arm")
    # If the then arm already ends in a folded statement call, the
    # still-raw 62 at the end of else cannot match it at the first visit.
    early = body.last_opcode in (66, 111, 112, 113, 114, 11, 12, 13, 14, 15, 130, 131, 132, 133)
    # A global array store can acquire its base offset from a preceding
    # address fold. At the first K7 visit only the then side has folded.
    # If this jump can thread or copy now, it cannot later share the
    # equal suffix produced by folding the else side.
    early_thread = bool(shared and body.last_opcode in (31, 32, 33) and body.tail and otherwise.raw
                        and otherwise.raw[-1][0] == body.last_opcode and body.tail[-1] != otherwise.raw[-1])
    _, total, _ = condition_test.jumps(inverted, size)
    through = jump + size - (WIDTH[body.last_opcode] if fused else 0)
    pending = _Join(keyword, through, otherwise.straight_bytes, total - jump,
                    else_sites=len(otherwise.sites), shared=shared, early_return_copy=early, early_thread=early_thread,
                    then_sites=len(body.sites), condition=condition_test, inverted=inverted,
                    folded=fused or 0, void_alternative=alternative,
                    collapse=collapse, immediate_alternative=immediate_alternative, then_tail=body.tail or (),
                    arm_guards=(None, otherwise.guard) if otherwise.guard else ())
    return Layout(join=pending, last_opcode=otherwise.last_opcode, terminal_tail=otherwise.terminal_tail,
                  sites=_patch(keyword, None, "unknown_join").sites + body.sites + otherwise.sites,
                  checked=body.checked + otherwise.checked, tail=otherwise.tail,
                  store_local=otherwise.store_local if shared else "",
                  end_targets=tuple(i + 1 + len(body.sites) for i in otherwise.end_targets), **start)


def before_immediate_return(layout: Layout) -> Layout | None:
    """The first visit sees a load (2). Only a later visit may copy 110."""
    if not layout.join or layout.join.arm_guards or layout.join.else_guard:
        return None
    if layout.join.child_outcomes:
        return layout.resolve_child(2) if len(layout.join.child_outcomes) == 3 else None
    alt = layout.join.immediate_alternative
    if layout.join.void_alternative and (not alt or alt.straight_bytes is None or alt.overflow):
        return None
    return resolve_join(layout, void_end=False, immediate=True)


def resolve_join(self: Layout, *, void_end: bool, immediate: bool = False) -> Layout:
    pending = self.join
    if not pending:
        return self
    if pending.threaded:
        from .nested_arms import resolve_threaded
        return resolve_threaded(self, void_end=void_end, immediate=immediate)
    # 0xAA2954 copies a return over the unconditional jump to it.
    shared = 0 if void_end and pending.early_return_copy else pending.shared
    copy_return = (void_end or immediate) and not shared and not pending.folded
    collapse = pending.collapse if shared else ""
    # AA2B4D inverts the adjacent test and removes 71 if the entire
    # first arm moved. AA5A32 removes 71 if the target is its successor.
    jump_op = (110 if immediate else 68) if copy_return else (pending.folded or 71)
    width = 0 if collapse else WIDTH[jump_op]
    alternative = pending.void_alternative if void_end else pending.immediate_alternative if immediate else None
    else_bytes = alternative.encoded_bytes if alternative else pending.else_bytes
    first_span = pending.through_then - shared + width
    farther = else_bytes - shared if collapse == "then" else 0
    if pending.condition and pending.condition.prior:
        offsets, _, _ = pending.condition.jumps(pending.inverted, first_span - WIDTH[pending.condition.opcode])
        if farther:
            # AA29F5 first redirects the short-circuit path entering then
            # through 71. Only then can AA2B4D invert the final test.
            if pending.condition.prior[0][2] == (-2 if pending.inverted else -1):
                offsets = (offsets[0] + farther, *offsets[1:])
            offsets = (*offsets[:-1], offsets[-1] + farther)
        first = _condition_edges(pending.keyword, offsets)
    else:
        first = _patch(pending.keyword, first_span + farther)
    across = None if copy_return or collapse else _patch(pending.keyword, width + else_bytes - shared, after_then=True)
    size = (None if pending.prefix is None else
            pending.prefix + pending.through_then - shared + width + else_bytes)
    marker = len(self.sites) - pending.else_sites - pending.then_sites - 1
    after = marker + 1 + pending.then_sites
    tail_sites = alternative.sites if alternative else self.sites[after:]
    sites = (self.sites[:marker] + first.sites + self.sites[marker + 1:after]
             + (across.sites if across else ()) + tail_sites)
    target = marker + len(first.sites) + pending.then_sites
    targets = () if copy_return or shared else (target,)
    checked = self.checked + first.checked + int(across is not None)
    if alternative:
        checked += alternative.checked - sum(site.offset is not None for site in self.sites[after:])
        targets += tuple(len(sites) - len(tail_sites) + i for i in alternative.end_targets)
    else:
        targets += tuple(i + len(sites) - len(self.sites) for i in self.end_targets)
    guard = pending.else_guard
    result = Layout(size, checked, self.overflow or first.overflow or (across.overflow if across else None),
                    self.last_opcode, sites=sites, reason=self.reason,
                    end_targets=targets, leading_raw=self.leading_raw, tail=self.tail,
                    terminal_tail=alternative.terminal_tail if alternative else self.terminal_tail,
                    guard=replace(guard, index=len(sites) - 1) if guard else None,
                    store_local=self.store_local if shared else "",
                    starts_packed_test=self.starts_packed_test, first_opcode=self.first_opcode,
                    load_local=self.load_local, reload_pair=self.reload_pair)
    return result.resolve_join(void_end=True) if void_end and guard else result
