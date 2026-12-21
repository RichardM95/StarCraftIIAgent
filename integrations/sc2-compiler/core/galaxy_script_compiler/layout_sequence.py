"""Compose two adjacent statement layouts, retaining unresolved patches."""
from __future__ import annotations

from dataclasses import replace

from . import optimizations
from .bytecode import WIDTH
from . import jump_bounds as edges


def _arm_without_guards(arm: edges.Layout) -> edges.Layout:
    if not arm.guard:
        return arm
    for branch in arm.guard.ordered():
        if branch.test and branch.distance == branch.width:
            # A terminal inverted conditional return has its own kind-7
            # patch. Its bytes cannot be moved to a common suffix.
            return replace(arm, guard=None, last_opcode=branch.test.opcode ^ 1)
    return replace(arm, guard=None)


def guarded_alternative(keyword, condition, body, otherwise, inverted):
    """A lone conditional return in the else arm still targets the epilogue.

    The then arm branches over the test. A patch record immediately before
    the final test excludes it from common-tail sharing (0xAA2815).
    """
    guard = otherwise.guard
    if (guard and not body.guard and guard.transfer == "return"
            and guard.distance > guard.width and not guard.index and not body.sites):
        from .nested_arms import guarded_body
        return guarded_body(keyword, condition, body, otherwise, inverted)
    test = edges._test(condition)
    if (guard and not body.guard and test and not test.value_sites and guard.transfer == "return" and not guard.more
            and guard.index == 0 and guard.distance == guard.width and len(otherwise.sites) == 1
            and body.straight_bytes and not body.sites and not body.store_local
            and body.last_opcode not in (None, 10, 134, 135)):
        head = test.first or test
        total = test.jumps(inverted, body.encoded_bytes)[1]
        width = WIDTH[test.opcode]
        pending = edges._Join(keyword, width + body.encoded_bytes, otherwise.encoded_bytes,
                              total - width, else_sites=1, condition=test,
                              inverted=inverted, else_guard=guard)
        return edges.Layout(join=pending,
                            sites=edges._patch(keyword, None, "unknown_join").sites + otherwise.sites,
                            first_opcode=edges._test_start(test), starts_packed_test=86 <= head.opcode <= 91,
                            leading_raw=head.leading_raw, load_local=head.load_local, reload_pair=head.reload_pair)
    # General nested return guards. Arm widths do not depend on pending
    # offsets. Let the normal arm optimizer decide their continuation.
    if (test and not test.value_sites and body.straight_bytes and (otherwise.straight_bytes or otherwise.join)
            and not body.end_targets and not body.overflow and not otherwise.overflow
            and all(g.transfer == "return" for arm in (body, otherwise)
                    if arm.guard for g in arm.guard.ordered())):
        from .arm_layout import two_arms
        plan = two_arms(keyword, test, _arm_without_guards(body), _arm_without_guards(otherwise), inverted)
        pending = plan.join
        if (pending and not pending.collapse and not pending.threaded and not pending.folded
                and not pending.else_guard and not (pending.arm_guards and guard)
                and (not pending.shared or all(g.distance - g.width >= pending.shared
                     for arm in (body, otherwise) if arm.guard for g in arm.guard.ordered()))):
            trailing = pending.arm_guards[1] if pending.arm_guards else guard
            return replace(plan, join=replace(pending, arm_guards=(body.guard, trailing)))
    return edges._unknown_branch(keyword, body, otherwise, "unresolved_loop_target")


