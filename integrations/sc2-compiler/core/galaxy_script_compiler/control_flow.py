"""Paths that survive emission and the Build 98370 optimizer (0xAA3546).

The parser separately checks return requirements and unreachable-code warnings
on the original statements, before constant selection or instruction removal.
"""
from __future__ import annotations

from enum import Flag


class Flow(Flag):
    """Possible ways to leave a statement within the current loop."""

    STOP = 0  # return or a loop with no exit
    NEXT = 1
    BREAK = 2
    CONTINUE = 4

    @property
    def falls_through(self) -> bool:
        return self is Flow.NEXT or bool(self & Flow.NEXT)

    @property
    def reaches_iteration_end(self) -> bool:
        return self.falls_through or bool(self & Flow.CONTINUE)

    def then(self, following: Flow) -> Flow:
        if self is Flow.NEXT:
            return following
        if not self.falls_through:
            return self
        return (self & ~Flow.NEXT) | following

    def after_loop(self, test: bool | None, *, post_test: bool = False) -> Flow:
        # Only breaks in this loop count. A pre-test may skip the body entirely.
        if self & Flow.BREAK:
            return Flow.NEXT
        if test is not True and (not post_test or self.reaches_iteration_end):
            return Flow.NEXT
        return Flow.STOP
