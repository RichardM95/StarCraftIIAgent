"""Build 98370 record identities and mutation primitives for offline comparison.

IDs are append-only storage slots, never byte positions.  Slot 0 is K8,
the circular list sentinel and the null target for an unresolved K7.
The integer columns store links directly; operations and metadata use the
same ordering, including barriers that occupy no serialized bytes.
"""
from __future__ import annotations

from array import array
from collections import Counter
from collections.abc import Iterator
from typing import NamedTuple

from .bytecode import WIDTH

Location = tuple[str, int, int]


class FrozenRecord(NamedTuple):
    id: int
    kind: int
    op: int
    arg: object
    flag: int
    target: int
    refs: int
    prev: int
    next: int
    source: Location | None
    action: int
    request: str


FrozenRecords = tuple[FrozenRecord, ...]


def _immutable(value):
    if value is None or isinstance(value, (int, str)):
        return value
    if isinstance(value, tuple):
        return tuple(map(_immutable, value))
    raise ValueError("unexpected record payload")


class RecordLimit(Exception):
    """The caller's limit on allocated nodes, including deferred labels."""


class RecordStream:
    def __init__(self, *, max_records: int | None = None, trace: bool = False) -> None:
        self.max_records = max_records
        self.kind = bytearray([8])
        self.op = bytearray(1)
        self.flag = bytearray(1)
        self._linked = bytearray([1])
        self.prev = array("I", [0])
        self.next = array("I", [0])
        self.refs = array("I", [0])
        self.target = array("I", [0])
        self.pc = array("q", [-1])
        self.arg: list[object] = [None]
        self.source: list[Location | None] = [None]
        self.gaps: list[dict] = []
        self.keywords: dict[int, str] = {}
        self.keyword_sources: dict[int, Location] = {}
        self.global_names: dict[int, str] = {}
        self.actions = array("H", [0]) if trace else None
        self.requests = [""] if trace else None
        self.context = (0, "")

    def snapshot(self) -> FrozenRecords:
        """Freeze complete raw operands and adjacency before destructive rewriting."""
        if self.gaps:
            raise ValueError("cannot snapshot an incomplete stream")
        self.validate()
        return tuple(FrozenRecord(
            i, self.kind[i], self.op[i], _immutable(self.arg[i]), self.flag[i], self.target[i],
            self.refs[i], self.prev[i], self.next[i], _immutable(self.source[i]),
            self.actions[i] if self.actions is not None else 0,
            self.requests[i] if self.requests is not None else "")
            for i in self.ids())

    def prepend_suffix(self, first: int) -> None:
        """Place global initializers ahead of definitions without renumbering IDs."""
        if not first or not self.live(first):
            raise ValueError("suffix must start on a live record")
        last_before = self.prev[first]
        if last_before:
            start, last = self.next[0], self.prev[0]
            self.next[0], self.prev[first] = first, 0
            self.next[last], self.prev[start] = start, last
            self.next[last_before], self.prev[0] = 0, last_before

    def gap(self, reason: str, source: Location | None = None) -> None:
        self.gaps.append(dict(reason=reason, source=source))

    def ids(self) -> Iterator[int]:
        """Walk live records in logical order. Do not mutate during iteration."""
        i = self.next[0]
        while i:
            yield i
            i = self.next[i]

    def live(self, i: int) -> bool:
        return 0 <= i < len(self.kind) and self._linked[i] == 1

    def _allocate(self, kind: int, arg: object, source: Location | None) -> int:
        i = len(self.kind)
        if self.max_records is not None and i > self.max_records:
            raise RecordLimit("record_budget")
        self.kind.append(kind)
        self.op.append(0)
        self.flag.append(0)
        self._linked.append(0)
        self.prev.append(0)
        self.next.append(0)
        self.refs.append(0)
        self.target.append(0)
        self.pc.append(-1)
        self.arg.append(arg)
        self.source.append(source)
        if self.actions is not None:
            self.actions.append(self.context[0])
            self.requests.append(self.context[1])
        return i

    def _insert(self, i: int, before: int) -> int:
        if not self.live(before):
            raise ValueError("cannot insert before an unbound or retired record")
        left = self.prev[before]
        self.prev[i], self.next[i] = left, before
        self.next[left] = self.prev[before] = i
        self._linked[i] = 1
        return i

    def label(self, flag: int = 0, source: Location | None = None) -> int:
        """Allocate a deferred K2; it may acquire references before binding."""
        i = self._allocate(2, None, source)
        self.flag[i] = flag
        return i

    def _check_label(self, i: int) -> None:
        if i <= 0 or i >= len(self.kind) or self.kind[i] != 2 or self._linked[i] == 2:
            raise ValueError("expected an active or deferred label")

    def bind(self, label: int, before: int = 0) -> int:
        self._check_label(label)
        if self.live(label):
            raise ValueError("label already bound")
        return self._insert(label, before)

    def emit(self, op: int, arg: object = None, source: Location | None = None, before: int = 0) -> int:
        if not 0 <= op < len(WIDTH):
            raise ValueError("unknown opcode")
        i = self._allocate(0, arg, source)
        self.op[i] = op
        return self._insert(i, before)

    def mark(self, kind: int, arg: object = None, source: Location | None = None, before: int = 0) -> int:
        if kind not in (1, 3, 4, 5, 6):
            raise ValueError("use label, emit or jump for this kind")
        return self._insert(self._allocate(kind, arg, source), before)

    def jump(self, op: int, target: int, arg: object = None,
             source: Location | None = None, before: int = 0) -> int:
        """Insert a K7 / K0 pair. A zero target must be resolved before use."""
        if target:
            self._check_label(target)
        instruction = self.emit(op, arg, source, before)
        patch = self._insert(self._allocate(7, None, source), instruction)
        if target:
            self.redirect(patch, target)
        return patch

    def _release(self, label: int) -> None:
        self.refs[label] -= 1
        if not self.refs[label] and self.live(label):
            self.remove(label)

    def redirect(self, p: int, target: int) -> None:
        if not self.live(p) or self.kind[p] != 7:
            raise ValueError("only a live K7 can be redirected")
        self._check_label(target)
        old = self.target[p]
        if old != target:
            self.refs[target] += 1
            self.target[p] = target
            if old:
                self._release(old)

    def remove(self, i: int) -> None:
        """Detach one node, releasing a K7's target when its last edge goes."""
        if not i or not self.live(i) or self.refs[i]:
            raise ValueError("cannot remove sentinel, absent or referenced record")
        left, right = self.prev[i], self.next[i]
        self.next[left], self.prev[right] = right, left
        self._linked[i] = 2
        self.prev[i] = self.next[i] = 0
        if self.target[i]:
            self._release(self.target[i])
            self.target[i] = 0

    def move_before(self, i: int, before: int) -> None:
        if not i or not self.live(i) or not self.live(before):
            raise ValueError("move requires a live record and insertion point")
        if i == before or self.next[i] == before:
            return
        left, right = self.prev[i], self.next[i]
        self.next[left], self.prev[right] = right, left
        self._insert(i, before)

    def validate(self) -> None:
        """Audit an entire completed emission or rewrite, including live edges."""
        counts: Counter[int] = Counter()
        previous = length = 0
        linked, kind, prev, nxt, refs = self._linked, self.kind, self.prev, self.next, self.refs
        size = len(kind)
        i = nxt[0]
        while i:
            length += 1
            if length >= size or i >= size or linked[i] != 1 or prev[i] != previous:
                raise ValueError(f"invalid record chain at {i}")
            if kind[i] == 7:
                target = self.target[i]
                if (target >= size or linked[target] != 1 or kind[target] != 2
                        or nxt[i] >= size or kind[nxt[i]] != 0):
                    raise ValueError(f"unresolved or unpaired jump {i}")
                counts[target] += 1
            previous, i = i, nxt[i]
        if prev[0] != previous or linked.count(1) != length + 1:
            raise ValueError("disconnected record chain")
        for i, count in enumerate(refs):
            if count != counts.get(i, 0):
                raise ValueError(f"inconsistent reference count at {i}")
