"""Nested two-arm layouts whose inner exits encounter an enclosing jump."""
from __future__ import annotations

from dataclasses import replace

from . import optimizations
from .bytecode import WIDTH
from .jump_bounds import (Layout, _Guard, _Join, _condition_edges, _defer_sites,
                          _patch, _test, _test_start, _unknown_branch)
from .jump_conditions import TestLayout
from .lexer import Token


def _shared_array_exit(keyword, test, body, otherwise, inverted):
    """AA27ED can move the target of an inner jump onto an outer K7.

    Both raw stores must still be present and equal on the first visit.
    Only a complete short middle arm proves the AA26F4 revisit.
    """
    from .arm_layout import two_arms
    pending = body.join
    if (not pending.shared or pending.early_thread or pending.collapse or not body.tail
            or body.tail[-1][0] not in (28, 29, 30) or not otherwise.tail
            or body.tail[-1] != otherwise.tail[-1]):
        return None
    child = body.resolve_join(void_end=False)
    if not child.straight_bytes or child.end_targets or child.overflow:
        return None
    outer = two_arms(keyword, test, child, otherwise, inverted)
    parent = outer.join
    if not parent or parent.shared < pending.shared:
        return outer
    unresolved = "nested_shared_tail"
    if (pending.then_sites or pending.else_sites or parent.collapse or parent.void_alternative
            or parent.shared != pending.shared or not otherwise.raw or otherwise.raw[-1] != body.tail[-1]
            or any(op < 0 for op, _ in body.tail)):
        return _unknown_branch(keyword, body, otherwise, unresolved)
    remaining = pending.else_bytes - pending.shared
    # The cursor backs past a physical predecessor and up to five K0s.
    # Allow for a label just before the outer K7 and the inner 71 itself.
    if (remaining <= 0 or sum(WIDTH[op] for op, _ in body.tail) != pending.else_bytes
            or sum(WIDTH[op] for op, _ in body.tail[:3]) < remaining):
        return _unknown_branch(keyword, body, otherwise, unresolved)
    # The two 71s now point to the same shared suffix in the final arm.
    # AA2A2E moves the earlier edge over the outer 71 and the unshared
    # part of the final arm. No instruction changes width in this step.
    i = len(child.sites)
    edge = outer.sites[i]
    if edge.offset != WIDTH[71] + remaining or not edge.token:
        return _unknown_branch(keyword, body, otherwise, unresolved)
    delta = WIDTH[71] + parent.else_bytes - parent.shared
    moved = _patch(edge.token, edge.offset + delta, after_then=True)
    if moved.overflow:
        return _unknown_branch(keyword, body, otherwise, "nested_exit_overflows")
    return replace(outer, sites=outer.sites[:i] + moved.sites + outer.sites[i + 1:])