def resolve_guarded_arms(layout: edges.Layout, void_end: bool) -> edges.Layout:
    """Preserve return targets across tail sharing, copying and nested joins."""
    from .arm_layout import resolve_join
    pending = layout.join
    resolved = resolve_join(layout, void_end=void_end)
    if resolved.encoded_bytes is None:
        return resolved
    alternative = pending.void_alternative if void_end else None
    else_bytes = alternative.encoded_bytes if alternative else pending.else_bytes
    split = len(resolved.sites) - (len(alternative.sites) if alternative else pending.else_sites)
    shared = 0 if void_end and pending.early_return_copy else pending.shared
    copied = void_end and not shared and not pending.folded
    width = WIDTH[68 if copied else (pending.folded or 71)]
    after = 0 if copied or pending.collapse else 1
    head = None
    for arm, start, following in (
            (pending.arm_guards[0], split - after - pending.then_sites, width + else_bytes - shared),
            (None if alternative else pending.arm_guards[1], split, 0)):
        if not arm:
            continue
        shifted = replace(arm, index=start + arm.index, distance=arm.distance + following)
        if head is None:
            head = shifted
        else:
            item = replace(shifted, index=shifted.index - head.index,
                           distance=shifted.distance - head.distance + head.width)
            head = replace(head, more=(head.more, item))
    result = replace(resolved, guard=head)
    return result.resolve_join(void_end=True) if void_end else result


def resolve_adjacent_join(layout: edges.Layout, void_end: bool) -> edges.Layout:
    """An earlier early exit crosses a join of as yet unknown width."""
    resolved = replace(layout, guard=None).resolve_join(void_end=void_end)
    if resolved.encoded_bytes is None:
        return resolved
    # While the join was pending, distance was relative to the block start.
    guard = replace(layout.guard, distance=layout.guard.distance + resolved.encoded_bytes)
    if resolved.guard:
        item = replace(resolved.guard, index=resolved.guard.index - guard.index,
                       distance=resolved.guard.distance - guard.distance + guard.width)
        guard = replace(guard, more=(guard.more, item))
    # Resolving the later join cannot change the instructions before this
    # earlier guard. AA4439 still sees that prefix when folding an iterator.
    result = replace(resolved, guard=guard, head=layout.head or resolved.head)
    return result.resolve_join(void_end=True) if void_end else result


def _repacked_prefix(left: edges.Layout, right: edges.Layout) -> int | None:
    """Re-run the optimizer across the store and the test's unfused operands.

    No label, jump or fused test opcode may be in the retained prefix.
    The comparison displacement then remains relative to the same branch.
    """
    if left.end_targets or not left.tail or not right.leading_raw or left.straight_bytes is None:
        return None
    store = left.tail[-1]
    if store[0] != left.last_opcode:
        return None
    separate = optimizations.layout(right.leading_raw)
    joined = optimizations.layout((store,) + right.leading_raw)
    if separate.encoded_bytes is None or joined.encoded_bytes is None or separate.sites or joined.sites:
        return None
    return left.encoded_bytes - WIDTH[store[0]] + joined.encoded_bytes - separate.encoded_bytes


def _packed_child_after_store(left: edges.Layout, right: edges.Layout) -> edges.Layout:
    """A nested statement has a different layout for each successor.

    0xAA424B consumes the first load before 124 can be formed. In each
    complete alternative the 7-byte packed test becomes 2 plus a 3-byte
    test. Store and store-reload both occupy 3 bytes. No later branch
    crosses the first comparison, so its own offset alone changes.
    """
    pending = right.join
    if (left.last_opcode == 10 and left.straight_bytes is not None and not left.end_targets
            and left.store_local not in ("", "*") and right.first_opcode == 4
            and right.load_local not in ("", "*") and pending.prefix == 0):
        outcomes = []
        delta = WIDTH[82] - WIDTH[90]
        for child in pending.child_outcomes:
            if child.encoded_bytes is None:
                outcomes.append(child)
                continue
            if (child.join or child.guard or child.overflow or not child.sites
                    or child.sites[0].token is not pending.keyword
                    or child.sites[0].offset is None or child.sites[0].offset < WIDTH[90]):
                break
            if left.store_local == right.load_local:
                edge = replace(child.sites[0], offset=child.sites[0].offset + delta)
                child = replace(child, encoded_bytes=child.encoded_bytes + WIDTH[2] + delta,
                                sites=(edge,) + child.sites[1:])
            outcomes.append(child)
        else:
            # The boundary is closed for this pair. No later generic reload
            # rule should consume the first operand a second time.
            return replace(right, join=replace(pending, child_outcomes=tuple(outcomes)),
                           first_opcode=128, load_local="", reload_pair=None,
                           starts_packed_test=False, leading_raw=())
    return edges._defer_sites(right, {0}, "nested_packed_join")


