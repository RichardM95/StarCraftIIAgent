"""Ordered image layout and relocation for comparison with Build 98370.

Use only the raw record stream as input. No estimates from syntax summaries
or previous runs are admitted, including on incomplete emission.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from .bytecode import HEADER_BYTES, IMAGE_LIMIT, WIDTH
from .record_optimize import optimize
from .record_stream import Location, RecordLimit, RecordStream


FunctionKey = tuple[str, int]
_INITIALIZER = ("$GIStackInit", 0)


@dataclass(frozen=True, slots=True)
class FunctionPatch:
    """A surviving K4, in actual linker order. An undefined use stops the scan."""
    record: int
    instruction: int
    pc: int
    key: FunctionKey
    opcode: int
    index: int | None
    operand: int | tuple[int, int] | None
    source: Location | None


@dataclass(frozen=True, slots=True)
class LayoutReport:
    bytes: int | None
    last_instruction_offset: int | None
    offsets: tuple[int, ...]
    jumps: tuple[dict, ...]
    functions: dict[FunctionKey, int]
    error: str | None
    error_source: Location | None
    gaps: tuple[dict, ...]
    ordinals: dict[FunctionKey, int | None] = field(default_factory=dict)
    references: tuple[FunctionPatch, ...] = ()
    error_record: int | None = None
    definitions: dict[FunctionKey, Location | None] = field(default_factory=dict)

    @property
    def global_bytes(self) -> int | None:
        """Includes the header and the unconditional global epilogue."""
        return None if self.gaps else next(iter(self.functions.values()), self.bytes)

    def function_layouts(self) -> list[dict]:
        if self.bytes is None:
            return []
        rows = []
        ends = iter(self.functions.values())
        next(ends, None)
        for key, pc in self.functions.items():
            file, line, column = self.definitions[key] or ("", 0, 0)
            rows.append(dict(file=file, line=line, column=column, function=key[0],
                             bytes=next(ends, self.bytes) - pc))
        return rows

    def jump_sites(self, stream: RecordStream | None = None) -> list[dict]:
        """Report checked edges and, on request, remaining assigned PC differences."""
        rows = []
        for edge in self.jumps:
            file, line, column = edge["keyword_source"] or edge["source"] or ("", 0, 0)
            rows.append(dict(file=file, line=line, column=column, function=edge["function"],
                             keyword=edge["keyword"], offset=edge["offset"], reason=""))
        if (stream is None or self.gaps or not self.error_record
                or self.error not in ("e_jumpOutOfBounds", "e_undefFunction")):
            return rows
        # AA59D0 assigned every PC before AA0FC0 stopped. Read the suffix
        # without applying fixups or counting another checked relocation.
        owner = "<global>"
        suffix = False
        for i in stream.ids():
            if stream.kind[i] == 1:
                owner = stream.arg[i][0]
            elif i == self.error_record:
                suffix = True
            elif suffix and stream.kind[i] == 7:
                file, line, column = stream.keyword_sources.get(i) or stream.source[i] or ("", 0, 0)
                function = f"<global:{stream.global_names[i]}>" if i in stream.global_names else owner
                rows.append(dict(file=file, line=line, column=column, function=function,
                                 keyword=stream.keywords.get(i, ""), reason="", after_link_failure=True,
                                 offset=stream.pc[stream.target[i]] - stream.pc[stream.next[i]]))
        return rows


def _adjacent(s: RecordStream, patch: int) -> bool:
    j = s.next[patch]
    if s.op[j] != 71:
        return False
    label = s.next[j]
    while s.kind[label] == 2:
        if s.target[patch] == label:
            return True
        label = s.next[label]
    return False


def _assign(s: RecordStream, trace, complete_unit):
    """AA59D0 visits once. Do not rerun sharing after removing a K7/71 pair."""
    functions: dict[FunctionKey, int] = {}
    definitions = {}
    pc = HEADER_BYTES
    last = None
    excess = None
    i = s.next[0]
    while i:
        s.pc[i] = pc
        kind = s.kind[i]
        if kind == 0:
            last = pc
            if complete_unit:
                previous = s.kind[s.prev[i]]
                if (71 <= s.op[i] <= 100) != (previous == 7):
                    s.gap("jump_patch_operand", s.source[i])
                if s.op[i] in (64, 65, 120) and previous != 4:
                    s.gap("missing_function_patch", s.source[i])
            if pc >= IMAGE_LIMIT and excess is None:
                excess = i
            pc += WIDTH[s.op[i]]
        elif kind == 1:
            key = s.arg[i]
            if key in functions:
                s.gap("duplicate_function_key", s.source[i])
            functions[key] = pc
            definitions[key] = s.source[i]
        elif kind == 7 and _adjacent(s, i):
            j = s.next[i]
            if trace is not None:
                trace.append(dict(rule="adjacent", record=i, instruction=j,
                                  target=s.target[i], pc=pc, source=s.source[i]))
            s.remove(i)
            # The previous release may have retired the next label.
            following = s.next[j]
            s.remove(j)
            i = following
            continue
        i = s.next[i]
    return functions, definitions, pc, last, excess


def _ordinals(functions: dict[FunctionKey, int]) -> dict[FunctionKey, int | None]:
    # A9FFD0: registration inserts a synthetic global initializer only in a
    # nonempty function table. Equal offsets require hash iteration evidence.
    table = dict(functions)
    if table:
        table.setdefault(_INITIALIZER, HEADER_BYTES)
    result = {}
    previous = None
    for n, key in enumerate(sorted(table, key=table.get)):
        if previous is not None and table[key] == table[previous]:
            result[key] = result[previous] = None
        else:
            result[key] = n
        previous = key
    return result


def _incomplete(s: RecordStream) -> LayoutReport:
    return LayoutReport(None, None, (), (), {}, None, None, tuple(s.gaps))


def finalize(stream: RecordStream, *, trace: list[dict] | None = None) -> LayoutReport:
    """Layout an already optimized chain. The stream is consumed by fixups."""
    if not stream.gaps:
        stream.validate()
    return _relocate(stream, trace, complete_unit=False)


def _relocate(s: RecordStream, trace, *, complete_unit: bool) -> LayoutReport:
    """The caller or optimizer has already checked the post-rewrite chain."""
    if s.gaps:
        return _incomplete(s)
    functions, definitions, size, last, excess = _assign(s, trace, complete_unit)
    table = _ordinals(functions)
    jumps = []
    references = []
    global_names = s.global_names
    owner = "<global>"
    if complete_unit and (None in table.values() or last is None or
                          (functions and functions[next(reversed(functions))] > last)):
        s.gap("ambiguous_function_boundaries")

    def report(error=None, record=0):
        s.validate()
        return LayoutReport(None if s.gaps else size, None if s.gaps else last,
                            tuple(j["offset"] for j in jumps), tuple(jumps), functions,
                            error, s.source[record], tuple(s.gaps), table, tuple(references),
                            record or None, definitions)

    if s.gaps:
        return report()
    # AA0FC0 resolves in physical order. Jump and function patches compete.
    p = s.next[0]
    while p:
        j = s.next[p]
        if s.kind[p] == 1:
            owner = s.arg[p][0]
            p = j
        elif s.kind[p] == 7:
            destination = s.target[p]
            delta = s.pc[destination] - s.pc[j]
            edge = dict(patch=p, instruction=j, opcode=s.op[j], pc=s.pc[j],
                        target=destination, target_pc=s.pc[destination],
                        source=s.source[p], offset=delta,
                        function=f"<global:{global_names[p]}>" if p in global_names else owner,
                        keyword=s.keywords.get(p, ""), keyword_source=s.keyword_sources.get(p))
            jumps.append(edge)
            if trace is not None:
                trace.append(dict(rule="jump", **edge))
            if not -32768 <= delta <= 32767:
                return report("e_jumpOutOfBounds", p)
            # K7 owns the displacement. K0.arg keeps its non-jump payload.
            s.arg[p] = delta
            p = s.next[j]
        elif s.kind[p] == 4:
            key = s.arg[p]
            if s.kind[j] or s.op[j] not in (2, 64, 65, 120):
                s.gap("function_patch_operand", s.source[p])
                return report()
            if key not in table:
                references.append(FunctionPatch(p, j, s.pc[j], key, s.op[j], None, None, s.source[p]))
                return report("e_undefFunction", p)
            n = table[key]
            if n is None:
                s.gap("ambiguous_function_ordinal", s.source[p])
                return report()
            if s.op[j] == 2:
                # AA7090 reports 2874 natives. Literal references retain K4.
                s.arg[j] = n + 2874
            else:
                s.arg[j] = (n & 0xffff, s.arg[j][1]) if s.op[j] == 120 else n & 0xffff
                s.remove(p)
            references.append(FunctionPatch(p, j, s.pc[j], key, s.op[j], n, s.arg[j], s.source[p]))
            if trace is not None:
                trace.append(dict(rule="function", record=p, key=key, index=n,
                                  instruction=j, operand=s.arg[j], source=s.source[p]))
            p = s.next[j]
        else:
            p = j
    # AA1120 starts only after the entire relocation pass succeeds.
    if excess is not None:
        return report("e_scriptTooLarge", excess)
    return report()


def measure(stream: RecordStream, *, trace: list[dict] | None = None) -> LayoutReport:
    """Optimize, assign offsets and patch the complete input exactly once."""
    optimize(stream, trace=trace)
    return _relocate(stream, trace, complete_unit=False)


def _check_raw_unit(s: RecordStream) -> None:
    """Reject partial roots, damaged records and cross-root edges before rewrites."""
    if s.kind[0] != 8 or any(len(column) != len(s.kind) for column in (
            s.op, s.prev, s.next, s.arg, s.source, s.flag, s.target, s.refs, s.pc)):
        s.gap("record_columns")
        return
    owner = 0
    labels = {}
    for i in s.ids():
        kind = s.kind[i]
        source = s.source[i]
        if kind > 7 or s.pc[i] != -1 or (kind != 7 and s.target[i]):
            s.gap("invalid_raw_record", source)
            return
        if kind in (1, 4, 7) and not (isinstance(source, tuple) and len(source) == 3):
            s.gap("missing_patch_source", source)
            return
        if kind == 0:
            op = s.op[i]
            # A direct call or packed instruction here would bypass the K4
            # operand check and conceal a second use of the same stream.
            if op in (64, 65, 66, 67) or 76 <= op <= 98 or op >= 110:
                s.gap("preoptimized_instruction", source)
                return
            if s.arg[i] is not None and not isinstance(s.arg[i], int):
                s.gap("invalid_raw_operand", source)
                return
        if kind in (1, 4):
            key = s.arg[i]
            if not (isinstance(key, tuple) and len(key) == 2 and isinstance(key[0], str)
                    and key[0] and isinstance(key[1], int) and key != _INITIALIZER):
                s.gap("invalid_function_key", source)
                return
        if kind == 1:
            if s.kind[s.prev[i]] != 0 or s.op[s.prev[i]] != 68:
                s.gap("missing_root_epilogue", source)
                return
            owner = i
        elif kind in (2, 7):
            label = s.target[i] if kind == 7 else i
            if labels.setdefault(label, owner) != owner:
                s.gap("cross_root_jump", source)
                return
        elif kind in (3, 4):
            j = s.next[i]
            if s.kind[j] or s.op[j] != 2 or s.arg[j] != (0 if kind == 4 else s.arg[i]):
                s.gap("raw_function_patch_operand", source)
                return
    if s.kind[s.prev[0]] != 0 or s.op[s.prev[0]] != 68:
        s.gap("missing_root_epilogue", s.source[s.prev[0]])


def measure_unit(stream: RecordStream, *, trace: list[dict] | None = None) -> LayoutReport:
    """Consume one complete raw compilation. Invalid input never becomes a language error."""
    if stream.gaps:
        return _incomplete(stream)
    try:
        optimize(stream, trace=trace, check_raw=_check_raw_unit)
        return _relocate(stream, trace, complete_unit=True)
    except RecordLimit:
        stream.gap("optimizer_record_budget")
    except (MemoryError, RecursionError):
        stream.gap("record_layout_resources")
    except (ValueError, IndexError, KeyError, TypeError, OverflowError, AssertionError) as exc:
        stream.gap("record_integrity")
        stream.gaps[-1]["exception"] = type(exc).__name__
    return _incomplete(stream)