def final_chain(keyword, condition, body: Layout, otherwise: Layout, inverted: bool) -> Layout | None:
    """Two nested selectors immediately followed by a void function exit.

    Keep this as a pending outcome. An ordinary continuation requires a
    different set of patches and must not inherit the function-end answer.
    """
    pending = body.join
    if (not pending or pending.folded or pending.threaded
            or pending.else_guard or pending.arm_guards or body.guard or body.overflow):
        return None
    test = _test(condition)
    if not test or test.value_sites or test.prior:
        return None
    moved = _shared_array_exit(keyword, test, body, otherwise, inverted)
    if moved is not None:
        return moved
    terminal = otherwise.last_opcode == 68 and otherwise.encoded_bytes == 1 and not otherwise.sites
    nested = (otherwise.join and otherwise.join.child_outcomes
              and otherwise.join.child_outcomes[0].reason == "selector_continuation")
    if not terminal and not nested:
        if pending.then_tail and body.tail and 70 in (pending.then_tail[-1][0], body.tail[-1][0]):
            if not otherwise.tail or otherwise.tail[-1][0] == 70 or pending.shared:
                return _unknown_branch(keyword, body, otherwise, "nested_shared_breakpoint")
            return (_nested_join(keyword, test, body, otherwise, inverted) or
                    _unknown_branch(keyword, body, otherwise, "nested_breakpoint_target"))
        if pending.then_tail and (pending.early_return_copy or pending.then_tail[-1][0] == 64):
            return _nested_join(keyword, test, body, otherwise, inverted)
        return None
    if not pending.early_return_copy or not body.end_targets:
        return None
    child = body.resolve_join(void_end=True)
    if (not child.straight_bytes or child.guard or child.overflow or not child.end_targets
            or child.checked != len(child.sites)):
        return None
    if terminal:
        # AA3546 deletes the unreachable else jump. The scan restarts
        # (AA35C2/AA26F4), and AA2954 copies the final return into the
        # preceding then jump. The false edge still needs the original 68.
        offsets, total, targets = test.jumps(inverted, child.encoded_bytes + WIDTH[68])
        edge = _condition_edges(keyword, offsets)
        outcome = Layout(total + child.encoded_bytes + WIDTH[68], edge.checked + child.checked,
                         edge.overflow, sites=edge.sites + child.sites,
                         end_targets=targets)
        outcome = _redirect(outcome, tuple(len(offsets) + i for i in child.end_targets), WIDTH[68])
    else:
        other = otherwise.resolve_join(void_end=True)
        if not other.straight_bytes or other.overflow or other.checked != len(other.sites):
            return None
        offsets, total, _ = test.jumps(inverted, child.encoded_bytes + WIDTH[68])
        edge = _condition_edges(keyword, offsets)
        after = len(offsets) + len(child.sites)
        outcome = Layout(total + child.encoded_bytes + WIDTH[68] + other.encoded_bytes,
                         edge.checked + child.checked + other.checked, edge.overflow,
                         sites=edge.sites + child.sites + other.sites,
                         end_targets=tuple(after + i for i in other.end_targets))
        outcome = _redirect(outcome, tuple(len(offsets) + i for i in child.end_targets),
                            WIDTH[68] + other.encoded_bytes)
    if outcome.overflow or outcome.encoded_bytes is None:
        return None
    deferred = _patch(keyword, None, "selector_continuation")
    ordinary = replace(deferred, encoded_bytes=None, reason="selector_continuation")
    return Layout(join=_Join(keyword, 0, 0, 0, child_outcomes=(ordinary, outcome)),
                  sites=_patch(keyword, None, "unknown_join").sites,
                  starts_packed_test=86 <= test.opcode <= 91, first_opcode=_test_start(test),
                  leading_raw=test.leading_raw, load_local=test.load_local)


def _nested_join(keyword, test, body, otherwise, inverted):
    """A then-side join encounters the *outer* skip before its own else folds."""
    pending = body.join
    child = body.resolve_join(void_end=True)
    other = otherwise.resolve_join(void_end=True)
    if (not child.straight_bytes or child.guard or child.overflow or not child.tail
            or child.tail[-1][0] not in (64, 66, 70, 111, 112, 113, 114, 130, 131, 132, 133)
            or not other.straight_bytes or other.guard or other.overflow):
        return None
    # Both jumps see an unfused opposite arm and copy the return at AA2954.
    offsets, total, _ = test.jumps(inverted, child.encoded_bytes + WIDTH[68])
    first = _condition_edges(keyword, offsets)
    after = len(offsets) + len(child.sites)
    outcome = Layout(total + child.encoded_bytes + WIDTH[68] + other.encoded_bytes,
                     first.checked + child.checked + other.checked, first.overflow,
                     sites=first.sites + child.sites + other.sites,
                     end_targets=tuple(after + i for i in other.end_targets), tail=other.tail)
    outcome = _redirect(outcome, tuple(len(offsets) + i for i in child.end_targets),
                        WIDTH[68] + other.encoded_bytes)
    start = dict(first_opcode=_test_start(test), leading_raw=test.leading_raw,
                 starts_packed_test=86 <= test.opcode <= 91, load_local=test.load_local)
    ordinary = Layout(reason="nested_continuation")
    # A normal continuation leaves the inner 71 targeting the outer suffix.
    # Its tail must be compared with that suffix, never the inner else.
    alt = otherwise.resolve_join(void_end=False)
    size = pending.through_then - WIDTH[pending.condition.opcode]
    left = Layout(size, last_opcode=pending.then_tail[-1][0], tail=pending.then_tail)
    shared = optimizations.shared_tail(left, alt)
    if (alt.straight_bytes and not alt.guard and not alt.overflow and shared is not None
            and shared < min(size, alt.encoded_bytes) and not (shared and pending.then_sites)):
        inner = replace(body, join=replace(pending, shared=shared, collapse="")).resolve_join(void_end=False)
        if shared:
            index = len(inner.sites) - pending.else_sites - 1
            inner = replace(inner, end_targets=(index, *inner.end_targets))
        ordinary = threaded_then(keyword, test, inner, alt, inverted, None, start)
        if ordinary.join:
            ordinary = ordinary.resolve_join(void_end=False)
    if outcome.overflow or ordinary.overflow:
        return None
    return Layout(join=_Join(keyword, 0, 0, 0, child_outcomes=(ordinary, outcome)),
                  sites=_patch(keyword, None, "unknown_join").sites, tail=other.tail, **start)