def _leading_reload(layout: edges.Layout) -> int | None:
    """Remember a load already consumed by a direct call before raw is dropped."""
    if layout.reload_pair is not None or not layout.load_local or not layout.raw or len(layout.raw) < 2:
        return layout.reload_pair
    first, call = layout.raw[:2]
    if first[1] != layout.load_local:
        return None
    return {(4, 65): 120, (4, 66): 111, (4, 67): 116, (6, 67): 117}.get((first[0], call[0]))


def _through_void_return(left: edges.Layout) -> edges.Layout:
    """AA2A2E sees K7/71 *before* AA2954 copies 68 over that jump.

    Keep the existing site identities. Their target is the original
    function epilogue, so each displacement must include the suffix.
    """
    sites = list(left.sites)
    guard = left.guard
    last = left.tail[-1][0] if left.tail else None
    for index in left.end_targets:
        site = sites[index]
        if site.offset is None or not site.token or last in (None, 10, 134, 135):
            return edges._defer_sites(left, set(left.end_targets), "possible_return_fold")
        # No instruction is inserted here. This is a relocation for an
        # existing branch, never a new conditional to fuse with the exit.
        shared = 0
        if last == 70:
            shared = (site.offset + WIDTH[68] if len(left.sites) == 1 and len(left.tail) >= 2
                      and 72 <= left.tail[-2][0] <= 93 else -1)
        item = edges._Guard(site.token, "return", index, site.offset, 0, shared_breakpoint=shared)
        if guard is None:
            guard = item
        else:
            relative = replace(item, index=index - guard.index,
                               distance=item.distance - guard.distance + guard.width)
            guard = replace(guard, more=(guard.more, relative))
        sites[index] = replace(site, offset=None, reason="pending_return")
    return replace(left, sites=tuple(sites), guard=guard, end_targets=(),
                   checked=left.checked - len(left.end_targets))


def shared_return(layout: edges.Layout) -> edges.Layout | None:
    """A one-op common tail before a return and before the epilogue.

    Only the single crossing edge case has sufficient source PCs here.
    The labels have already threaded when the final 70 moves. The new
    jump now targets the retained 70 just before the epilogue.
    """
    guard = layout.guard
    if (guard.more or guard.shared_breakpoint <= 0 or guard.index != 1 or
            len(layout.sites) != 2 or layout.overflow or layout.end_targets or
            layout.sites[0].offset is None or layout.sites[0].keyword != "if" or
            layout.sites[0].offset <= guard.shared_breakpoint):
        return None
    suffix = guard.distance - guard.shared_breakpoint
    if suffix < 2:
        return None
    delta = WIDTH[71] - WIDTH[68] - WIDTH[70]
    outer = edges._patch(layout.sites[0].token, layout.sites[0].offset + delta)
    inner = edges._patch(guard.token, guard.distance + delta)
    extra = edges._patch(guard.token, WIDTH[71] + suffix - WIDTH[70], after_then=True)
    return replace(layout, encoded_bytes=layout.encoded_bytes + delta, guard=None,
                   sites=outer.sites + inner.sites + extra.sites, checked=3,
                   overflow=outer.overflow or inner.overflow or extra.overflow)


