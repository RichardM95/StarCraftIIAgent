from __future__ import annotations
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Optional
from weakref import WeakValueDictionary

# Canonical single-character type descriptors used by the Galaxy type system
CHAR_TO_NAME: dict[str, str] = {
    "-": "void",
    "?": "bool",
    "1": "byte",
    "'": "char",
    "2": "color",
    "{": "datetime",
    "3": "fixed",
    "4": "int",
    "s": "string",
    ".": "null",
    "a": "abilcmd",
    "i": "actor",
    "e": "actorscope",
    "j": "aifilter",
    "b": "bank",
    "z": "bitmask",
    "c": "camerainfo",
    "M": "doodad",
    "k": "effecthistory",
    "q": "generichandle",
    "h": "handle",
    "m": "marker",
    "o": "order",
    "l": "playergroup",
    "p": "point",
    "r": "region",
    "R": "revealer",
    "n": "sound",
    "d": "soundlink",
    "x": "text",
    "t": "timer",
    "y": "transmissionsource",
    "T": "trigger",
    "U": "unit",
    "f": "unitfilter",
    "u": "unitgroup",
    "v": "unitref",
    "W": "wave",
    "w": "waveinfo",
    "g": "wavetarget",
}

NAME_TO_CHAR: dict[str, str] = {v: k for k, v in CHAR_TO_NAME.items()}

# Type storage sizes (1 byte for bool/byte/char, 0 for void, 4 bytes for other primitives/handles)
PRIMITIVE_SIZES: dict[str, int] = {
    "-": 0,
    "?": 1,
    "1": 1,
    "'": 1,
}