def _redirect(result: Layout, indexes: tuple[int, ...], delta: int) -> Layout:
    """Move the selected inner exits from the end of then to the original join."""
    sites = list(result.sites)
    overflow = result.overflow
    for index in indexes:
        site = sites[index]
        if not site.token or site.offset is None:
            return _defer_sites(result, set(indexes), "nested_exit_target")
        edge = _patch(site.token, site.offset + delta)
        if edge.overflow and overflow:
            return _defer_sites(result, set(indexes), "nested_exit_overflows")
        overflow = overflow or edge.overflow
        sites[index] = edge.sites[0]
    return replace(result, sites=tuple(sites), overflow=overflow,
                   end_targets=tuple(sorted(indexes + result.end_targets)))


def threaded_then(keyword: Token, test: TestLayout, body: Layout, other: Layout, inverted: bool,
                  alternative: Layout | None, start: dict) -> Layout:
    """0xAA29F5 redirects incoming edges through the unconditional 71."""
    size = body.straight_bytes
    if (not size or not other.straight_bytes or body.guard or other.guard or body.overflow
            or other.overflow or not body.end_targets or test.value_sites):
        return _unknown_branch(keyword, body, other, "nested_exit_target")
    offsets, total, _ = test.jumps(inverted, size)
    last = body.tail[-1][0] if body.tail else body.last_opcode
    if alternative and last in (10, 69, 71, 94, 95, 96, 110, 134, 135):
        # This layer either drops the outer jump or fuses it into a store.
        # Only the inner else chain depends on the continuation. Both of its
        # layouts have already been resolved, so the work stays linear in
        # the number of combinations rather than doubling at each nesting.
        variants = tuple(threaded_then(keyword, test, body, arm, inverted, None, start)
                         for arm in (other, alternative))
        if any(v.encoded_bytes is None or v.overflow or v.guard for v in variants):
            return _unknown_branch(keyword, body, other, "nested_exit_target")
        return Layout(join=_Join(keyword, 0, 0, 0, child_outcomes=variants),
                      sites=_patch(keyword, None, "unknown_join").sites,
                      tail=other.tail if other.tail == alternative.tail else None,
                      **{**start, "reload_pair": None})
    if last in (69, 71, 94, 95, 96, 110):
        # With no incoming label left, 0xAA3546 removes the enclosing
        # unreachable 71 after a value return or a loop's own back edge.
        first = _condition_edges(keyword, offsets)
        base = len(first.sites)
        result = Layout(total + size + other.encoded_bytes,
                        first.checked + body.checked + other.checked, first.overflow,
                        other.last_opcode, sites=first.sites + body.sites + other.sites,
                        end_targets=tuple(base + len(body.sites) + i for i in other.end_targets),
                        tail=other.tail, **start)
        return _redirect(result, tuple(base + i for i in body.end_targets), other.encoded_bytes)

    folded = {10: 94, 134: 95, 135: 96}.get(last)
    if folded:
        # All incoming patches precede the store. They have already threaded
        # through 71 by the time AA420E sees the now adjacent store and jump.
        # The store becomes part of the new branch. Previously redirected
        # jumps must include only the net growth plus the entire else arm.
        delta = WIDTH[folded] - WIDTH[last]
        offsets, total, _ = test.jumps(inverted, size + delta)
        first = _condition_edges(keyword, offsets)
        across = _patch(keyword, WIDTH[folded] + other.encoded_bytes, after_then=True)
        index = len(first.sites) + len(body.sites)
        result = Layout(total + size + delta + other.encoded_bytes,
                        first.checked + body.checked + across.checked + other.checked,
                        first.overflow or across.overflow, other.last_opcode,
                        sites=first.sites + body.sites + across.sites + other.sites,
                        end_targets=(index, *(index + 1 + i for i in other.end_targets)),
                        tail=other.tail, **start)
        return _redirect(result, tuple(len(first.sites) + i for i in body.end_targets),
                         delta + other.encoded_bytes)

    # An ordinary trailing action still needs the jump. Its optimized tail
    # can match the else action on a later scan, after the inner edge was
    # redirected to the original join. Never move that edge to the shared code.
    if not body.tail or last not in (
            -6, 11, 12, 13, 14, 15, 31, 32, 33, 64, 66, 70, 111, 112, 113, 114, 130, 131, 132, 133,
            138, 139, 142, 143):
        return _unknown_branch(keyword, body, other, "nested_action_tail")
    shared = optimizations.shared_tail(body, other)
    if (shared is None or shared >= other.encoded_bytes or (shared and last in (31, 32, 33, 70, 138, 139, 142, 143)) or
            any(body.sites[i].offset is None or body.sites[i].offset <= shared + WIDTH[71]
                for i in body.end_targets)):
        return _unknown_branch(keyword, body, other, "nested_shared_tail")
    width = WIDTH[test.opcode]
    pending = _Join(keyword, width + size, other.encoded_bytes, total - width, len(other.sites),
                    shared, True, len(body.sites), test, inverted,
                    void_alternative=alternative, threaded=body.end_targets)
    return Layout(join=pending, last_opcode=other.last_opcode, checked=body.checked + other.checked,
                  sites=_patch(keyword, None, "unknown_join").sites + body.sites + other.sites,
                  end_targets=tuple(1 + len(body.sites) + i for i in other.end_targets),
                  tail=other.tail, **start)


