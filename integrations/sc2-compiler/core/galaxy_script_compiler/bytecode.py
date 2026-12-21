"""Build 98370 instruction widths and the serialization limit at 0xAA1480."""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .compiler import ExprNode
    from .jump_bounds import Layout
    from .typesys import GType


# RVA 0x4C1C4E0, shared by the linker (0xAA59D0) and writer (0xAA1120).
WIDTH = {
    0: 1, 1: 1,  # null handle, empty string
    2: 5, 3: 4,  # immediate / string pool reference
    4: 3, 5: 3, 6: 3,  # load local int / byte / handle
    7: 4, 8: 4, 9: 4,  # load global int / byte / handle
    10: 3, 11: 3, 12: 3,  # store local int / byte / handle
    13: 4, 14: 4, 15: 4,  # store global int / byte / handle
    16: 1, 17: 1, 18: 1,  # arithmetic, bitwise, logical negation
    19: 3, 20: 3, 21: 3, 22: 4, 23: 4, 24: 4, 25: 2, 26: 2, 27: 2,
    28: 3, 29: 3, 30: 3, 31: 4, 32: 4, 33: 4, 34: 2, 35: 2, 36: 2,
    37: 1, 38: 4, 42: 1,  # add / add signed 24-bit immediate / subtract
    39: 1, 40: 1, 41: 2, 43: 1, 44: 1, 45: 1, 46: 1, 47: 1, 48: 1,
    49: 1, 50: 1, 51: 1, 52: 1, 53: 1, 55: 1, 56: 1, 58: 1, 59: 1,
    54: 1, 57: 1, 60: 1, 61: 1,  # integer equality, inequality, greater, greater or equal
    62: 1, 63: 1,
    64: 3, 65: 3,  # direct user call, result discarded / kept
    66: 3, 67: 3,  # direct native call, result discarded / kept
    68: 1, 69: 1,  # void / value return
    70: 1,    # breakpoint
    71: 3,    # unconditional branch
    72: 3, 73: 3,   # conditional branches
    74: 3, 75: 3, 76: 3, 77: 3, 78: 6, 79: 6,  # fused comparisons
    80: 3, 81: 3, 82: 3, 83: 3, 84: 3, 85: 3,
    86: 7, 87: 7, 88: 7, 89: 7, 90: 7, 91: 7,
    92: 5, 93: 5,   # fused local byte load and branch
    94: 5, 95: 7, 96: 7, 97: 7, 98: 6,
    99: 3, 100: 3, 101: 3, 102: 3, 103: 5, 104: 5, 105: 5, 106: 1, 107: 3,
    108: 1,   # loop header
    109: 1,
    110: 2,   # return signed byte immediate
    111: 5, 112: 6,  # local or global int load and native call
    113: 7, 114: 6,  # small immediate or null plus opcode 112
    115: 6, 116: 5, 117: 5, 118: 5, 119: 8,  # fused loads and native value call
    120: 5,  # load local integer and call a user function for its value
    121: 5, 122: 7, 123: 5, 124: 5, 125: 5, 126: 6, 127: 7,  # packed arguments
    128: 3, 129: 3,  # local store and reload
    130: 5, 131: 6, 132: 5,  # immediate stores to local int, global int, global byte
    133: 7,   # string pool reference and global store
    134: 5, 135: 5,  # add immediate or local into the same local
    136: 8, 137: 8, 138: 8, 139: 8, 140: 8, 141: 8, 142: 8, 143: 8,
}
RETURN_OPS = frozenset((68, 69, 110))
IMAGE_LIMIT = 0x800000
HEADER_BYTES = 4


def initializer_width(target: GType, value: ExprNode | None) -> int | None:
    return initializer_layout(target, value).encoded_bytes


def initializer_layout(target: GType, value: ExprNode | None) -> Layout:
    """Global declarations use the same direct stores as assignments."""
    from .jump_bounds import EMPTY
    if value is None or (target.is_const_compile_time_primitive() and value.has_known_value()):
        return EMPTY
    from .emission import global_layout
    return global_layout(target, value, allow_jumps=True)


def patches_complete(layout: Layout) -> bool:
    """Never certify a root whose optimized branch destinations are still pending."""
    return (layout.guard is None and layout.join is None and layout.checked == len(layout.sites)
            and all(site.offset is not None for site in layout.sites))


@dataclass(slots=True)
class ImageSize:
    """Accumulate global and function roots separately, regardless of source order."""
    # 0xA94825 calls 0xAA0D60 even for an empty global initializer list.
    global_bytes: int = HEADER_BYTES + WIDTH[68]
    function_bytes: int = 0
    last_opcode: int = 68
    unknown_initializers: int = 0
    unknown_functions: int = 0
    end_location: tuple[str, int, int] | None = None

    def add_initializer(self, width: int | None, location: tuple[str, int, int]) -> None:
        if width is None:
            self.unknown_initializers += 1
        else:
            self.global_bytes += width
        if not self.function_bytes and width:
            self.end_location = location

    def add_function(self, body: Layout, void: bool, location: tuple[str, int, int]) -> None:
        # Function metadata is kind 1. Only kind 0 records advance the cursor.
        # AA3546 discards an unreachable epilogue after the last back edge.
        # A value-returning function can also end in an unconditional loop.
        terminal = body.last_opcode in RETURN_OPS or (body.no_epilogue and body.last_opcode in (71, 94, 95, 96))
        if body.encoded_bytes is None or not patches_complete(body) or (not terminal and (not void or body.no_epilogue)):
            self.unknown_functions += 1
            return
        self.function_bytes += body.encoded_bytes
        if terminal:
            self.last_opcode = body.last_opcode
        else:
            self.function_bytes += WIDTH[68]
            self.last_opcode = 68
        self.end_location = location

    @property
    def complete(self) -> bool:
        return not (self.unknown_initializers or self.unknown_functions)

    @property
    def byte_count(self) -> int:
        return self.global_bytes + self.function_bytes

    @property
    def last_offset(self) -> int:
        return self.byte_count - WIDTH[self.last_opcode]

    def exceeds_limit(self) -> bool:
        # Each write checks its starting offset. All widths are positive,
        # so the final start is sufficient even for a multi-byte return.
        return self.complete and self.last_offset >= IMAGE_LIMIT

    def report(self) -> dict[str, int]:
        if not self.complete:
            return {"unmeasured_global_initializers": self.unknown_initializers,
                    "unmeasured_functions": self.unknown_functions}
        return {"bytes": self.byte_count, "last_instruction_offset": self.last_offset,
                "limit_bytes": IMAGE_LIMIT}