@dataclass
class GType:
    """Represents a canonical Galaxy compiler type descriptor."""
    mangled: str
    kind: str  # 'prim', 'const', 'array', 'arrayref', 'struct', 'structref', 'func', 'native', 'funcref', 'params'
    size: int = 4
    inner: Optional["GType"] = None         # base type for const/array/arrayref/structref, ret type for func/funcref
    params: Optional[list["GType"]] = None  # parameter types for func/native/funcref/params
    array_len: Optional[int] = 0  # None when the bound needs an unresolved declaration
    struct_name: Optional[str] = None
    fields: dict[str, tuple["GType", int]] = field(default_factory=dict)  # field_name -> (type, offset)
    field_order: list[str] = field(default_factory=list)
    struct_complete: bool = True

    def is_const(self) -> bool:
        return self.kind == "const"

    def could_have_scalar_size(self) -> bool:
        """Scalar checks allow one or four bytes. Unresolved layouts give a lower bound."""
        if self.size in (1, 4):
            return True
        return self.size < 4 and self.has_unresolved_size()

    def storage_types(self) -> Iterator["GType"]:
        """Walk only by-value storage, once per descriptor, even during error recovery."""
        pending = [self]
        seen: set[int] = set()
        while pending:
            item = pending.pop()
            if id(item) in seen:
                continue
            seen.add(id(item))
            yield item
            if item.kind in ("array", "const") and item.inner is not None:
                pending.append(item.inner)
            elif item.kind == "struct":
                pending.extend(t for t, _ in item.fields.values())

    def has_unresolved_size(self) -> bool:
        return any(t.kind == "any" or t.array_len is None for t in self.storage_types())

    def matches_known_shape(self, other: "GType") -> bool:
        """Match declaration identity, relaxing only unresolved parts of a type."""
        if self.mangled == other.mangled:
            return True
        pending = [(self, other)]
        while pending:
            left, right = pending.pop()
            if left is right or left.kind == "any" or right.kind == "any":
                continue
            if left.kind != right.kind:
                return False
            if left.inner is None or right.inner is None:
                if left.mangled != right.mangled:
                    return False
                continue
            if left.kind in ("func", "native", "funcref"):
                # 0xACBA6B compares complete descriptors, including %$ vs %@.
                if left.params is not None and right.params is not None:
                    if (left.uses_native_template() != right.uses_native_template()
                            or len(left.params) != len(right.params)):
                        return False
                    pending.extend(zip(left.params, right.params))
            elif (left.kind == "array" and left.array_len is not None
                  and right.array_len is not None and left.array_len != right.array_len):
                return False
            pending.append((left.inner, right.inner))
        return True

    def uses_native_template(self) -> bool:
        return self.kind == "funcref" and self.mangled.startswith("%$")

    def signature_difference(self, actual: "GType") -> Optional[str]:
        """First differing slot. Binding compares return and parameter types (0xACDCE0)."""
        if self.inner is None or actual.inner is None or not self.inner.matches_known_shape(actual.inner):
            return "return type"
        if self.params is None or actual.params is None:
            return None
        if len(self.params) != len(actual.params):
            return f"parameter count {len(actual.params)}, expected {len(self.params)}"
        for index, (expected, supplied) in enumerate(zip(self.params, actual.params), 1):
            if not expected.matches_known_shape(supplied):
                return f"parameter #{index}"
        return None

    def strip_const(self) -> "GType":
        # Integral scalar types (byte, char, int)
        return self.inner if self.kind == "const" and self.inner is not None else self

    def tag_char(self) -> str:
        t = self.strip_const()
        return t.mangled[0] if t.mangled else "-"

    def is_void(self) -> bool:
        return self.strip_const().mangled == "-"

    def is_void_or_array_of_void(self) -> bool:
        # Numeric scalar types (byte, char, fixed, int)
        cur: Optional[GType] = self
        if cur.is_func_like():
            return False
        while cur is not None:
            if cur.mangled == "-":
                return True
            if cur.is_func_like():
                return False
            cur = cur.inner
        return False

    def is_func_like(self) -> bool:
        # Function-like types: '@' (user func), '$' (native func), '%' (funcref)
        return self.kind == "any_func" or self.tag_char() in ("@", "$", "%")

    def is_handle_lowercase(self) -> bool:
        # Lowercase primitive/handle descriptor: len == 1 and 'a' <= ch <= '{' (97..123)
        t = self.strip_const()
        return len(t.mangled) == 1 and 97 <= ord(t.mangled[0]) <= 123

    def is_nullable(self) -> bool:
        # Nullable types: uppercase handles, lowercase handles/objects, or function-like types
        t = self.strip_const()
        if t.mangled and 65 <= ord(t.mangled[0]) <= 90:
            return True
        if t.mangled and 97 <= ord(t.mangled[0]) <= 123:
            return True
        return t.is_func_like()

    def is_const_compile_time_primitive(self) -> bool:
        # Handle/object types eligible for reference/null checks:
        # Must start with '#' (const), inner must be in {bool '?', byte '1', char '\'', fixed '3', int '4'}
        # Note: 's' (string), '2' (color), '{' (datetime) return False!
        if not self.is_const():
            return False
        inner = self.strip_const()
        return inner.mangled in ("?", "1", "'", "3", "4")

    def contains_data_ref(self) -> bool:
        # Checks whether this type or any inner type is an arrayref ('|') or structref (',')
        cur: Optional[GType] = self
        while cur is not None:
            tc = cur.tag_char()
            if tc in ("|", ","):
                return True
            cur = cur.inner
        return False

    def is_valid_param_type(self) -> bool:
        # Valid function parameter/return scalar/ref type (no raw arrays or structs by value)
        tc = self.tag_char()
        if tc in ("[", "<"):
            return False
        return self.size in (0, 1, 4)

    def pretty(self) -> str:
        """Format arbitrarily deep aliases without recursive diagnostic rendering."""
        pieces: list[str] = []
        pending: list[GType | str] = [self]
        while pending:
            t = pending.pop()
            if isinstance(t, str):
                pieces.append(t)
            elif t.kind == "prim":
                pieces.append(CHAR_TO_NAME.get(t.mangled, t.mangled))
            elif t.kind == "const" and t.inner:
                pieces.append("const ")
                pending.append(t.inner)
            elif t.kind == "array" and t.inner:
                bounds = []
                while t.kind == "array" and t.inner is not None:
                    bounds.append(f"[{t.array_len if t.array_len is not None else '?'}]")
                    t = t.inner
                pending.extend(("".join(bounds), t))
            elif t.kind == "struct":
                pieces.append(f"struct {t.struct_name}")
            elif t.kind in ("structref", "arrayref") and t.inner:
                pieces.append(f"{t.kind}<")
                pending.extend((">", t.inner.struct_name or t.inner))
            elif t.kind in ("func", "native", "funcref"):
                if t.kind == "funcref":
                    pieces.append("funcref<native " if t.uses_native_template() else "funcref<")
                    pending.append(">")
                pending.append(")")
                if t.params:
                    for index in reversed(range(len(t.params))):
                        pending.append(t.params[index])
                        if index:
                            pending.append(", ")
                pending.extend(("(", t.inner or "void"))
            else:
                pieces.append(t.mangled)
        return "".join(pieces)