def resolve_threaded(block: Layout, *, void_end: bool, immediate: bool = False) -> Layout:
    from .arm_layout import resolve_join
    pending = block.join
    resolved = resolve_join(replace(block, join=replace(pending, threaded=())),
                            void_end=void_end, immediate=immediate)
    marker = len(block.sites) - pending.else_sites - pending.then_sites - 1
    first = marker + 1 + len(pending.condition.prior)
    indexes = tuple(first + i for i in pending.threaded)
    if resolved.encoded_bytes is None or pending.prefix is None:
        return _defer_sites(resolved, set(indexes), "nested_exit_target")
    return _redirect(resolved, indexes, resolved.encoded_bytes - pending.prefix - pending.through_then)


def guard_else_return(keyword: Token, test: TestLayout, body: Layout, other: Layout, inverted: bool,
                      start: dict) -> Layout:
    """The false path redirects directly to the function exit via the else 71."""
    if (test.prior or test.value_sites or not body.straight_bytes or body.sites or body.store_local
            or other.encoded_bytes != WIDTH[68] or other.sites or other.last_opcode != 68):
        return _unknown_branch(keyword, body, other, "else_return_target")
    # AA3546 deletes the else jump. For a normal successor AA5A32 can
    # remove the then jump. A void end is revisited sooner at AA2954.
    width = WIDTH[test.opcode]
    distance = width + body.encoded_bytes
    guard = _Guard(keyword, "return", 0, distance, width, test=test, copy_at_end=distance)
    return Layout(test.prefix + width + body.encoded_bytes, last_opcode=body.last_opcode,
                  sites=_patch(keyword, None, "pending_return").sites,
                  guard=guard, tail=body.tail, **start)


def guarded_body(keyword, condition, body, otherwise, inverted):
    """Resolve a then action followed by an else-if that ends in else return."""
    test = _test(condition)
    guard = otherwise.guard
    # A trailing 'else return' leaves a jump to the adjacent continuation.
    # AA5A32 removes it only during linking. Its kind-7 patch is still a
    # barrier at AA2822, so the apparent last actions cannot share a suffix.
    shared = 0 if guard.copy_at_end is not None else optimizations.shared_tail(body, otherwise)
    if (not test or test.value_sites or not body.straight_bytes or body.sites or body.store_local
            or guard.transfer != "return" or guard.more or guard.index or len(otherwise.sites) != 1
            or not otherwise.straight_bytes or shared is None or shared >= body.encoded_bytes
            or shared >= guard.distance - guard.width):
        return _unknown_branch(keyword, body, otherwise, "nested_return_target")
    head = test.first or test
    total = test.jumps(inverted, body.encoded_bytes)[1]
    width = WIDTH[test.opcode]
    early = body.last_opcode in (66, 111, 112, 113, 114, 11, 12, 13, 14, 15, 130, 131, 132, 133)
    pending = _Join(keyword, width + body.encoded_bytes, otherwise.encoded_bytes,
                    total - width, else_sites=1, shared=shared, early_return_copy=early,
                    condition=test, inverted=inverted, else_guard=guard)
    return Layout(join=pending, sites=_patch(keyword, None, "unknown_join").sites + otherwise.sites,
                  first_opcode=_test_start(test), starts_packed_test=86 <= head.opcode <= 91,
                  leading_raw=head.leading_raw, load_local=head.load_local, reload_pair=head.reload_pair)