def _loop_shared_tail(prefix: edges.Layout, loop: edges.Layout) -> edges.Layout:
    """AA27ED can move the loop target before a matching preheader suffix.

    The back edge source and destination both move by the same amount.
    Only exits crossing the shortened body require a new displacement.
    """
    if (not prefix.tail or prefix.end_targets or prefix.straight_bytes is None or
            not loop.encoded_bytes or loop.overflow):
        return loop
    tail = loop.loop_suffix
    if tail[-1] != prefix.tail[-1]:
        return loop
    common = optimizations.shared_tail(edges.Layout(loop.loop_body_size, last_opcode=tail[-1][0], tail=tail), prefix)
    if common is None:
        # The retained suffix is exhausted. AA27ED can continue past
        # labels, so a truncated match cannot certify an enclosing jump.
        return edges._defer_sites(loop, set(loop.end_targets), "unknown_loop_suffix")
    if not common:
        return loop
    if common == prefix.encoded_bytes:
        # K1 immediately before the first statement blocks sharing one
        # instruction. This projection is valid only at function entry.
        if not prefix.raw or prefix.sites or len(prefix.tail) < 1:
            return loop
        common -= WIDTH[prefix.tail[0][0]]
        loop = replace(loop, entry_sensitive=True)
    if not loop.end_targets:
        # No exit test in a literal-true loop. Even sharing the entire
        # body leaves 108 and the unconditional back edge (no inversion).
        return replace(loop, encoded_bytes=loop.encoded_bytes - common)
    if common == loop.loop_body_size:
        # AA2AC3 inverts the now adjacent conditional when moving the
        # entire body before the header. Preserve the surviving test.
        if len(loop.sites) != 2 or loop.end_targets != (0,):
            return edges._defer_sites(loop, set(range(len(loop.sites))), "shared_loop_body")
        first, back = loop.sites
        offset = back.offset + first.offset - WIDTH[71] - common
        patch = edges._patch(first.token, offset)
        return replace(loop, encoded_bytes=loop.encoded_bytes - common - WIDTH[71], sites=patch.sites,
                       checked=1, end_targets=(), overflow=patch.overflow, terminal_tail=False,
                       last_opcode=None, tail=None)
    sites = list(loop.sites)
    for index in loop.end_targets:
        site = sites[index]
        if site.offset is None or site.offset <= common:
            return loop
        sites[index] = replace(site, offset=site.offset - common)
    return replace(loop, encoded_bytes=loop.encoded_bytes - common, sites=tuple(sites))