class TypeSystem:
    """Manages canonical Galaxy types, implicit conversions, and operator typing rules."""

    def __init__(self) -> None:
        self._by_mangled: dict[str, GType] = {}
        # Appending a dimension rebuilds every suffix. Retaining all obsolete
        # suffixes until end of compilation costs cubic space in array rank.
        self._arrays: WeakValueDictionary[str, GType] = WeakValueDictionary()
        for ch, name in CHAR_TO_NAME.items():
            sz = PRIMITIVE_SIZES.get(ch, 4)
            self._by_mangled[ch] = GType(mangled=ch, kind="prim", size=sz)
        # Wildcard 'any' type used ONLY in lenient-externs mode for symbols from missing includes
        self.any_type = GType(mangled="*", kind="any", size=0)
        self.any_func = GType(mangled="@*(*)", kind="any_func", size=4, inner=self.any_type, params=None)

    def prim(self, ch: str) -> GType:
        return self._by_mangled[ch]

    def by_name(self, name: str) -> GType:
        return self._by_mangled[NAME_TO_CHAR[name]]

    def make_const(self, base: GType) -> GType:
        if base.is_const():
            return base
        m = "#" + base.mangled
        if m not in self._by_mangled:
            self._by_mangled[m] = GType(mangled=m, kind="const", size=base.size, inner=base)
        return self._by_mangled[m]

    def make_array(self, elem: GType, length: Optional[int]) -> GType:
        """Append the written bound after existing dimensions, including typedefs.

        Build 98370, 0xAA77F0: int[2][3] has two rows of three ints.
        Rebuild the chain from the inside so shared typedefs stay unchanged.
        """
        original = elem
        outer = []
        while elem.kind == "array" and elem.inner is not None:
            outer.append(elem.array_len)
            elem = elem.inner
        # For equal dimensions prepending keeps the same order, and the
        # entire existing type is already the canonical suffix.
        if outer.count(length) == len(outer):
            return self._array_of(original, length)
        result = self._array_of(elem, length)
        for bound in reversed(outer):
            result = self._array_of(result, bound)
        return result

    def _array_of(self, elem: GType, length: Optional[int]) -> GType:
        m = f"[{length if length is not None else '?'}]{elem.mangled}"
        cached = self._arrays.get(m)
        if cached is not None:
            return cached
        # Every legal bound is positive. Charge only the known minimum while unresolved.
        size = elem.size if length is None else elem.size * length
        if length is not None and length < 0:
            size &= 0xFFFFFFFF  # Recover the native storage size for an invalid dimension.
        result = GType(mangled=m, kind="array", size=size, inner=elem, array_len=length)
        self._arrays[m] = result
        return result

    def make_arrayref(self, arr_type: GType) -> GType:
        m = "|" + arr_type.mangled
        if m not in self._by_mangled:
            self._by_mangled[m] = GType(mangled=m, kind="arrayref", size=4, inner=arr_type)
        return self._by_mangled[m]

    def make_struct(self, name: str) -> GType:
        m = f"<{name}>"
        t = GType(mangled=m, kind="struct", size=0, struct_name=name, struct_complete=False)
        self._by_mangled[m] = t
        return t

    def make_structref(self, st_type: GType) -> GType:
        m = "," + st_type.mangled
        if m not in self._by_mangled:
            self._by_mangled[m] = GType(mangled=m, kind="structref", size=4, inner=st_type)
        return self._by_mangled[m]

    def make_func(self, ret: GType, params: list[GType], is_native: bool = False) -> GType:
        prefix = "$" if is_native else "@"
        p_mangled = "".join(p.mangled for p in params) if params else "-"
        m = f"{prefix}{ret.mangled}({p_mangled})"
        if m not in self._by_mangled:
            self._by_mangled[m] = GType(
                mangled=m,
                kind="native" if is_native else "func",
                size=4,
                inner=ret,
                params=list(params),
            )
        return self._by_mangled[m]

    def make_funcref(self, fn_type: GType) -> GType:
        # Disallow nested funcref inside funcref parameters
        m = "%" + fn_type.mangled
        if m not in self._by_mangled:
            self._by_mangled[m] = GType(
                mangled=m,
                kind="funcref",
                size=4,
                inner=fn_type.inner,
                params=None if fn_type.params is None else list(fn_type.params),
            )
        return self._by_mangled[m]

    def can_basic_convert(self, src: GType, dst: GType) -> bool:
        """Validate explicit/implicit type conversion between source and destination types."""
        if src.kind == "any" or dst.kind == "any":
            return True
        if dst.mangled == "-":
            return False
        v8 = dst.strip_const()
        v9 = src.strip_const()
        if v9.mangled == v8.mangled:
            return True
        # byte ('1') -> int ('4') or fixed ('3')
        if v9.mangled == "1" and v8.mangled in ("4", "3"):
            return True
        # int ('4') -> byte ('1') or fixed ('3')
        if v9.mangled == "4" and v8.mangled in ("1", "3"):
            return True
        # null ('.') -> nullable type (uppercase obj, lowercase handle, func/funcref)
        if v9.mangled == "." and v8.is_nullable():
            return True
        # function ('@'/'$') -> funcref ('%') with matching return + params
        if v8.tag_char() == "%" and v9.is_func_like():
            return v8.signature_difference(v9) is None
        return False

    def check_assign_convert(self, src: GType, dst: GType) -> tuple[bool, Optional[str]]:
        """Check value conversion. The assignment node validates the destination."""
        if src.kind == "any" or dst.kind == "any":
            return True, None
        # 0xACD7F0 binds a matching array/struct before the bulk-copy check.
        # Script Test also accepts a matching function result in this position.
        ref = dst.strip_const()
        if (ref.kind, src.kind) in (("arrayref", "array"), ("structref", "struct")):
            if ref.inner is not None and src.matches_known_shape(ref.inner):
                return True, None

        # Bulk copy check: sizeof > 4 -> e_noBulkCopy
        if src.size > 4 or dst.size > 4:
            return False, "e_noBulkCopy"

        if src.matches_known_shape(dst):
            return True, None

        # 0xACD91C / 0xACD974 require the exact handle descriptor.
        # Only the other side may skip a const prefix before the a..{ test.
        if dst.mangled == "h" and src.is_handle_lowercase():
            return True, None
        if src.mangled == "h" and dst.is_handle_lowercase():
            return True, None

        # null ('.') -> nullable
        if src.mangled == "." and dst.is_nullable():
            return True, None

        if self.can_basic_convert(src, dst):
            return True, None

        return False, "e_noImplicitCast"

    def check_arith_op(self, op: str, lhs: GType, rhs: GType) -> tuple[Optional[GType], Optional[str]]:
        """Type-check arithmetic binary operators (+, -, *, /, %)."""
        if lhs.strip_const().kind == "any" or rhs.strip_const().kind == "any":
            return self.any_type, None
        lt = lhs.strip_const()
        rt = rhs.strip_const()
        # ACE7B0 / ACE670 compare base types without rewriting the
        # descriptor copied from the left child by the constructor.
        if op == "+" and lt.mangled == rt.mangled and lt.mangled in ("s", "x", "p"):
            return lhs, None
        if op == "-" and lt.mangled == rt.mangled and lt.mangled == "p":
            return lhs, None
        # ACEDB1 copies the post-conversion left type, including const.
        # ACDD3A keeps an equal base type unchanged. Only widening a byte
        # or int replaces the left node with a non-const conversion.
        if lt.mangled in ("1", "4", "3") and rt.mangled in ("1", "4", "3"):
            if (lt.mangled == "1" and rt.mangled in ("4", "3")
                    or lt.mangled == "4" and rt.mangled == "3"):
                return rt, None
            return lhs, None
        return None, "e_noImplicitCast"

    def check_bitwise_op(self, lhs: GType, rhs: GType) -> tuple[Optional[GType], Optional[str]]:
        """Type-check bitwise binary operators (&, |, ^)."""
        if lhs.kind == "any" or rhs.kind == "any":
            return self.prim("4"), None
        lt = lhs.strip_const()
        rt = rhs.strip_const()
        if lt.mangled != rt.mangled:
            return None, "e_typeMismatch"
        # Like shifts, this checks the base type but preserves qualifiers.
        if lt.mangled in ("1", "4"):
            return lhs, None
        return None, "e_expectedIntType"

    def check_shift_op(self, lhs: GType, rhs: GType) -> tuple[Optional[GType], Optional[str]]:
        """Type-check bit-shift operators (<<, >>)."""
        if lhs.kind == "any" or rhs.kind == "any":
            return self.prim("4"), None
        lt = lhs.strip_const()
        rt = rhs.strip_const()
        if lt.mangled in ("1", "4") and rt.mangled in ("1", "4"):
            return lhs, None
        return None, "e_expectedIntType"

    def check_rel_op(self, lhs: GType, rhs: GType) -> tuple[Optional[GType], Optional[str]]:
        """Type-check relational comparison operators (<, <=, >, >=)."""
        if lhs.kind == "any" or rhs.kind == "any":
            return self.prim("?"), None
        if lhs.strip_const().mangled == "'" and rhs.strip_const().mangled == "'":
            return self.prim("?"), None
        if self.can_basic_convert(lhs, rhs) or self.can_basic_convert(rhs, lhs):
            return self.prim("?"), None
        return None, "e_noImplicitCast"

    def check_eq_op(self, lhs: GType, rhs: GType) -> tuple[Optional[GType], Optional[str]]:
        """Type-check equality comparison operators (==, !=)."""
        if lhs.kind == "any" or rhs.kind == "any":
            return self.prim("?"), None
        if lhs.is_void() or rhs.is_void():
            return None, "e_noImplicitCast"
        if lhs.strip_const().mangled == rhs.strip_const().mangled:
            return self.prim("?"), None
        if self.can_basic_convert(lhs, rhs) or self.can_basic_convert(rhs, lhs):
            return self.prim("?"), None
        # 98370: equality (0xACEC40) stops after basic conversions.
        # Only the assignment path (0xACD7F0) bridges handle and point etc.
        return None, "e_noImplicitCast"

    def check_logical_op(self, lhs: GType, rhs: GType) -> tuple[Optional[GType], Optional[str]]:
        """Type-check logical operators (&&, ||): both operands must strictly be bool."""
        if lhs.kind == "any" or rhs.kind == "any":
            return self.prim("?"), None
        if lhs.mangled == "?" and rhs.mangled == "?":
            return self.prim("?"), None
        return None, "e_expectedBoolExpr"

    def check_bool_cond(self, expr_type: GType, *, do_while: bool = False) -> tuple[bool, Optional[str]]:
        """Type-check control-flow condition expressions (if/while/do/for)."""
        if expr_type.kind == "any":
            return True, None
        t = expr_type.strip_const()
        # In a do-while node the editor applies the reference check to the body,
        # but still checks the storage size of the condition itself.
        if not do_while and (t.is_func_like() or t.kind in ("arrayref", "structref")):
            return False, "e_expectedBoolExpr"
        if t.could_have_scalar_size():
            return True, None
        return False, "e_expectedBoolExpr"