def sequence(self: edges.Layout, other: edges.Layout) -> edges.Layout:
    if other.encoded_bytes == 0 and not other.sites and not other.raw:
        return self
    if self.encoded_bytes == 0 and not self.sites and not self.raw:
        return other
    if other.entry_sensitive:
        other = edges._defer_sites(other, set(range(len(other.sites))), "loop_predecessor")
    elif other.loop_suffix:
        other = _loop_shared_tail(self, other)
    if (self.encoded_bytes and not self.overflow and not self.join and
            other.last_opcode == 68 and other.encoded_bytes == WIDTH[68] and not other.sites):
        if self.end_targets:
            self = _through_void_return(self)
            if self.terminal_tail:
                # No fallthrough reaches this 71 once its incoming references
                # have been redirected. AA3546 deletes it before AA2954.
                return self
        elif self.guard and any(g.transfer == "return" and g.distance == g.width
                                for g in self.guard.ordered()):
            return edges._defer_sites(self, {g.index for g in self.guard.ordered()}, "return_target")
    head = self.head
    if not head and self.tail and self.raw and len(self.raw) <= 32:
        head = self.tail[:4]
    if self.store_local and other.raw:
        combined = optimizations.combine(self, other)
        if combined is not None:
            if self.guard and combined.encoded_bytes is not None:
                distance = self.guard.distance + combined.encoded_bytes - self.encoded_bytes
                return replace(combined, guard=replace(self.guard, distance=distance))
            return combined
    if (self.end_targets and other.reason == "loop_transfer" and other.sites
            and other.sites[0].keyword in ("break", "continue")):
        return edges._defer_threaded(self).then(other)
    # The join is the next statement's first instruction. 0xAA2954 copies
    # returns, 0xAA29F5 threads unconditional branches. No other visible
    # opcode changes a plain forward edge, even if later patches exist.
    if (self.join and not self.guard and other.last_opcode == 110
            and other.encoded_bytes == WIDTH[110] and not other.sites):
        from .arm_layout import before_immediate_return
        resolved = before_immediate_return(self)
        if resolved is not None:
            return resolved.then(other)
    if self.join and other.first_opcode not in (None, 68, 69, 71, 110) and (
            other.encoded_bytes or other.join) and not (
            other.last_opcode == 110 and other.encoded_bytes == WIDTH[110]):
        return self.resolve_join(void_end=False).then(other)
    if (other.join and other.join.child_outcomes and other.starts_packed_test and
            (self.last_opcode == 10 and self.store_local or self.encoded_bytes is None)):
        other = _packed_child_after_store(self, other)
    if other.starts_packed_test and ((self.last_opcode == 10 and self.store_local) or
            (self.encoded_bytes is None and self.last_opcode is None)):
        if not (self.last_opcode == 10 and self.store_local not in ("", "*")
                and other.reload_pair == 124 and other.load_local not in ("", "*")
                and not self.end_targets):
            other = edges._defer_sites(other, {0}, "possible_store_load_fold")
    # 0xAA420E, 0xAA424B, 0xAA42AF: local stores may merge with
    # a following unconditional jump or a reload of that same local.
    unsafe_store = self.store_local and (other.first_opcode is None or
                    (self.last_opcode, other.first_opcode) in ((10, 4), (12, 6), (10, 71), (134, 71), (135, 71)))
    prefix = self.straight_bytes
    if self.store_local and self.last_opcode in (10, 12) and other.first_opcode == 2 and other.leading_raw:
        # A constant address followed by an indirect read becomes a local
        # load. The optimizer walks back to the preceding store (0xAA26F4).
        prefix = _repacked_prefix(self, other)
    if unsafe_store:
        reload = (self.last_opcode, other.first_opcode)
        combined = {(10, 4): 128, (12, 6): 129}.get(reload)
        if combined and other.leading_raw and other.reload_pair is None:
            prefix = _repacked_prefix(self, other)
        elif not combined or not other.load_local or "*" in (self.store_local, other.load_local):
            prefix = None
        elif self.store_local == other.load_local and prefix is not None:
            prefix += WIDTH[combined] - WIDTH[self.last_opcode] - WIDTH[other.first_opcode]
            # AA4245 consumes the load before it can fuse with its consumer.
            # Recover the unfused call width even after losing the raw suffix.
            if other.reload_pair in (111, 116, 117, 120):
                prefix += WIDTH[other.first_opcode] + WIDTH[67] - WIDTH[other.reload_pair]
            elif other.reload_pair == 123:
                prefix += 2 * WIDTH[4] - WIDTH[123]
            elif other.reload_pair == 124:
                delta = WIDTH[82] - WIDTH[90]
                prefix += WIDTH[4] + WIDTH[2]
                first = other.sites[0]
                if other.join and first.reason == "unknown_join":
                    # The 3-byte comparison now starts after an unfused
                    # immediate. Its displacement excludes that immediate.
                    pending = other.join
                    test = pending.condition
                    if test and test.prior:
                        before, op, target = test.prior[0]
                        prior = ((before, {86: 80, 87: 81, 88: 84, 89: 85, 90: 82, 91: 83}[op], target),)
                        test = replace(test, prior=prior + test.prior[1:])
                        prefix += delta
                        pending = replace(pending, condition=test)
                    else:
                        pending = replace(pending, through_then=pending.through_then + delta)
                    other = replace(other, join=pending)
                else:
                    prefix += delta
                    if other.guard and other.guard.index == 0:
                        other = replace(other, guard=replace(other.guard,
                                        distance=other.guard.distance + delta, width=other.guard.width + delta,
                                        copy_at_end=(other.guard.copy_at_end + delta
                                                     if other.guard.copy_at_end is not None else None)))
                    elif first.offset is not None:
                        adjusted = replace(first, offset=first.offset + delta)
                        sites = (adjusted,) + other.sites[1:]
                        overflow = other.overflow
                        # Removing 124 can bring the first branch back inside
                        # the signed range. Preserve any later independent error.
                        if first.offset > 32767 and first.token:
                            overflow = None
                            for site in sites:
                                if site.offset is not None and not -32768 <= site.offset <= 32767 and site.token:
                                    overflow = edges.Overflow(site.token, site.offset)
                                    break
                        other = replace(other, sites=sites, overflow=overflow)
    size = prefix + other.encoded_bytes if prefix is not None and other.encoded_bytes is not None else None
    if not self.sites and not other.sites:
        if size is not None:
            tail = other.tail
            if tail and self.tail and not unsafe_store and len(tail) < 32:
                tail = (self.tail + tail)[-32:]
            raw = None
            if self.raw and other.raw and len(self.raw) + len(other.raw) <= optimizations.RAW_LIMIT:
                raw = self.raw + other.raw
            return edges.Layout(size, last_opcode=other.last_opcode, raw=raw, head=head,
                          first_opcode=self.first_opcode, store_local=other.store_local,
                          load_local=self.load_local, reload_pair=_leading_reload(self),
                          breakpoint_before_return=(other.last_opcode == 68 and
                              other.encoded_bytes == WIDTH[68] and self.last_opcode == 70 and
                              (self.encoded_bytes == WIDTH[70] or bool(self.tail and
                               len(self.tail) > 1 and self.tail[-2][0] >= 0))),
                          tail=tail if not unsafe_store else None)
        return self if self.reason else other if other.reason else edges.UNKNOWN
    join = other.join
    guard = edges.shift_layout_guards(self, other, size) if self.guard or other.guard else None
    if join:
        total = prefix + join.prefix if prefix is not None and join.prefix is not None else None
        join = replace(join, prefix=total)
        if total is not None and (self.guard or other.guard):
            # The pending RHS measures early exits relative to its *start*.
            # Prefixing declarations must preserve both patch sets, just as
            # appending a join to a block with pending exits does.
            guard = edges.shift_layout_guards(self, other, self.encoded_bytes)
            guard = replace(guard, distance=guard.distance - self.encoded_bytes)
    issue = self.reason or ("prefixed_transfer" if other.reason == "loop_transfer" else other.reason)
    if not issue and size is None and not join:
        issue = "unknown_join" if self.join else "store_boundary" if unsafe_store else "statement_boundary"
    # A leading reload only rewrites the test operands. A retained suffix
    # after its branch cannot cross the kind-7 patch before that branch.
    separate_tail = other.sites and not other.raw and other.tail
    tail = other.tail if separate_tail or not unsafe_store else None
    if (tail and self.tail and not unsafe_store and not self.end_targets
            and not other.sites and other.raw and len(tail) < 32):
        tail = (self.tail + tail)[-32:]
    adjacent = ()
    if size is not None and not guard and not join:
        if self.breakpoint_before_return and self.terminal_tail and other == edges.BREAKPOINT:
            adjacent = self.end_targets
        elif other.adjacent_return_edges:
            adjacent = tuple(len(self.sites) + i for i in other.adjacent_return_edges)
    return edges.Layout(size, self.checked + other.checked, self.overflow or other.overflow,
                  other.last_opcode, join, self.sites + other.sites,
                  issue,
                  tuple(len(self.sites) + i for i in other.end_targets), self.starts_packed_test,
                  self.first_opcode, other.store_local, self.load_local, _leading_reload(self),
                  tail=tail, no_epilogue=other.no_epilogue,
                  guard=guard, head=head, leading_raw=self.leading_raw,
                  adjacent_return_edges=adjacent, breakpoint_before_return=other.breakpoint_before_return,
                  terminal_tail=other.terminal_tail, entry_sensitive=self.entry_sensitive or other.entry_sensitive)
